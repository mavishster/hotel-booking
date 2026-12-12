"""Выгрузка броней и платежей за период в Excel."""
import calendar
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import Booking, Payment

MONEY = '#,##0" KGS";-#,##0" KGS"'
HEADER_FILL = PatternFill("solid", fgColor="E8EDFF")


def _period(request):
    today = timezone.localdate()
    start = today.replace(day=1)
    end = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    try:
        req_start = date.fromisoformat(request.GET.get("start_date", ""))
        req_end = date.fromisoformat(request.GET.get("end_date", ""))
    except ValueError:
        return start, end
    if req_start <= req_end and (req_end - req_start).days < 366:
        return req_start, req_end
    return start, end


def _sheet(workbook, title, headers, rows, money_columns=(), widths=None, first=False):
    sheet = workbook.active if first else workbook.create_sheet()
    sheet.title = title[:31]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in rows:
        sheet.append(row)
    for index, header in enumerate(headers, start=1):
        letter = get_column_letter(index)
        width = (widths or {}).get(index) or max(10, min(40, len(str(header)) + 4))
        sheet.column_dimensions[letter].width = width
        if index in money_columns:
            for cell in sheet[letter][1:]:
                cell.number_format = MONEY
    sheet.freeze_panes = "A2"
    if rows:
        sheet.auto_filter.ref = sheet.dimensions
    return sheet


def _local(dt):
    return timezone.localtime(dt).replace(tzinfo=None) if dt else None


@login_required
def export_excel(request):
    start, end = _period(request)
    bookings = list(
        Booking.objects.filter(check_in__range=(start, end))
        .select_related("room", "rate_plan", "created_by")
        .prefetch_related("payments")
        .order_by("check_in", "room__number")
    )
    payments = list(
        Payment.objects.filter(created_at__date__range=(start, end))
        .select_related("booking", "booking__room", "created_by")
        .order_by("created_at")
    )

    workbook = Workbook()
    booking_rows = []
    for b in bookings:
        money = b.payment_summary()
        total = b.total_price or Decimal("0")
        stay = total - b.meals_total - b.transfer_total
        booking_rows.append([
            b.pk, b.guest_name, b.guest_phone, b.room.number, b.check_in, b.check_out,
            (b.check_out - b.check_in).days, b.adults_count, b.children_count,
            ", ".join(str(age) for age in b.children_ages or []),
            b.rate_plan.name if b.rate_plan_id else "", b.booking_source, b.get_status_display(),
            stay, b.lunch_amount or 0, b.dinner_amount or 0, b.transfer_total, total,
            money["paid"], money["balance"],
            _local(b.created_at), b.created_by.get_username() if b.created_by else "",
            b.special_requests,
        ])
    _sheet(workbook, _("Bookings"), [
        "№", _("Guest"), _("Phone"), _("Room"), _("Check-in"), _("Check-out"), _("Nights"),
        _("Adults"), _("Children"), _("Children ages"), _("Rate"), _("Source"), _("Status"),
        _("Accommodation"), _("Lunches"), _("Dinners"), _("Transfer"), _("Total"),
        _("Paid"), _("Balance"), _("Created"), _("Created by"), _("Special requests"),
    ], booking_rows, money_columns=range(14, 21),
        widths={2: 22, 3: 16, 4: 14, 5: 12, 6: 12, 11: 22, 12: 14, 13: 16, 21: 17, 23: 30}, first=True)
    for row in workbook.active.iter_rows(min_row=2):
        row[4].number_format = row[5].number_format = "DD.MM.YYYY"
        row[20].number_format = "DD.MM.YYYY HH:MM"

    payment_rows = []
    for p in payments:
        sign = -1 if p.transaction_type == Payment.TransactionType.REFUND else 1
        payment_rows.append([
            _local(p.created_at), p.booking.guest_name, p.booking.room.number,
            p.get_transaction_type_display(), p.get_method_display(), p.amount * sign,
            _("yes") if p.is_prepayment else "", p.created_by.get_username() if p.created_by else "",
            p.comment,
        ])
    sheet = _sheet(workbook, _("Payments"), [
        _("Date"), _("Guest"), _("Room"), _("Type"), _("Method"), _("Amount"),
        _("Prepayment"), _("Employee"), _("Comment"),
    ], payment_rows, money_columns=(6,), widths={1: 17, 2: 22, 9: 30})
    for row in sheet.iter_rows(min_row=2):
        row[0].number_format = "DD.MM.YYYY HH:MM"

    # Сводка
    live = [b for b in bookings if b.status in (
        Booking.Status.CONFIRMED, Booking.Status.CHECKED_IN, Booking.Status.CHECKED_OUT)]
    summary = workbook.create_sheet(_("Summary"), 0)
    summary.column_dimensions["A"].width = 36
    summary.column_dimensions["B"].width = 18
    summary.append([_("Period"), f"{start:%d.%m.%Y} — {end:%d.%m.%Y}"])
    summary.append([])
    lines = [
        (_("Bookings"), len(bookings), None),
        (_("Confirmed bookings"), len(live), None),
        (_("Booked revenue"), sum((b.total_price or 0 for b in live), Decimal("0")), MONEY),
        (_("Accommodation"), sum(((b.total_price or 0) - b.meals_total - b.transfer_total for b in live), Decimal("0")), MONEY),
        (_("Lunches"), sum((b.lunch_amount or 0 for b in live), Decimal("0")), MONEY),
        (_("Dinners"), sum((b.dinner_amount or 0 for b in live), Decimal("0")), MONEY),
        (_("Transfer"), sum((b.transfer_total for b in live), Decimal("0")), MONEY),
        (_("Nights sold"), sum((b.check_out - b.check_in).days for b in live), None),
        (_("Payments received (minus refunds)"), sum((r[5] for r in payment_rows), Decimal("0")), MONEY),
        (_("Cancelled and no-shows"), sum(1 for b in bookings if b.status in (Booking.Status.CANCELLED, Booking.Status.NO_SHOW)), None),
    ]
    for label, value, fmt in lines:
        summary.append([label, value])
        if fmt:
            summary.cell(row=summary.max_row, column=2).number_format = fmt
    summary["A1"].font = Font(bold=True)
    workbook.active = 0

    buffer = BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="report_{start:%Y-%m-%d}_{end:%Y-%m-%d}.xlsx"'
    return response
