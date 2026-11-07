#!/usr/bin/env bash
# Nightly copy of the database and photos, keeping the last 14 days. This stays
# on the same server, so also copy /var/backups/routara somewhere else.
set -euo pipefail

DIR=/var/backups/routara
STAMP="$(date +%F)"

install -d -m 700 "$DIR"
sudo -u postgres pg_dump -Fc routara > "$DIR/routara-$STAMP.dump"
tar -czf "$DIR/media-$STAMP.tar.gz" -C /var/www/peopletrack/backend media
chmod 600 "$DIR"/*
find "$DIR" -type f -mtime +14 -delete
