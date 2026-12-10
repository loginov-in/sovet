#!/bin/sh
# Run on host, with Coolify's actual Compose project and file.
# Usage: SOVET_COMPOSE_PROJECT=... SOVET_COMPOSE_FILE=... SOVET_BACKUP_DIR=/protected/path sh deploy/backup.sh
set -eu
umask 077
: "${SOVET_COMPOSE_PROJECT:?Set actual Compose project}"
: "${SOVET_COMPOSE_FILE:?Set actual deployed Compose file}"
: "${SOVET_BACKUP_DIR:?Set protected backup directory}"
mkdir -p "$SOVET_BACKUP_DIR"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
tmp=$(mktemp "$SOVET_BACKUP_DIR/.sovet-$stamp.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
docker compose -p "$SOVET_COMPOSE_PROJECT" -f "$SOVET_COMPOSE_FILE" exec -T db pg_dump -U sovet -d sovet -Fc > "$tmp"
test -s "$tmp"
docker compose -p "$SOVET_COMPOSE_PROJECT" -f "$SOVET_COMPOSE_FILE" exec -T db pg_restore --list < "$tmp" >/dev/null
mv "$tmp" "$SOVET_BACKUP_DIR/sovet-$stamp.dump"
printf 'Backup saved: %s\n' "$SOVET_BACKUP_DIR/sovet-$stamp.dump"
