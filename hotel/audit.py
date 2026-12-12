"""Запись действий пользователей в журнал (AuditLog)."""
from .models import AuditLog


def booking_label(booking):
    if booking is None:
        return ""
    guest = booking.guest_name or "—"
    room = getattr(booking.room, "number", "") if booking.room_id else ""
    dates = ""
    if booking.check_in and booking.check_out:
        dates = f"{booking.check_in:%d.%m.%Y}–{booking.check_out:%d.%m.%Y}"
    return f"#{booking.pk} {guest}, {room}, {dates}".strip(", ")


def payment_text(payment):
    kind = "возврат" if payment.transaction_type == payment.TransactionType.REFUND else (
        "предоплата" if payment.is_prepayment else "оплата"
    )
    text = f"{kind} {payment.amount:.2f} KGS, {payment.get_method_display()}"
    if payment.comment:
        text += f", «{payment.comment}»"
    return text


def log_action(user, action, booking=None, details="", keep_booking_link=True):
    authenticated = user is not None and getattr(user, "is_authenticated", False)
    AuditLog.objects.create(
        user=user if authenticated else None,
        username=user.get_username() if authenticated else "",
        action=action,
        booking=booking if keep_booking_link else None,
        booking_label=booking_label(booking),
        details=details,
    )
