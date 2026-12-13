from django.db import migrations


def create(apps, schema_editor):
    from hotel.message_defaults import default_templates

    MessageTemplate = apps.get_model("hotel", "MessageTemplate")
    HotelSettings = apps.get_model("hotel", "HotelSettings")
    for (kind, language), body in default_templates().items():
        MessageTemplate.objects.get_or_create(kind=kind, language=language, defaults={"body": body})
    if not HotelSettings.objects.exists():
        HotelSettings.objects.create(
            rules_ru="• Тишина после 23:00\n• Курение только в специальных местах\n• Костёр — только в мангальной зоне",
            rules_ky="• Саат 23:00дөн кийин тынчтык\n• Тамеки атайын жерлерде гана чегилет\n• От мангал аймагында гана жагылат",
            rules_en="• Quiet hours after 23:00\n• Smoking only in designated areas\n• Fires only in the barbecue area",
        )


class Migration(migrations.Migration):
    dependencies = [("hotel", "0029_messaging")]
    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
