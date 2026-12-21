#!/bin/bash
# On-demand MariaDB dump with local rotation.
#
# Usage:
#   scripts/backup-db.sh [keep_count]        (or: make backup [keep=14])
#
# Dumps the stack database through docker exec (credentials never leave the
# container) into ./backups/ as a gzipped SQL file, then prunes old dumps,
# keeping the most recent `keep_count` files (default 14).
#
# Nightly backups are NOT this script's job: the host-level
# docker-controller-bot already dumps every stack database daily and rclone
# syncs it offsite (see /home/pinano/scripts/gdrive-sync.sh). This script is
# for point-in-time snapshots before risky operations (rebuilds, upgrades).

set -eu

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [ ! -f "$ROOT_DIR/.env" ]; then
    echo "ERROR: .env not found at $ROOT_DIR/.env"
    exit 1
fi

get_env() {
    grep -E "^$1=" "$ROOT_DIR/.env" | head -n1 | cut -d= -f2- | tr -d "\"'"
}

PROJECT_NAME="$(get_env PROJECT_NAME)"
KEEP="${1:-14}"
BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
CONTAINER="${PROJECT_NAME:-ib1}-db"

if ! docker inspect "$CONTAINER" >/dev/null 2>&1; then
    echo "ERROR: container $CONTAINER not found (is the stack running?)"
    exit 1
fi

mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="$BACKUP_DIR/${PROJECT_NAME:-db}_$STAMP.sql.gz"

docker exec "$CONTAINER" sh -c \
    'mariadb-dump -u root -p"$MARIADB_ROOT_PASSWORD" --single-transaction --quick "$MARIADB_DATABASE"' \
    | gzip > "$FILE"

# A zero-byte dump means the pipe failed somewhere; refuse to keep it.
if [ ! -s "$FILE" ]; then
    rm -f "$FILE"
    echo "ERROR: dump was empty, removed ($FILE)"
    exit 1
fi

# Rotate: keep the newest $KEEP dumps.
ls -1t "$BACKUP_DIR/${PROJECT_NAME:-db}_"*.sql.gz 2>/dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
    rm -f "$old"
done

echo "OK: $FILE ($(du -h "$FILE" | cut -f1)) — kept the $KEEP most recent dumps"
