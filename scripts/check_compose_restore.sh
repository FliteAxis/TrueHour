#!/usr/bin/env bash
# Two disposable Compose projects with synthetic records, no published ports.
set -euo pipefail
cd "$(dirname "$0")/../infrastructure"
prefix="thcheck-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
export POSTGRES_USER=fixture POSTGRES_DB=test
POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
export POSTGRES_PASSWORD
export DATABASE_URL="postgresql://fixture:$POSTGRES_PASSWORD@db:5432/test"
source_db() {
  docker compose --env-file /dev/null -p "$prefix-source" -f docker-compose.ghcr.yml "$@"
}
restore_db() {
  docker compose --env-file /dev/null -p "$prefix-restore" -f docker-compose.ghcr.yml -f restore.override.yml "$@"
}
cleanup() {
  restore_db down -v
  source_db down -v
}
trap cleanup EXIT
source_db run --rm --no-deps -e TRUEHOUR_INIT=new db
source_db up -d --wait --wait-timeout 60 db
source_db exec -T db psql -v ON_ERROR_STOP=1 -U fixture -d test -c \
  "INSERT INTO flights(date,total_time) VALUES ('2026-01-01',1.15),('2026-01-02',2.25)"
verify() {
  test "$("$1" exec -T db psql -U fixture -d test -Atc 'SELECT count(*),sum(total_time) FROM flights')" = '2|3.40'
}
verify source_db
restore_db run --rm --no-deps -e TRUEHOUR_INIT=new db
restore_db up -d --wait --wait-timeout 60 db
normal_db() {
  docker compose --env-file /dev/null -p "$prefix-restore" -f docker-compose.ghcr.yml "$@"
}
if restore_db exec -T db pg_isready -h 127.0.0.1; then exit 1; fi
if output=$(normal_db run --rm --no-deps db 2>&1); then exit 1; fi
grep -F 'Unverified restore' <<< "$output"
source_db exec -T db pg_dump -U fixture -Fc test |
  restore_db exec -T db pg_restore -U fixture --no-owner --single-transaction --exit-on-error -d test
verify restore_db
restore_db stop db
restore_db run --rm --no-deps --entrypoint rmdir db /var/lib/postgresql/data/.restore-pending
normal_db up -d --wait --wait-timeout 60 db
verify normal_db
source_db stop db
normal_db stop db
source_db start --wait db
verify source_db

# Inject failure after PG_VERSION exists. Recreating the container must still fail.
scratch=$(mktemp -d)
broken_db() {
  docker compose --env-file /dev/null -p "$prefix-broken" -f docker-compose.ghcr.yml -f "$scratch/broken.yml" "$@"
}
trap 'broken_db down -v; cleanup; rm -f "$scratch/broken.yml" "$scratch/error.sql"; rmdir "$scratch"' EXIT
echo 'SELECT 1/0;' > "$scratch/error.sql"
cat > "$scratch/broken.yml" <<YAML
services:
  db:
    volumes:
      - "$scratch/error.sql:/docker-entrypoint-initdb.d/init.sql:ro"
YAML
if broken_db run --rm --no-deps -e TRUEHOUR_INIT=new db; then exit 1; fi
if output=$(broken_db run --rm --no-deps db 2>&1); then exit 1; fi
grep -F 'Interrupted initialization' <<< "$output"
