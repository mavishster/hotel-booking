
from django import forms

from .models import (
    Bed,
    Booking,
    BookingSourceOption,
    DietaryOption,
    Payment,
    Room,
    booking_source_choices,
)
from .services import validate_booking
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
        label=_("Final price (manual)"),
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
            "lunch_price",
            "dinner_price",
            "dietary_requirements",
            "allergies",
            "meal_notes",
        ]
        widgets = {
            "check_in": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "check_out": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "children_ages": forms.HiddenInput(),
            "special_requests": forms.Textarea(attrs={"rows": 2}),
            "allergies": forms.Textarea(attrs={"rows": 2}),
            "lunch_price": forms.NumberInput(attrs={"min": 0, "step": "any"}),
            "dinner_price": forms.NumberInput(attrs={"min": 0, "step": "any"}),
            "meal_notes": forms.Textarea(attrs={"rows": 2}),
            "internal_notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        
        super().__init__(*args, **kwargs)
        for name in ("lunch_price", "dinner_price"):
            self.fields[name].required = False
        if self.instance.pk and self.instance.price_overridden:
            self.fields["manual_total_price"].initial = self.instance.total_price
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
        """Сохраняет расчётную цену и, если указан, ручной итог."""
        manual_total = self.cleaned_data.get("manual_total_price")
        calculated_total = calculated_total + booking.meals_total
        booking.calculated_price = calculated_total
        if manual_total is not None:
            booking.total_price = manual_total
            booking.price_overridden = True
        else:
            booking.total_price = calculated_total
            booking.price_overridden = False

    def save_prepayment(self, booking):
        """Создаёт, обновляет или удаляет предоплату по данным формы."""
        amount = self.cleaned_data.get("prepayment_amount")
        method = self.cleaned_data.get("prepayment_method") or Payment.Method.CASH
        prepayment = booking.payments.filter(
            is_prepayment=True,
            transaction_type=Payment.TransactionType.PAYMENT,
        ).order_by("created_at").first()
        if amount:
            if prepayment:
                if prepayment.amount != amount or prepayment.method != method:
                    prepayment.amount = amount
                    prepayment.method = method
                    prepayment.save(update_fields=["amount", "method"])
            else:
                Payment.objects.create(
                    booking=booking,
                    amount=amount,
                    method=method,
                    is_prepayment=True,
                    comment="Предоплата",
                )
        elif prepayment:
            prepayment.delete()

    def clean_lunch_price(self):
        value = self.cleaned_data.get("lunch_price") or 0
        if value < 0:
            raise forms.ValidationError(_("Price cannot be negative."))
        return value

    def clean_dinner_price(self):
        value = self.cleaned_data.get("dinner_price") or 0
        if value < 0:
            raise forms.ValidationError(_("Price cannot be negative."))
        return value

    def clean_breakfast_count(self):
        return self.cleaned_data.get("breakfast_count") or 0

    def clean_lunch_count(self):
        return self.cleaned_data.get("lunch_count") or 0

    def clean_dinner_count(self):
        return self.cleaned_data.get("dinner_count") or 0
