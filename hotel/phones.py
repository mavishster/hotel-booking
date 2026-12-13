"""Приведение телефонов к одному виду: +996XXXXXXXXX."""
import re

KG_CODE = "996"


def normalize_phone(raw):
    """Возвращает номер в виде +<цифры> или "" если цифр нет.

    +996 507 12-34-56, 996507123456, 0507123456, 507123456 → +996507123456
    8 701 123 45 67 (Казахстан/Россия без +) → +77011234567
    """
    if not raw:
        return ""
    text = str(raw).strip()
    digits = re.sub(r"\D", "", text)
    if not digits:
        return ""
    if text.startswith("+"):
        return "+" + digits
    if digits.startswith("00"):
        return "+" + digits[2:]
    if len(digits) == 12 and digits.startswith(KG_CODE):
        return "+" + digits
    if len(digits) == 10 and digits.startswith("0"):
        return "+" + KG_CODE + digits[1:]
    if len(digits) == 9:
        return "+" + KG_CODE + digits
    if len(digits) == 11 and digits[0] in "78":
        return "+7" + digits[1:]
    return "+" + digits


def phone_looks_valid(normalized):
    digits = normalized.lstrip("+")
    if normalized.startswith("+" + KG_CODE):
        return len(digits) == 12
    return 10 <= len(digits) <= 15


def format_phone(normalized):
    """+996507123456 → +996 507 123 456 (для показа)."""
    if normalized.startswith("+" + KG_CODE) and len(normalized) == 13:
        n = normalized
        return f"{n[:4]} {n[4:7]} {n[7:10]} {n[10:]}"
    return normalized


def phone_digits(value):
    return re.sub(r"\D", "", value or "")
