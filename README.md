# SOVET

Мультитенантная платформа школьного самоуправления. Foundation v0.1 — только технический фундамент, без авторизации и данных школ.

## Локальный запуск

Требуется Docker Compose. Создайте локальный .env (не коммитьте его):

```sh
password=$(openssl rand -hex 24)
printf 'POSTGRES_PASSWORD=%s\nSECRET_KEY=%s\nDATABASE_URL=postgresql+psycopg://sovet:%s@db:5432/sovet\n' "$password" "$(openssl rand -hex 32)" "$password" > .env
docker compose up --build -d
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
