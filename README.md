# SOVET

Мультитенантная платформа школьного самоуправления. Foundation v0.2 — технический фундамент и начальная схема БД. Авторизация и серверная изоляция организаций ещё не реализованы.

## Локальный запуск

Требуется Docker Compose. Создайте локальный .env (не коммитьте его):

```sh
password=$(openssl rand -hex 24)
printf 'POSTGRES_PASSWORD=%s\nSECRET_KEY=%s\nDATABASE_URL=postgresql+psycopg://sovet:%s@db:5432/sovet\n' "$password" "$(openssl rand -hex 32)" "$password" > .env
docker compose up --build -d
docker compose exec app flask --app app:create_app db upgrade
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

## Тесты

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Рабочая ветка: dev. Стабильная ветка: main. Не публикуйте секреты или данные учащихся.

## Миграции

После обновления кода: `docker compose up --build -d`, затем `docker compose exec app flask --app app:create_app db upgrade`. Не пересоздавайте .env и не удаляйте том PostgreSQL. Роли owner/admin/member — технические роли доступа, школьные должности добавим отдельно. Коды приглашений и пароли должны обрабатываться безопасными сервисами до запуска регистрации; модели сами не реализуют эту логику.
