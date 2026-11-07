#!/usr/bin/env bash
# Puts the uploaded code live. Run as root on the server.
set -euo pipefail

APP=/var/www/peopletrack
BACKEND="$APP/backend"
WEB="$APP/web"

install -d "$BACKEND/media" "$BACKEND/staticfiles"
chown -R routara:routara "$APP"

as_app() { sudo -u routara env HOME="$APP" DJANGO_SETTINGS_MODULE=config.settings.prod "$@"; }

echo "==> Backend"
[ -x "$BACKEND/.venv/bin/python" ] || as_app python3 -m venv "$BACKEND/.venv"
as_app "$BACKEND/.venv/bin/pip" install --quiet --upgrade pip
as_app "$BACKEND/.venv/bin/pip" install --quiet -r "$BACKEND/requirements.txt"
cd "$BACKEND"
as_app .venv/bin/python manage.py migrate --noinput
as_app .venv/bin/python manage.py collectstatic --noinput

echo "==> Panel"
cd "$WEB"
as_app npm ci
as_app npm run build

echo "==> Restart"
systemctl restart routara-api routara-ws routara-worker routara-beat routara-panel
sleep 3
systemctl is-active routara-api routara-ws routara-worker routara-beat routara-panel
