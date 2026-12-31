# Verify the PostgreSQL volume before upgrading

For all three templates, set POSTGRES_USER, POSTGRES_DB and POSTGRES_PASSWORD
to the actual database settings and set DATABASE_URL to the matching URL
with URL-encoded credentials as needed. Use the same values for restore.
Changing the environment does not change an existing PostgreSQL role or
password. Earlier registry templates used the truehour defaults even if
other settings were present in .env. Verify the actual credentials first.

Existing installations should check their data directory **before replacing
the old container**. Run the following in the original Compose project, with
its original Compose file and environment. Use the actual database role and
database name if they differ from the defaults.

```sh
docker compose exec -T db psql -U truehour -d truehour -Atc 'SHOW data_directory'
docker compose exec -T db psql -U truehour -d truehour -Atc 'SELECT count(*) FROM flights'
docker inspect --format '{{json .Mounts}}' "$(docker compose ps -q db)"
```

The new configuration uses the named volume at `/var/lib/postgresql/data`.
Earlier PostgreSQL 18 containers could store records at
`/var/lib/postgresql/18/docker` on a separate, potentially anonymous parent
volume. Normal startup refuses an empty target even if the old volume is detached. Keep a record of both volume names. Never delete volumes as
part of this upgrade.

1. Stop application writes. Keep the original database running for backup.
   Save the existing images, configuration and volume names for rollback.
2. Back up the database to private storage with enough space. Use a fresh
   file name. Check the dump and verify an isolated restore.
3. If the old directory differs, use an isolated PostgreSQL 18 instance
   with a fresh named volume mounted at the new path. Do not run TrueHour
   bootstrap SQL in the restore target. Start with an empty database owned
   by the application role. Restore before starting the application.
4. Verify flight counts, user settings and representative records. Point
   the new Compose project at the restored volume, leaving the original
   parent volume detached and preserved. Start the application and check
   health and existing records before allowing writes.
5. For rollback before accepting writes, stop the new stack and restart
   the original database and application with their original volumes.
   After writes resume, reconcile those changes before rolling back.

Run the backup in the original installation. Stop on any error. Keep the backup outside the repository.

```sh
umask 077
set -C
docker compose exec -T db pg_dump -U truehour -Fc truehour > "$HOME/truehour-before-upgrade.dump"
pg_restore --list "$HOME/truehour-before-upgrade.dump"
```

From the **new** infrastructure directory choose an unused project name.
Check that its target volume does not exist. The override substitutes empty
SQL for the application bootstrap. Keep the original project intact.

```sh
project=truehour-restore-01
restore_db() {
  docker compose -p "$project" -f docker-compose.ghcr.yml -f restore.override.yml "$@"
}
restore_db run --rm --no-deps -e TRUEHOUR_INIT=new db &&
restore_db up -d --wait db &&
restore_db exec -T db pg_restore -U truehour --no-owner --single-transaction --exit-on-error -d truehour < "$HOME/truehour-before-upgrade.dump" &&
restore_db exec -T db psql -U truehour -Atc 'SELECT count(*) FROM flights'
```

The isolated restore accepts only local socket connections. Normal startup
is blocked while verification is pending. If any step fails, keep the target
isolated and restart with a new project. Only after comparing the restored
records and settings with the original, stop the database and approve the
verified target. Keep the same project name and shell function.

```sh
restore_db stop db &&
restore_db run --rm --no-deps --entrypoint rmdir db /var/lib/postgresql/data/.restore-pending &&
docker compose -p "$project" -f docker-compose.ghcr.yml up -d
```

For rollback before
writes, stop the new project and start the original containers with
`docker compose start` from their original directory.

For a **fresh installation only**, run the following once from the
infrastructure directory. Use the same Compose file and project name for
both commands. Never use this to clear an upgrade error.

```sh
docker compose run --rm --no-deps -e TRUEHOUR_INIT=new db
docker compose up -d
```

The one-off container exits after initialization. Normal startup never
receives the initialization flag. Configure database credentials for the API and
database. The static frontend does not require the database environment.

## Interrupted initialization

New installations initialize inside a temporary directory on the same
named data volume. After PostgreSQL shuts down successfully, the setup
command renames it to `/var/lib/postgresql/data/cluster`. A surviving
`.initializing` directory blocks startup. Existing clusters directly at
`/var/lib/postgresql/data` continue to run in place. Use `SHOW data_directory`
to check the actual server path.

If setup fails, leave the entire data volume intact. Inspect the setup error and correct
its cause. For an empty new installation, initialize a fresh project under a
different name. For existing data, restore a verified backup into a separate
project as above. Validate the records before switching. Do not clear the
temporary directory to force startup.
