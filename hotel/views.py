
import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.views import LoginView, LogoutView
from django.db.models import Count, Q, Sum
from django.views.decorators.http import require_POST
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _

from .audit import log_action, payment_text
from .models import AuditLog, Bed, Booking, HotelSettings, Payment, RatePlan, Room
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.core.exceptions import ValidationError

from .forms import BookingForm
from .report_extras import extra_reports
from .messaging import booking_messages, qr_url, whatsapp_number

import json

from django.http import JsonResponse

from .services import (
    calculate_booking_breakdown,
    calculate_booking_total,
    plans_for_room,
    save_booking_safely,
)

def _lookup_labels():
    return {
        "found": _("Guest found"),
        "visits": _("Stays"),
        "last": _("last"),
        "spent": _("spent"),
        "card": _("guest card"),
        "fill": _("Fill in"),
        "replace_name": _("Replace the name with"),
    }


def _safe_next(request):
    """Адрес возврата из ?next=, только внутри нашего сайта."""
    target = request.GET.get("next") or ""
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return ""


def _other_payments_total(booking):
    """Оплаты по брони, кроме предоплаты из формы (возвраты вычитаются)."""
    money = booking.payment_summary()
    return money["paid"] - money["prepaid"]


def _price_labels(request):
    return {
        "lang": (request.LANGUAGE_CODE or "ru")[:2],
        "adults": [_("adult"), _("adults (2-4)"), _("adults")],
        "children": [_("child"), _("children (2-4)"), _("children")],
        "nights": [_("night"), _("nights (2-4)"), _("nights")],
        "breakfasts": _("Breakfasts"),
        "lunches": _("Lunches"),
        "dinners": _("Dinners"),
        "included": _("included"),
        "years": _("years old"),
        "lunches_label": _("Lunches"),
        "pcs": _("pcs."),
        "transfer": _("Transfer"),
        "total_with_extras": _("Total with meals and transfer"),
        "dinners_label": _("Dinners"),
        "child_n": _("Child"),
        "choose_age": _("— age —"),
        "under_one": _("under 1 year"),
        "years_one": _("year"),
        "years_few": _("years (2-4)"),
        "years_many": _("years"),
        "per_unit": _("per unit"),
        "children_surcharge": _("children surcharge"),
        "discount": _("Discount"),
        "markup": _("Markup"),
        "balance": _("Balance due"),
        "other_paid": _("Other payments"),
        "fully_paid": _("Fully paid"),
        "overpaid": _("Overpaid"),
        "unavailable": _("Could not calculate the price. Check the connection."),
    }


# Брони, которые занимают номер (не отменены, гость не выехал).
ACTIVE_STATUSES = [
    Booking.Status.TENTATIVE,
    Booking.Status.CONFIRMED,
    Booking.Status.CHECKED_IN,
]


class StaffLoginView(LoginView):
    template_name = "hotel/login.html"
    redirect_authenticated_user = True


class StaffLogoutView(LogoutView):
    next_page = reverse_lazy("login")


@login_required
def dashboard(request):
    today = timezone.localdate()

    try:
        month = int(request.GET.get("month", today.month))
        year = int(request.GET.get("year", today.year))
        first_day = date(year, month, 1)
    except (TypeError, ValueError):
        first_day = today.replace(day=1)
        year, month = first_day.year, first_day.month

    month_grid_start = first_day - timedelta(days=first_day.weekday())
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    month_grid_end = last_day + timedelta(days=(6 - last_day.weekday()))
    days = [
        month_grid_start + timedelta(days=offset)
        for offset in range((month_grid_end - month_grid_start).days + 1)
    ]
    rooms = list(Room.objects.filter(is_active=True).select_related("room_type").order_by("number"))
    bookings = (
        Booking.objects.filter(
            room__in=rooms,
            check_in__lte=month_grid_end,
            check_out__gt=month_grid_start,
        )
        .exclude(status__in=[Booking.Status.CANCELLED, Booking.Status.NO_SHOW])
        .select_related("room")
        .prefetch_related("beds")
        .order_by("check_in")
    )
    bookings_by_room = {room.id: [] for room in rooms}
    for booking in bookings:
        bookings_by_room[booking.room_id].append(booking)

    calendar_rows = []
    for room in rooms:
        cells = []
        for day in days:
            day_bookings = [
                booking for booking in bookings_by_room[room.id]
                if booking.check_in <= day < booking.check_out
            ]
            cells.append({"day": day, "bookings": day_bookings})
        calendar_rows.append({"room": room, "cells": cells})

    previous_month = first_day - timedelta(days=1)
    next_month = last_day + timedelta(days=1)

    context = {
        "active_bookings": Booking.objects.filter(
            status__in=ACTIVE_STATUSES,
            check_out__gt=today,
        ).count(),
        "free_rooms_today": len(rooms) - len({
            booking.room_id
            for booking in Booking.objects.filter(
                room__in=rooms,
                status__in=ACTIVE_STATUSES,
                check_in__lte=today,
                check_out__gt=today,
            ).only("room_id")
        }),
        "total_rooms": len(rooms),
        "arrivals_today": Booking.objects.filter(
            status__in=ACTIVE_STATUSES,
            check_in=today,
        ).count(),
        "departures_today": Booking.objects.filter(
            status__in=[*ACTIVE_STATUSES, Booking.Status.CHECKED_OUT],
            check_out=today,
        ).count(),
        "calendar_days": days,
        "calendar_rows": calendar_rows,
        "calendar_month": first_day,
        "calendar_previous": previous_month,
        "calendar_next": next_month,
        "calendar_today": today,
    }

    return render(request, "hotel/dashboard.html", context)
@login_required
def booking_list(request):
    bookings = (
        Booking.objects
        .select_related("room")
        .prefetch_related("beds", "payments")
        .order_by("check_in", "room__number")
    )
    bookings = list(bookings)
    for booking in bookings:
        booking.money = booking.payment_summary()

    return render(
        request,
        "hotel/booking_list.html",
        {"bookings": bookings},
    )


@login_required
def reports(request):
    today = timezone.localdate()
    default_start = today.replace(day=1)
    default_end = date(
        today.year,
        today.month,
        calendar.monthrange(today.year, today.month)[1],
    )
    start_date = default_start
    end_date = default_end

    requested_start = request.GET.get("start_date")
    requested_end = request.GET.get("end_date")
    if requested_start or requested_end:
        try:
            start_date = date.fromisoformat(requested_start)
            end_date = date.fromisoformat(requested_end)
        except (TypeError, ValueError):
            messages.error(request, _("Enter valid start and end dates."))
            start_date, end_date = default_start, default_end
        else:
            if end_date < start_date:
                messages.error(request, _("The end date must be on or after the start date."))
                start_date, end_date = default_start, default_end
            elif (end_date - start_date).days >= 90:
                messages.error(request, _("Choose a date range of 90 days or less."))
                start_date, end_date = default_start, default_end

    days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    report_bookings = Booking.objects.filter(check_in__range=(start_date, end_date))
    revenue_bookings = report_bookings.filter(
        status__in=[
            Booking.Status.CONFIRMED,
            Booking.Status.CHECKED_IN,
            Booking.Status.CHECKED_OUT,
        ],
    )
    booked_revenue = (
        revenue_bookings.aggregate(total=Sum("total_price"))["total"]
        or Decimal("0.00")
    )
    payment_rows = (
        Payment.objects.filter(created_at__date__range=(start_date, end_date))
        .values("created_at__date")
        .annotate(
            collected=Sum("amount", filter=Q(transaction_type=Payment.TransactionType.PAYMENT)),
            refunded=Sum("amount", filter=Q(transaction_type=Payment.TransactionType.REFUND)),
        )
    )
    daily_payments = {
        row["created_at__date"]: (row["collected"] or Decimal("0.00"))
        - (row["refunded"] or Decimal("0.00"))
        for row in payment_rows
    }
    net_collected = sum(daily_payments.values(), Decimal("0.00"))
    max_daily_amount = max(
        (abs(amount) for amount in daily_payments.values()),
        default=Decimal("0.00"),
    )
    daily_chart = [
        {
            "day": day,
            "amount": daily_payments.get(day, Decimal("0.00")),
            "height": (
                max(4, round(abs(daily_payments.get(day, Decimal("0.00"))) / max_daily_amount * 100))
                if max_daily_amount
                else 0
            ),
        }
        for day in days
    ]

    active_rooms = list(
        Room.objects.filter(is_active=True)
        .select_related("room_type")
        .order_by("number")
    )
    active_beds_by_room = {room.pk: set() for room in active_rooms}
    for bed in Bed.objects.filter(
        room_id__in=active_beds_by_room,
        is_active=True,
    ).values("id", "room_id"):
        active_beds_by_room[bed["room_id"]].add(bed["id"])
    inventory_units_by_room = {
        room_id: len(bed_ids) or 1
        for room_id, bed_ids in active_beds_by_room.items()
    }
    occupied_units_by_room = {room.pk: {} for room in active_rooms}
    # Сумма по номеру за период: доля стоимости брони за ночи внутри периода.
    amount_by_room = {room.pk: Decimal("0.00") for room in active_rooms}
    occupancy_bookings = (
        Booking.objects.filter(
            room__in=active_rooms,
            check_in__lt=end_date + timedelta(days=1),
            check_out__gt=start_date,
            status__in=[
                Booking.Status.CONFIRMED,
                Booking.Status.CHECKED_IN,
                Booking.Status.CHECKED_OUT,
            ],
        )
        .select_related("room")
        .prefetch_related("beds")
    )
    for booking in occupancy_bookings:
        room_id = booking.room_id
        if booking.booking_mode == Booking.BookingMode.ROOM:
            occupied_units = active_beds_by_room[room_id] or {None}
        else:
            occupied_units = {
                bed.pk for bed in booking.beds.all()
                if bed.is_active and bed.room_id == room_id
            }
        first_night = max(start_date, booking.check_in)
        last_night = min(end_date + timedelta(days=1), booking.check_out)
        nights_in_period = (last_night - first_night).days
        booking_nights = (booking.check_out - booking.check_in).days
        if booking.total_price and booking_nights > 0 and nights_in_period > 0:
            amount_by_room[room_id] += (
                booking.total_price * nights_in_period / booking_nights
            )
        for offset in range(nights_in_period):
            night = first_night + timedelta(days=offset)
            occupied_units_by_room[room_id].setdefault(night, set()).update(
                occupied_units
            )

    total_unit_nights = sum(inventory_units_by_room.values()) * len(days)
    occupied_unit_nights = sum(
        len(units) for occupied_by_night in occupied_units_by_room.values()
        for units in occupied_by_night.values()
    )
    occupancy_percent = (
        round(occupied_unit_nights / total_unit_nights * 100, 1)
        if total_unit_nights
        else 0
    )
    room_chart = []
    for room in active_rooms:
        unit_nights = sum(
            len(units)
            for units in occupied_units_by_room[room.pk].values()
        )
        total_room_unit_nights = inventory_units_by_room[room.pk] * len(days)
        room_chart.append({
            "room": room,
            "unit_nights": unit_nights,
            "total_unit_nights": total_room_unit_nights,
            "percent": round(unit_nights / total_room_unit_nights * 100, 1),
            "amount": amount_by_room[room.pk].quantize(Decimal("0.01")),
        })
    room_chart.sort(key=lambda item: (-item["unit_nights"], item["room"].number))
    rooms_total_amount = sum((item["amount"] for item in room_chart), Decimal("0.00"))

    status_counts = report_bookings.values("status").annotate(total=Count("id")).order_by()
    status_labels = dict(Booking.Status.choices)
    booking_statuses = [
        {"label": status_labels.get(row["status"], row["status"]), "count": row["total"]}
        for row in status_counts
    ]
    source_counts = (
        report_bookings.values("booking_source")
        .annotate(total=Count("id"))
        .order_by("-total", "booking_source")
    )
    booking_sources = [
        {
            "label": row["booking_source"],
            "count": row["total"],
        }
        for row in source_counts
    ]
    # Тарифы и питание считаем только по состоявшимся (не отменённым) броням.
    live_bookings = report_bookings.exclude(
        status__in=[Booking.Status.CANCELLED, Booking.Status.NO_SHOW]
    )
    plan_counts = (
        live_bookings.values("rate_plan__name")
        .annotate(total=Count("id"))
        .order_by("-total", "rate_plan__name")
    )
    booking_plans = [
        {"label": row["rate_plan__name"] or _("Without rate"), "count": row["total"]}
        for row in plan_counts
    ]
    meals = live_bookings.aggregate(
        breakfasts=Sum("breakfast_count"),
        lunches=Sum("lunch_count"),
        lunch_amount=Sum("lunch_amount"),
        dinners=Sum("dinner_count"),
        dinner_amount=Sum("dinner_amount"),
        transfers=Count("id", filter=Q(has_transfer=True)),
        transfer_amount=Sum("transfer_amount", filter=Q(has_transfer=True)),
    )
    meals = {key: value or 0 for key, value in meals.items()}
    meals["amount"] = meals["lunch_amount"] + meals["dinner_amount"]

    extras = extra_reports(
        report_bookings, revenue_bookings, days,
        occupied_units_by_room, inventory_units_by_room,
    )
    for item in booking_sources:
        item["amount"] = extras["source_money"].get(item["label"], Decimal("0"))
    for item, row in zip(booking_plans, plan_counts):
        item["amount"] = extras["plan_money"].get(row["rate_plan__name"], Decimal("0"))

    max_mix_count = max(
        [item["count"] for item in booking_statuses + booking_sources + booking_plans],
        default=0,
    )
    for item in booking_statuses + booking_sources + booking_plans:
        item["width"] = round(item["count"] / max_mix_count * 100) if max_mix_count else 0

    return render(request, "hotel/reports.html", {
        "start_date": start_date,
        "end_date": end_date,
        "report_days": len(days),
        "booking_count": report_bookings.count(),
        "booked_revenue": booked_revenue,
        "rooms_total_amount": rooms_total_amount,
        "net_collected": net_collected,
        "occupancy_percent": occupancy_percent,
        "occupied_unit_nights": occupied_unit_nights,
        "total_unit_nights": total_unit_nights,
        "daily_chart": daily_chart,
        "room_chart": room_chart,
        "booking_statuses": booking_statuses,
        "booking_sources": booking_sources,
        "booking_plans": booking_plans,
        "meals": meals,
        **extras,
    })



@login_required
def booking_create(request):
    if request.method == "POST":
        form = BookingForm(request.POST)

        if form.is_valid():
            booking = form.save(commit=False)

            try:
                form.apply_price(booking, calculate_booking_total(
                    booking,
                    beds_count=form.cleaned_data["beds"].count(),
                ))
            except ValueError as error:
                form.add_error(None, str(error))
            else:
                booking.created_by = request.user
                try:
                    save_booking_safely(booking, form.cleaned_data["beds"])
                    log_action(request.user, AuditLog.Action.BOOKING_CREATED, booking,
                               f"итог {booking.total_price} KGS")
                    form.save_prepayment(booking, request.user)
                except ValidationError as error:
                    for field, errors in getattr(error, "message_dict", {}).items():
                        for message in errors:
                            form.add_error(field if field in form.fields else None, message)
                else:

                    messages.success(
                        request,
                        f"Бронирование для {booking.guest_name or 'гостя'} создано. "
                        f"Стоимость: {booking.total_price} KGS.",
                    )
                    return redirect(_safe_next(request) or "booking_list")
       

    else:
        initial = {}
        for field in ("room", "check_in", "check_out", "guest_name", "guest_phone"):
            if request.GET.get(field):
                initial[field] = request.GET[field]
        form = BookingForm(initial=initial)

    return render(
        request,
        "hotel/booking_form.html",
        {
            "form": form,
            "price_labels": _price_labels(request),
            "next_url": _safe_next(request),
            "lookup_labels": _lookup_labels(),
        },
    )


@login_required
def booking_detail(request, booking_id):
    booking = get_object_or_404(
        Booking.objects.select_related("room", "room__room_type", "created_by")
        .prefetch_related("beds", "payments"),
        pk=booking_id,
    )
    money = booking.payment_summary()
    return render(request, "hotel/booking_detail.html", {
        "booking": booking,
        "money": money,
        "payments": sorted(booking.payments.all(), key=lambda p: p.created_at),
        "payment_methods": Payment.Method.choices,
        "allowed_statuses": booking.STATUS_TRANSITIONS.get(booking.status, set()),
        "status_choices": Booking.Status.choices,
        "wa_messages": booking_messages(booking, request),
        "wa_number": whatsapp_number(booking),
        "wa_qr_url": qr_url(HotelSettings.load(), request),
    })


@login_required
def booking_change_status(request, booking_id):
    booking = get_object_or_404(Booking, pk=booking_id)
    if request.method == "POST":
        new_status = request.POST.get("status")
        reason = request.POST.get("cancellation_reason", "")
        try:
            from django.db import transaction
            with transaction.atomic():
                locked_booking = Booking.objects.select_for_update().get(pk=booking.pk)
                booking.refresh_from_db()
                if booking.status != locked_booking.status:
                    booking = locked_booking
                old_status = booking.get_status_display()
                booking.transition_to(new_status, reason=reason)
                details = f"{old_status} → {booking.get_status_display()}"
                if reason:
                    details += f"; причина: {reason}"
                log_action(request.user, AuditLog.Action.BOOKING_STATUS, booking, details)
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        else:
            messages.success(request, _("Booking status updated."))
    else:
        return redirect("booking_detail", booking_id=booking.pk)
    return redirect(_safe_next(request) or reverse("booking_detail", args=[booking.pk]))


@login_required
def booking_edit(request, booking_id):
    booking = get_object_or_404(Booking.objects.prefetch_related("beds"), pk=booking_id)
    old_total = booking.total_price
    if request.method == "POST":
        form = BookingForm(request.POST, instance=booking)
        if form.is_valid():
            updated_booking = form.save(commit=False)
            try:
                form.apply_price(updated_booking, calculate_booking_total(
                    updated_booking,
                    beds_count=form.cleaned_data["beds"].count(),
                ))
            except ValueError as error:
                form.add_error(None, str(error))
            else:
                try:
                    save_booking_safely(updated_booking, form.cleaned_data["beds"])
                    changed = ", ".join(form.changed_data) or "без изменений полей"
                    if old_total != updated_booking.total_price:
                        changed += f"; итог {old_total} → {updated_booking.total_price} KGS"
                    log_action(request.user, AuditLog.Action.BOOKING_UPDATED, updated_booking, changed)
                    form.save_prepayment(updated_booking, request.user)
                except ValidationError as error:
                    for field, errors in getattr(error, "message_dict", {}).items():
                        for message in errors:
                            form.add_error(field if field in form.fields else None, message)
                else:
                    messages.success(request, _("Booking updated."))
                    return redirect("booking_detail", booking_id=booking.pk)
    else:
        form = BookingForm(instance=booking)
    return render(
        request,
        "hotel/booking_form.html",
        {
            "form": form,
            "booking": booking,
            "price_labels": _price_labels(request),
            "other_paid": _other_payments_total(booking),
            "lookup_labels": _lookup_labels(),
        },
    )


@login_required
def booking_quote(request):
    """Предварительный расчёт стоимости для формы брони (без сохранения)."""
    params = request.GET
    try:
        room = Room.objects.select_related("room_type").get(pk=int(params.get("room")))
        check_in = date.fromisoformat(params.get("check_in", ""))
        check_out = date.fromisoformat(params.get("check_out", ""))
        adults = int(params.get("adults_count") or 0)
        ages = json.loads(params.get("children_ages") or "[]")
        if not isinstance(ages, list) or not all(isinstance(a, int) for a in ages):
            raise ValueError
    except (TypeError, ValueError, Room.DoesNotExist):
        return JsonResponse({"ok": False, "error": _("Fill in room, dates and guests to see the price.")})

    if check_out <= check_in:
        return JsonResponse({"ok": False, "error": _("Check-out must be after check-in.")})
    if (check_out - check_in).days > 366:
        return JsonResponse({"ok": False, "error": _("The stay is too long.")})

    booking_mode = params.get("booking_mode") or Booking.BookingMode.ROOM
    beds_count = len(params.getlist("beds"))
    rate_plan = None
    if params.get("rate_plan"):
        rate_plan = RatePlan.objects.filter(pk=params.get("rate_plan")).first()
    else:
        applicable = list(plans_for_room(room, booking_mode))
        if len(applicable) > 1:
            return JsonResponse({"ok": False, "error": _("Select a rate to see the price.")})
    booking = Booking(
        room=room,
        booking_mode=booking_mode,
        check_in=check_in,
        check_out=check_out,
        adults_count=adults,
        children_count=len(ages),
        children_ages=ages,
        rate_plan=rate_plan,
    )
    try:
        breakdown = calculate_booking_breakdown(booking, beds_count=beds_count)
    except ValueError as error:
        return JsonResponse({"ok": False, "error": str(error)})

    return JsonResponse({
        "ok": True,
        "nights_count": len(breakdown["nights"]),
        "total": str(breakdown["total"]),
        "nights": [
            {
                "date": night["date"].strftime("%d.%m.%Y"),
                "rule": night["rule"],
                "plan": night["plan"],
                "is_base": night["is_base"],
                "rate": str(night["rate"]),
                "per_person": night["per_person"],
                "base_amount": str(night["base_amount"]),
                "children_surcharge": str(night["children_surcharge"]),
                "total": str(night["total"]),
            }
            for night in breakdown["nights"]
        ],
    })


@login_required
@require_POST
def booking_add_payment(request, booking_id):
    """Добавляет оплату (или возврат) по брони."""
    booking = get_object_or_404(Booking, pk=booking_id)
    try:
        amount = Decimal(request.POST.get("amount", "").replace(",", ".").replace(" ", ""))
    except ArithmeticError:
        amount = None
    if amount is None or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
        messages.error(request, _("Enter a positive amount."))
        return redirect("booking_detail", booking_id=booking.pk)

    method = request.POST.get("method")
    if method not in Payment.Method.values:
        method = Payment.Method.CASH
    transaction_type = request.POST.get("transaction_type")
    if transaction_type not in Payment.TransactionType.values:
        transaction_type = Payment.TransactionType.PAYMENT

    payment = Payment.objects.create(
        booking=booking,
        amount=amount,
        method=method,
        transaction_type=transaction_type,
        comment=request.POST.get("comment", "").strip()[:500],
        created_by=request.user,
    )
    log_action(request.user, AuditLog.Action.PAYMENT_ADDED, booking, payment_text(payment))
    messages.success(request, _("Payment recorded."))
    return redirect("booking_detail", booking_id=booking.pk)


@login_required
@permission_required("hotel.delete_booking", raise_exception=True)
def booking_delete(request, booking_id):
    """Удаление брони вместе с её оплатами (только для администраторов)."""
    from django.db import transaction

    booking = get_object_or_404(Booking.objects.select_related("room"), pk=booking_id)
    if request.method == "POST":
        guest = booking.guest_name or _("guest")
        with transaction.atomic():
            payments = [payment_text(p) for p in booking.payments.all()]
            details = f"итог {booking.total_price} KGS"
            if payments:
                details += "; удалены оплаты: " + "; ".join(payments)
            log_action(request.user, AuditLog.Action.BOOKING_DELETED, booking, details,
                       keep_booking_link=False)
            booking.payments.all().delete()
            booking.delete()
        messages.success(request, _("Booking for %(guest)s deleted.") % {"guest": guest})
        return redirect("booking_list")
    return render(request, "hotel/booking_confirm_delete.html", {
        "booking": booking,
        "payments_count": booking.payments.count(),
    })


@login_required
@permission_required("hotel.delete_payment", raise_exception=True)
@require_POST
def payment_delete(request, payment_id):
    payment = get_object_or_404(Payment.objects.select_related("booking__room"), pk=payment_id)
    booking_id = payment.booking_id
    log_action(request.user, AuditLog.Action.PAYMENT_DELETED, payment.booking, payment_text(payment))
    payment.delete()
    messages.success(request, _("Payment deleted."))
    return redirect("booking_detail", booking_id=booking_id)
