"""Тексты сообщений гостям по шаблонам (WhatsApp)."""
import re
import secrets
from decimal import Decimal
from urllib.parse import quote

from django.urls import reverse

from .models import HotelSettings, MessageTemplate
from .phones import normalize_phone, phone_looks_valid

FIELD = re.compile(r"\{(\w+)\}")
LANGUAGES = ("ru", "ky", "en")


def _plural_ru(n, one, few, many):
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _nights(n, lang):
    if lang == "ru":
        return f"{n} {_plural_ru(n, 'ночь', 'ночи', 'ночей')}"
    if lang == "ky":
        return f"{n} түн"
    return f"{n} night" if n == 1 else f"{n} nights"


def _guests(booking, lang):
    adults, children = booking.adults_count or 0, booking.children_count or 0
    ages = ", ".join(str(age) for age in booking.children_ages or [])
    if lang == "ru":
        text = f"{adults} {_plural_ru(adults, 'взрослый', 'взрослых', 'взрослых')}"
        if children:
            text += f", {children} {_plural_ru(children, 'ребёнок', 'ребёнка', 'детей')}"
            if ages:
                text += f" ({ages} {_plural_ru(booking.children_ages[-1], 'год', 'года', 'лет')})"
    elif lang == "ky":
        text = f"{adults} чоң киши"
        if children:
            text += f", {children} бала" + (f" ({ages} жаш)" if ages else "")
    else:
        text = f"{adults} adult" + ("" if adults == 1 else "s")
        if children:
            text += f", {children} " + ("child" if children == 1 else "children")
            if ages:
                text += f" (age {ages})"
    return text


def _money(value):
    if not value or value <= 0:
        return ""
    return f"{Decimal(value).quantize(Decimal('1')):,}".replace(",", " ")


def qr_url(settings_obj, request):
    if not settings_obj.qr_image:
        return ""
    if not settings_obj.qr_token:
        settings_obj.qr_token = secrets.token_urlsafe(12)
        settings_obj.save(update_fields=["qr_token"])
    path = reverse("payment_qr", args=[settings_obj.qr_token])
    return request.build_absolute_uri(path) if request else path


def build_context(booking, lang, settings_obj, request=None):
    money = booking.payment_summary()
    return {
        "guest_name": booking.guest_name or "",
        "hotel_name": settings_obj.hotel_name,
        "hotel_phone": settings_obj.hotel_phone,
        "room": booking.room.number,
        "check_in": booking.check_in.strftime("%d.%m.%Y"),
        "check_out": booking.check_out.strftime("%d.%m.%Y"),
        "nights": _nights((booking.check_out - booking.check_in).days, lang),
        "guests": _guests(booking, lang),
        "rate": booking.rate_plan.name if booking.rate_plan_id else "",
        "total": _money(money["total"]),
        "paid": _money(money["paid"]),
        "balance": _money(money["balance"]),
        "checkin_time": settings_obj.checkin_time,
        "checkout_time": settings_obj.checkout_time,
        "payment_phone": settings_obj.payment_phone,
        "payment_recipient": settings_obj.payment_recipient,
        "payment_link": settings_obj.payment_link,
        "qr_link": qr_url(settings_obj, request),
        "map_2gis": settings_obj.map_2gis,
        "map_google": settings_obj.map_google,
        "instagram": settings_obj.instagram,
        "rules": getattr(settings_obj, f"rules_{lang}", "").strip(),
    }


def render_text(body, context):
    """Подставляет поля. Строки с пустыми полями убираются,
    как и заголовки «…:», под которыми ничего не осталось."""
    if not context.get("guest_name"):
        body = re.sub(r",?[ \t]*\{guest_name\}", "", body)
    kept = []
    for line in body.replace("\r\n", "\n").split("\n"):
        names = FIELD.findall(line)
        if any(not context.get(name) for name in names):
            continue
        kept.append(FIELD.sub(lambda m: str(context.get(m.group(1), m.group(0))), line))

    result = []
    for index, line in enumerate(kept):
        if line.rstrip().endswith(":"):
            following = kept[index + 1] if index + 1 < len(kept) else ""
            if not following.strip():
                continue
        result.append(line)
    text = "\n".join(result)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def booking_messages(booking, request=None):
    """{kind: {"label": ..., "texts": {lang: text}}} для страницы брони."""
    settings_obj = HotelSettings.load()
    templates = {
        (t.kind, t.language): t.body
        for t in MessageTemplate.objects.filter(is_active=True)
    }
    contexts = {lang: build_context(booking, lang, settings_obj, request) for lang in LANGUAGES}
    result = {}
    for kind, label in MessageTemplate.Kind.choices:
        texts = {
            lang: render_text(templates[(kind, lang)], contexts[lang])
            for lang in LANGUAGES if (kind, lang) in templates
        }
        if texts:
            result[kind] = {"label": str(label), "texts": texts}
    return result


def whatsapp_number(booking):
    phone = normalize_phone(booking.guest_phone)
    return phone.lstrip("+") if phone and phone_looks_valid(phone) else ""


def whatsapp_link(number, text):
    # api.whatsapp.com, а не wa.me: через wa.me эмодзи в WhatsApp Desktop превращаются в «?»
    return f"https://api.whatsapp.com/send?phone={number}&text={quote(text)}"
