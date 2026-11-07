#!/usr/bin/env bash
# First-time server setup for Ubuntu 22.04 or 24.04. Safe to run again.
#   sudo bash /opt/routara/backend/deploy/setup.sh example.com you@example.com
# Expects the code in /opt/routara/backend and /opt/routara/web, and DNS for
# api.<domain> and admin.<domain> already pointing at this server.
set -euo pipefail

DOMAIN="${1:?Usage: setup.sh <domain> <email for HTTPS notices>}"
EMAIL="${2:?Usage: setup.sh <domain> <email for HTTPS notices>}"
APP=/opt/routara
BACKEND="$APP/backend"
WEB="$APP/web"

[ "$(id -u)" = 0 ] || { echo "Run this with sudo."; exit 1; }
[ -f "$BACKEND/manage.py" ] || { echo "Backend code not found in $BACKEND."; exit 1; }
[ -f "$WEB/package.json" ] || { echo "Panel code not found in $WEB."; exit 1; }

echo "==> Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3-venv python3-dev build-essential libpq-dev binutils gdal-bin libgdal-dev libproj-dev \
  postgresql postgis postgresql-contrib redis-server nginx certbot python3-certbot-nginx ufw curl git openssl
PG_VERSION="$(ls /usr/lib/postgresql | sort -n | tail -1)"
apt-get install -y "postgresql-$PG_VERSION-postgis-3"

if ! command -v node >/dev/null || [ "$(node -v | cut -c2- | cut -d. -f1)" -lt 22 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  apt-get install -y nodejs
fi

echo "==> Memory"
if [ "$(free -m | awk '/^Mem:/{print $2}')" -lt 3500 ] && ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "==> User and firewall"
id routara >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin routara
ufw allow OpenSSH
ufw allow 'Nginx Full'
ufw --force enable

echo "==> Secrets"
if [ ! -f "$BACKEND/.env" ]; then
  DB_PASSWORD="$(openssl rand -hex 24)"
  cat > "$BACKEND/.env" <<EOF
DJANGO_SETTINGS_MODULE=config.settings.prod
DJANGO_SECRET_KEY=$(openssl rand -hex 48)
JWT_ACCESS_SECRET=$(openssl rand -hex 48)
DJANGO_ALLOWED_HOSTS=api.$DOMAIN
CSRF_TRUSTED_ORIGINS=https://api.$DOMAIN
DB_NAME=routara
DB_USERNAME=routara
DB_PASSWORD=$DB_PASSWORD
DB_HOST=127.0.0.1
DB_PORT=5432
REDIS_URL=redis://127.0.0.1:6379
BUSINESS_TIME_ZONE=Asia/Dhaka
EOF
  chmod 600 "$BACKEND/.env"
fi
set -a; . "$BACKEND/.env"; set +a

echo "==> Database"
sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='routara'" | grep -q 1 \
  || sudo -u postgres psql -c "CREATE ROLE routara LOGIN PASSWORD '$DB_PASSWORD'"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='routara'" | grep -q 1 \
  || sudo -u postgres createdb -O routara routara
sudo -u postgres psql -d routara -c "CREATE EXTENSION IF NOT EXISTS postgis"

echo "==> Panel settings"
cat > "$WEB/.env.production" <<EOF
API_ORIGIN=https://api.$DOMAIN
NEXT_PUBLIC_WS_ORIGIN=wss://api.$DOMAIN
NEXT_PUBLIC_TIME_ZONE=Asia/Dhaka
EOF

echo "==> Web server and HTTPS"
sed "s/__DOMAIN__/$DOMAIN/g" "$BACKEND/deploy/nginx/routara.conf" > /etc/nginx/sites-available/routara.conf
ln -sf /etc/nginx/sites-available/routara.conf /etc/nginx/sites-enabled/routara.conf
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx
certbot --nginx --non-interactive --agree-tos --redirect -m "$EMAIL" -d "api.$DOMAIN" -d "admin.$DOMAIN"

echo "==> Services"
cp "$BACKEND"/deploy/systemd/routara-*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable routara-api routara-ws routara-worker routara-beat routara-panel redis-server

echo "==> Backups"
install -d -m 700 /var/backups/routara
echo "30 21 * * * root $BACKEND/deploy/backup.sh >> /var/log/routara-backup.log 2>&1" > /etc/cron.d/routara-backup

bash "$BACKEND/deploy/update.sh" --no-pull

sudo -u routara "$BACKEND/.venv/bin/python" "$BACKEND/manage.py" seed_divisions_districts

echo
echo "Done. Next, create your first login:"
echo "  sudo -u routara $BACKEND/.venv/bin/python $BACKEND/manage.py createsuperuser"
echo "Then open https://admin.$DOMAIN"
