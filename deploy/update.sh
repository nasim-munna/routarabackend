#!/usr/bin/env bash
# Puts new code live. Run with sudo. --no-pull uses the code already here.
set -euo pipefail

APP=/opt/routara
BACKEND="$APP/backend"
WEB="$APP/web"

if [ "${1:-}" != "--no-pull" ]; then
  git -C "$BACKEND" pull --ff-only
  git -C "$WEB" pull --ff-only
fi

install -d -o routara -g routara "$BACKEND/media" "$BACKEND/staticfiles"
chown -R routara:routara "$APP"

as_app() { sudo -u routara --preserve-env=HOME HOME="$APP" "$@"; }

echo "==> Backend"
[ -x "$BACKEND/.venv/bin/python" ] || as_app python3 -m venv "$BACKEND/.venv"
as_app "$BACKEND/.venv/bin/pip" install --quiet --upgrade pip
as_app "$BACKEND/.venv/bin/pip" install --quiet -r "$BACKEND/requirements.txt"
as_app "$BACKEND/.venv/bin/python" "$BACKEND/manage.py" migrate --noinput
as_app "$BACKEND/.venv/bin/python" "$BACKEND/manage.py" collectstatic --noinput

echo "==> Panel"
cd "$WEB"
as_app npm ci
as_app npm run build

echo "==> Restart"
systemctl restart routara-api routara-ws routara-worker routara-beat routara-panel
systemctl --no-pager --lines=0 status routara-api routara-ws routara-worker routara-beat routara-panel | grep -E '●|Active:'
