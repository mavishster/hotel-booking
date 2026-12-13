
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .admin import BookingAdminForm
from .forms import BookingForm
from .models import Bed
from .services import find_booking_conflicts

from decimal import Decimal
from .services import calculate_children_surcharge

from .models import Booking, Bed, Guest, Payment, RatePlan, RateRule, Room, RoomType
from .services import (
    calculate_booking_total,
    calculate_children_surcharge,
    find_booking_conflicts,
    get_room_rate_for_date,
)

class BookingModelTests(TestCase):
    def setUp(self):
        self.room_type = RoomType.objects.create(
            name="Glamping",
            capacity=6,
        )

        self.room = Room.objects.create(
            room_type=self.room_type,
            number="TEST-101",
        )

    def test_checkout_must_be_after_checkin(self):
        booking = Booking(
            room=self.room,
            booking_mode=Booking.BookingMode.BED,
            check_in=date(2026, 10, 17),
            check_out=date(2026, 10, 17),
            adults_count=1,
        )

        with self.assertRaises(ValidationError):
            booking.full_clean()


    def test_valid_date_range_passes_validation(self):
        booking = Booking(
            room=self.room,
            booking_mode=Booking.BookingMode.BED,
            check_in=date(2026, 10, 17),
            check_out=date(2026, 10, 19),
            adults_count=1,
        )

        booking.full_clean()

class BookingAdminFormTests(TestCase):
    def setUp(self):
        room_type = RoomType.objects.create(
            name="Glamping",
            capacity=6,
        )

        self.room = Room.objects.create(
            room_type=room_type,
            number="TEST-101",
        )

        self.bed = Bed.objects.create(
            room=self.room,
            number="1",
        )

        existing_booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.BED,
            check_in=date(2026, 10, 17),
            check_out=date(2026, 10, 19),
            adults_count=1,
        )
        existing_booking.beds.add(self.bed)

    def test_cannot_book_same_bed_for_overlapping_dates(self):
        form = BookingAdminForm(
            data={
                "room": self.room.pk,
                "booking_mode": Booking.BookingMode.BED,
                "beds": [self.bed.pk],
                "check_in": "2026-10-18",
                "check_out": "2026-10-20",
                "adults_count": 1,
                "status": Booking.Status.CONFIRMED,
                "guest_name": "",
                "guest_phone": "",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("beds", form.errors)

    def test_can_book_bed_when_previous_booking_checks_out_that_day(self):
        form = BookingAdminForm(
            data={
                "room": self.room.pk,
                "booking_mode": Booking.BookingMode.BED,
                "beds": [self.bed.pk],
                "check_in": "2026-10-19",
                "check_out": "2026-10-21",
                "adults_count": 1,
                "status": Booking.Status.CONFIRMED,
                "guest_name": "",
                "guest_phone": "",
            }
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_cannot_book_whole_room_when_bed_is_already_booked(self):
        form = BookingAdminForm(
            data={
                "room": self.room.pk,
                "booking_mode": Booking.BookingMode.ROOM,
                "beds": [],
                "check_in": "2026-10-18",
                "check_out": "2026-10-20",
                "adults_count": 2,
                "status": Booking.Status.CONFIRMED,
                "guest_name": "",
                "guest_phone": "",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("room", form.errors)

    def test_cannot_book_bed_when_whole_room_is_already_booked(self):
        whole_room_booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.ROOM,
            check_in=date(2026, 10, 17),
            check_out=date(2026, 10, 19),
            adults_count=2,
        )

        form = BookingAdminForm(
            data={
                "room": self.room.pk,
                "booking_mode": Booking.BookingMode.BED,
                "beds": [self.bed.pk],
                "check_in": "2026-10-18",
                "check_out": "2026-10-20",
                "adults_count": 1,
                "status": Booking.Status.CONFIRMED,
                "guest_name": "",
                "guest_phone": "",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("beds", form.errors)

    def test_cannot_book_multiple_beds_if_one_is_occupied(self):
        second_bed = Bed.objects.create(
            room=self.room,
            number="2",
        )

        existing_booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.BED,
            check_in=date(2026, 10, 17),
            check_out=date(2026, 10, 19),
            adults_count=1,
        )
        existing_booking.beds.add(self.bed)

        form = BookingAdminForm(
            data={
                "room": self.room.pk,
                "booking_mode": Booking.BookingMode.BED,
                "beds": [self.bed.pk, second_bed.pk],
                "check_in": "2026-10-18",
                "check_out": "2026-10-20",
                "adults_count": 2,
                "status": Booking.Status.CONFIRMED,
                "guest_name": "",
                "guest_phone": "",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("beds", form.errors)

    def test_editing_booking_does_not_conflict_with_itself(self):
        Booking.objects.all().delete()
        existing_booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.BED,
            check_in=date(2026, 10, 17),
            check_out=date(2026, 10, 19),
            adults_count=1,
        )
        existing_booking.beds.add(self.bed)

        form = BookingAdminForm(
            data={
                "room": self.room.pk,
                "booking_mode": Booking.BookingMode.BED,
                "beds": [self.bed.pk],
                "check_in": "2026-10-17",
                "check_out": "2026-10-19",
                "adults_count": 1,
                "status": Booking.Status.CONFIRMED,
                "guest_name": "",
                "guest_phone": "",
            },
            instance=existing_booking,
        )

        self.assertTrue(form.is_valid(), form.errors)

class ChildrenSurchargeTests(TestCase):
    def test_first_child_under_seven_is_free(self):
        self.assertEqual(
            calculate_children_surcharge(2000, [4]),
            Decimal("0.00"),
        )

    def test_additional_children_under_seven_pay_half(self):
        self.assertEqual(
            calculate_children_surcharge(2000, [3, 6]),
            Decimal("1000.00"),
        )

    def test_children_aged_seven_to_twelve_pay_half(self):
        self.assertEqual(
            calculate_children_surcharge(2000, [7, 12]),
            Decimal("2000.00"),
        )

    def test_children_over_twelve_pay_full_rate(self):
        self.assertEqual(
            calculate_children_surcharge(2000, [13]),
            Decimal("2000.00"),
        )

    def test_mixed_children_ages(self):
        self.assertEqual(
            calculate_children_surcharge(2000, [4, 6, 9, 13]),
            Decimal("4000.00"),
        )


class BookingPriceTests(TestCase):
    def setUp(self):
        self.room_type = RoomType.objects.create(
            name="Glamping",
            capacity=6,
        )
        self.room = Room.objects.create(
            room_type=self.room_type,
            number="PRICE-101",
        )
        self.plan = RatePlan.objects.create(
            name="Базовый тариф",
            booking_mode=RatePlan.BookingMode.ROOM,
            room_type=self.room_type,
        )
        RateRule.objects.create(
            rate_plan=self.plan,
            name="Базовая цена",
            is_base=True,
            price=Decimal("2000.00"),
        )

    def test_returns_base_rate(self):
        self.assertEqual(
            get_room_rate_for_date(
                self.room,
                Booking.BookingMode.ROOM,
                date(2026, 10, 20),
            ),
            Decimal("2000.00"),
        )

    def test_seasonal_rule_overrides_base_rate(self):
        RateRule.objects.create(
            rate_plan=self.plan,
            name="Специальная цена",
            price=Decimal("3000.00"),
            start_date=date(2026, 10, 20),
            end_date=date(2026, 10, 25),
            priority=10,
        )

        self.assertEqual(
            get_room_rate_for_date(
                self.room,
                Booking.BookingMode.ROOM,
                date(2026, 10, 22),
            ),
            Decimal("3000.00"),
        )

    def test_calculates_two_nights_with_child_surcharge(self):
        booking = Booking(
            room=self.room,
            booking_mode=Booking.BookingMode.ROOM,
            check_in=date(2026, 10, 20),
            check_out=date(2026, 10, 22),
            adults_count=2,
            children_count=1,
            children_ages=[10],
        )

        self.assertEqual(
            calculate_booking_total(booking),
            Decimal("6000.00"),
        )


class OwnerReportViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="hotel-owner",
            password="test-password",
        )
        self.room_type = RoomType.objects.create(name="Glamping", capacity=4)
        self.room = Room.objects.create(
            room_type=self.room_type,
            number="REPORT-101",
        )
        today = timezone.localdate()
        self.booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.ROOM,
            check_in=today,
            check_out=today + timedelta(days=1),
            adults_count=2,
            total_price=Decimal("1200.00"),
        )
        Payment.objects.create(
            booking=self.booking,
            transaction_type=Payment.TransactionType.PAYMENT,
            amount=Decimal("500.00"),
        )
        self.client.force_login(self.user)

    def test_reports_summarize_bookings_payments_and_occupancy(self):
        response = self.client.get(reverse("reports"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["booking_count"], 1)
        self.assertEqual(response.context["booked_revenue"], Decimal("1200.00"))
        self.assertEqual(response.context["net_collected"], Decimal("500.00"))
        self.assertEqual(response.context["occupied_unit_nights"], 1)
        self.assertEqual(response.context["total_unit_nights"], response.context["report_days"])

    def test_reports_filter_dates_and_subtract_refunds(self):
        today = timezone.localdate()
        Payment.objects.create(
            booking=self.booking,
            transaction_type=Payment.TransactionType.REFUND,
            amount=Decimal("100.00"),
        )
        response = self.client.get(
            reverse("reports"),
            {"start_date": today.isoformat(), "end_date": today.isoformat()},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["report_days"], 1)
        self.assertEqual(response.context["booking_count"], 1)
        self.assertEqual(response.context["net_collected"], Decimal("400.00"))
        self.assertEqual(response.context["occupied_unit_nights"], 1)
        self.assertEqual(response.context["total_unit_nights"], 1)

    def test_bed_booking_occupancy_counts_only_the_booked_bed(self):
        first_bed = Bed.objects.create(room=self.room, number=1)
        Bed.objects.create(room=self.room, number=2)
        self.booking.booking_mode = Booking.BookingMode.BED
        self.booking.save(update_fields=["booking_mode"])
        self.booking.beds.add(first_bed)
        today = timezone.localdate()

        response = self.client.get(
            reverse("reports"),
            {"start_date": today.isoformat(), "end_date": today.isoformat()},
        )

        self.assertEqual(response.context["occupancy_percent"], 50.0)
        self.assertEqual(response.context["occupied_unit_nights"], 1)
        self.assertEqual(response.context["total_unit_nights"], 2)

    def test_reports_reject_invalid_date_ranges(self):
        response = self.client.get(
            reverse("reports"),
            {"start_date": "2026-03-10", "end_date": "2026-03-01"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["messages"])


class BookingListStatusTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username="booking-list-owner",
            password="test-password",
        )
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Glamping", capacity=4)
        self.room = Room.objects.create(
            room_type=room_type,
            number="LIST-101",
        )

    def test_booking_list_marks_only_cancelled_and_no_show(self):
        today = timezone.localdate()
        status_labels = dict(Booking.Status.choices)
        for index, status in enumerate(Booking.Status.values):
            Booking.objects.create(
                room=self.room,
                booking_mode=Booking.BookingMode.ROOM,
                check_in=today + timedelta(days=index),
                check_out=today + timedelta(days=index + 1),
                adults_count=1,
                status=status,
            )

        response = self.client.get(reverse("booking_list"))

        self.assertEqual(response.status_code, 200)
        for status in (Booking.Status.CANCELLED, Booking.Status.NO_SHOW):
            self.assertContains(response, str(status_labels[status]))
        self.assertContains(response, 'class="row-inactive"', count=2)

    def test_booking_list_links_to_booking_edit_page(self):
        today = timezone.localdate()
        booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.ROOM,
            check_in=today,
            check_out=today + timedelta(days=1),
            adults_count=1,
        )

        response = self.client.get(reverse("booking_list"))

        self.assertContains(
            response,
            f'href="{reverse("booking_edit", args=[booking.pk])}"',
        )
        self.assertContains(response, "Редактировать бронирование")

    def test_edit_form_shows_existing_booking_dates(self):
        check_in = date(2026, 11, 12)
        check_out = date(2026, 11, 16)
        booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.ROOM,
            check_in=check_in,
            check_out=check_out,
            adults_count=1,
        )

        response = self.client.get(reverse("booking_edit", args=[booking.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'value="{check_in.isoformat()}"',
        )
        self.assertContains(
            response,
            f'value="{check_out.isoformat()}"',
        )

    def test_disallowed_status_transition_shows_one_validation_error(self):
        today = timezone.localdate()
        booking = Booking.objects.create(
            room=self.room,
            booking_mode=Booking.BookingMode.ROOM,
            check_in=today + timedelta(days=1),
            check_out=today + timedelta(days=2),
            adults_count=1,
            status=Booking.Status.CONFIRMED,
        )
        form = BookingForm(
            data={
                "guest_name": "",
                "guest_phone": "",
                "guest_email": "",
                "room": self.room.pk,
                "booking_mode": Booking.BookingMode.ROOM,
                "check_in": (today + timedelta(days=1)).isoformat(),
                "check_out": (today + timedelta(days=2)).isoformat(),
                "adults_count": "1",
                "children_count": "0",
                "children_ages": "[]",
                "booking_source": Booking.DEFAULT_SOURCE,
                "status": Booking.Status.CHECKED_OUT,
                "cancellation_reason": "",
                "special_requests": "",
                "breakfast_count": "0",
                "lunch_count": "0",
                "dinner_count": "0",
                "dietary_requirements": [],
                "allergies": "",
                "meal_notes": "",
            },
            instance=booking,
        )

        self.assertFalse(form.is_valid())
        self.assertEqual(
            len(form.errors.as_data()["status"]),
            1,
        )


class PerPersonPricingTests(TestCase):
    def setUp(self):
        self.room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=self.room_type, number="B1")
        self.plan = RatePlan.objects.create(
            name="Burnhouse",
            booking_mode=RatePlan.BookingMode.ROOM,
            pricing_mode=RatePlan.PricingMode.PER_PERSON,
            room_type=self.room_type,
        )
        RateRule.objects.create(
            rate_plan=self.plan, name="Базовая", is_base=True, price=Decimal("2500.00"),
        )

    def make_booking(self, adults, ages=()):
        return Booking(
            room=self.room,
            booking_mode=Booking.BookingMode.ROOM,
            check_in=date(2026, 10, 20),
            check_out=date(2026, 10, 21),
            adults_count=adults,
            children_count=len(ages),
            children_ages=list(ages),
        )

    def test_one_adult_pays_one_rate(self):
        self.assertEqual(calculate_booking_total(self.make_booking(1)), Decimal("2500.00"))

    def test_two_adults_pay_double(self):
        self.assertEqual(calculate_booking_total(self.make_booking(2)), Decimal("5000.00"))

    def test_children_use_existing_surcharge_rules(self):
        # 2 adults + child 4 (free) + child 10 (50%)
        booking = self.make_booking(2, ages=[4, 10])
        self.room_type.capacity = 4
        self.room_type.save()
        self.assertEqual(calculate_booking_total(booking), Decimal("6250.00"))

    def test_per_unit_plan_is_unchanged(self):
        self.plan.pricing_mode = RatePlan.PricingMode.PER_UNIT
        self.plan.save()
        self.assertEqual(calculate_booking_total(self.make_booking(2)), Decimal("2500.00"))


class ManualTotalPriceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("staff", password="pass-12345")
        self.client.force_login(self.user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        plan = RatePlan.objects.create(
            name="Burnhouse",
            booking_mode=RatePlan.BookingMode.ROOM,
            pricing_mode=RatePlan.PricingMode.PER_PERSON,
            room_type=room_type,
        )
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("2500.00"))

    def post_data(self, **extra):
        data = {
            "guest_name": "Гость",
            "room": self.room.pk,
            "booking_mode": "ROOM",
            "check_in": "2026-10-20",
            "check_out": "2026-10-22",
            "adults_count": 2,
            "children_count": 0,
            "children_ages": "[]",
            "status": "CONFIRMED",
            "booking_source": "Телефон",
            "dietary_requirements": [],
        }
        data.update(extra)
        return data

    def test_without_manual_price_uses_rate(self):
        response = self.client.post(reverse("booking_create"), self.post_data())
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get()
        self.assertEqual(booking.total_price, Decimal("10000.00"))
        self.assertEqual(booking.calculated_price, Decimal("10000.00"))
        self.assertFalse(booking.price_overridden)

    def test_manual_price_overrides_total_and_keeps_calculated(self):
        response = self.client.post(
            reverse("booking_create"), self.post_data(manual_total_price="8000")
        )
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get()
        self.assertEqual(booking.total_price, Decimal("8000.00"))
        self.assertEqual(booking.calculated_price, Decimal("10000.00"))
        self.assertTrue(booking.price_overridden)

        detail = self.client.get(reverse("booking_detail", args=[booking.pk]))
        self.assertContains(detail, "8000")

        # Edit form keeps the manual price; clearing it returns to the rate price.
        edit = self.client.get(reverse("booking_edit", args=[booking.pk]))
        self.assertContains(edit, 'value="8000.00"')
        self.client.post(
            reverse("booking_edit", args=[booking.pk]), self.post_data(manual_total_price="")
        )
        booking.refresh_from_db()
        self.assertEqual(booking.total_price, Decimal("10000.00"))
        self.assertFalse(booking.price_overridden)


class AdministrationLinkVisibilityTests(TestCase):
    def test_link_hidden_for_regular_staff_user(self):
        user = get_user_model().objects.create_user("worker", password="pass-12345")
        self.client.force_login(user)
        for name in ("dashboard", "booking_list", "reports"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, reverse("admin:index"))

    def test_link_shown_for_staff_user(self):
        user = get_user_model().objects.create_user("boss", password="pass-12345", is_staff=True)
        self.client.force_login(user)
        for name in ("dashboard", "booking_list", "reports"):
            self.assertContains(self.client.get(reverse(name)), reverse("admin:index"))


class BookingQuoteViewTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("staff2", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=4)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        plan = RatePlan.objects.create(
            name="Burnhouse",
            booking_mode=RatePlan.BookingMode.ROOM,
            pricing_mode=RatePlan.PricingMode.PER_PERSON,
            room_type=room_type,
        )
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("2500.00"))

    def test_quote_returns_breakdown(self):
        response = self.client.get(reverse("booking_quote"), {
            "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-22",
            "adults_count": 2, "children_ages": "[10]",
        })
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["nights_count"], 2)
        self.assertEqual(data["total"], "12500.00")
        self.assertEqual(data["nights"][0]["children_surcharge"], "1250.00")
        self.assertTrue(data["nights"][0]["per_person"])

    def test_quote_with_incomplete_data_returns_message(self):
        data = self.client.get(reverse("booking_quote"), {"room": ""}).json()
        self.assertFalse(data["ok"])

    def test_quote_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("booking_quote"))
        self.assertEqual(response.status_code, 302)

    def test_form_page_has_price_block(self):
        response = self.client.get(reverse("booking_create"))
        self.assertContains(response, 'id="price-summary"')
        self.assertContains(response, 'id="id_manual_total_price"')


class PrepaymentAndPaymentsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("cashier", password="pass-12345")
        self.client.force_login(self.user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        plan = RatePlan.objects.create(
            name="Burnhouse",
            booking_mode=RatePlan.BookingMode.ROOM,
            pricing_mode=RatePlan.PricingMode.PER_PERSON,
            room_type=room_type,
        )
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("2500.00"))

    def post_data(self, **extra):
        data = {
            "guest_name": "Гость", "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-21",
            "adults_count": 2, "children_count": 0, "children_ages": "[]",
            "status": "CONFIRMED", "booking_source": "Телефон",
        }
        data.update(extra)
        return data

    def test_prepayment_on_create_and_balance_in_list(self):
        self.client.post(reverse("booking_create"), self.post_data(
            manual_total_price="4000", prepayment_amount="1000", prepayment_method="CASHLESS",
        ))
        booking = Booking.objects.get()
        prepayment = booking.payments.get()
        self.assertTrue(prepayment.is_prepayment)
        self.assertEqual(prepayment.amount, Decimal("1000.00"))
        self.assertEqual(prepayment.method, "CASHLESS")
        money = booking.payment_summary()
        self.assertEqual(money["balance"], Decimal("3000.00"))

        page = self.client.get(reverse("booking_list"))
        self.assertContains(page, "3\u00a0000")
        self.assertContains(page, reverse("booking_detail", args=[booking.pk]))
        self.assertContains(page, reverse("booking_edit", args=[booking.pk]))
        self.assertNotContains(page, "Dietary requirements")

    def test_edit_updates_or_removes_prepayment(self):
        self.client.post(reverse("booking_create"), self.post_data(prepayment_amount="1000"))
        booking = Booking.objects.get()
        self.client.post(reverse("booking_edit", args=[booking.pk]), self.post_data(prepayment_amount="1500"))
        self.assertEqual(booking.payments.get().amount, Decimal("1500.00"))
        self.client.post(reverse("booking_edit", args=[booking.pk]), self.post_data(prepayment_amount=""))
        self.assertFalse(booking.payments.exists())

    def test_add_remaining_payment_marks_paid(self):
        self.client.post(reverse("booking_create"), self.post_data(prepayment_amount="1000"))
        booking = Booking.objects.get()
        detail = self.client.get(reverse("booking_detail", args=[booking.pk]))
        self.assertContains(detail, 'placeholder="Остаток: 4000"')
        self.client.post(reverse("booking_add_payment", args=[booking.pk]), {"amount": "4000", "method": "CASH"})
        self.assertEqual(booking.payment_summary()["balance"], Decimal("0.00"))
        page = self.client.get(reverse("booking_list"))
        self.assertContains(page, 'class="paid"')
        self.assertContains(page, "5\u00a0000")  # paid column shows all payments

    def test_invalid_payment_amount_rejected(self):
        self.client.post(reverse("booking_create"), self.post_data())
        booking = Booking.objects.get()
        for bad in ["", "-5", "abc"]:
            self.client.post(reverse("booking_add_payment", args=[booking.pk]), {"amount": bad})
        self.assertFalse(booking.payments.exists())


class DashboardCountersTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("counter", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.rooms = [Room.objects.create(room_type=room_type, number=f"B{i}") for i in range(1, 7)]
        self.today = timezone.localdate()

    def book(self, room, start, nights=1, status=Booking.Status.CONFIRMED):
        return Booking.objects.create(
            room=room, booking_mode=Booking.BookingMode.ROOM,
            check_in=self.today + timedelta(days=start),
            check_out=self.today + timedelta(days=start + nights),
            adults_count=1, status=status, cancellation_reason="x",
        )

    def test_counters(self):
        self.book(self.rooms[0], 0)                                   # arrives today
        self.book(self.rooms[1], -1, 2, Booking.Status.CHECKED_IN)    # staying
        self.book(self.rooms[2], -2, 2, Booking.Status.CHECKED_IN)    # leaves today
        self.book(self.rooms[3], 0, 1, Booking.Status.CANCELLED)      # cancelled
        self.book(self.rooms[4], 3)                                   # future
        self.book(self.rooms[5], -10, 2, Booking.Status.CHECKED_OUT)  # past

        context = self.client.get(reverse("dashboard")).context
        self.assertEqual(context["free_rooms_today"], 4)  # rooms 1 and 2 are taken tonight
        self.assertEqual(context["total_rooms"], 6)
        self.assertEqual(context["arrivals_today"], 1)
        self.assertEqual(context["departures_today"], 1)
        self.assertEqual(context["active_bookings"], 3)


class EditFormOtherPaymentsTests(TestCase):
    def test_edit_form_knows_about_payments_made_on_detail_page(self):
        user = get_user_model().objects.create_user("editor", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        room = Room.objects.create(room_type=room_type, number="B1")
        booking = Booking.objects.create(
            room=room, booking_mode=Booking.BookingMode.ROOM,
            check_in=date(2026, 12, 11), check_out=date(2026, 12, 12),
            adults_count=1, total_price=Decimal("2500.00"),
        )
        Payment.objects.create(booking=booking, amount=Decimal("2500.00"))
        response = self.client.get(reverse("booking_edit", args=[booking.pk]))
        self.assertContains(response, 'data-other-paid="2500.00"')


class DeleteBookingAndPaymentTests(TestCase):
    def setUp(self):
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        room = Room.objects.create(room_type=room_type, number="B1")
        self.booking = Booking.objects.create(
            room=room, booking_mode=Booking.BookingMode.ROOM,
            check_in=date(2026, 12, 11), check_out=date(2026, 12, 12),
            adults_count=1, total_price=Decimal("2500.00"), guest_name="gul",
        )
        self.payment = Payment.objects.create(booking=self.booking, amount=Decimal("2500.00"))
        self.admin = get_user_model().objects.create_superuser("boss", password="pass-12345")
        self.worker = get_user_model().objects.create_user("worker", password="pass-12345")

    def test_regular_user_cannot_delete_or_see_buttons(self):
        self.client.force_login(self.worker)
        detail = self.client.get(reverse("booking_detail", args=[self.booking.pk]))
        self.assertNotContains(detail, reverse("booking_delete", args=[self.booking.pk]))
        self.assertNotContains(detail, reverse("payment_delete", args=[self.payment.pk]))
        self.assertEqual(self.client.post(reverse("booking_delete", args=[self.booking.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("payment_delete", args=[self.payment.pk])).status_code, 403)
        self.assertTrue(Booking.objects.exists())

    def test_admin_deletes_payment(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("payment_delete", args=[self.payment.pk]))
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.booking.payment_summary()["balance"], Decimal("2500.00"))

    def test_admin_deletes_booking_with_payments_after_confirmation(self):
        self.client.force_login(self.admin)
        confirm = self.client.get(reverse("booking_delete", args=[self.booking.pk]))
        self.assertContains(confirm, "gul")
        self.assertTrue(Booking.objects.exists())
        response = self.client.post(reverse("booking_delete", args=[self.booking.pk]), follow=True)
        self.assertRedirects(response, reverse("booking_list"))
        self.assertFalse(Booking.objects.exists())
        self.assertFalse(Payment.objects.exists())

    def test_payment_amount_is_not_prefilled(self):
        self.payment.delete()
        self.client.force_login(self.worker)
        detail = self.client.get(reverse("booking_detail", args=[self.booking.pk])).content.decode()
        self.assertIn('name="amount"', detail)
        self.assertNotIn('value="2500.00"', detail)


class BookingFormOptionsTests(TestCase):
    def setUp(self):
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")

    def test_default_mode_is_whole_room_and_bed_mode_hidden_without_beds(self):
        form = BookingForm()
        self.assertEqual(form.fields["booking_mode"].initial, Booking.BookingMode.ROOM)
        values = [value for value, _label in form.fields["booking_mode"].choices]
        self.assertNotIn(Booking.BookingMode.BED, values)

    def test_bed_mode_available_when_beds_exist(self):
        Bed.objects.create(room=self.room, number=1)
        values = [value for value, _label in BookingForm().fields["booking_mode"].choices]
        self.assertIn(Booking.BookingMode.BED, values)

    def test_dietary_options_come_from_admin_list(self):
        from .models import DietaryOption
        DietaryOption.objects.create(name="Без сахара")
        DietaryOption.objects.create(name="Скрытый", is_active=False)
        names = [value for value, _label in BookingForm().fields["dietary_requirements"].choices]
        self.assertIn("Без сахара", names)
        self.assertIn("Халяль", names)  # seeded by migration
        self.assertNotIn("Скрытый", names)

    def test_existing_value_kept_when_option_disabled(self):
        from .models import DietaryOption
        DietaryOption.objects.filter(name="Халяль").update(is_active=False)
        booking = Booking.objects.create(
            room=self.room, booking_mode=Booking.BookingMode.ROOM,
            check_in=date(2026, 12, 11), check_out=date(2026, 12, 12),
            adults_count=1, dietary_requirements=["Халяль"],
        )
        names = [value for value, _label in BookingForm(instance=booking).fields["dietary_requirements"].choices]
        self.assertIn("Халяль", names)


class BookingSourceFieldTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("src", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        plan = RatePlan.objects.create(name="B", booking_mode="ROOM", room_type=room_type)
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("2500"))

    def data(self, **extra):
        data = {
            "guest_name": "Гость", "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-21",
            "adults_count": 1, "children_count": 0, "children_ages": "[]", "status": "CONFIRMED",
        }
        data.update(extra)
        return data

    def test_form_shows_source_email_requests_notes(self):
        page = self.client.get(reverse("booking_create"))
        for name in ("booking_source", "guest_email", "special_requests", "internal_notes"):
            self.assertContains(page, f'name="{name}"')

    def test_source_is_required_and_saved(self):
        response = self.client.post(reverse("booking_create"), self.data())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Booking.objects.exists())
        self.client.post(reverse("booking_create"), self.data(
            booking_source="WhatsApp", internal_notes="VIP", special_requests="Поздний заезд",
        ))
        booking = Booking.objects.get()
        self.assertEqual(booking.booking_source, "WhatsApp")
        self.assertEqual(booking.internal_notes, "VIP")
        self.assertEqual(booking.special_requests, "Поздний заезд")


class BookingSourceAdminListTests(TestCase):
    def test_sources_come_from_admin_and_default_is_preselected(self):
        from .models import BookingSourceOption
        names = [v for v, _l in BookingForm().fields["booking_source"].choices]
        self.assertIn("WhatsApp", names)  # seeded by migration
        self.assertEqual(BookingForm().fields["booking_source"].initial, "")

        BookingSourceOption.objects.create(name="Instagram", is_default=True)
        form = BookingForm()
        self.assertIn("Instagram", [v for v, _l in form.fields["booking_source"].choices])
        self.assertEqual(form.fields["booking_source"].initial, "Instagram")

    def test_only_one_default(self):
        from .models import BookingSourceOption
        first = BookingSourceOption.objects.get(name="Телефон")
        first.is_default = True
        first.save()
        second = BookingSourceOption.objects.get(name="WhatsApp")
        second.is_default = True
        second.save()
        self.assertEqual(
            list(BookingSourceOption.objects.filter(is_default=True).values_list("name", flat=True)),
            ["WhatsApp"],
        )

    def test_hidden_source_kept_on_existing_booking(self):
        from .models import BookingSourceOption
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        room = Room.objects.create(room_type=room_type, number="B1")
        BookingSourceOption.objects.filter(name="Сайт").update(is_active=False)
        booking = Booking.objects.create(
            room=room, booking_mode=Booking.BookingMode.ROOM,
            check_in=date(2026, 12, 11), check_out=date(2026, 12, 12),
            adults_count=1, booking_source="Сайт",
        )
        names = [v for v, _l in BookingForm(instance=booking).fields["booking_source"].choices]
        self.assertIn("Сайт", names)
        self.assertNotIn("Сайт", [v for v, _l in BookingForm().fields["booking_source"].choices])


class MealPricesTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("meals", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        plan = RatePlan.objects.create(
            name="B", booking_mode="ROOM", pricing_mode="PER_PERSON", room_type=room_type,
        )
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("2500"))

    def data(self, **extra):
        data = {
            "guest_name": "Гость", "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-21", "booking_source": "Телефон",
            "adults_count": 2, "children_count": 0, "children_ages": "[]", "status": "CONFIRMED",
        }
        data.update(extra)
        return data

    def test_lunches_and_dinners_added_to_total(self):
        self.client.post(reverse("booking_create"), self.data(
            lunch_count=2, lunch_amount="1000", dinner_count=2, dinner_amount="1400",
        ))
        booking = Booking.objects.get()
        # 2 × 2500 + 2 × 500 + 2 × 700
        self.assertEqual(booking.total_price, Decimal("7400.00"))
        self.assertEqual(booking.calculated_price, Decimal("7400.00"))
        detail = self.client.get(reverse("booking_detail", args=[booking.pk]))
        self.assertContains(detail, "1\u00a0000 KGS")

    def test_manual_total_still_wins(self):
        self.client.post(reverse("booking_create"), self.data(
            lunch_count=2, lunch_amount="1000", manual_total_price="5500",
        ))
        booking = Booking.objects.get()
        # ручная цена — только проживание, обеды прибавляются
        self.assertEqual(booking.total_price, Decimal("6500.00"))
        self.assertEqual(booking.calculated_price, Decimal("6000.00"))

    def test_no_meal_prices_keeps_old_behaviour(self):
        self.client.post(reverse("booking_create"), self.data(lunch_count=2))
        self.assertEqual(Booking.objects.get().total_price, Decimal("5000.00"))


class RatePlanChoiceTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("plans", password="pass-12345")
        self.client.force_login(user)
        self.room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=self.room_type, number="B1")
        other_type = RoomType.objects.create(name="Glamping Big", capacity=4)
        self.other_room = Room.objects.create(room_type=other_type, number="G1")

        def plan(name, price, breakfast=True, room_type=None, active=True):
            p = RatePlan.objects.create(
                name=name, booking_mode="ROOM", pricing_mode="PER_PERSON",
                room_type=room_type or self.room_type, includes_breakfast=breakfast, is_active=active,
            )
            RateRule.objects.create(rate_plan=p, name="Базовая", is_base=True, price=Decimal(price))
            return p

        self.no_breakfast = plan("Ночь без завтрака", "2200", breakfast=False)
        self.breakfast = plan("Ночь с завтраком", "2500")
        self.full_board = plan("Комплексное питание", "3500")
        self.summer = plan("Комплексное + кымыз", "4000", active=False)
        self.other_plan = plan("Big", "10000", room_type=other_type)

    def data(self, **extra):
        data = {
            "guest_name": "Гость", "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-22", "booking_source": "Телефон",
            "adults_count": 2, "children_count": 0, "children_ages": "[]", "status": "CONFIRMED",
        }
        data.update(extra)
        return data

    def test_selected_plan_is_used(self):
        self.client.post(reverse("booking_create"), self.data(rate_plan=self.full_board.pk))
        booking = Booking.objects.get()
        self.assertEqual(booking.rate_plan, self.full_board)
        self.assertEqual(booking.total_price, Decimal("14000.00"))  # 3500 × 2 × 2 ночи

    def test_plan_required_when_several(self):
        response = self.client.post(reverse("booking_create"), self.data())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Выберите тариф")
        self.assertFalse(Booking.objects.exists())

    def test_single_plan_selected_automatically(self):
        self.client.post(reverse("booking_create"), self.data(
            room=self.other_room.pk, adults_count=2,
        ))
        booking = Booking.objects.get()
        self.assertEqual(booking.rate_plan, self.other_plan)

    def test_plan_of_other_room_type_rejected(self):
        response = self.client.post(reverse("booking_create"), self.data(rate_plan=self.other_plan.pk))
        self.assertContains(response, "не подходит")
        self.assertFalse(Booking.objects.exists())

    def test_inactive_plan_not_offered(self):
        page = self.client.get(reverse("booking_create"))
        self.assertContains(page, "Ночь без завтрака")
        self.assertNotContains(page, "Комплексное + кымыз")

    def test_quote_uses_plan(self):
        data = self.client.get(reverse("booking_quote"), {
            "room": self.room.pk, "booking_mode": "ROOM", "rate_plan": self.no_breakfast.pk,
            "check_in": "2026-10-20", "check_out": "2026-10-21", "adults_count": 2, "children_ages": "[]",
        }).json()
        self.assertEqual(data["total"], "4400.00")
        self.assertEqual(data["nights"][0]["plan"], "Ночь без завтрака")
        no_plan = self.client.get(reverse("booking_quote"), {
            "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-21", "adults_count": 2, "children_ages": "[]",
        }).json()
        self.assertFalse(no_plan["ok"])

    def test_reports_show_plans_and_meals(self):
        self.client.post(reverse("booking_create"), self.data(
            rate_plan=self.breakfast.pk, lunch_count=3, lunch_amount="1800", dinner_count=2, dinner_amount="2000",
        ))
        response = self.client.get(reverse("reports"), {"start_date": "2026-10-01", "end_date": "2026-10-31"})
        self.assertEqual(response.context["meals"]["lunch_amount"], Decimal("1800.00"))
        self.assertEqual(response.context["meals"]["amount"], Decimal("3800.00"))
        self.assertEqual(response.context["booking_plans"][0]["label"], "Ночь с завтраком")
        self.assertContains(response, "Бронирования по тарифам")


class StandardRatePlansTests(TestCase):
    def setUp(self):
        def setup(name, capacity, plan_name, mode, price):
            room_type = RoomType.objects.create(name=name, capacity=capacity)
            plan = RatePlan.objects.create(
                name=plan_name, booking_mode="ROOM", pricing_mode=mode, room_type=room_type,
            )
            RateRule.objects.create(rate_plan=plan, name=plan_name, is_base=True, price=Decimal(price))
            return room_type, plan

        self.burn, self.burn_old = setup("Burnhouse", 3, "Трехместный Burnhouse", "PER_PERSON", "2500")
        self.small, _ = setup("Glamping Small", 2, "Двухместный Glamping", "PER_PERSON", "2500")
        self.big, _ = setup("Glamping Big", 4, "Четырехместный Glamping", "PER_UNIT", "10000")

    def prices(self, room_type):
        return {
            plan.name: (plan.price_rules.get(is_base=True).price, plan.is_active, plan.includes_breakfast)
            for plan in RatePlan.objects.filter(room_type=room_type)
        }

    def test_creates_four_plans_and_keeps_old_one(self):
        from .rate_setup import create_standard_plans
        for room_type in (self.burn, self.small, self.big):
            create_standard_plans(room_type)
        burn = self.prices(self.burn)
        self.assertEqual(len(burn), 4)
        self.assertEqual(burn["Ночь без завтрака"], (Decimal("2200"), True, False))
        self.assertEqual(burn["Ночь с завтраком"], (Decimal("2500"), True, True))
        self.assertEqual(burn["Ночь с комплексным питанием"], (Decimal("3500"), False, True))
        self.assertEqual(burn["Ночь с комплексным питанием и кымызом"], (Decimal("4000"), False, True))
        # old plan was renamed (same object), so existing bookings stay linked
        self.burn_old.refresh_from_db()
        self.assertEqual(self.burn_old.name, "Ночь с завтраком")
        # Glamping Big is priced per unit: per-person price × capacity 4
        big = self.prices(self.big)
        self.assertEqual(big["Ночь с завтраком"][0], Decimal("10000"))
        self.assertEqual(big["Ночь без завтрака"][0], Decimal("8800"))
        self.assertEqual(big["Ночь с комплексным питанием"][0], Decimal("14000"))
        self.assertTrue(all(p.pricing_mode == "PER_UNIT" for p in RatePlan.objects.filter(room_type=self.big)))

    def test_running_twice_does_not_duplicate(self):
        from .rate_setup import create_standard_plans
        create_standard_plans(self.burn)
        create_standard_plans(self.burn)
        self.assertEqual(RatePlan.objects.filter(room_type=self.burn).count(), 4)
        self.assertEqual(RateRule.objects.filter(rate_plan__room_type=self.burn).count(), 4)

    def test_admin_action(self):
        admin_user = get_user_model().objects.create_superuser("root", password="pass-12345")
        self.client.force_login(admin_user)
        response = self.client.post(reverse("admin:hotel_roomtype_changelist"), {
            "action": "create_standard_rate_plans",
            "_selected_action": [self.burn.pk, self.small.pk, self.big.pk],
        }, follow=True)
        self.assertContains(response, "создан «Ночь без завтрака»")
        self.assertEqual(RatePlan.objects.count(), 12)

    def test_command(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command("create_rate_plans", stdout=out)
        self.assertIn("Glamping Big", out.getvalue())
        self.assertEqual(RatePlan.objects.count(), 12)


class TransferAndPaymentMethodTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("transfer", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Burnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        plan = RatePlan.objects.create(name="B", booking_mode="ROOM", pricing_mode="PER_PERSON", room_type=room_type)
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("2500"))

    def data(self, **extra):
        data = {
            "guest_name": "Гость", "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-21", "booking_source": "Телефон",
            "adults_count": 2, "children_count": 0, "children_ages": "[]", "status": "CONFIRMED",
        }
        data.update(extra)
        return data

    def test_transfer_added_to_total_and_shown(self):
        self.client.post(reverse("booking_create"), self.data(has_transfer="on", transfer_amount="1500", lunch_amount="1000"))
        booking = Booking.objects.get()
        self.assertTrue(booking.has_transfer)
        self.assertEqual(booking.total_price, Decimal("7500.00"))  # 5000 + 1000 + 1500
        page = self.client.get(reverse("booking_list"))
        self.assertContains(page, '1 500')
        self.assertContains(self.client.get(reverse("booking_detail", args=[booking.pk])), "1 500 KGS")
        report = self.client.get(reverse("reports"), {"start_date": "2026-10-01", "end_date": "2026-10-31"})
        self.assertEqual(report.context["meals"]["transfers"], 1)
        self.assertEqual(report.context["meals"]["transfer_amount"], Decimal("1500.00"))

    def test_amount_ignored_without_checkbox(self):
        self.client.post(reverse("booking_create"), self.data(transfer_amount="1500"))
        booking = Booking.objects.get()
        self.assertFalse(booking.has_transfer)
        self.assertEqual(booking.transfer_amount, 0)
        self.assertEqual(booking.total_price, Decimal("5000.00"))

    def test_only_cash_and_cashless(self):
        self.assertEqual(Payment.Method.values, ["CASH", "CASHLESS"])
        page = self.client.get(reverse("booking_create")).content.decode()
        self.assertIn("Наличные", page)
        self.assertIn("Безналичные", page)
        self.assertNotIn("Онлайн", page)


class ManualStayPriceWithExtrasTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("stay", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B3")
        plan = RatePlan.objects.create(name="B", booking_mode="ROOM", pricing_mode="PER_PERSON", room_type=room_type)
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("2500"))

    def data(self, **extra):
        data = {
            "guest_name": "CHRIS", "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-12-11", "check_out": "2026-12-12", "booking_source": "Телефон",
            "adults_count": 2, "children_count": 1, "children_ages": "[5]", "status": "CONFIRMED",
        }
        data.update(extra)
        return data

    def test_transfer_added_on_top_of_manual_stay_price(self):
        self.client.post(reverse("booking_create"), self.data(
            manual_total_price="4000", has_transfer="on", transfer_amount="3000",
        ))
        booking = Booking.objects.get()
        self.assertEqual(booking.total_price, Decimal("7000.00"))
        self.assertEqual(booking.calculated_price, Decimal("8000.00"))
        edit = self.client.get(reverse("booking_edit", args=[booking.pk]))
        self.assertContains(edit, 'name="manual_total_price" value="4000.00"')

    def test_transfer_added_later_is_not_lost(self):
        self.client.post(reverse("booking_create"), self.data(manual_total_price="4000"))
        booking = Booking.objects.get()
        self.assertEqual(booking.total_price, Decimal("4000.00"))
        self.client.post(reverse("booking_edit", args=[booking.pk]), self.data(
            manual_total_price="4000", has_transfer="on", transfer_amount="3000", dinner_amount="500",
        ))
        booking.refresh_from_db()
        self.assertEqual(booking.total_price, Decimal("7500.00"))


class RateRuleAdminListTests(TestCase):
    def test_list_shows_plan_and_type(self):
        admin_user = get_user_model().objects.create_superuser("rules", password="pass-12345")
        self.client.force_login(admin_user)
        room_type = RoomType.objects.create(name="Glamping Big", capacity=4)
        plan = RatePlan.objects.create(name="Ночь с завтраком Glamping Big", booking_mode="ROOM", room_type=room_type)
        RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal("10000"))
        page = self.client.get(reverse("admin:hotel_raterule_changelist"))
        self.assertContains(page, "Ночь с завтраком Glamping Big")
        self.assertContains(page, "Тип домика")


class SecurityAndAuditTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("anna", password="Correct-pass-123")
        room_type = RoomType.objects.create(name="Barnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        self.plans = []
        for name, price, default in [("Без завтрака", "2200", False), ("С завтраком", "2500", True)]:
            plan = RatePlan.objects.create(
                name=name, booking_mode="ROOM", pricing_mode="PER_PERSON",
                room_type=room_type, is_default=default,
            )
            RateRule.objects.create(rate_plan=plan, name="Базовая", is_base=True, price=Decimal(price))
            self.plans.append(plan)

    def data(self, **extra):
        data = {
            "guest_name": "Гость", "room": self.room.pk, "booking_mode": "ROOM",
            "check_in": "2026-10-20", "check_out": "2026-10-21", "booking_source": "Телефон",
            "adults_count": 2, "children_count": 0, "children_ages": "[]", "status": "CONFIRMED",
        }
        data.update(extra)
        return data

    def test_login_locked_after_five_wrong_passwords(self):
        url = reverse("login")
        for _ in range(5):
            self.client.post(url, {"username": "anna", "password": "wrong"})
        response = self.client.post(url, {"username": "anna", "password": "Correct-pass-123"})
        self.assertContains(response, "Слишком много попыток", status_code=429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_correct_password_still_works(self):
        response = self.client.post(reverse("login"), {"username": "anna", "password": "Correct-pass-123"})
        self.assertEqual(response.status_code, 302)

    def test_client_ip_uses_last_forwarded_value(self):
        from django.test import RequestFactory
        from .security import client_ip
        request = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.7", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(client_ip(request), "203.0.113.7")

    def test_actions_are_logged(self):
        from .models import AuditLog
        self.client.force_login(self.user)
        self.client.post(reverse("booking_create"), self.data(prepayment_amount="1000"))
        booking = Booking.objects.get()
        self.client.post(reverse("booking_add_payment", args=[booking.pk]), {"amount": "2000", "method": "CASH"})
        payment = booking.payments.get(is_prepayment=False)
        self.assertEqual(payment.created_by, self.user)
        admin_user = get_user_model().objects.create_superuser("boss", password="Boss-pass-123")
        self.client.force_login(admin_user)
        self.client.post(reverse("payment_delete", args=[payment.pk]))
        self.client.post(reverse("booking_delete", args=[booking.pk]))
        actions = list(AuditLog.objects.order_by("created_at").values_list("action", "username"))
        self.assertEqual(actions, [
            ("BOOKING_CREATED", "anna"),
            ("PAYMENT_ADDED", "anna"),
            ("PAYMENT_ADDED", "anna"),
            ("PAYMENT_DELETED", "boss"),
            ("BOOKING_DELETED", "boss"),
        ])
        deleted = AuditLog.objects.get(action="BOOKING_DELETED")
        self.assertIn("Гость", deleted.booking_label)
        self.assertIn("1000.00", deleted.details)

    def test_audit_log_is_read_only_in_admin(self):
        admin_user = get_user_model().objects.create_superuser("root2", password="Root-pass-123")
        self.client.force_login(admin_user)
        self.assertEqual(self.client.get(reverse("admin:hotel_auditlog_add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:hotel_auditlog_changelist")).status_code, 200)

    def test_default_plan_used_when_none_selected(self):
        self.client.force_login(self.user)
        self.client.post(reverse("booking_create"), self.data())
        self.assertEqual(Booking.objects.get().rate_plan, self.plans[1])

    def test_only_one_default_per_type(self):
        self.plans[0].is_default = True
        self.plans[0].save()
        self.plans[1].refresh_from_db()
        self.assertFalse(self.plans[1].is_default)

    def test_booking_type_hidden_without_beds(self):
        self.client.force_login(self.user)
        page = self.client.get(reverse("booking_create")).content.decode()
        self.assertIn('type="hidden" name="booking_mode" value="ROOM"', page)
        self.assertNotIn("Тип бронирования</label>", page)


class RoomAmountsReportTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("rep", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=3)
        self.b1 = Room.objects.create(room_type=room_type, number="Barnhouse 1")
        self.b2 = Room.objects.create(room_type=room_type, number="Barnhouse 2")

    def book(self, room, start, end, total, status=Booking.Status.CONFIRMED):
        return Booking.objects.create(
            room=room, booking_mode="ROOM", check_in=start, check_out=end,
            adults_count=1, total_price=Decimal(total), status=status, cancellation_reason="x",
        )

    def test_amounts_per_room_and_total(self):
        self.book(self.b1, date(2026, 12, 10), date(2026, 12, 12), "5000")   # 2 ночи в декабре
        self.book(self.b1, date(2026, 12, 30), date(2027, 1, 3), "8000")    # 2 из 4 ночей в декабре
        self.book(self.b2, date(2026, 12, 5), date(2026, 12, 6), "2500")
        self.book(self.b2, date(2026, 12, 20), date(2026, 12, 21), "9999", Booking.Status.CANCELLED)
        response = self.client.get(reverse("reports"), {"start_date": "2026-12-01", "end_date": "2026-12-31"})
        rows = {item["room"].number: item for item in response.context["room_chart"]}
        self.assertEqual(rows["Barnhouse 1"]["amount"], Decimal("9000.00"))  # 5000 + 8000 × 2/4
        self.assertEqual(rows["Barnhouse 1"]["unit_nights"], 4)
        self.assertEqual(rows["Barnhouse 2"]["amount"], Decimal("2500.00"))
        self.assertEqual(response.context["rooms_total_amount"], Decimal("11500.00"))
        self.assertContains(response, "Итого по всем номерам")
        self.assertContains(response, "11 500 KGS")


class BookingCalendarTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("cal", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=3)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        self.other = Room.objects.create(room_type=room_type, number="B2")

    def book(self, start, end, status=Booking.Status.CONFIRMED, name="Иван"):
        return Booking.objects.create(
            room=self.room, booking_mode="ROOM", check_in=start, check_out=end,
            adults_count=2, total_price=Decimal("5000"), status=status,
            guest_name=name, cancellation_reason="x",
        )

    def test_bars_are_clipped_to_window_and_cancelled_hidden(self):
        self.book(date(2026, 12, 8), date(2026, 12, 12), name="Раньше")   # до окна, 2 ночи внутри
        self.book(date(2026, 12, 20), date(2026, 12, 30), name="Позже")   # уходит за окно
        self.book(date(2026, 12, 15), date(2026, 12, 16), Booking.Status.CANCELLED, name="Отмена")
        response = self.client.get(reverse("calendar"), {"start": "2026-12-10", "days": "14"})
        self.assertEqual(response.status_code, 200)
        row = response.context["groups"][0]["rows"][0]
        bars = {bar["booking"].guest_name: bar for bar in row["bars"]}
        self.assertEqual(set(bars), {"Раньше", "Позже"})
        self.assertEqual((bars["Раньше"]["col_start"], bars["Раньше"]["col_end"]), (1, 3))
        self.assertTrue(bars["Раньше"]["starts_before"])
        self.assertEqual((bars["Позже"]["col_start"], bars["Позже"]["col_end"]), (11, 15))
        self.assertTrue(bars["Позже"]["ends_after"])
        self.assertEqual(row["free_nights"], 14 - 2 - 4)
        self.assertContains(response, "Шахматка")
        # свободная клетка ведёт на создание брони с номером и датами
        self.assertContains(response, f"room={self.room.pk}&check_in=2026-12-12&check_out=2026-12-13")

    def test_bad_params_fall_back(self):
        response = self.client.get(reverse("calendar"), {"start": "oops", "days": "999"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["days_count"], 14)

    def test_create_redirects_back_only_to_local_next(self):
        from hotel.views import _safe_next
        from django.test import RequestFactory
        factory = RequestFactory()
        self.assertEqual(_safe_next(factory.get("/", {"next": "/calendar/?days=7"})), "/calendar/?days=7")
        self.assertEqual(_safe_next(factory.get("/", {"next": "https://evil.example/"})), "")


class DaySheetTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("day", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=4)
        self.r1 = Room.objects.create(room_type=room_type, number="B1")
        self.r2 = Room.objects.create(room_type=room_type, number="B2")
        self.r3 = Room.objects.create(room_type=room_type, number="B3")

    def book(self, room, start, end, **extra):
        data = dict(room=room, booking_mode="ROOM", check_in=start, check_out=end,
                    adults_count=2, total_price=Decimal("10000"),
                    status=Booking.Status.CONFIRMED, cancellation_reason="x")
        data.update(extra)
        return Booking.objects.create(**data)

    def test_meals_are_split_per_day(self):
        from hotel.views_ops import meals_on_day
        booking = self.book(self.r1, date(2026, 12, 10), date(2026, 12, 13),
                            breakfast_count=6, lunch_count=5, dinner_count=6)
        # 10-е: заезд — только ужин; 11-е и 12-е — всё; 13-е: выезд — завтрак и обед.
        self.assertEqual(meals_on_day(booking, date(2026, 12, 10)), {"breakfast": 0, "lunch": 0, "dinner": 2})
        self.assertEqual(meals_on_day(booking, date(2026, 12, 11)), {"breakfast": 2, "lunch": 2, "dinner": 2})
        self.assertEqual(meals_on_day(booking, date(2026, 12, 13)), {"breakfast": 2, "lunch": 1, "dinner": 0})
        total = {"breakfast": 0, "lunch": 0, "dinner": 0}
        for offset in range(4):
            for meal, count in meals_on_day(booking, date(2026, 12, 10 + offset)).items():
                total[meal] += count
        self.assertEqual(total, {"breakfast": 6, "lunch": 5, "dinner": 6})

    def test_day_sheet_sections(self):
        from datetime import time
        day = date(2026, 12, 12)
        arriving = self.book(self.r1, day, date(2026, 12, 14), guest_name="Заезд",
                             arrival_time=time(15, 0), has_transfer=True,
                             transfer_direction="ARRIVAL", transfer_note="Аэропорт")
        leaving = self.book(self.r2, date(2026, 12, 10), day, guest_name="Выезд",
                            status=Booking.Status.CHECKED_IN, breakfast_count=4,
                            dietary_requirements=["Без свинины"])
        staying = self.book(self.r3, date(2026, 12, 11), date(2026, 12, 13), guest_name="Живёт",
                            has_transfer=True, transfer_direction="ARRIVAL")
        self.book(self.r3, day, date(2026, 12, 13), guest_name="Отмена", status=Booking.Status.CANCELLED)

        response = self.client.get(reverse("day_sheet"), {"date": "2026-12-12"})
        self.assertEqual(response.status_code, 200)
        ctx = response.context
        self.assertEqual(ctx["arrivals"], [arriving])
        self.assertEqual(ctx["departures"], [leaving])
        self.assertEqual(ctx["staying"], [staying])
        self.assertEqual([t["booking"] for t in ctx["transfers"]], [arriving])  # трансфер «Живёт» был при заезде 11-го
        self.assertEqual(ctx["kitchen_totals"]["breakfast"], 2)
        self.assertEqual(ctx["in_house_guests"], 4)  # «Заезд» + «Живёт», «Выезд» уезжает
        self.assertContains(response, "Без свинины")
        self.assertContains(response, "Аэропорт")
        self.assertContains(response, "Заселить")
        self.assertContains(response, "Выселить")
        self.assertNotContains(response, "Отмена")

    def test_check_in_from_day_sheet_returns_back(self):
        booking = self.book(self.r1, date(2026, 12, 12), date(2026, 12, 14))
        back = "/day/?date=2026-12-12"
        response = self.client.post(
            reverse("booking_change_status", args=[booking.pk]) + "?next=" + back,
            {"status": "CHECKED_IN"},
        )
        self.assertRedirects(response, back, fetch_redirect_response=False)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CHECKED_IN)

    def test_form_saves_times_and_transfer_details(self):
        response = self.client.get(reverse("booking_create"), {"room": self.r1.pk})
        self.assertContains(response, 'name="arrival_time"')
        self.assertContains(response, 'name="transfer_direction"')


class MoneyPageTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("cash", password="pass-12345")
        self.client.force_login(self.user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=4)
        self.room = Room.objects.create(room_type=room_type, number="B1")
        self.today = timezone.localdate()

    def book(self, start, end, total="10000", **extra):
        data = dict(room=self.room, booking_mode="ROOM", check_in=start, check_out=end,
                    adults_count=2, total_price=Decimal(total),
                    status=Booking.Status.CONFIRMED, cancellation_reason="x")
        data.update(extra)
        return Booking.objects.create(**data)

    def pay(self, booking, amount, method="CASH", kind="PAYMENT"):
        return Payment.objects.create(booking=booking, amount=Decimal(amount), method=method,
                                      transaction_type=kind, created_by=self.user)

    def test_debts_are_grouped(self):
        t = self.today
        left = self.book(t - timedelta(days=5), t - timedelta(days=3), guest_name="Уехал",
                         status=Booking.Status.CHECKED_OUT)
        self.pay(left, "4000")
        staying = self.book(t - timedelta(days=1), t + timedelta(days=1), guest_name="Живёт")
        soon = self.book(t + timedelta(days=3), t + timedelta(days=5), guest_name="Скоро")
        paid = self.book(t + timedelta(days=10), t + timedelta(days=12), guest_name="Оплатил")
        self.pay(paid, "10000")
        self.book(t + timedelta(days=2), t + timedelta(days=4), guest_name="Отменил",
                  status=Booking.Status.CANCELLED)

        response = self.client.get(reverse("money"))
        groups = response.context["groups"]
        self.assertEqual(groups["left"]["items"], [left])
        self.assertEqual(groups["left"]["sum"], Decimal("6000"))
        self.assertEqual(groups["staying"]["items"], [staying])
        self.assertEqual(groups["soon"]["items"], [soon])
        self.assertEqual(groups["later"]["items"], [])
        self.assertEqual(response.context["debts_total"], Decimal("26000"))
        self.assertContains(response, "Без предоплаты")
        self.assertNotContains(response, "Отменил")

    def test_cash_desk_for_day(self):
        booking = self.book(self.today, self.today + timedelta(days=2))
        self.pay(booking, "5000", "CASH")
        self.pay(booking, "3000", "CASHLESS")
        self.pay(booking, "1000", "CASH", "REFUND")
        old = self.pay(booking, "777", "CASH")
        Payment.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=2))

        response = self.client.get(reverse("money"), {"tab": "cash"})
        ctx = response.context
        self.assertEqual(len(ctx["payments"]), 3)
        self.assertEqual(ctx["cash_total"], Decimal("7000"))
        self.assertEqual(ctx["cash_box"]["income"], Decimal("5000"))
        self.assertEqual(ctx["cash_box"]["refunds"], Decimal("1000"))
        self.assertEqual(ctx["cash_box"]["net"], Decimal("4000"))
        self.assertEqual(ctx["by_user"][0]["net"], Decimal("7000"))
        self.assertContains(response, "Должно быть в кассе")


class ExtraReportsTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("rx", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=4)
        self.room = Room.objects.create(room_type=room_type, number="B1")

    def book(self, start, end, total, **extra):
        data = dict(room=self.room, booking_mode="ROOM", check_in=start, check_out=end,
                    adults_count=2, total_price=Decimal(total), booking_source="Instagram",
                    status=Booking.Status.CONFIRMED, cancellation_reason="x")
        data.update(extra)
        return Booking.objects.create(**data)

    def test_items_metrics_weekdays_cancellations(self):
        # 2 ночи (пн-вт), 10000 = 7000 проживание + 1000 обеды + 500 ужины + 1500 трансфер
        self.book(date(2026, 12, 7), date(2026, 12, 9), "10000", lunch_amount=Decimal("1000"),
                  dinner_amount=Decimal("500"), has_transfer=True, transfer_amount=Decimal("1500"),
                  price_overridden=True, calculated_price=Decimal("8000"))
        self.book(date(2026, 12, 12), date(2026, 12, 13), "3000", booking_source="Booking")  # суббота
        self.book(date(2026, 12, 20), date(2026, 12, 22), "6000", status=Booking.Status.CANCELLED)
        response = self.client.get(reverse("reports"), {"start_date": "2026-12-01", "end_date": "2026-12-31"})
        ctx = response.context
        amounts = {c["label"]: c["amount"] for c in ctx["categories"]}
        self.assertEqual(amounts["Проживание"], Decimal("10000"))
        self.assertEqual(amounts["Трансфер"], Decimal("1500"))
        self.assertEqual(ctx["categories_total"], Decimal("13000"))
        self.assertEqual(ctx["metrics"]["nights_sold"], 3)
        self.assertEqual(ctx["metrics"]["adr"], Decimal("3333"))
        self.assertEqual(ctx["metrics"]["discounts"], Decimal("1000"))
        weekdays = {w["label"]: w for w in ctx["weekday_rows"]}
        self.assertEqual(weekdays["Понедельник"]["occupied"], 1)
        self.assertEqual(weekdays["Суббота"]["occupied"], 1)
        self.assertEqual(weekdays["Среда"]["occupied"], 0)
        self.assertEqual(ctx["cancellations"]["count"], 1)
        self.assertEqual(ctx["cancellations"]["amount"], Decimal("6000"))
        sources = {s["label"]: s["amount"] for s in ctx["booking_sources"]}
        self.assertEqual(sources["Instagram"], Decimal("10000"))
        self.assertEqual(sources["Booking"], Decimal("3000"))
        self.assertContains(response, "Средняя цена ночи")


class ExcelExportTests(TestCase):
    def test_export_has_sheets_and_rows(self):
        from io import BytesIO
        from openpyxl import load_workbook
        user = get_user_model().objects.create_user("xl", password="pass-12345")
        self.client.force_login(user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=4)
        room = Room.objects.create(room_type=room_type, number="B1")
        booking = Booking.objects.create(
            room=room, booking_mode="ROOM", check_in=date(2026, 12, 5), check_out=date(2026, 12, 7),
            adults_count=2, total_price=Decimal("7000"), guest_name="Айгуль",
            status=Booking.Status.CONFIRMED, has_transfer=True, transfer_amount=Decimal("1000"),
        )
        Payment.objects.create(booking=booking, amount=Decimal("2000"), method="CASH", created_by=user)
        response = self.client.get(reverse("export_excel"), {"start_date": "2026-12-01", "end_date": "2026-12-31"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("report_2026-12-01_2026-12-31.xlsx", response["Content-Disposition"])
        book = load_workbook(BytesIO(response.content))
        self.assertEqual(book.sheetnames, ["Сводка", "Бронирования", "Платежи"])
        rows = list(book["Бронирования"].iter_rows(values_only=True))
        self.assertEqual(rows[1][1], "Айгуль")
        self.assertEqual(rows[1][13], 6000)   # проживание
        self.assertEqual(rows[1][19], 5000)   # остаток
        self.assertEqual(book["Сводка"]["B1"].value, "01.12.2026 — 31.12.2026")

    def test_requires_login(self):
        response = self.client.get(reverse("export_excel"))
        self.assertEqual(response.status_code, 302)


class PhoneAndGuestTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("g", password="pass-12345", is_staff=True, is_superuser=True)
        self.client.force_login(self.user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=4)
        self.room = Room.objects.create(room_type=room_type, number="B1")

    def book(self, phone, name="Асель", **extra):
        data = dict(room=self.room, booking_mode="ROOM", check_in=date(2026, 12, 10),
                    check_out=date(2026, 12, 12), adults_count=2, total_price=Decimal("5000"),
                    status=Booking.Status.CONFIRMED, guest_phone=phone, guest_name=name)
        data.update(extra)
        return Booking.objects.create(**data)

    def test_normalize_variants(self):
        from hotel.phones import format_phone, normalize_phone
        for raw in ["+996 507 12-34-56", "996507123456", "0507 123 456", "507123456", "(0507) 12 34 56", "00996507123456"]:
            self.assertEqual(normalize_phone(raw), "+996507123456", raw)
        self.assertEqual(normalize_phone("8 701 123 45 67"), "+77011234567")
        self.assertEqual(normalize_phone("+7 701 123 45 67"), "+77011234567")
        self.assertEqual(normalize_phone(""), "")
        self.assertEqual(format_phone("+996507123456"), "+996 507 123 456")

    def test_bookings_with_different_formats_share_guest(self):
        first = self.book("0507 123 456")
        second = self.book("+996507123456", check_in=date(2027, 1, 5), check_out=date(2027, 1, 6))
        self.assertIsNotNone(first.guest)
        self.assertEqual(first.guest_id, second.guest_id)
        self.assertEqual(Guest.objects.count(), 1)
        self.assertEqual(first.guest.phone, "+996507123456")
        self.assertEqual(first.guest.name, "Асель")
        no_phone = self.book("")
        self.assertIsNone(no_phone.guest)
        self.assertIsNone(self.book("5555").guest)

    def test_lookup_by_full_and_partial_number(self):
        self.book("0507 123 456", total_price=Decimal("7000"))
        self.book("0555 000 111", name="Другой")
        for query in ["507123456", "+996 507 123 456", "3456"]:
            data = self.client.get(reverse("guest_lookup"), {"phone": query}).json()
            self.assertEqual([r["name"] for r in data["results"]], ["Асель"], query)
            self.assertEqual(data["results"][0]["visits"], 1)
            self.assertEqual(data["results"][0]["spent"], "7000")
        self.assertEqual(self.client.get(reverse("guest_lookup"), {"phone": "12"}).json()["results"], [])

    def test_guest_pages_and_update(self):
        booking = self.book("0507123456")
        guest = booking.guest
        self.assertContains(self.client.get(reverse("guest_list"), {"q": "0507 12"}), "Асель")
        response = self.client.get(reverse("guest_detail", args=[guest.pk]))
        self.assertContains(response, "+996 507 123 456")
        self.client.post(reverse("guest_update", args=[guest.pk]), {"name": "Асель Т.", "notes": "не ест баранину"})
        guest.refresh_from_db()
        self.assertEqual(guest.notes, "не ест баранину")
        data = self.client.get(reverse("guest_lookup"), {"phone": "0507123456"}).json()
        self.assertEqual(data["results"][0]["notes"], "не ест баранину")

    def test_admin_merge_keeps_link_after_resave(self):
        a = self.book("0507123456")
        b = self.book("0700999888", name="Асель", check_in=date(2027, 2, 1), check_out=date(2027, 2, 2))
        self.client.post(reverse("admin:hotel_guest_changelist"), {
            "action": "merge_guests", "_selected_action": [a.guest_id, b.guest_id],
        })
        self.assertEqual(Guest.objects.count(), 1)
        b.refresh_from_db()
        b.adults_count = 3
        b.save()
        b.refresh_from_db()
        self.assertEqual(b.guest_id, Guest.objects.get().pk)
        self.assertEqual(Guest.objects.count(), 1)

    def test_data_migration_function(self):
        import importlib
        from django.apps import apps as global_apps
        module = importlib.import_module("hotel.migrations.0028_link_existing_guests")
        booking = self.book("0507123456")
        Booking.objects.filter(pk=booking.pk).update(guest=None)
        Guest.objects.all().delete()
        module.link(global_apps, None)
        booking.refresh_from_db()
        self.assertEqual(booking.guest.phone, "+996507123456")


class WhatsAppMessageTests(TestCase):
    def setUp(self):
        from hotel.models import HotelSettings
        self.user = get_user_model().objects.create_user("wa", password="pass-12345", is_staff=True, is_superuser=True)
        self.client.force_login(self.user)
        room_type = RoomType.objects.create(name="Barnhouse", capacity=4)
        self.room = Room.objects.create(room_type=room_type, number="Burnhouse 2")
        self.settings = HotelSettings.load()
        self.settings.hotel_name = "Ала-Тоо Глэмпинг"
        self.settings.payment_phone = "MBank +996 700 111 222"
        self.settings.map_2gis = "https://2gis.kg/x"
        self.settings.map_google = ""
        self.settings.instagram = "https://instagram.com/alatoo"
        self.settings.save()
        self.booking = Booking.objects.create(
            room=self.room, booking_mode="ROOM", check_in=date(2026, 12, 10), check_out=date(2026, 12, 13),
            adults_count=2, children_count=1, children_ages=[6], total_price=Decimal("22500"),
            status=Booking.Status.CONFIRMED, guest_name="Асель", guest_phone="0507 123 456",
        )
        Payment.objects.create(booking=self.booking, amount=Decimal("10000"), method="CASH", created_by=self.user)

    def test_render_drops_empty_lines_and_headers(self):
        from hotel.messaging import render_text
        body = "Hi, {guest_name}!\nPay:\n{a}\n{b}\n\nMap: {m}\nEnd"
        self.assertEqual(render_text(body, {"guest_name": "", "a": "", "b": "", "m": "x"}), "Hi!\n\nMap: x\nEnd")
        self.assertEqual(render_text(body, {"guest_name": "A", "a": "1", "b": "", "m": ""}), "Hi, A!\nPay:\n1\n\nEnd")

    def test_default_templates_in_three_languages(self):
        from hotel.messaging import booking_messages
        data = booking_messages(self.booking)
        self.assertEqual(set(data), {"CONFIRMATION", "PAYMENT", "REMINDER"})
        ru = data["CONFIRMATION"]["texts"]["ru"]
        self.assertIn("Здравствуйте, Асель!", ru)
        self.assertIn("10.12.2026 – 13.12.2026, 3 ночи", ru)
        self.assertIn("2 взрослых, 1 ребёнок (6 лет)", ru)
        self.assertIn("Стоимость: 22 500 сом", ru)
        self.assertIn("Предоплата получена: 10 000 сом", ru)
        self.assertIn("Остаток к оплате: 12 500 сом", ru)
        self.assertIn("MBank +996 700 111 222", ru)
        self.assertIn("2ГИС: https://2gis.kg/x", ru)
        self.assertNotIn("Google Maps", ru)            # пустая ссылка — строки нет
        self.assertIn("Instagram: https://instagram.com/alatoo", ru)
        self.assertNotIn("{", ru)
        self.assertIn("конные прогулки", ru)
        self.assertIn("Тишина после 23:00", ru)
        self.assertIn("Саламатсызбы, Асель!", data["CONFIRMATION"]["texts"]["ky"])
        self.assertIn("3 түн", data["CONFIRMATION"]["texts"]["ky"])
        self.assertIn("2 adults, 1 child (age 6)", data["CONFIRMATION"]["texts"]["en"])

    def test_detail_page_has_panel_and_number(self):
        response = self.client.get(reverse("booking_detail", args=[self.booking.pk]))
        self.assertContains(response, "Открыть в WhatsApp")
        self.assertEqual(response.context["wa_number"], "996507123456")

    def test_qr_upload_and_public_link(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from hotel.messaging import booking_messages
        png = b"\\x89PNG\\r\\n\\x1a\\nfake"
        url = reverse("admin:hotel_hotelsettings_change", args=[self.settings.pk])
        form = self.client.get(url).context["adminform"].form
        data = {k: (v if v is not None else "") for k, v in form.initial.items() if k not in ("qr_upload", "qr_remove")}
        data["qr_upload"] = SimpleUploadedFile("qr.png", png, content_type="image/png")
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.settings.refresh_from_db()
        self.assertTrue(self.settings.qr_token)
        public = self.client.__class__()  # без входа
        image = public.get(reverse("payment_qr", args=[self.settings.qr_token]))
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.content, png)
        self.assertEqual(public.get(reverse("payment_qr", args=["wrong"])).status_code, 404)
        text = booking_messages(self.booking)["PAYMENT"]["texts"]["ru"]
        self.assertNotIn("/pay/qr/", text)  # QR отправляется картинкой, не ссылкой
        page = self.client.get(reverse("booking_detail", args=[self.booking.pk]))
        self.assertContains(page, "Скопировать QR-код")
        self.assertContains(page, "api.whatsapp.com/send?phone=")
