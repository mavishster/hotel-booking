"""Операционные страницы: шахматка (календарь занятости) и др."""
from datetime import date, timedelta

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import Booking, Room

# Брони, которые занимают номер (отменённые и незаезды не показываем).
CALENDAR_STATUSES = (
    Booking.Status.TENTATIVE,
    Booking.Status.CONFIRMED,
    Booking.Status.CHECKED_IN,
    Booking.Status.CHECKED_OUT,
)
CALENDAR_PERIODS = (7, 14, 30)


def _parse_date(value, default):
    try:
        return date.fromisoformat(value) if value else default
    except ValueError:
        return default


@login_required
def booking_calendar(request):
    today = timezone.localdate()
    start = _parse_date(request.GET.get("start"), today)
    try:
        days_count = int(request.GET.get("days", 14))
    except ValueError:
        days_count = 14
    if days_count not in CALENDAR_PERIODS:
        days_count = 14
    end = start + timedelta(days=days_count)  # не включительно
    days = [start + timedelta(days=offset) for offset in range(days_count)]

    rooms = list(
        Room.objects.filter(is_active=True)
        .select_related("room_type")
        .order_by("room_type__name", "number")
    )
    bookings = (
        Booking.objects.filter(
            room__in=rooms,
            status__in=CALENDAR_STATUSES,
            check_in__lt=end,
            check_out__gt=start,
        )
        .select_related("room")
        .prefetch_related("payments", "beds")
        .order_by("check_in")
    )

    bars_by_room = {room.pk: [] for room in rooms}
    busy_by_room = {room.pk: set() for room in rooms}
    for booking in bookings:
        first = max(booking.check_in, start)
        last = min(booking.check_out, end)  # день выезда не занят
        money = booking.payment_summary()
        bars_by_room[booking.room_id].append({
            "booking": booking,
            "col_start": (first - start).days + 1,
            "col_end": (last - start).days + 1,
            "short": (last - first).days <= 1,
            "starts_before": booking.check_in < start,
            "ends_after": booking.check_out > end,
            "nights": (booking.check_out - booking.check_in).days,
            "balance": money["balance"],
            "beds": ", ".join(str(bed.number) for bed in booking.beds.all())
            if booking.booking_mode == Booking.BookingMode.BED else "",
        })
        for offset in range((last - first).days):
            busy_by_room[booking.room_id].add(first + timedelta(days=offset))

    create_url = reverse("booking_create")
    back = f"{reverse('calendar')}?start={start.isoformat()}&days={days_count}"
    groups = []
    for room in rooms:
        cells = [
            {
                "day": day,
                "next": day + timedelta(days=1),
                "weekend": day.weekday() >= 5,
                "busy": day in busy_by_room[room.pk],
            }
            for day in days
        ]
        free_nights = sum(1 for cell in cells if not cell["busy"])
        row = {
            "room": room,
            "cells": cells,
            "bars": bars_by_room[room.pk],
            "free_nights": free_nights,
        }
        if not groups or groups[-1]["room_type"] != room.room_type:
            groups.append({"room_type": room.room_type, "rows": []})
        groups[-1]["rows"].append(row)

    weekday_names = [_("Mo"), _("Tu"), _("We"), _("Th"), _("Fr"), _("Sa"), _("Su")]
    header = [
        {
            "day": day,
            "weekday": weekday_names[day.weekday()],
            "weekend": day.weekday() >= 5,
            "today": day == today,
            "month_start": day.day == 1 or day == start,
        }
        for day in days
    ]

    return render(request, "hotel/calendar.html", {
        "start": start,
        "end_inclusive": end - timedelta(days=1),
        "days_count": days_count,
        "periods": CALENDAR_PERIODS,
        "header": header,
        "groups": groups,
        "today": today,
        "prev_start": start - timedelta(days=days_count),
        "next_start": start + timedelta(days=days_count),
        "create_url": create_url,
        "back_url": back,
    })


DAY_STATUSES = CALENDAR_STATUSES


def _share(count, slots, index):
    """Делим общее количество блюд равномерно по дням, остаток — в первые дни."""
    if not count or slots <= 0 or not 0 <= index < slots:
        return 0
    base, extra = divmod(count, slots)
    return base + (1 if index < extra else 0)


def meals_on_day(booking, day):
    """Сколько завтраков/обедов/ужинов у брони в этот день.

    Завтраки и обеды — на следующий день после каждой ночи,
    ужины — вечером каждой ночи.
    """
    nights = (booking.check_out - booking.check_in).days
    morning = (day - booking.check_in).days - 1  # номер утра после ночи
    evening = (day - booking.check_in).days      # номер вечера (ночи)
    return {
        "breakfast": _share(booking.breakfast_count, nights, morning),
        "lunch": _share(booking.lunch_count, nights, morning),
        "dinner": _share(booking.dinner_count, nights, evening),
    }


def _sort_time(value):
    return (value is None, value or "")


@login_required
def day_sheet(request):
    today = timezone.localdate()
    day = _parse_date(request.GET.get("date"), today)

    bookings = list(
        Booking.objects.filter(
            status__in=DAY_STATUSES,
            check_in__lte=day,
            check_out__gte=day,
        )
        .select_related("room", "room__room_type")
        .prefetch_related("payments")
        .order_by("room__number")
    )
    for booking in bookings:
        booking.money = booking.payment_summary()
        booking.meals_today = meals_on_day(booking, day)
        booking.nights = (booking.check_out - booking.check_in).days

    arrivals = sorted(
        (b for b in bookings if b.check_in == day),
        key=lambda b: (_sort_time(b.arrival_time), b.room.number),
    )
    departures = sorted(
        (b for b in bookings if b.check_out == day),
        key=lambda b: (_sort_time(b.departure_time), b.room.number),
    )
    staying = [b for b in bookings if b.check_in < day < b.check_out]

    transfers = []
    for booking in arrivals:
        if booking.transfer_on_arrival:
            transfers.append({"booking": booking, "kind": "arrival", "time": booking.arrival_time})
    for booking in departures:
        if booking.transfer_on_departure:
            transfers.append({"booking": booking, "kind": "departure", "time": booking.departure_time})
    transfers.sort(key=lambda item: (_sort_time(item["time"]), item["booking"].room.number))

    kitchen = [
        b for b in bookings
        if any(b.meals_today.values())
    ]
    kitchen_totals = {
        meal: sum(b.meals_today[meal] for b in kitchen)
        for meal in ("breakfast", "lunch", "dinner")
    }
    special_diets = [
        b for b in kitchen
        if b.dietary_requirements or b.allergies or b.meal_notes
    ]

    return render(request, "hotel/day_sheet.html", {
        "day": day,
        "today": today,
        "prev_day": day - timedelta(days=1),
        "next_day": day + timedelta(days=1),
        "tomorrow": today + timedelta(days=1),
        "arrivals": arrivals,
        "departures": departures,
        "staying": staying,
        "in_house_guests": sum(b.guest_count for b in bookings if b.check_out > day),
        "transfers": transfers,
        "kitchen": kitchen,
        "kitchen_totals": kitchen_totals,
        "special_diets": special_diets,
        "back_url": f"{reverse('day_sheet')}?date={day.isoformat()}",
    })


DEBT_STATUSES = (
    Booking.Status.TENTATIVE,
    Booking.Status.CONFIRMED,
    Booking.Status.CHECKED_IN,
    Booking.Status.CHECKED_OUT,
)


@login_required
def money_page(request):
    from collections import OrderedDict
    from decimal import Decimal

    from .models import Payment

    today = timezone.localdate()
    tab = request.GET.get("tab") if request.GET.get("tab") in ("debts", "cash") else "debts"

    # --- Долги гостей ---
    bookings = (
        Booking.objects.filter(status__in=DEBT_STATUSES, total_price__isnull=False)
        .select_related("room")
        .prefetch_related("payments")
        .order_by("check_in", "room__number")
    )
    groups = OrderedDict([
        ("left", {"title": _("Already left but not fully paid"), "items": [], "sum": Decimal("0")}),
        ("staying", {"title": _("Staying now"), "items": [], "sum": Decimal("0")}),
        ("soon", {"title": _("Arriving within 7 days"), "items": [], "sum": Decimal("0")}),
        ("later", {"title": _("Arriving later"), "items": [], "sum": Decimal("0")}),
    ])
    soon_limit = today + timedelta(days=7)
    for booking in bookings:
        money = booking.payment_summary()
        if money["balance"] <= 0:
            continue
        booking.money = money
        if booking.status == Booking.Status.CHECKED_OUT or booking.check_out <= today:
            key = "left"
        elif booking.check_in <= today:
            key = "staying"
        elif booking.check_in <= soon_limit:
            key = "soon"
        else:
            key = "later"
        booking.no_prepayment = money["paid"] <= 0
        groups[key]["items"].append(booking)
        groups[key]["sum"] += money["balance"]
    debts_total = sum((group["sum"] for group in groups.values()), Decimal("0"))
    debts_count = sum(len(group["items"]) for group in groups.values())

    # --- Касса за день ---
    day = _parse_date(request.GET.get("date"), today)
    payments = list(
        Payment.objects.filter(created_at__date=day)
        .select_related("booking", "booking__room", "created_by")
        .order_by("created_at")
    )
    by_method = OrderedDict()
    by_user = OrderedDict()
    cash_total = Decimal("0")
    for payment in payments:
        sign = -1 if payment.transaction_type == Payment.TransactionType.REFUND else 1
        amount = payment.amount * sign
        payment.signed_amount = amount
        cash_total += amount
        method = by_method.setdefault(payment.method, {
            "label": payment.get_method_display(), "income": Decimal("0"),
            "refunds": Decimal("0"), "net": Decimal("0"), "count": 0,
        })
        method["count"] += 1
        method["net"] += amount
        if sign > 0:
            method["income"] += payment.amount
        else:
            method["refunds"] += payment.amount
        user_name = payment.created_by.get_username() if payment.created_by else "—"
        user = by_user.setdefault(user_name, {"name": user_name, "methods": OrderedDict(), "net": Decimal("0")})
        user["net"] += amount
        user["methods"][payment.get_method_display()] = (
            user["methods"].get(payment.get_method_display(), Decimal("0")) + amount
        )
    for method_value, label in Payment.Method.choices:
        by_method.setdefault(method_value, {
            "label": label, "income": Decimal("0"), "refunds": Decimal("0"),
            "net": Decimal("0"), "count": 0,
        })

    return render(request, "hotel/money.html", {
        "tab": tab,
        "today": today,
        "groups": groups,
        "debts_total": debts_total,
        "debts_count": debts_count,
        "day": day,
        "prev_day": day - timedelta(days=1),
        "next_day": day + timedelta(days=1),
        "payments": payments,
        "by_method": [by_method[value] for value, _label in Payment.Method.choices] + [
            item for key, item in by_method.items() if key not in Payment.Method.values
        ],
        "cash_box": by_method[Payment.Method.CASH],
        "by_user": [
            {**user, "methods": list(user["methods"].items())} for user in by_user.values()
        ],
        "cash_total": cash_total,
    })
