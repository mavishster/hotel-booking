
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from hotel.export import export_excel
from hotel.views_guests import guest_detail, guest_list, guest_lookup, guest_update, payment_qr
from hotel.views_ops import booking_calendar, day_sheet, money_page
from hotel.views import (
    StaffLoginView,
    StaffLogoutView,
    booking_create,
    booking_change_status,
    booking_detail,
    booking_edit,
    booking_list,
    booking_quote,
    booking_add_payment,
    booking_delete,
    payment_delete,
    dashboard,
    reports,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("i18n/", include("django.conf.urls.i18n")),
    path("login/", StaffLoginView.as_view(), name="login"),
    path("logout/", StaffLogoutView.as_view(), name="logout"),
    path("dashboard/", dashboard, name="dashboard"),
    path("bookings/", booking_list, name="booking_list"),
    path("reports/", reports, name="reports"),
    path("reports/excel/", export_excel, name="export_excel"),
    path("calendar/", booking_calendar, name="calendar"),
    path("day/", day_sheet, name="day_sheet"),
    path("money/", money_page, name="money"),
    path("guests/", guest_list, name="guest_list"),
    path("guests/lookup/", guest_lookup, name="guest_lookup"),
    path("pay/qr/<str:token>/", payment_qr, name="payment_qr"),
    path("guests/<int:guest_id>/", guest_detail, name="guest_detail"),
    path("guests/<int:guest_id>/save/", guest_update, name="guest_update"),
    path(
        "",
        RedirectView.as_view(
            pattern_name="dashboard",
            permanent=False,
        ),
        name="home",
    ),
    path("bookings/new/", booking_create, name="booking_create"),
    path("bookings/quote/", booking_quote, name="booking_quote"),
    path("bookings/<int:booking_id>/", booking_detail, name="booking_detail"),
    path("bookings/<int:booking_id>/edit/", booking_edit, name="booking_edit"),
    path("bookings/<int:booking_id>/payments/", booking_add_payment, name="booking_add_payment"),
    path("bookings/<int:booking_id>/delete/", booking_delete, name="booking_delete"),
    path("payments/<int:payment_id>/delete/", payment_delete, name="payment_delete"),
    path("bookings/<int:booking_id>/status/", booking_change_status, name="booking_change_status"),
]
