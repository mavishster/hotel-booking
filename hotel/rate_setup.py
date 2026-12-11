"""Создание стандартного набора тарифов для типов домиков.

Цены — стартовые, их потом можно поправить в администрировании
(Rate rules). Повторный запуск ничего не дублирует.
"""
from decimal import Decimal

from django.db import transaction

from .models import RatePlan, RateRule

# (название, цена за человека за ночь, завтрак включён, летний тариф)
STANDARD_PLANS = [
    ("Ночь без завтрака", Decimal("2200"), False, False),
    ("Ночь с завтраком", Decimal("2500"), True, False),
    ("Ночь с комплексным питанием", Decimal("3500"), True, True),
    ("Ночь с комплексным питанием и кымызом", Decimal("4000"), True, True),
]
MAIN_PLAN = "Ночь с завтраком"


def _base_price(plan):
    rule = plan.price_rules.filter(is_base=True).first()
    return rule.price if rule else None


@transaction.atomic
def create_standard_plans(room_type, summer_active=False):
    """Создаёт недостающие тарифы для типа домика. Возвращает список строк-отчёта."""
    report = []
    existing = list(
        RatePlan.objects.filter(room_type=room_type, booking_mode=RatePlan.BookingMode.ROOM)
    )
    names = {plan.name for plan in existing}

    # Режим цены берём из уже заведённого тарифа (у Glamping Big — «за домик»).
    pricing_mode = existing[0].pricing_mode if existing else RatePlan.PricingMode.PER_PERSON
    per_unit = pricing_mode == RatePlan.PricingMode.PER_UNIT
    factor = room_type.capacity if per_unit else 1

    # Если у типа был один старый тариф, превращаем его в «Ночь с завтраком»:
    # его цена и уже сделанные брони сохраняются.
    old_plans = [plan for plan in existing if plan.name not in {p[0] for p in STANDARD_PLANS}]
    if MAIN_PLAN not in names and len(old_plans) == 1:
        old = old_plans[0]
        report.append(f"«{old.name}» переименован в «{MAIN_PLAN}» (цена сохранена)")
        old.name = MAIN_PLAN
        old.includes_breakfast = True
        old.is_active = True
        old.save(update_fields=["name", "includes_breakfast", "is_active"])
        names.add(MAIN_PLAN)
        if _base_price(old) is None:
            RateRule.objects.create(
                rate_plan=old, name="Базовая", is_base=True,
                price=STANDARD_PLANS[1][1] * factor,
            )
    elif old_plans:
        for old in old_plans:
            report.append(f"«{old.name}» оставлен как есть — проверьте, нужен ли он")

    for name, price, breakfast, summer in STANDARD_PLANS:
        if name in names:
            report.append(f"«{name}» уже есть — пропущен")
            continue
        plan = RatePlan.objects.create(
            name=name,
            room_type=room_type,
            booking_mode=RatePlan.BookingMode.ROOM,
            pricing_mode=pricing_mode,
            includes_breakfast=breakfast,
            is_active=summer_active or not summer,
        )
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=price * factor)
        state = "активен" if plan.is_active else "выключен до лета"
        unit = "за домик" if per_unit else "за человека"
        report.append(f"создан «{name}»: {price * factor:.0f} {unit}, {state}")
    return report
