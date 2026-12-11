from datetime import timedelta
from decimal import Decimal
from django.utils import timezone

from django.db import models

from .models import Booking, RatePlan, RateRule


def get_room_rate_for_date(room, booking_mode, date, rate_plan=None):
    """Возвращает цену за ночь с учетом тарифов и приоритетов."""
    return get_room_rate_rule_for_date(room, booking_mode, date, rate_plan).price


def plans_for_room(room, booking_mode):
    """Активные тарифы, которые относятся к номеру или его типу."""
    return RatePlan.objects.filter(
        is_active=True,
        booking_mode=booking_mode,
    ).filter(
        models.Q(room=room)
        | models.Q(room_type=room.room_type)
    )


def get_room_rate_rule_for_date(room, booking_mode, date, rate_plan=None):
    """Возвращает правило цены (RateRule), действующее для номера на дату.

    Если тариф выбран в брони, считаем только по нему.
    """
    if rate_plan is not None:
        rate_plans = [rate_plan]
    else:
        rate_plans = list(plans_for_room(room, booking_mode))

    if not rate_plans:
        raise ValueError(
            f"Не найден активный тариф для комнаты {room.number}"
        )

    plan_ids = [plan.pk for plan in rate_plans]

    applicable_rules = list(
        RateRule.objects.filter(
            rate_plan_id__in=plan_ids,
            is_active=True,
            is_base=False,
        ).filter(
            models.Q(start_date__isnull=True)
            | models.Q(start_date__lte=date),
            models.Q(end_date__isnull=True)
            | models.Q(end_date__gte=date),
        ).select_related("rate_plan")
    )

    applicable_rules = [
        rule for rule in applicable_rules
        if not rule.weekdays or date.weekday() in rule.weekdays
    ]

    applicable_rules.sort(
        key=lambda rule: (
            -rule.priority,
            0 if rule.rate_plan.room_id == room.pk else 1,
            rule.pk,
        )
    )

    if applicable_rules:
        return applicable_rules[0]

    base_rules = list(
        RateRule.objects.filter(
            rate_plan_id__in=plan_ids,
            is_active=True,
            is_base=True,
        ).select_related("rate_plan")
    )

    base_rules.sort(
        key=lambda rule: (
            0 if rule.rate_plan.room_id == room.pk else 1,
            rule.pk,
        )
    )

    if base_rules:
        return base_rules[0]

    if rate_plan is not None:
        raise ValueError(
            f"Тариф «{rate_plan.name}» не действует на {date:%d.%m.%Y}: "
            f"добавьте ему базовую цену или правило на эти даты"
        )
    raise ValueError(
        f"Не найден базовый тариф для комнаты {room.number} "
        f"на {date:%d.%m.%Y}"
    )

def calculate_children_surcharge(room_rate, children_ages):
    """Рассчитывает доплату за детей за одну ночь."""
    room_rate = Decimal(str(room_rate))
    free_child_used = False
    surcharge = Decimal("0.00")

    for age in children_ages:
        if 0 <= age <= 6 and not free_child_used:
            free_child_used = True
        elif age <= 12:
            surcharge += room_rate * Decimal("0.50")
        else:
            surcharge += room_rate

    return surcharge.quantize(Decimal("0.01"))

def find_booking_conflicts(
    *,
    room,
    booking_mode,
    beds,
    check_in,
    check_out,
    exclude_booking_id=None,
):
    """
    Возвращает активные брони, конфликтующие с новой бронью.

    День выезда не считается занятой ночью.
    """
    overlapping = Booking.objects.filter(
        room=room,
        status__in=[
            Booking.Status.TENTATIVE,
            Booking.Status.CONFIRMED,
            Booking.Status.CHECKED_IN,
        ],
        check_in__lt=check_out,
        check_out__gt=check_in,
    )

    if exclude_booking_id is not None:
        overlapping = overlapping.exclude(pk=exclude_booking_id)

    if booking_mode == Booking.BookingMode.ROOM:
        return overlapping

    if booking_mode == Booking.BookingMode.BED:
        room_bookings = overlapping.filter(
            booking_mode=Booking.BookingMode.ROOM,
        )

        bed_bookings = overlapping.filter(
            booking_mode=Booking.BookingMode.BED,
            beds__in=beds,
        )

        return (room_bookings | bed_bookings).distinct()

    return Booking.objects.none()


def validate_booking(booking, beds):
    """Validate resource assignment and overlap rules for any booking form."""
    from django.core.exceptions import ValidationError

    errors = {}
    beds = list(beds or [])

    if booking.booking_mode == Booking.BookingMode.BED:
        if not beds:
            errors["beds"] = "Выберите хотя бы одно место для бронирования мест."
        elif any(bed.room_id != booking.room_id for bed in beds):
            errors["beds"] = "Все выбранные места должны быть в выбранном номере."
        elif any(not bed.is_active for bed in beds):
            errors["beds"] = "Неактивные места нельзя бронировать."
        if booking.room_id and len(beds) > booking.room.room_type.capacity:
            errors["beds"] = "Выбрано больше мест, чем вмещает номер."
    elif booking.booking_mode == Booking.BookingMode.ROOM and beds:
        errors["beds"] = "При бронировании номера целиком места выбирать не нужно."


    if (
        booking.room_id
        and booking.check_in
        and booking.check_out
        and booking.check_out > booking.check_in
        and booking.booking_mode in (Booking.BookingMode.BED, Booking.BookingMode.ROOM)
        and not errors.get("beds")
    ):
        conflicts = find_booking_conflicts(
            room=booking.room,
            booking_mode=booking.booking_mode,
            beds=beds,
            check_in=booking.check_in,
            check_out=booking.check_out,
            exclude_booking_id=booking.pk,
        )
        if conflicts.exists():
            key = "room" if booking.booking_mode == Booking.BookingMode.ROOM else "beds"
            errors[key] = "Номер или выбранные места уже заняты на эти даты."

    if errors:
        raise ValidationError(errors)


def save_booking_safely(booking, beds, *, using=None):
    """Serialize writes per room, then recheck availability inside the transaction."""
    from django.core.exceptions import ValidationError
    from django.db import router, transaction

    database = using or router.db_for_write(Booking, instance=booking)
    bed_ids = [bed.pk for bed in beds]
    with transaction.atomic(using=database):
        # A room is the shared lock for both whole-room and bed reservations.
        room = booking.room.__class__.objects.using(database).select_for_update().get(
            pk=booking.room_id
        )
        booking.room = room
        locked_beds = list(
            room.beds.using(database).filter(pk__in=bed_ids, is_active=True)
        )
        if len(locked_beds) != len(set(bed_ids)):
            raise ValidationError({"beds": "Одно или несколько выбранных мест недоступны."})
        validate_booking(booking, locked_beds)
        previous_status = None
        if booking.pk:
            previous_status = Booking.objects.using(database).filter(
                pk=booking.pk
            ).values_list("status", flat=True).first()
        if (
            booking.status == Booking.Status.CANCELLED
            and previous_status != Booking.Status.CANCELLED
            and not booking.cancelled_at
        ):
            booking.cancelled_at = timezone.now()
        booking.full_clean(exclude=["beds"])
        booking.save(using=database)
        booking.beds.set(locked_beds)
    return booking


def calculate_booking_total(booking, beds_count=1):
    """Рассчитывает полную стоимость бронирования."""
    return calculate_booking_breakdown(booking, beds_count)["total"]


def calculate_booking_breakdown(booking, beds_count=1):
    """Возвращает расчёт по каждой ночи и итог."""
    total = Decimal("0.00")
    nights = []
    current_date = booking.check_in

    while current_date < booking.check_out:
        rate_rule = get_room_rate_rule_for_date(
            booking.room,
            booking.booking_mode,
            current_date,
            booking.rate_plan if booking.rate_plan_id else None,
        )
        nightly_rate = rate_rule.price
        per_person = False
        children_surcharge = Decimal("0.00")

        if booking.booking_mode == Booking.BookingMode.ROOM:
            per_person = (
                rate_rule.rate_plan.pricing_mode == RatePlan.PricingMode.PER_PERSON
            )
            if per_person:
                base_amount = nightly_rate * booking.adults_count
            else:
                base_amount = nightly_rate
            children_surcharge = calculate_children_surcharge(
                nightly_rate,
                booking.children_ages or [],
            )
        else:
            base_amount = nightly_rate * beds_count

        nightly_total = base_amount + children_surcharge
        nights.append({
            "date": current_date,
            "rule": rate_rule.name,
            "plan": rate_rule.rate_plan.name,
            "is_base": rate_rule.is_base,
            "rate": nightly_rate,
            "per_person": per_person,
            "base_amount": base_amount,
            "children_surcharge": children_surcharge,
            "total": nightly_total,
        })
        total += nightly_total
        current_date += timedelta(days=1)

    return {"nights": nights, "total": total.quantize(Decimal("0.01"))}
