# SOVET 1.0.0-rc.1 — candidate for controlled testing

[Русская версия](RELEASE.ru.md)

Not approved for real student data yet. Public release requires email verification or an administrator-provisioned identity flow, password recovery, a privacy and retention policy, administrative audit logging, independent security review, verified backup/restore and browser acceptance testing.

## Deployment on a separate test server

Use a distinct Compose project and a private .env. Set a random SECRET_KEY (at least 32 characters), PostgreSQL password, matching DATABASE_URL, and TRUSTED_HOSTS to the real DNS hostname. Do not copy real user data into the test environment. Set up exactly one trusted TLS reverse proxy on the host. It must replace X-Forwarded-For and X-Forwarded-Proto, preserve Host, and forward to 127.0.0.1:8000. Never expose Gunicorn directly. Allow 15 MiB request bodies at the proxy. Enable HTTPS before accessing the app.

```sh
docker compose -p sovet-staging -f compose.production.yaml up -d db
docker compose -p sovet-staging -f compose.production.yaml build app
docker compose -p sovet-staging -f compose.production.yaml run --rm app flask --app app:create_app db upgrade
docker compose -p sovet-staging -f compose.production.yaml up -d app
docker compose -p sovet-staging -f compose.production.yaml ps
```

Check /health and /ready through HTTPS. /ready rejects an outdated schema in production.

## Before updating
Back up the existing database to a protected location, e.g. for local compose:
```sh
umask 077
docker compose exec -T db pg_dump -U sovet -Fc sovet > sovet-backup.dump
```
Verify restoration into a separate test database. Never commit dumps or delete volumes. On failed migration stop deployment, inspect logs, restore only after testing recovery.

## Release gate
- CI: SQLite and PostgreSQL, container build, dependency audit.
- Verify login, logout, session revocation and password changes on two browsers.
- Verify multi-tenant access, invitation expiration, approvals and assignment notifications.
- Check keyboard navigation, mobile layout, dark theme and reduced motion.
- Verify TLS, forwarded header handling, rate limits, backup and recovery.
- Record approval before merging dev to main or tagging stable.
