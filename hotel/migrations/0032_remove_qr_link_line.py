from django.db import migrations

QR_LINES = (
    "🔳 QR-код для оплаты: {qr_link}",
    "🔳 Төлөм үчүн QR-код: {qr_link}",
    "🔳 Payment QR code: {qr_link}",
)


def remove_qr_line(apps, schema_editor):
    """Ссылка на QR в тексте выглядит подозрительно — QR теперь отправляется картинкой."""
    MessageTemplate = apps.get_model("hotel", "MessageTemplate")
    for template in MessageTemplate.objects.filter(body__contains="{qr_link}"):
        lines = [line for line in template.body.split("\n") if line.strip() not in QR_LINES]
        body = "\n".join(lines)
        if body != template.body:
            template.body = body
            template.save(update_fields=["body"])


class Migration(migrations.Migration):
    dependencies = [("hotel", "0031_settings_instagram")]
    operations = [migrations.RunPython(remove_qr_line, migrations.RunPython.noop)]
