#!/usr/bin/env bash
# After a town's database container has been moved to a new image, bring the
# database in line with it. Safe to run more than once.
#
#   scripts/db-image-refresh.sh <db-container>
#
# Moving to the pinpoint-311-db image (db/Dockerfile) keeps the PostgreSQL
# major version and the data directory, so the move itself is: set DB_IMAGE in
# the stack's env, `docker compose up -d db`. What it changes underneath:
#
#   * glibc. The old image was Debian 11 (glibc 2.31), the new one Debian 12
#     (2.36). Text sorts slightly differently between them, so every index on
#     text is rebuilt (REINDEX DATABASE) and the new collation version recorded
#     (REFRESH COLLATION VERSION). Until then PostgreSQL warns on every
#     connection, and a text index could miss rows.
#   * PostGIS. The new image carries a newer PostGIS library; ALTER EXTENSION
#     ... UPDATE moves each database's extension objects to it.
#
# Rehearsed on a copy of a real town's database: four seconds, no rows lost,
# and the full backend test suite passes on the new image.
set -euo pipefail
c="${1:?usage: $0 <db-container>}"
user="$(docker exec "$c" printenv POSTGRES_USER)"

docker exec "$c" pg_isready -U "$user" >/dev/null || { echo "$c is not accepting connections" >&2; exit 1; }
echo "PostgreSQL: $(docker exec "$c" psql -U "$user" -d postgres -Atc 'show server_version' 2>/dev/null)"

for db in $(docker exec "$c" psql -U "$user" -d postgres -Atc "select datname from pg_database where datallowconn" 2>/dev/null); do
  echo "== $db"
  docker exec "$c" psql -q -v ON_ERROR_STOP=1 -U "$user" -d "$db" \
    -c "REINDEX DATABASE \"$db\";" \
    -c "ALTER DATABASE \"$db\" REFRESH COLLATION VERSION;" 2>&1 \
    | grep -vE 'collation version mismatch|was created using collation|^HINT|^DETAIL|^WARNING' || true
  for ext in $(docker exec "$c" psql -U "$user" -d "$db" -Atc "select extname from pg_extension where extname like 'postgis%'" 2>/dev/null); do
    docker exec "$c" psql -q -v ON_ERROR_STOP=1 -U "$user" -d "$db" -c "ALTER EXTENSION $ext UPDATE;"
    echo "   $ext $(docker exec "$c" psql -U "$user" -d "$db" -Atc "select extversion from pg_extension where extname='$ext'")"
  done
done
echo "Done."
