from django.db import migrations


def link(apps, schema_editor):
    from hotel.phones import normalize_phone, phone_looks_valid

    Booking = apps.get_model("hotel", "Booking")
    Guest = apps.get_model("hotel", "Guest")
    for booking in Booking.objects.order_by("created_at", "pk"):
        phone = normalize_phone(booking.guest_phone)
        if not phone or not phone_looks_valid(phone):
            continue
        guest, _ = Guest.objects.get_or_create(phone=phone)
        if booking.guest_name:  # имя берём из самой свежей брони
            guest.name = booking.guest_name
            guest.save(update_fields=["name"])
        Booking.objects.filter(pk=booking.pk).update(guest=guest)


class Migration(migrations.Migration):
    dependencies = [("hotel", "0027_guests")]
    operations = [migrations.RunPython(link, migrations.RunPython.noop)]
