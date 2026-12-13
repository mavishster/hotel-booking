
from django.db import models
from django.conf import settings
from django.utils.translation import gettext_lazy as _

class RoomType(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    capacity = models.PositiveSmallIntegerField()
    is_active = models.BooleanField(default=True)
    breakfast = models.BooleanField(default=False)
    lunch = models.BooleanField(default=False)
    dinner = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class DietaryOption(models.Model):
    """Вариант особенностей питания (редактируется в администрировании)."""
    name = models.CharField("Название", max_length=100, unique=True)
    is_active = models.BooleanField("Активен", default=True)
    sort_order = models.PositiveSmallIntegerField("Порядок", default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Особенность питания"
        verbose_name_plural = "Особенности питания"

    def __str__(self):
        return self.name


class BookingSourceOption(models.Model):
    """Источник (канал) бронирования — редактируется в администрировании."""
    name = models.CharField("Название", max_length=100, unique=True)
    is_active = models.BooleanField("Активен", default=True)
    is_default = models.BooleanField(
        "По умолчанию",
        default=False,
        help_text="Подставляется в новую бронь автоматически. Может быть только один.",
    )
    sort_order = models.PositiveSmallIntegerField("Порядок", default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Источник бронирования"
        verbose_name_plural = "Источники бронирования"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.is_default:
            self.is_active = True
        super().save(*args, **kwargs)
        if self.is_default:
            type(self).objects.exclude(pk=self.pk).filter(is_default=True).update(is_default=False)

    @classmethod
    def default_name(cls):
        option = cls.objects.filter(is_default=True, is_active=True).first()
        return option.name if option else ""


def booking_source_choices(current=None):
    """Активные источники + текущее значение брони, если его скрыли."""
    names = list(
        BookingSourceOption.objects.filter(is_active=True).values_list("name", flat=True)
    )
    if current and current not in names:
        names.append(current)
    return [(name, name) for name in names]


class Room(models.Model):
    room_type = models.ForeignKey(
        RoomType,
        on_delete=models.PROTECT,
        related_name="rooms",
    )
    number = models.CharField(max_length=20, unique=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"Комната {self.number}"


class Bed(models.Model):
    room = models.ForeignKey(
        Room,
        on_delete=models.CASCADE,
        related_name="beds",
    )
    number = models.PositiveSmallIntegerField()
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room", "number"],
                name="unique_bed_number_per_room",
            ),
        ]

    def __str__(self):
        return f"Комната {self.room.number}, место {self.number}"


class RatePlan(models.Model):
    class BookingMode(models.TextChoices):
        BED = "BED", _("Individual beds")
        ROOM = "ROOM", _("Entire unit")

    class PricingMode(models.TextChoices):
        PER_UNIT = "PER_UNIT", _("Per unit")
        PER_PERSON = "PER_PERSON", _("Per person")

    name = models.CharField(max_length=100)
    booking_mode = models.CharField(
        max_length=10,
        choices=BookingMode.choices,
    )
    pricing_mode = models.CharField(
        max_length=12,
        choices=PricingMode.choices,
        default=PricingMode.PER_UNIT,
        help_text=(
            "За домик: цена правила — за весь номер за ночь. "
            "За человека: цена правила умножается на число взрослых, "
            "дети считаются по обычным правилам доплат."
        ),
    )

    room_type = models.ForeignKey(
        RoomType,
        on_delete=models.PROTECT,
        related_name="rate_plans",
        null=True,
        blank=True,
    )

    room = models.ForeignKey(
        Room,
        on_delete=models.CASCADE,
        related_name="rate_plans",
        null=True,
        blank=True,
    )

    description = models.TextField(blank=True)
    is_default = models.BooleanField(
        "По умолчанию",
        default=False,
        help_text="Подставляется в бронь сразу после выбора номера. Один на тип домика.",
    )
    includes_breakfast = models.BooleanField(
        "Завтрак включён",
        default=True,
        help_text="Если выключено, завтраки в брони по этому тарифу не начисляются автоматически.",
    )
    is_active = models.BooleanField(default=True)


    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            # Тариф по умолчанию — только один на тип домика (или на номер).
            RatePlan.objects.filter(
                booking_mode=self.booking_mode,
                room_type_id=self.room_type_id,
                room_id=self.room_id,
                is_default=True,
            ).exclude(pk=self.pk).update(is_default=False)

    def clean(self):
        from django.core.exceptions import ValidationError

        if bool(self.room_type_id) == bool(self.room_id):
            raise ValidationError(
                "Укажите либо тип комнаты, либо конкретную комнату."
            )


    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(room_type__isnull=False)
                        & models.Q(room__isnull=True)
                    )
                    |
                    (
                        models.Q(room_type__isnull=True)
                        & models.Q(room__isnull=False)
                    )
                ),
                name="rate_plan_exactly_one_target",
            ),
            models.CheckConstraint(
                condition=models.Q(booking_mode__in=["BED", "ROOM"]),
                name="rate_plan_valid_booking_mode",
            ),
        ]


    def __str__(self):
        return f"{self.name} ({self.get_booking_mode_display()})"


class RateRule(models.Model):
    rate_plan = models.ForeignKey(
        RatePlan,
        on_delete=models.CASCADE,
        related_name="price_rules",
    )
    name = models.CharField(max_length=100)


    is_base = models.BooleanField(
        default=False,
        help_text="Базовая цена тарифа, действующая по умолчанию",
    )

    price = models.DecimalField(max_digits=10, decimal_places=2)

    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    weekdays = models.JSONField(
        default=list,
        blank=True,
        help_text="Дни недели: 0 — понедельник, 6 — воскресенье",
    )

    priority = models.PositiveIntegerField(
        default=0,
        help_text="Чем больше число, тем выше приоритет правила",
    )

    is_active = models.BooleanField(default=True)


    def clean(self):
        from django.core.exceptions import ValidationError

        errors = {}


        if self.is_base:
            if self.priority != 0:
                errors["priority"] = (
                    "Базовое правило должно иметь приоритет 0."
                )

            if self.start_date or self.end_date:
                errors["start_date"] = (
                    "Базовое правило не должно иметь ограничений по датам."
                )

            if self.weekdays:
                errors["weekdays"] = (
                    "Базовое правило не должно иметь ограничений по дням недели."
                )


        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                errors["end_date"] = (
                    "Дата окончания не может быть раньше даты начала."
                )

        if not isinstance(self.weekdays, list):
            errors["weekdays"] = (
                "Дни недели должны быть списком чисел от 0 до 6."
            )
        elif any(
            type(day) is not int or day < 0 or day > 6
            for day in self.weekdays
        ):
            errors["weekdays"] = (
                "Дни недели должны быть числами от 0 до 6."
            )

        if errors:
            raise ValidationError(errors)


    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price__gte=0),
                name="rate_rule_price_non_negative",
            ),
            models.UniqueConstraint(
                fields=["rate_plan"],
                condition=models.Q(is_base=True),
                name="unique_base_rule_per_rate_plan",
            ),
        ]



    def __str__(self):
        return f"{self.name}: {self.price}"


class Guest(models.Model):
    """Гость: брони с одним телефоном собираются в одну карточку."""

    phone = models.CharField("Телефон", max_length=20, unique=True)
    name = models.CharField("Имя", max_length=150, blank=True)
    notes = models.TextField("Заметки", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "phone"]
        verbose_name = "Гость"
        verbose_name_plural = "Гости"

    def __str__(self):
        from .phones import format_phone
        return f"{self.name or '—'} ({format_phone(self.phone)})"

    @property
    def phone_display(self):
        from .phones import format_phone
        return format_phone(self.phone)


class Booking(models.Model):
    class BookingMode(models.TextChoices):
        BED = "BED", _("Individual beds")
        ROOM = "ROOM", _("Entire unit")

    class Status(models.TextChoices):
        TENTATIVE = "TENTATIVE", _("Tentative")
        CONFIRMED = "CONFIRMED", _("Confirmed")
        CHECKED_IN = "CHECKED_IN", _("Checked in")
        CHECKED_OUT = "CHECKED_OUT", _("Checked out")
        CANCELLED = "CANCELLED", _("Cancelled")
        NO_SHOW = "NO_SHOW", _("No-show")

    STATUS_TRANSITIONS = {
        "TENTATIVE": {"CONFIRMED", "CANCELLED", "NO_SHOW"},
        "CONFIRMED": {"CHECKED_IN", "CANCELLED", "NO_SHOW"},
        "CHECKED_IN": {"CHECKED_OUT"},
        "CHECKED_OUT": set(),
        "CANCELLED": set(),
        "NO_SHOW": set(),
    }

    DEFAULT_SOURCE = "Другое"

    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="bookings",
    )

    booking_mode = models.CharField(
        max_length=10,
        choices=BookingMode.choices,
    )

    beds = models.ManyToManyField(
        Bed,
        blank=True,
        related_name="bookings",
    )

    check_in = models.DateField()
    check_out = models.DateField()

    adults_count = models.PositiveSmallIntegerField(
        verbose_name="Количество взрослых",
    )

    # Новые поля о детях.
    children_count = models.PositiveSmallIntegerField(default=0)
    children_ages = models.JSONField(default=list, blank=True)

    guest_name = models.CharField(
        max_length=150,
        blank=True,
        null=True,
    )
    guest_phone = models.CharField(
        max_length=30,
        blank=True,
        null=True,
    )
    guest_email = models.EmailField(blank=True)
    guest = models.ForeignKey(
        Guest,
        verbose_name="Гость",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
    )

    booking_reference = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True,
    )

    booking_source = models.CharField(
        max_length=100,
        default=DEFAULT_SOURCE,
    )

    special_requests = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True)
    breakfast_count = models.PositiveSmallIntegerField(default=0)
    lunch_count = models.PositiveSmallIntegerField(default=0)
    dinner_count = models.PositiveSmallIntegerField(default=0)
    lunch_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        help_text="Сумма за все обеды",
    )
    dinner_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        help_text="Сумма за все ужины",
    )
    arrival_time = models.TimeField("Время заезда", null=True, blank=True)
    departure_time = models.TimeField("Время выезда", null=True, blank=True)
    has_transfer = models.BooleanField("Трансфер", default=False)
    transfer_amount = models.DecimalField(
        "Сумма за трансфер",
        max_digits=10, decimal_places=2, default=0,
    )
    transfer_direction = models.CharField(
        "Трансфер когда",
        max_length=10,
        choices=[
            ("ARRIVAL", _("On arrival")),
            ("DEPARTURE", _("On departure")),
            ("BOTH", _("Both ways")),
        ],
        default="ARRIVAL",
    )
    transfer_note = models.CharField(
        "Трансфер: откуда/куда", max_length=200, blank=True
    )
    rate_plan = models.ForeignKey(
        "RatePlan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
        verbose_name="Тариф",
    )

    dietary_requirements = models.JSONField(default=list, blank=True)
    allergies = models.TextField(blank=True)
    meal_notes = models.TextField(blank=True)

    total_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    price_overridden = models.BooleanField(default=False)
    calculated_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Стоимость по тарифу до ручного изменения итога",
    )

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_bookings",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(blank=True)

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._loaded_phone = instance.__dict__.get("guest_phone")
        return instance

    def save(self, *args, **kwargs):
        link_guest(self)
        super().save(*args, **kwargs)
        self._loaded_phone = self.guest_phone

    def clean(self):
        from django.core.exceptions import ValidationError

        errors = {}

        if self.check_in and self.check_out:
            if self.check_out <= self.check_in:
                errors["check_out"] = (
                    "Дата выезда должна быть позже даты заезда."
                )

        if self.adults_count < 1:
            errors["adults_count"] = (
                "Количество взрослых должно быть не меньше одного."
            )

        if self.room_id and self.booking_mode == self.BookingMode.ROOM:
            total_guests = self.adults_count + self.children_count

            if total_guests > self.room.room_type.capacity:
                errors["adults_count"] = (
                    "Общее количество гостей превышает вместимость помещения."
                )

        if not isinstance(self.children_ages, list):
            errors["children_ages"] = (
                "Возраст детей должен быть списком."
            )
        elif any(
            type(age) is not int or age < 0 or age > 17
            for age in self.children_ages
        ):
            errors["children_ages"] = (
                "Возраст каждого ребёнка должен быть от 0 до 17 лет."
            )
        elif len(self.children_ages) != self.children_count:
            errors["children_ages"] = (
                "Количество возрастов должно совпадать "
                "с количеством детей."
            )

        if self.pk:
            previous_status = type(self).objects.filter(pk=self.pk).values_list(
                "status", flat=True
            ).first()
            if (
                previous_status
                and previous_status != self.status
                and self.status not in self.STATUS_TRANSITIONS[previous_status]
            ):
                errors["status"] = "Такая смена статуса недопустима."

        if self.status == self.Status.CANCELLED and not (self.cancellation_reason or "").strip():
            if self.pk:
                previous_reason = type(self).objects.filter(pk=self.pk).values_list(
                    "cancellation_reason", flat=True
                ).first()
            else:
                previous_reason = ""
            if not previous_reason:
                errors["cancellation_reason"] = "Укажите причину отмены."
     
        if errors:
            raise ValidationError(errors)

    def payment_summary(self):
        """Итог, оплачено, предоплата и остаток по броне."""
        from decimal import Decimal

        paid = Decimal("0.00")
        prepaid = Decimal("0.00")
        prepaid_at = None
        last_paid_at = None
        for payment in self.payments.all():
            if payment.transaction_type == Payment.TransactionType.REFUND:
                paid -= payment.amount
                continue
            paid += payment.amount
            if last_paid_at is None or payment.created_at > last_paid_at:
                last_paid_at = payment.created_at
            if payment.is_prepayment:
                prepaid += payment.amount
                if prepaid_at is None or payment.created_at < prepaid_at:
                    prepaid_at = payment.created_at
        total = self.total_price or Decimal("0.00")
        return {
            "total": total,
            "paid": paid,
            "prepaid": prepaid,
            "prepaid_at": prepaid_at,
            "balance": total - paid,
            "last_paid_at": last_paid_at,
        }

    @property
    def meals_total(self):
        from decimal import Decimal
        return (self.lunch_amount or Decimal("0")) + (self.dinner_amount or Decimal("0"))

    @property
    def transfer_total(self):
        from decimal import Decimal
        if not self.has_transfer:
            return Decimal("0")
        return self.transfer_amount or Decimal("0")

    @property
    def transfer_on_arrival(self):
        return self.has_transfer and self.transfer_direction in ("ARRIVAL", "BOTH")

    @property
    def transfer_on_departure(self):
        return self.has_transfer and self.transfer_direction in ("DEPARTURE", "BOTH")

    @property
    def guest_count(self):
        return self.adults_count + self.children_count

    def __str__(self):
        return (
            f"{self.room.number}: "
            f"{self.check_in} — {self.check_out}"
        )

    def transition_to(self, new_status, *, reason=""):
        from django.core.exceptions import ValidationError
        from django.utils import timezone

        if new_status == self.status:
            return
        if new_status not in self.STATUS_TRANSITIONS.get(self.status, set()):
            raise ValidationError({"status": "Такая смена статуса недопустима."})
        self.status = new_status
        if new_status == self.Status.CANCELLED:
            if not reason.strip():
                raise ValidationError({"cancellation_reason": "Укажите причину отмены."})
            self.cancellation_reason = reason.strip()
            self.cancelled_at = timezone.now()
        self.full_clean(exclude=["beds"])
        self.save()

class Payment(models.Model):
    class TransactionType(models.TextChoices):
        PAYMENT = "PAYMENT", _("Payment")
        REFUND = "REFUND", _("Refund")

    class Method(models.TextChoices):
        CASH = "CASH", _("Cash")
        CASHLESS = "CASHLESS", _("Cashless")

    booking = models.ForeignKey(
        Booking,
        on_delete=models.PROTECT,
        related_name="payments",
    )
    transaction_type = models.CharField(
        max_length=10,
        choices=TransactionType.choices,
        default=TransactionType.PAYMENT,
    )
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
    )
    method = models.CharField(
        max_length=20,
        choices=Method.choices,
        default=Method.CASH,
    )
    comment = models.TextField(blank=True)
    is_prepayment = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Внёс",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return (
            f"{self.get_transaction_type_display()} "
            f"{self.amount} — {self.booking}"
        )


class AuditLog(models.Model):
    """Журнал действий с бронями и деньгами. Записи только добавляются."""

    class Action(models.TextChoices):
        BOOKING_CREATED = "BOOKING_CREATED", "Бронь создана"
        BOOKING_UPDATED = "BOOKING_UPDATED", "Бронь изменена"
        BOOKING_STATUS = "BOOKING_STATUS", "Статус изменён"
        BOOKING_DELETED = "BOOKING_DELETED", "Бронь удалена"
        PAYMENT_ADDED = "PAYMENT_ADDED", "Оплата добавлена"
        PAYMENT_CHANGED = "PAYMENT_CHANGED", "Оплата изменена"
        PAYMENT_DELETED = "PAYMENT_DELETED", "Оплата удалена"

    created_at = models.DateTimeField("Когда", auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Пользователь",
    )
    username = models.CharField("Логин", max_length=150, blank=True)
    action = models.CharField("Действие", max_length=20, choices=Action.choices, db_index=True)
    booking = models.ForeignKey(
        Booking,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_entries",
        verbose_name="Бронь",
    )
    booking_label = models.CharField("Бронь (текстом)", max_length=255, blank=True)
    details = models.TextField("Подробности", blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Запись журнала"
        verbose_name_plural = "Журнал действий"

    def __str__(self):
        return f"{self.created_at:%d.%m.%Y %H:%M} {self.username}: {self.get_action_display()}"


def link_guest(booking):
    """Привязывает бронь к гостю по нормализованному телефону."""
    from .phones import normalize_phone, phone_looks_valid

    phone = normalize_phone(booking.guest_phone)
    if not phone or not phone_looks_valid(phone):  # «5555» и т.п. не превращаем в гостя
        booking.guest = None
        return
    unchanged = normalize_phone(getattr(booking, "_loaded_phone", None)) == phone
    if booking.guest_id and (booking.guest.phone == phone or unchanged):
        # тот же номер, или гостя объединили вручную — не трогаем привязку
        guest = booking.guest
    else:
        guest, _created = Guest.objects.get_or_create(
            phone=phone, defaults={"name": booking.guest_name or ""}
        )
        booking.guest = guest
    if not guest.name and booking.guest_name:
        guest.name = booking.guest_name
        guest.save(update_fields=["name"])


class HotelSettings(models.Model):
    """Общие настройки для сообщений гостям (одна запись)."""

    hotel_name = models.CharField("Название", max_length=150, default="наш глэмпинг")
    hotel_phone = models.CharField("Телефон для гостей", max_length=40, blank=True)
    payment_phone = models.CharField(
        "Номер для перевода", max_length=60, blank=True,
        help_text="Например: MBank / О!Деньги +996 700 000 000",
    )
    payment_recipient = models.CharField("Получатель", max_length=100, blank=True)
    payment_link = models.URLField("Ссылка на оплату", blank=True,
                                   help_text="Если банк даёт ссылку вместо QR-кода.")
    qr_image = models.BinaryField("QR-код для оплаты", blank=True, null=True, editable=False)
    qr_content_type = models.CharField(max_length=50, blank=True, editable=False)
    qr_token = models.CharField(max_length=32, blank=True, editable=False)
    map_2gis = models.URLField("Ссылка 2ГИС", blank=True)
    map_google = models.URLField("Ссылка Google Maps", blank=True)
    instagram = models.URLField("Ссылка Instagram", blank=True,
                                help_text="Например: https://instagram.com/your_glamping")
    checkin_time = models.CharField("Заезд с", max_length=10, default="14:00")
    checkout_time = models.CharField("Выезд до", max_length=10, default="12:00")
    rules_ru = models.TextField("Правила (русский)", blank=True)
    rules_ky = models.TextField("Правила (кыргызский)", blank=True)
    rules_en = models.TextField("Правила (английский)", blank=True)

    class Meta:
        verbose_name = "Настройки сообщений"
        verbose_name_plural = "Настройки сообщений"

    def __str__(self):
        return "Настройки сообщений"

    @classmethod
    def load(cls):
        obj = cls.objects.order_by("pk").first()
        return obj or cls.objects.create()


class MessageTemplate(models.Model):
    """Шаблон сообщения гостю для WhatsApp."""

    class Kind(models.TextChoices):
        CONFIRMATION = "CONFIRMATION", _("Booking confirmation")
        PAYMENT = "PAYMENT", _("Prepayment details")
        REMINDER = "REMINDER", _("Reminder before arrival")

    class Language(models.TextChoices):
        RU = "ru", "Русский"
        KY = "ky", "Кыргызча"
        EN = "en", "English"

    kind = models.CharField("Тип", max_length=20, choices=Kind.choices)
    language = models.CharField("Язык", max_length=2, choices=Language.choices)
    body = models.TextField(
        "Текст",
        help_text=(
            "Поля в фигурных скобках подставятся сами: {guest_name} {hotel_name} {room} "
            "{check_in} {check_out} {nights} {guests} {rate} {total} {paid} {balance} "
            "{checkin_time} {checkout_time} {payment_phone} {payment_recipient} "
            "{payment_link} {qr_link} {map_2gis} {map_google} {instagram} {rules} {hotel_phone}. "
            "Строка, в которой поле оказалось пустым, в сообщение не попадёт."
        ),
    )
    is_active = models.BooleanField("Активен", default=True)

    class Meta:
        ordering = ["kind", "language"]
        unique_together = [("kind", "language")]
        verbose_name = "Шаблон сообщения"
        verbose_name_plural = "Шаблоны сообщений"

    def __str__(self):
        return f"{self.get_kind_display()} · {self.get_language_display()}"
