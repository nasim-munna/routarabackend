#!/usr/bin/env bash
# Puts the uploaded release live for one client, or for every client. Run as root.
#   update-client.sh acme
#   update-client.sh all
# The release is the code uploaded to /var/www/routara-release (see README.md).
# Each client's .env, photos and installed packages are kept.
set -euo pipefail

RELEASE=/var/www/routara-release
CONF_DIR=/etc/routara/clients
HERE="$(cd "$(dirname "$0")" && pwd)"

die() { echo "ERROR: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "Run this as root."
[ "${1:-}" ] || die "Usage: update-client.sh <client> | all"
[ -d "$RELEASE/backend" ] && [ -d "$RELEASE/web" ] || die "Upload the release to $RELEASE first."

update_one() {
    local slug="$1"
    local app="/var/www/routara-$slug"
    local owner="routara-$slug"
    [ -f "$CONF_DIR/$slug.conf" ] || die "No client called $slug."

    echo "==> $slug: code"
    rsync -a --delete --exclude .env --exclude .venv --exclude media --exclude staticfiles "$RELEASE/backend/" "$app/backend/"
    rsync -a --delete --exclude .env.production --exclude node_modules --exclude .next "$RELEASE/web/" "$app/web/"
    install -d "$app/backend/media" "$app/backend/staticfiles"
    chown -R "$owner:$owner" "$app"

    as_app() { sudo -u "$owner" env HOME="$app" DJANGO_SETTINGS_MODULE=config.settings.prod "$@"; }

    echo "==> $slug: backend"
    [ -x "$app/backend/.venv/bin/python" ] || as_app python3 -m venv "$app/backend/.venv"
    as_app "$app/backend/.venv/bin/pip" install --quiet --upgrade pip
    as_app "$app/backend/.venv/bin/pip" install --quiet -r "$app/backend/requirements.txt"
    (cd "$app/backend" && as_app .venv/bin/python manage.py migrate --noinput && as_app .venv/bin/python manage.py collectstatic --noinput >/dev/null)

    echo "==> $slug: panel"
    (cd "$app/web" && as_app npm ci --no-audit --no-fund --loglevel=error && as_app npm run build >/dev/null)

    echo "==> $slug: restart"
    install -m 644 "$HERE"/systemd/routara-*@.service /etc/systemd/system/
    systemctl daemon-reload
    local units=()
    for part in api ws worker beat panel; do units+=("routara-$part@$slug"); done
    systemctl enable --quiet "${units[@]}"
    systemctl restart "${units[@]}"
    sleep 4
    systemctl is-active "${units[@]}" >/dev/null || { systemctl --no-pager status "${units[@]}" | tail -30; die "$slug did not start."; }
    echo "==> $slug: running"
}

if [ "$1" = all ]; then
    shopt -s nullglob
    for conf in "$CONF_DIR"/*.conf; do update_one "$(basename "$conf" .conf)"; done
else
    update_one "$1"
fi
