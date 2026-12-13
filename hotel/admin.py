
from django import forms
from django.contrib import admin, messages
from django.db import transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.utils.html import format_html
from django.urls import path, reverse
from .models import (
    AuditLog,
    Bed,
    Booking,
    BookingSourceOption,
    DietaryOption,
    Guest,
    HotelSettings,
    MessageTemplate,
    Payment,
    RatePlan,
    RateRule,
    Room,
    RoomType,
    booking_source_choices,
)
from .services import save_booking_safely, validate_booking




@admin.register(RoomType)
class RoomTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "capacity", "is_active")
    actions = ["create_standard_rate_plans"]

    @admin.action(description="Создать стандартные тарифы для выбранных типов")
    def create_standard_rate_plans(self, request, queryset):
        from .rate_setup import create_standard_plans

        for room_type in queryset:
            lines = create_standard_plans(room_type)
            self.message_user(request, f"{room_type.name}: " + "; ".join(lines))
admin.site.register(Room)
admin.site.register(Bed)


@admin.register(RatePlan)
class RatePlanAdmin(admin.ModelAdmin):
    list_display = ("name", "room_type", "room", "pricing_mode", "includes_breakfast", "is_default", "is_active")
    list_editable = ("is_default", "is_active")
    list_filter = ("is_active", "room_type")
    search_fields = ("name",)


@admin.register(RateRule)
class RateRuleAdmin(admin.ModelAdmin):
    list_display = (
        "rate_plan",
        "room_type_name",
        "name",
        "price",
        "is_base",
        "start_date",
        "end_date",
        "weekdays",
        "priority",
        "is_active",
    )
    list_display_links = ("rate_plan", "name")
    list_editable = ("price",)
    list_filter = ("rate_plan__room_type", "is_base", "rate_plan__is_active")
    search_fields = ("name", "rate_plan__name")
    ordering = ("rate_plan__room_type__name", "rate_plan__name", "-is_base", "-priority")
    list_select_related = ("rate_plan", "rate_plan__room_type", "rate_plan__room")

    @admin.display(description="Тип домика", ordering="rate_plan__room_type__name")
    def room_type_name(self, obj):
        plan = obj.rate_plan
        return plan.room_type or plan.room


@admin.register(BookingSourceOption)
class BookingSourceOptionAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "is_default", "sort_order")
    list_editable = ("is_active", "is_default", "sort_order")
    search_fields = ("name",)


@admin.register(DietaryOption)
class DietaryOptionAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "sort_order")
    list_editable = ("is_active", "sort_order")
    search_fields = ("name",)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("booking", "transaction_type", "is_prepayment", "amount", "method", "created_at")
    list_filter = ("transaction_type", "is_prepayment", "method")
    date_hierarchy = "created_at"


class BookingAdminForm(forms.ModelForm):
    children_count = forms.IntegerField(
        min_value=0,
        required=False,
        initial=0,
        label="Количество детей",
    )

    breakfast_count = forms.IntegerField(
        min_value=0, required=False, initial=0
    )
    lunch_count = forms.IntegerField(
        min_value=0, required=False, initial=0
    )
    dinner_count = forms.IntegerField(
        min_value=0, required=False, initial=0
    )

    booking_source = forms.ChoiceField(
        choices=[],
        required=False,
        initial=Booking.DEFAULT_SOURCE,
        label="Источник бронирования",
    )
    class Meta:
        model = Booking
        fields = "__all__"

    def clean_transfer_direction(self):
        return self.cleaned_data.get("transfer_direction") or "ARRIVAL"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current_source = self.instance.booking_source if self.instance.pk else None
        self.fields["booking_source"].choices = booking_source_choices(current_source)
        for name in ("lunch_amount", "dinner_amount", "transfer_amount"):
            if name in self.fields:
                self.fields[name].required = False
        if "transfer_direction" in self.fields:
            self.fields["transfer_direction"].required = False

        self.fields["room"].widget.attrs["data-bed-options-url"] = reverse(
            "admin:hotel_booking_bed_options"
        )

        room_id = None

        if self.is_bound:
            room_id = self.data.get("room")
        elif self.instance and self.instance.pk:
            room_id = self.instance.room_id

        if room_id:
            self.fields["beds"].queryset = Bed.objects.filter(
                room_id=room_id,
                is_active=True,
            )
        else:
            self.fields["beds"].queryset = Bed.objects.none()


    def clean_children_ages(self):
        return self.cleaned_data.get("children_ages") or []

    def clean(self):
        cleaned_data = super().clean()

        if cleaned_data.get("children_count") is None:
            cleaned_data["children_count"] = 0

        for name in ("lunch_amount", "dinner_amount", "transfer_amount"):
            if cleaned_data.get(name) is None:
                cleaned_data[name] = 0

        if not cleaned_data.get("booking_source"):
            cleaned_data["booking_source"] = Booking.DEFAULT_SOURCE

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
                candidate.full_clean(exclude=["beds"])
                validate_booking(candidate, beds)
            except forms.ValidationError as error:
                if hasattr(error, "message_dict"):
                    for field, errors in error.message_dict.items():
                        for message in errors:
                            self.add_error(field if field in self.fields else None, message)
                else:
                    self.add_error(None, error)

        return cleaned_data


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    form = BookingAdminForm

    list_display = (
        "guest_name",
        "guest_phone",
        "room",
        "booking_mode",
        "check_in",
        "check_out",
        "status",
    )

    list_filter = (
        "status",
        "booking_mode",
        "room",
    )

    search_fields = (
        "guest_name",
        "guest_phone",
    )

    date_hierarchy = "check_in"
    readonly_fields = ("guest",)

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "bed-options/",
                self.admin_site.admin_view(self.bed_options_view),
                name="hotel_booking_bed_options",
            ),
        ]
        return custom_urls + urls

    def bed_options_view(self, request):
        room_id = request.GET.get("room_id")

        beds = Bed.objects.none()

        if room_id and room_id.isdigit():
            beds = Bed.objects.filter(
                room_id=int(room_id),
                is_active=True,
            ).order_by("number")

        return JsonResponse(
            [
                {"id": bed.id, "label": str(bed)}
                for bed in beds
            ],
            safe=False,
        )

    class Media:
        js = ("hotel/admin/booking_form.js",)

    def save_model(self, request, obj, form, change):
        obj.created_by = obj.created_by or request.user
        beds = form.cleaned_data.get("beds", [])
        save_booking_safely(obj, beds)

    def save_related(self, request, form, formsets, change):
        # BookingForm's M2M value is committed under the same room lock in save_model.
        super().save_related(request, form, formsets, change)


@admin.register(Guest)
class GuestAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "booking_count", "created_at")
    search_fields = ("name", "phone", "notes")
    actions = ("merge_guests",)

    @admin.display(description="Броней")
    def booking_count(self, obj):
        return obj.bookings.count()

    @admin.action(description="Объединить выбранных гостей в одного")
    def merge_guests(self, request, queryset):
        guests = sorted(queryset, key=lambda g: (-g.bookings.count(), g.pk))
        if len(guests) < 2:
            self.message_user(request, "Выберите хотя бы двух гостей.", messages.WARNING)
            return
        main, others = guests[0], guests[1:]
        with transaction.atomic():
            notes = [main.notes] if main.notes else []
            for other in others:
                Booking.objects.filter(guest=other).update(guest=main)
                if other.notes:
                    notes.append(other.notes)
                if not main.name and other.name:
                    main.name = other.name
                other.delete()
            main.notes = "\n".join(notes)
            main.save()
        self.message_user(
            request,
            f"Объединено в «{main}». Брони с других номеров остались привязаны к этому гостю.",
            messages.SUCCESS,
        )


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Журнал только для просмотра: записи нельзя добавить, изменить или удалить."""

    list_display = ("created_at", "username", "action", "booking_label", "details")
    list_filter = ("action", "username", "created_at")
    search_fields = ("booking_label", "details", "username")
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class HotelSettingsForm(forms.ModelForm):
    qr_upload = forms.FileField(
        label="Загрузить QR-код", required=False,
        help_text="Картинка QR-кода из банковского приложения (до 1 МБ). "
                  "Гостю уйдёт ссылка на эту картинку.",
    )
    qr_remove = forms.BooleanField(label="Удалить QR-код", required=False)

    class Meta:
        model = HotelSettings
        fields = "__all__"

    def clean_qr_upload(self):
        upload = self.cleaned_data.get("qr_upload")
        if upload and upload.size > 1024 * 1024:
            raise forms.ValidationError("Файл больше 1 МБ.")
        if upload and (upload.content_type or "") not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
            raise forms.ValidationError("Загрузите картинку PNG, JPG или WEBP.")
        return upload


@admin.register(HotelSettings)
class HotelSettingsAdmin(admin.ModelAdmin):
    form = HotelSettingsForm
    readonly_fields = ("qr_preview",)
    fieldsets = (
        ("Глэмпинг", {"fields": ("hotel_name", "hotel_phone", "checkin_time", "checkout_time")}),
        ("Оплата", {"fields": ("payment_phone", "payment_recipient", "payment_link", "qr_preview", "qr_upload", "qr_remove")}),
        ("Как добраться", {"fields": ("map_2gis", "map_google")}),
        ("Instagram", {"fields": ("instagram",)}),
        ("Правила проживания", {"fields": ("rules_ru", "rules_ky", "rules_en")}),
    )

    @admin.display(description="Текущий QR-код")
    def qr_preview(self, obj):
        if not obj or not obj.qr_image:
            return "—"
        from .messaging import qr_url
        return format_html('<img src="{}" style="max-width:180px;border:1px solid #ddd">', qr_url(obj, None))

    def has_add_permission(self, request):
        return not HotelSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = HotelSettings.load()
        return HttpResponseRedirect(reverse("admin:hotel_hotelsettings_change", args=[obj.pk]))

    def save_model(self, request, obj, form, change):
        upload = form.cleaned_data.get("qr_upload")
        if form.cleaned_data.get("qr_remove"):
            obj.qr_image, obj.qr_content_type = None, ""
        elif upload:
            obj.qr_image = upload.read()
            obj.qr_content_type = upload.content_type or "image/png"
            import secrets
            obj.qr_token = secrets.token_urlsafe(12)
        super().save_model(request, obj, form, change)


@admin.register(MessageTemplate)
class MessageTemplateAdmin(admin.ModelAdmin):
    list_display = ("kind", "language", "is_active")
    list_filter = ("kind", "language", "is_active")
    list_editable = ("is_active",)
