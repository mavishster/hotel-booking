
from django import forms
from django.db import models

from .models import (
    Bed,
    Booking,
    BookingSourceOption,
    DietaryOption,
    Payment,
    RatePlan,
    Room,
    booking_source_choices,
)
from .services import plans_for_room, validate_booking
from django.utils.translation import gettext_lazy as _


class BookingForm(forms.ModelForm):
    beds = forms.ModelMultipleChoiceField(
        queryset=Bed.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Beds",
    )
    children_count = forms.IntegerField(
        min_value=0,
        initial=0,
        required=False,
        label="Количество детей",
    )
    breakfast_count = forms.IntegerField(
        min_value=0,
        required=False,
        initial=0,
        label="Breakfasts needed (included)",
    )
    lunch_count = forms.IntegerField(
        min_value=0,
        required=False,
        initial=0,
        label="Lunches needed",
    )
    dinner_count = forms.IntegerField(
        min_value=0,
        required=False,
        initial=0,
        label="Dinners needed",
    )
    dietary_requirements = forms.MultipleChoiceField(
        choices=[],
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label=_("Dietary requirements"),
    )
    booking_source = forms.ChoiceField(
        choices=[],
        required=True,
        label=_("Booking source"),
    )
    cancellation_reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))
    prepayment_amount = forms.DecimalField(
        min_value=0,
        max_digits=10,
        decimal_places=2,
        required=False,
        label=_("Prepayment"),
    )
    prepayment_method = forms.ChoiceField(
        choices=Payment.Method.choices,
        initial=Payment.Method.CASH,
        required=False,
        label=_("Payment method"),
    )
    manual_total_price = forms.DecimalField(
        min_value=0,
        max_digits=10,
        decimal_places=2,
        required=False,
        label=_("Stay price (manual)"),
    )

    class Meta:
        model = Booking
        fields = [
            "guest_name",
            "guest_phone",
            "guest_email",
            "room",
            "booking_mode",
            "beds",
            "check_in",
            "check_out",
            "adults_count",
            "children_count",
            "children_ages",
            "booking_source",
            "status",
            "cancellation_reason",
            "special_requests",
            "internal_notes",
            "breakfast_count",
            "lunch_count",
            "dinner_count",
            "lunch_amount",
            "dinner_amount",
            "arrival_time",
            "departure_time",
            "has_transfer",
            "transfer_amount",
            "transfer_direction",
            "transfer_note",
            "rate_plan",
            "dietary_requirements",
            "allergies",
            "meal_notes",
        ]
        widgets = {
            "check_in": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "check_out": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "arrival_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "departure_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "transfer_note": forms.TextInput(attrs={"placeholder": _("e.g. Bishkek airport, flight at 14:30")}),
            "children_ages": forms.HiddenInput(),
            "special_requests": forms.Textarea(attrs={"rows": 2}),
            "allergies": forms.Textarea(attrs={"rows": 2}),
            "lunch_amount": forms.NumberInput(attrs={"min": 0, "step": "any"}),
            "dinner_amount": forms.NumberInput(attrs={"min": 0, "step": "any"}),
            "transfer_amount": forms.NumberInput(attrs={"min": 0, "step": "any"}),
            "meal_notes": forms.Textarea(attrs={"rows": 2}),
            "internal_notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        
        super().__init__(*args, **kwargs)
        for name in ("lunch_amount", "dinner_amount", "transfer_amount"):
            self.fields[name].required = False
        self.fields["transfer_direction"].required = False

        # Тарифы: активные (и текущий тариф брони, даже если его уже выключили).
        plan_filter = models.Q(is_active=True)
        if self.instance.pk and self.instance.rate_plan_id:
            plan_filter |= models.Q(pk=self.instance.rate_plan_id)
        plans = list(RatePlan.objects.filter(plan_filter).order_by("name"))
        self.fields["rate_plan"].queryset = RatePlan.objects.filter(pk__in=[p.pk for p in plans]).order_by("name")
        self.fields["rate_plan"].label_from_instance = lambda plan: plan.name
        self.fields["rate_plan"].empty_label = _("Select a rate")
        self.fields["rate_plan"].label = _("Rate")
        self.plan_info = {
            str(plan.pk): {
                "room_type": str(plan.room_type_id or ""),
                "room": str(plan.room_id or ""),
                "mode": plan.booking_mode,
                "breakfast": plan.includes_breakfast,
                "default": plan.is_default,
            }
            for plan in plans
        }
        self.room_types = {
            str(room.pk): str(room.room_type_id) for room in self.fields["room"].queryset
        }
        if self.instance.pk and self.instance.price_overridden:
            # В поле — только проживание: питание и трансфер прибавляются отдельно.
            self.fields["manual_total_price"].initial = (
                self.instance.total_price
                - self.instance.meals_total
                - self.instance.transfer_total
            )
        if self.instance.pk:
            prepayment = self.instance.payments.filter(
                is_prepayment=True,
                transaction_type=Payment.TransactionType.PAYMENT,
            ).order_by("created_at").first()
            if prepayment:
                self.fields["prepayment_amount"].initial = prepayment.amount
                self.fields["prepayment_method"].initial = prepayment.method
        self.fields["room"].empty_label = _("Select an option")
        self.fields["booking_mode"].choices = [
            ("", _("Select an option")),
            *Booking.BookingMode.choices,
        ]

        self.fields["room"].queryset = Room.objects.filter(
            is_active=True,
        ).select_related("room_type")

        self.fields["beds"].queryset = Bed.objects.filter(
            is_active=True,
            room__is_active=True,
        ).select_related("room").order_by("room__number", "number")
        self.bed_rooms = {
            str(bed.pk): str(bed.room_id) for bed in self.fields["beds"].queryset
        }

        # Тип бронирования: по умолчанию «комната целиком»; «отдельные места»
        # показываем, только если места заведены (или бронь уже такая).
        if not self.instance.pk:
            self.fields["booking_mode"].initial = Booking.BookingMode.ROOM
        if not self.bed_rooms and self.instance.booking_mode != Booking.BookingMode.BED:
            self.fields["booking_mode"].choices = [
                choice for choice in self.fields["booking_mode"].choices
                if choice[0] != Booking.BookingMode.BED
            ]
        self.has_beds = bool(self.bed_rooms)
        real_modes = [value for value, _label in self.fields["booking_mode"].choices if value]
        self.single_booking_mode = len(real_modes) == 1
        if self.single_booking_mode:
            self.fields["booking_mode"].initial = real_modes[0]
            self.fields["booking_mode"].widget = forms.HiddenInput()

        # Источники бронирования — из справочника в администрировании.
        current_source = self.instance.booking_source if self.instance.pk else None
        self.fields["booking_source"].choices = [
            ("", _("Select an option")),
            *booking_source_choices(current_source),
        ]
        if not self.instance.pk:
            self.fields["booking_source"].initial = BookingSourceOption.default_name()

        # Особенности питания — из справочника в администрировании.
        options = [o.name for o in DietaryOption.objects.filter(is_active=True)]
        current = list(self.instance.dietary_requirements or []) if self.instance.pk else []
        options += [value for value in current if value not in options]
        self.fields["dietary_requirements"].choices = [(o, o) for o in options]

    def clean(self):
        cleaned_data = super().clean()
        self._check_rate_plan(cleaned_data)
        beds = cleaned_data.get("beds")
        if all(cleaned_data.get(field) is not None for field in (
            "room", "booking_mode", "check_in", "check_out", "adults_count", "children_count"
        )):
            candidate = self.instance
            for field in (
                "room", "booking_mode", "check_in", "check_out", "adults_count",
                "children_count", "children_ages", "status",
            ):
                if field in cleaned_data:
                    setattr(candidate, field, cleaned_data[field])
            try:
                validate_booking(candidate, beds)
            except forms.ValidationError as error:
                if hasattr(error, "message_dict"):
                    for field, errors in error.message_dict.items():
                        if field in self.fields:
                            for message in errors:
                                self.add_error(field, message)
                        else:
                            for message in errors:
                                self.add_error(None, message)
                else:
                    self.add_error(None, error)

        return cleaned_data

    def apply_price(self, booking, calculated_total):
        """Сохраняет расчётную цену и итог.

        Ручная сумма — это цена проживания; питание и трансфер
        прибавляются к ней всегда.
        """
        manual_stay = self.cleaned_data.get("manual_total_price")
        extras = booking.meals_total + booking.transfer_total
        calculated_total = calculated_total + extras
        booking.calculated_price = calculated_total
        if manual_stay is not None:
            booking.total_price = manual_stay + extras
            booking.price_overridden = True
        else:
            booking.total_price = calculated_total
            booking.price_overridden = False

    def save_prepayment(self, booking, user=None):
        """Создаёт, обновляет или удаляет предоплату по данным формы."""
        from .audit import log_action, payment_text
        from .models import AuditLog

        amount = self.cleaned_data.get("prepayment_amount")
        method = self.cleaned_data.get("prepayment_method") or Payment.Method.CASH
        prepayment = booking.payments.filter(
            is_prepayment=True,
            transaction_type=Payment.TransactionType.PAYMENT,
        ).order_by("created_at").first()
        if amount:
            if prepayment:
                if prepayment.amount != amount or prepayment.method != method:
                    before = payment_text(prepayment)
                    prepayment.amount = amount
                    prepayment.method = method
                    prepayment.save(update_fields=["amount", "method"])
                    log_action(user, AuditLog.Action.PAYMENT_CHANGED, booking,
                               f"{before} → {payment_text(prepayment)}")
            else:
                created = Payment.objects.create(
                    booking=booking,
                    amount=amount,
                    method=method,
                    is_prepayment=True,
                    comment="Предоплата",
                    created_by=user if user and user.is_authenticated else None,
                )
                log_action(user, AuditLog.Action.PAYMENT_ADDED, booking, payment_text(created))
        elif prepayment:
            text = payment_text(prepayment)
            prepayment.delete()
            log_action(user, AuditLog.Action.PAYMENT_DELETED, booking, text)

    def clean_lunch_amount(self):
        value = self.cleaned_data.get("lunch_amount") or 0
        if value < 0:
            raise forms.ValidationError(_("Price cannot be negative."))
        return value

    def clean_transfer_amount(self):
        if not self.cleaned_data.get("has_transfer"):
            return 0
        value = self.cleaned_data.get("transfer_amount") or 0
        if value < 0:
            raise forms.ValidationError(_("Price cannot be negative."))
        return value

    def clean_dinner_amount(self):
        value = self.cleaned_data.get("dinner_amount") or 0
        if value < 0:
            raise forms.ValidationError(_("Price cannot be negative."))
        return value

    def _check_rate_plan(self, cleaned_data):
        """Тариф должен подходить номеру; если подходящий один — подставляем сам."""
        room = cleaned_data.get("room")
        mode = cleaned_data.get("booking_mode")
        plan = cleaned_data.get("rate_plan")
        if not room or not mode:
            return
        applicable = list(plans_for_room(room, mode))
        if plan is not None:
            fits = plan.booking_mode == mode and (
                plan.room_id == room.pk or plan.room_type_id == room.room_type_id
            )
            if not fits:
                self.add_error("rate_plan", _("This rate does not apply to the selected room."))
            return
        defaults = [plan for plan in applicable if plan.is_default]
        if len(applicable) == 1 or defaults:
            chosen = applicable[0] if len(applicable) == 1 else defaults[0]
            cleaned_data["rate_plan"] = chosen
            self.instance.rate_plan = chosen
        elif len(applicable) > 1:
            self.add_error("rate_plan", _("Select a rate."))

    def clean_transfer_direction(self):
        return self.cleaned_data.get("transfer_direction") or "ARRIVAL"

    def clean_breakfast_count(self):
        return self.cleaned_data.get("breakfast_count") or 0

    def clean_lunch_count(self):
        return self.cleaned_data.get("lunch_count") or 0

    def clean_dinner_count(self):
        return self.cleaned_data.get("dinner_count") or 0
