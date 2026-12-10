#!/usr/bin/env bash
# Back up the studio's data folder: a consistent copy of the database, then everything else.
# Run daily as the aurum user (cron or a systemd timer). Usage: backup.sh [backup dir] [days to keep]
set -euo pipefail
DATA="${STUDIO_DATA_DIR:-/srv/aurum/data}"
DEST="${1:-/srv/aurum/backup}"
KEEP="${2:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"
PY="${AURUM_PYTHON:-/opt/aurum/.venv/bin/python}"
mkdir -p "$DEST"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# the database is copied with SQLite's own backup, so a job writing at that moment doesn't leave it half-written
"$PY" - "$DATA/studio.db" "$WORK/studio.db" <<'PY'
import sqlite3, sys
src, dst = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
PY
# not compressed: pictures and videos already are, and gzip on gigabytes of them takes minutes for nothing
tar -C "$DATA" --exclude=./studio.db --exclude=./models -cf "$WORK/files.tar" .
tar -C "$WORK" -cf "$DEST/aurum-$STAMP.tar" studio.db files.tar
find "$DEST" -name 'aurum-*.tar' -mtime +"$KEEP" -delete
echo "backup written: $DEST/aurum-$STAMP.tar"
