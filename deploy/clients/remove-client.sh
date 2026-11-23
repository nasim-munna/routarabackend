#!/usr/bin/env bash
# Removes one client's copy of Routara, for a client who has left or a setup
# that failed halfway. Run as root.
#   remove-client.sh acme
# A last backup of the database and photos is kept in
# /var/backups/routara-clients/<client>/final-*. Other sites are not touched.
set -uo pipefail

SLUG="${1:-}"
CONF_DIR=/etc/routara/clients
APP="/var/www/routara-$SLUG"
OWNER="routara-$SLUG"
DB="routara_$SLUG"
NGINX_CONF=/etc/nginx/nginx.conf

die() { echo "ERROR: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "Run this as root."
[[ "$SLUG" =~ ^[a-z][a-z0-9]{1,19}$ ]] || die "Usage: remove-client.sh <client>"

DOMAIN=""
[ -f "$CONF_DIR/$SLUG.conf" ] && DOMAIN="$(sed -n 's/^DOMAIN=//p' "$CONF_DIR/$SLUG.conf")"

echo "This removes client $SLUG${DOMAIN:+ ($DOMAIN)}: its services, database, files and sites."
read -r -p "Type the client name again to confirm: " answer
[ "$answer" = "$SLUG" ] || die "Not confirmed. Nothing was changed."

stamp="$(date +%F-%H%M%S)"
backup="/var/backups/routara-clients/$SLUG"
install -d -m 700 "$backup"
if sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB'" </dev/null | grep -q 1; then
    sudo -u postgres pg_dump -Fc "$DB" > "$backup/final-$stamp.dump" || die "Backup failed, so nothing was removed."
fi
[ -d "$APP/backend/media" ] && tar -czf "$backup/final-media-$stamp.tar.gz" -C "$APP/backend" media
chmod 600 "$backup"/* 2>/dev/null

for part in api ws worker beat panel; do systemctl disable --now "routara-$part@$SLUG" 2>/dev/null; done

if [ "$DOMAIN" ]; then
    if grep -Eq "^[[:space:]]*$DOMAIN[[:space:]]" "$NGINX_CONF"; then
        cp -p "$NGINX_CONF" "$NGINX_CONF.before-removing-$SLUG-$stamp"
        grep -Ev "^[[:space:]]*$DOMAIN[[:space:]]" "$NGINX_CONF.before-removing-$SLUG-$stamp" > "$NGINX_CONF"
    fi
    rm -f "/etc/nginx/sites-enabled/$DOMAIN" "/etc/nginx/sites-available/$DOMAIN"
    if nginx -t; then systemctl reload nginx; else echo "WARNING: nginx -t failed; check nginx before reloading."; fi
    a2dissite -q "$DOMAIN.conf" 2>/dev/null && rm -f "/etc/apache2/sites-available/$DOMAIN.conf" && systemctl reload apache2
    certbot delete --non-interactive --cert-name "$DOMAIN" 2>/dev/null
fi

sudo -u postgres psql -q -c "DROP DATABASE IF EXISTS \"$DB\";" -c "DROP ROLE IF EXISTS \"$DB\";" </dev/null
id "$OWNER" >/dev/null 2>&1 && userdel "$OWNER"
rm -rf "$APP"
rm -f "$CONF_DIR/$SLUG.conf" "$CONF_DIR/$SLUG.admin"
for n in 0 1 2 3 4; do redis-cli -n "$n" --scan --pattern "$SLUG:*" | xargs -r -n 500 redis-cli -n "$n" DEL >/dev/null; done

echo "Removed $SLUG. The last backup is in $backup."
