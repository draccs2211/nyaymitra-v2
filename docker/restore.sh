#!/bin/sh
# Restore one backup made by backup.sh. Stop the api and scheduler first (docs/DEPLOY.md):
#   docker compose stop api scheduler
#   docker compose run --rm backup restore.sh 20261206T020000Z     (or: restore.sh latest)
#   docker compose start api scheduler
# Replaces the whole database and all uploaded case files with the backup's copy.
set -eu
set -o pipefail

: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is required}"
DIR=${BACKUP_DIR:-/backups}
UPLOADS=${UPLOADS_DIR:-/uploads}
APP_UID=${APP_UID:-10001}          # the api image's user (owns the case files)

stamp=${1:?usage: restore.sh <stamp>|latest}
if [ "$stamp" = "latest" ]; then
  stamp=$(ls "$DIR"/db-*.dump.enc 2>/dev/null | sed 's|.*/db-||; s|\.dump\.enc$||' | sort | tail -n 1)
  [ -n "$stamp" ] || { echo "no backups in $DIR"; exit 1; }
fi
db="$DIR/db-$stamp.dump.enc"
up="$DIR/uploads-$stamp.tar.gz.enc"
[ -f "$db" ] && [ -f "$up" ] || { echo "backup $stamp not found in $DIR"; exit 1; }

dec() { openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE -in "$1"; }

# Check both files before changing anything (wrong passphrase or a damaged file stops here).
dec "$db" | pg_restore --list >/dev/null
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
dec "$up" | tar -C "$tmp" -xzf -

echo "Restoring database from $stamp ..."
# One transaction: empty the schema (also drops tables made after this backup, e.g. by a newer
# migration) and load the dump; any error rolls everything back to the current database.
{
  echo "SET client_min_messages = warning; DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
  dec "$db" | pg_restore --no-owner --no-privileges --file -
} | psql --quiet --no-psqlrc -v ON_ERROR_STOP=1 --single-transaction --dbname "$PGDATABASE" >/dev/null

echo "Restoring case files from $stamp ..."
mkdir -p "$UPLOADS"
find "$UPLOADS" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
cp -a "$tmp"/. "$UPLOADS"/
chown -R "$APP_UID:$APP_UID" "$UPLOADS"
echo "Restore of $stamp done. Start the api: docker compose start api scheduler"
