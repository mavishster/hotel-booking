def client_ip(request):
    """IP посетителя для блокировки подбора пароля.

    Прокси Render дописывает настоящий IP в конец X-Forwarded-For,
    а начало заголовка посетитель может подделать. Поэтому берём
    последнее значение.
    """
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR")
