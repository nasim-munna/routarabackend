#!/usr/bin/env bash
# Nightly copy of every client's database and photos, keeping the last 14 days.
# This stays on the same server, so also copy /var/backups/routara-clients
# somewhere else.
set -euo pipefail

CONF_DIR=/etc/routara/clients
ROOT=/var/backups/routara-clients
STAMP="$(date +%F)"

shopt -s nullglob
for conf in "$CONF_DIR"/*.conf; do
    slug="$(basename "$conf" .conf)"
    dir="$ROOT/$slug"
    install -d -m 700 "$dir"
    sudo -u postgres pg_dump -Fc "routara_$slug" > "$dir/db-$STAMP.dump"
    tar -czf "$dir/media-$STAMP.tar.gz" -C "/var/www/routara-$slug/backend" media
    chmod 600 "$dir"/*
    find "$dir" -type f -mtime +14 -delete
done
