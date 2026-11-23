#!/usr/bin/env bash
# Sets up a new client's own copy of Routara on this server. Run as root.
#   new-client.sh <client> <domain> <admin email>
#   new-client.sh acme sfa.acme.com.bd admin@acme.com.bd
#
# <client> is a short name: lowercase letters and digits, starting with a
# letter. The domain's DNS A record must already point at this server.
#
# Each client gets its own Linux user, database, folders, services, ports and
# certificate. The only shared file it changes is nginx.conf, where it adds one
# line to the stream map so the new domain reaches its own nginx site. A copy
# of nginx.conf is saved first, and the change is undone if nginx rejects it.
set -euo pipefail

SLUG="${1:-}"
DOMAIN="${2:-}"
ADMIN_EMAIL="${3:-}"

RELEASE=/var/www/routara-release
CONF_DIR=/etc/routara/clients
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="/var/www/routara-$SLUG"
OWNER="routara-$SLUG"
DB="routara_$SLUG"
NGINX_CONF=/etc/nginx/nginx.conf

die() { echo "ERROR: $*" >&2; exit 1; }
step() { echo; echo "==> $*"; }

# ── Checks, before anything is changed ────────────────────────────────────
[ "$(id -u)" = 0 ] || die "Run this as root."
[ "$SLUG" ] && [ "$DOMAIN" ] && [ "$ADMIN_EMAIL" ] || die "Usage: new-client.sh <client> <domain> <admin email>"
[[ "$SLUG" =~ ^[a-z][a-z0-9]{1,19}$ ]] || die "Client name must be 2-20 lowercase letters or digits, starting with a letter."
[[ "$DOMAIN" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] || die "That doesn't look like a domain: $DOMAIN"
[[ "$ADMIN_EMAIL" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]] || die "That doesn't look like an email: $ADMIN_EMAIL"
[ -d "$RELEASE/backend" ] && [ -d "$RELEASE/web" ] || die "Upload the release to $RELEASE first (see README.md)."
[ ! -e "$CONF_DIR/$SLUG.conf" ] || die "A client called $SLUG already exists."
[ ! -e "$APP" ] || die "$APP already exists."
! id "$OWNER" >/dev/null 2>&1 || die "The Linux user $OWNER already exists."
! grep -rqsx "DOMAIN=$DOMAIN" "$CONF_DIR" || die "$DOMAIN is already used by another client."
! grep -Eq "^[[:space:]]*$DOMAIN[[:space:]]" "$NGINX_CONF" || die "$DOMAIN is already in nginx.conf."
[ ! -e "/etc/nginx/sites-available/$DOMAIN" ] || die "An nginx site for $DOMAIN already exists."
[ ! -e "/etc/apache2/sites-available/$DOMAIN.conf" ] || die "An Apache site for $DOMAIN already exists."
! sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB'" </dev/null | grep -q 1 || die "The database $DB already exists."

resolved="$(getent ahostsv4 "$DOMAIN" | awk '{print $1; exit}')"
[ "$resolved" ] || die "$DOMAIN has no DNS A record yet. Point it at this server and try again."
hostname -I | tr ' ' '\n' | grep -qx "$resolved" || die "$DOMAIN points at $resolved, which isn't this server."

# Free ports: API, WebSocket and panel in a block of ten from 8110, and the
# internal TLS port from 8601.
port_free() { ! ss -ltnH "sport = :$1" | grep -q . && ! grep -rqs "=$1\$" "$CONF_DIR"; }
for n in $(seq 1 60); do
    base=$((8100 + n * 10)); tls=$((8600 + n))
    if port_free "$base" && port_free $((base + 1)) && port_free $((base + 2)) && port_free "$tls"; then break; fi
    base=""
done
[ "$base" ] || die "No free ports left."
API_PORT=$base; WS_PORT=$((base + 1)); PANEL_PORT=$((base + 2)); TLS_PORT=$tls

echo "Setting up $SLUG at https://$DOMAIN (ports $API_PORT, $WS_PORT, $PANEL_PORT, $TLS_PORT)."

# ── Client record ─────────────────────────────────────────────────────────
step "Client record"
install -d -m 700 "$CONF_DIR"
cat > "$CONF_DIR/$SLUG.conf" <<EOF
DOMAIN=$DOMAIN
API_PORT=$API_PORT
WS_PORT=$WS_PORT
PANEL_PORT=$PANEL_PORT
TLS_PORT=$TLS_PORT
EOF
chmod 600 "$CONF_DIR/$SLUG.conf"

# ── User and folders ──────────────────────────────────────────────────────
step "User and folders"
useradd --system --home-dir "$APP" --no-create-home --shell /usr/sbin/nologin "$OWNER"
install -d -o "$OWNER" -g "$OWNER" "$APP" "$APP/backend" "$APP/web"

# ── Database ──────────────────────────────────────────────────────────────
step "Database"
DB_PASSWORD="$(openssl rand -hex 24)"
sudo -u postgres psql -v ON_ERROR_STOP=1 -q <<SQL
CREATE ROLE "$DB" LOGIN PASSWORD '$DB_PASSWORD';
CREATE DATABASE "$DB" OWNER "$DB";
\c "$DB"
CREATE EXTENSION IF NOT EXISTS postgis;
SQL

# ── Settings ──────────────────────────────────────────────────────────────
step "Settings"
cat > "$APP/backend/.env" <<EOF
DJANGO_SETTINGS_MODULE=config.settings.prod
DJANGO_SECRET_KEY=$(openssl rand -hex 32)
JWT_ACCESS_SECRET=$(openssl rand -hex 32)
DJANGO_ALLOWED_HOSTS=$DOMAIN
CSRF_TRUSTED_ORIGINS=https://$DOMAIN
DB_NAME=$DB
DB_USERNAME=$DB
DB_PASSWORD=$DB_PASSWORD
DB_HOST=127.0.0.1
DB_PORT=5432
REDIS_URL=redis://127.0.0.1:6379
REDIS_PREFIX=$SLUG:
BUSINESS_TIME_ZONE=Asia/Dhaka
EOF
cat > "$APP/web/.env.production" <<EOF
API_ORIGIN=https://$DOMAIN
NEXT_PUBLIC_WS_ORIGIN=wss://$DOMAIN
NEXT_PUBLIC_TIME_ZONE=Asia/Dhaka
EOF
chown "$OWNER:$OWNER" "$APP/backend/.env" "$APP/web/.env.production"
chmod 600 "$APP/backend/.env" "$APP/web/.env.production"

# ── Certificate ───────────────────────────────────────────────────────────
# Port 80 belongs to Apache, so the certificate is issued through it, the same
# way as for the other sites on this server.
step "Certificate"
cat > "/etc/apache2/sites-available/$DOMAIN.conf" <<EOF
<VirtualHost *:80>
    ServerName $DOMAIN
    RewriteEngine On
    RewriteCond %{HTTPS} off
    RewriteRule ^(.*)\$ https://%{HTTP_HOST}%{REQUEST_URI} [L,R=301]
</VirtualHost>
EOF
a2ensite -q "$DOMAIN.conf"
apache2ctl configtest
systemctl reload apache2
certbot certonly --apache --non-interactive --key-type ecdsa -d "$DOMAIN"

# nginx serves the certificate, so it has to reload after each renewal.
install -d /etc/letsencrypt/renewal-hooks/deploy
if [ ! -e /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh ]; then
    printf '#!/bin/sh\nsystemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
    chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
fi

# ── Install, migrate, build, start ────────────────────────────────────────
step "Install and start"
bash "$HERE/update-client.sh" "$SLUG"

as_app() { (cd "$APP/backend" && sudo -u "$OWNER" env HOME="$APP" DJANGO_SETTINGS_MODULE=config.settings.prod "$@"); }
as_app .venv/bin/python manage.py seed_divisions_districts

ADMIN_PASSWORD="$(openssl rand -base64 12 | tr -d '/+=' | cut -c1-12)A1"
as_app env DJANGO_SUPERUSER_PASSWORD="$ADMIN_PASSWORD" .venv/bin/python manage.py createsuperuser \
    --noinput --email "$ADMIN_EMAIL" --first_name Company --last_name Admin
printf 'Panel: https://%s\nEmail: %s\nPassword: %s\n' "$DOMAIN" "$ADMIN_EMAIL" "$ADMIN_PASSWORD" > "$CONF_DIR/$SLUG.admin"
chmod 600 "$CONF_DIR/$SLUG.admin"

# ── nginx ─────────────────────────────────────────────────────────────────
step "nginx"
sed -e "s|@DOMAIN@|$DOMAIN|g" -e "s|@SLUG@|$SLUG|g" -e "s|@TLS_PORT@|$TLS_PORT|g" \
    -e "s|@API_PORT@|$API_PORT|g" -e "s|@WS_PORT@|$WS_PORT|g" -e "s|@PANEL_PORT@|$PANEL_PORT|g" \
    "$HERE/nginx-site.template" > "/etc/nginx/sites-available/$DOMAIN"
ln -s "/etc/nginx/sites-available/$DOMAIN" "/etc/nginx/sites-enabled/$DOMAIN"

backup="$NGINX_CONF.before-$SLUG-$(date +%F-%H%M%S)"
cp -p "$NGINX_CONF" "$backup"
# One new line in the stream map, just above its "default" line.
awk -v line="        $DOMAIN 127.0.0.1:$TLS_PORT;" '
    /map \$ssl_preread_server_name/ { inmap = 1 }
    inmap && /^[[:space:]]*default[[:space:]]/ && !done { print line; done = 1 }
    inmap && /}/ { inmap = 0 }
    { print }
    END { if (!done) exit 1 }
' "$backup" > "$NGINX_CONF.new" || { rm -f "$NGINX_CONF.new"; die "Couldn't find the stream map in nginx.conf. Add $DOMAIN 127.0.0.1:$TLS_PORT; to it by hand."; }
cat "$NGINX_CONF.new" > "$NGINX_CONF"
rm -f "$NGINX_CONF.new"
if ! nginx -t; then
    cat "$backup" > "$NGINX_CONF"
    rm -f "/etc/nginx/sites-enabled/$DOMAIN"
    die "nginx rejected the new settings, so nginx.conf was put back. Nothing else on the server changed."
fi
systemctl reload nginx

# ── Nightly backups ───────────────────────────────────────────────────────
step "Backups"
if [ ! -e /etc/cron.d/routara-clients-backup ]; then
    echo "45 21 * * * root $RELEASE/backend/deploy/clients/backup-clients.sh >> /var/log/routara-clients-backup.log 2>&1" > /etc/cron.d/routara-clients-backup
fi

# ── Check ─────────────────────────────────────────────────────────────────
step "Check"
sleep 3
code="$(curl -s -o /dev/null -w '%{http_code}' "https://$DOMAIN/login")"
[ "$code" = 200 ] || echo "WARNING: https://$DOMAIN/login answered $code. Check: journalctl -u routara-panel@$SLUG -n 50"

cat <<EOF

Done. $SLUG is live.

  Web panel        https://$DOMAIN
  Admin sign-in    saved in $CONF_DIR/$SLUG.admin (readable by root only)
  Mobile app       reps type "$DOMAIN" as the company address when signing in

Change the admin password after the first sign-in.
EOF
