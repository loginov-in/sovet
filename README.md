# SOVET

Мультитенантная платформа школьного самоуправления. v0.4 — локальная авторизация и проверка членства в рабочих пространствах. Подтверждение почты, восстановление пароля, приглашения и изоляция будущих рабочих модулей ещё не реализованы. Не публиковать для реальных пользователей.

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

## Авторизация

После миграции откройте http://localhost:8000/register или /login. Используйте тестовые адреса. Cookie без Secure разрешён только в локальном Docker Compose (HTTP); при внешнем развёртывании обязателен HTTPS и Secure. Лимиты входа используют общие счётчики БД с фиксированным 15-минутным окном. Для production нужны доверенная конфигурация прокси, подтверждение почты и дополнительная защита от злоупотреблений.

## Организации

Зарегистрируйте тестовый аккаунт, затем создайте организацию через доверенную административную CLI:

```sh
docker compose exec app flask --app app:create_app create-organization --name "Тестовая школа" --slug test-school --owner-email test@example.com
```

Откройте /workspace. Организация и владелец создаются одной транзакцией. Каждый запрос к /workspace/<id> проверяет членство в БД; выбранное пространство в cookie не является разрешением доступа. Публичного создания школ пока нет. Никаких новых миграций для v0.4 не требуется.
