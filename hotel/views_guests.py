"""Гости: поиск по телефону, список и карточка гостя."""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .models import Booking, Guest
from .phones import normalize_phone, phone_digits

STAY_STATUSES = (
    Booking.Status.CONFIRMED,
    Booking.Status.CHECKED_IN,
    Booking.Status.CHECKED_OUT,
)


def _with_stats(queryset):
    stay = Q(bookings__status__in=STAY_STATUSES)
    return queryset.annotate(
        visits=Count("bookings", filter=stay, distinct=True),
        spent=Sum("bookings__total_price", filter=stay),
        last_visit=Max("bookings__check_in", filter=stay),
    )


def _partial_digits(digits):
    """Часть номера для поиска: без 996 и ведущего 0 (0507… → 507…)."""
    if digits.startswith("996"):
        return digits[3:]
    if digits.startswith("0"):
        return digits[1:]
    return digits


def find_guests(raw, limit=5):
    digits = phone_digits(raw)
    if len(digits) < 4:
        return Guest.objects.none()
    if len(digits) >= 9:
        guests = Guest.objects.filter(phone=normalize_phone(raw))
    else:
        guests = Guest.objects.filter(phone__contains=_partial_digits(digits))
    return _with_stats(guests).order_by("-last_visit", "name")[:limit]


@login_required
def guest_lookup(request):
    results = []
    for guest in find_guests(request.GET.get("phone", "")):
        last = guest.bookings.order_by("-check_in").first()
        results.append({
            "id": guest.pk,
            "name": guest.name,
            "phone": guest.phone_display,
            "visits": guest.visits,
            "spent": str((guest.spent or Decimal("0")).quantize(Decimal("1"))),
            "last_visit": guest.last_visit.strftime("%d.%m.%Y") if guest.last_visit else "",
            "notes": guest.notes,
            "dietary": list(last.dietary_requirements or []) if last else [],
            "allergies": last.allergies if last else "",
            "url": reverse("guest_detail", args=[guest.pk]),
        })
    return JsonResponse({"results": results})


@login_required
def guest_list(request):
    query = (request.GET.get("q") or "").strip()
    guests = Guest.objects.all()
    if query:
        digits = phone_digits(query)
        condition = Q(name__icontains=query)
        if len(digits) >= 3:
            condition |= Q(phone__contains=digits[-9:] if len(digits) >= 9 else _partial_digits(digits))
        guests = guests.filter(condition)
    guests = _with_stats(guests).order_by("-last_visit", "name")
    page = Paginator(guests, 50).get_page(request.GET.get("page"))
    return render(request, "hotel/guest_list.html", {"page": page, "query": query})


@login_required
def guest_detail(request, guest_id):
    guest = get_object_or_404(_with_stats(Guest.objects.all()), pk=guest_id)
    bookings = list(
        guest.bookings.select_related("room", "rate_plan")
        .prefetch_related("payments")
        .order_by("-check_in")
    )
    paid = debt = Decimal("0")
    nights = 0
    for booking in bookings:
        booking.money = booking.payment_summary()
        if booking.status in STAY_STATUSES:
            paid += booking.money["paid"]
            debt += max(booking.money["balance"], Decimal("0"))
            nights += (booking.check_out - booking.check_in).days
    return render(request, "hotel/guest_detail.html", {
        "guest": guest,
        "bookings": bookings,
        "paid": paid,
        "debt": debt,
        "nights": nights,
        "new_booking_url": reverse("booking_create") + "?" + urlencode(
            {"guest_name": guest.name, "guest_phone": guest.phone}
        ),
    })


@login_required
@require_POST
def guest_update(request, guest_id):
    guest = get_object_or_404(Guest, pk=guest_id)
    guest.name = (request.POST.get("name") or "").strip()[:150]
    guest.notes = (request.POST.get("notes") or "").strip()
    guest.save(update_fields=["name", "notes"])
    messages.success(request, _("Guest saved."))
    return redirect("guest_detail", guest_id=guest.pk)


def payment_qr(request, token):
    """Публичная картинка QR-кода для оплаты (ссылка уходит гостю)."""
    from django.http import Http404, HttpResponse

    from .models import HotelSettings

    settings_obj = HotelSettings.objects.filter(qr_token=token).exclude(qr_token="").first()
    if not settings_obj or not settings_obj.qr_image:
        raise Http404
    response = HttpResponse(bytes(settings_obj.qr_image), content_type=settings_obj.qr_content_type or "image/png")
    response["Cache-Control"] = "public, max-age=3600"
    return response
