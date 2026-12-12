# Резервные копии базы

Каждую ночь GitHub Actions делает копию базы Neon, шифрует её паролем
и хранит 30 дней: вкладка **Actions → Backup → (запуск) → Artifacts**.

## Настройка (один раз)

1. GitHub → репозиторий → **Settings → Secrets and variables → Actions → New repository secret**.
2. Добавьте два секрета:
   - `BACKUP_DATABASE_URL` — строка подключения к Neon (та же, что `DATABASE_URL` в Render).
   - `BACKUP_PASSPHRASE` — длинный пароль для шифрования. **Сохраните его в менеджере паролей**:
     без него копию не расшифровать.
3. **Actions → Backup → Run workflow** — первый запуск вручную, чтобы проверить.
   Если шаг «Dump» упал с ошибкой про версию сервера, поменяйте `PG_IMAGE`
   в `.github/workflows/backup.yml` на версию Postgres из Neon (например `postgres:19`).

Репозиторий публичный: файл копии без пароля бесполезен — он зашифрован (AES-256).

## Восстановление

```
gpg --decrypt hotel-2026-12-12.dump.gpg > hotel.dump
pg_restore --clean --if-exists --no-owner --dbname "СТРОКА_ПОДКЛЮЧЕНИЯ" hotel.dump
```

Лучше восстанавливать в **новую** базу (новый проект или ветку в Neon), проверить данные,
и только потом переключить на неё `DATABASE_URL` в Render.
