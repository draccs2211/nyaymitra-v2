#!/bin/sh
# Encrypted backups of the database and the uploaded case files.
#   backup.sh         one backup now
#   backup.sh loop    one backup now, then every BACKUP_INTERVAL_HOURS (default 24)
# Writes db-<stamp>.dump.enc and uploads-<stamp>.tar.gz.enc to BACKUP_DIR (default /backups),
# AES-256 with BACKUP_PASSPHRASE (openssl, PBKDF2), checks each one decrypts and reads back,
# and deletes backups older than BACKUP_KEEP_DAYS (default 14).
# The case files are already encrypted with FILE_ENCRYPTION_KEY: a restore needs that key too.
# Connection: PGHOST / PGUSER / PGPASSWORD / PGDATABASE.
set -eu
set -o pipefail

: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is required}"
DIR=${BACKUP_DIR:-/backups}
UPLOADS=${UPLOADS_DIR:-/uploads}
KEEP=${BACKUP_KEEP_DAYS:-14}
INTERVAL=${BACKUP_INTERVAL_HOURS:-24}

enc() { openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:BACKUP_PASSPHRASE -out "$1"; }
dec() { openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE -in "$1"; }

run_once() {
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  umask 077
  mkdir -p "$DIR"
  rm -f "$DIR"/*.part
  db="$DIR/db-$stamp.dump.enc"
  up="$DIR/uploads-$stamp.tar.gz.enc"

  pg_dump --format=custom --no-owner --no-privileges | enc "$db.part"
  dec "$db.part" | pg_restore --list >/dev/null          # decrypts and is a readable dump
  mv "$db.part" "$db"

  mkdir -p "$UPLOADS"
  tar -C "$UPLOADS" -czf - . | enc "$up.part"
  dec "$up.part" | tar -tzf - >/dev/null
  mv "$up.part" "$up"

  find "$DIR" -maxdepth 1 -name '*.enc' -mtime +"$KEEP" -exec rm -f {} +
  echo "backup $stamp OK: $(du -h "$db" | cut -f1) database, $(du -h "$up" | cut -f1) case files"
}

if [ "${1:-}" = "loop" ]; then
  while :; do
    # a fresh shell per run: `set -e` does not apply inside a function called with ||
    "$0" || echo "backup FAILED"
    sleep $((INTERVAL * 3600))
  done
else
  run_once
fi
