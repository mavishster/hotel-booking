#!/usr/bin/env bash
# Сборка на Render: зависимости, статика, миграции, первый администратор.
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input

# Создаёт суперпользователя, если заданы DJANGO_SUPERUSER_USERNAME и
# DJANGO_SUPERUSER_PASSWORD. Если такой пользователь уже есть, шаг пропускается.
if [[ -n "${DJANGO_SUPERUSER_USERNAME:-}" && -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]]; then
  python manage.py createsuperuser --no-input --email "${DJANGO_SUPERUSER_EMAIL:-admin@example.com}" \
    || echo "Суперпользователь уже существует — пропускаю."
fi
