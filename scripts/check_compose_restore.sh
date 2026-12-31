#!/usr/bin/env bash
# Two disposable Compose projects with synthetic records, no published ports.
set -euo pipefail
cd "$(dirname "$0")/../infrastructure"
prefix="thcheck-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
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
source_db exec -T db psql -v ON_ERROR_STOP=1 -U truehour -c \
  "INSERT INTO flights(date,total_time) VALUES ('2026-01-01',1.15),('2026-01-02',2.25)"
verify() {
  test "$("$1" exec -T db psql -U truehour -Atc 'SELECT count(*),sum(total_time) FROM flights')" = '2|3.40'
}
verify source_db
restore_db run --rm --no-deps -e TRUEHOUR_INIT=new db
restore_db up -d --wait --wait-timeout 60 db
source_db exec -T db pg_dump -U truehour -Fc truehour |
  restore_db exec -T db pg_restore -U truehour --no-owner --exit-on-error -d truehour
verify restore_db
source_db stop db
restore_db stop db
source_db start --wait db
verify source_db
