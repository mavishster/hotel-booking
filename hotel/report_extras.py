"""Дополнительные показатели для страницы отчётов."""
from collections import OrderedDict
from decimal import Decimal

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from .models import Booking

ZERO = Decimal("0")
LEAD_BUCKETS = (
    (1, gettext_lazy("Same or next day")),
    (7, gettext_lazy("2–7 days")),
    (30, gettext_lazy("8–30 days")),
    (None, gettext_lazy("More than 30 days")),
)


def _width(items, key):
    top = max((item[key] for item in items), default=0)
    for item in items:
        item["width"] = round(item[key] / top * 100) if top else 0
    return items


def _stay_amount(booking):
    total = booking.total_price or ZERO
    return total - booking.meals_total - booking.transfer_total


def extra_reports(report_bookings, revenue_bookings, days, occupied_units_by_room, inventory_units_by_room):
    revenue_list = list(revenue_bookings.select_related("rate_plan"))
    count = len(revenue_list)

    # --- Выручка по статьям ---
    stay = sum((_stay_amount(b) for b in revenue_list), ZERO)
    lunches = sum((b.lunch_amount or ZERO for b in revenue_list), ZERO)
    dinners = sum((b.dinner_amount or ZERO for b in revenue_list), ZERO)
    transfers = sum((b.transfer_total for b in revenue_list), ZERO)
    total = stay + lunches + dinners + transfers
    categories = [
        {"label": _("Accommodation"), "amount": stay},
        {"label": _("Lunches"), "amount": lunches},
        {"label": _("Dinners"), "amount": dinners},
        {"label": _("Transfer"), "amount": transfers},
    ]
    for item in categories:
        item["percent"] = round(item["amount"] / total * 100, 1) if total else 0
    _width(categories, "amount")

    # --- Показатели ---
    nights_sold = sum((b.check_out - b.check_in).days for b in revenue_list)
    guests = sum(b.guest_count for b in revenue_list)
    discounts = ZERO
    discounted = 0
    for booking in revenue_list:
        if booking.price_overridden and booking.calculated_price is not None:
            diff = booking.calculated_price - _stay_amount(booking)
            if diff > 0:
                discounts += diff
                discounted += 1
    metrics = {
        "adr": (stay / nights_sold).quantize(Decimal("1")) if nights_sold else ZERO,
        "average_check": (total / count).quantize(Decimal("1")) if count else ZERO,
        "average_nights": round(nights_sold / count, 1) if count else 0,
        "average_guests": round(guests / count, 1) if count else 0,
        "nights_sold": nights_sold,
        "discounts": discounts,
        "discounted": discounted,
    }

    # --- Загрузка по дням недели ---
    names = [_("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday"), _("Sunday")]
    inventory = sum(inventory_units_by_room.values())
    weekday_rows = []
    for weekday in range(7):
        weekday_days = [day for day in days if day.weekday() == weekday]
        available = inventory * len(weekday_days)
        occupied = sum(
            len(by_night.get(day, ()))
            for by_night in occupied_units_by_room.values()
            for day in weekday_days
        )
        weekday_rows.append({
            "label": names[weekday],
            "weekend": weekday >= 5,
            "occupied": occupied,
            "available": available,
            "percent": round(occupied / available * 100, 1) if available else 0,
        })

    # --- Отмены ---
    all_bookings = list(report_bookings)
    lost = [b for b in all_bookings if b.status in (Booking.Status.CANCELLED, Booking.Status.NO_SHOW)]
    by_source = OrderedDict()
    for booking in lost:
        item = by_source.setdefault(booking.booking_source or "—", {"label": booking.booking_source or "—", "count": 0, "amount": ZERO})
        item["count"] += 1
        item["amount"] += booking.total_price or ZERO
    cancellations = {
        "count": len(lost),
        "no_show": sum(1 for b in lost if b.status == Booking.Status.NO_SHOW),
        "amount": sum((b.total_price or ZERO for b in lost), ZERO),
        "rate": round(len(lost) / len(all_bookings) * 100, 1) if all_bookings else 0,
        "by_source": _width(sorted(by_source.values(), key=lambda i: -i["count"]), "count"),
    }

    # --- За сколько дней бронируют ---
    leads = [max((b.check_in - b.created_at.date()).days, 0) for b in revenue_list]
    buckets = []
    lower = 0
    for upper, label in LEAD_BUCKETS:
        hits = sum(1 for lead in leads if lead >= lower and (upper is None or lead <= upper))
        buckets.append({"label": label, "count": hits,
                        "percent": round(hits / len(leads) * 100) if leads else 0})
        lower = (upper or 0) + 1
    _width(buckets, "count")
    lead_time = {
        "average": round(sum(leads) / len(leads)) if leads else 0,
        "buckets": buckets,
    }

    # --- Деньги по источникам и тарифам ---
    source_money = {}
    plan_money = {}
    for booking in revenue_list:
        source_money[booking.booking_source] = source_money.get(booking.booking_source, ZERO) + (booking.total_price or ZERO)
        plan_name = booking.rate_plan.name if booking.rate_plan_id else None
        plan_money[plan_name] = plan_money.get(plan_name, ZERO) + (booking.total_price or ZERO)

    return {
        "categories": categories,
        "categories_total": total,
        "metrics": metrics,
        "weekday_rows": weekday_rows,
        "cancellations": cancellations,
        "lead_time": lead_time,
        "source_money": source_money,
        "plan_money": plan_money,
    }
