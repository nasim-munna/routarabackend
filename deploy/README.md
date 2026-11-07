# Deploying Routara

The API runs at `api.<domain>` and the panel at `admin.<domain>`, on one Ubuntu
22.04 or 24.04 server with at least 2 GB of RAM.

## First time

1. Point two DNS **A records** at the server: `api` and `admin`.
2. Put the code on the server. `routarabackend` is private, so use a GitHub deploy key or token.

   ```bash
   sudo mkdir -p /opt/routara
   sudo git clone <backend repo> /opt/routara/backend
   sudo git clone <web panel repo> /opt/routara/web
   ```

3. Run setup. It installs everything, creates the database and secrets, and turns on HTTPS.

   ```bash
   sudo bash /opt/routara/backend/deploy/setup.sh example.com you@example.com
   ```

4. Create your first login, then open `https://admin.<domain>`.

   ```bash
   sudo -u routara /opt/routara/backend/.venv/bin/python /opt/routara/backend/manage.py createsuperuser
   ```

## Updating

```bash
sudo bash /opt/routara/backend/deploy/update.sh
```

## Checking on it

```bash
systemctl status routara-api routara-ws routara-worker routara-beat routara-panel
journalctl -u routara-worker -n 50
```

## Backups

A copy of the database and photos is saved to `/var/backups/routara` at 03:30
Dhaka time, for 14 days. It is on the same server, so copy it elsewhere too.

To restore a database:

```bash
sudo -u postgres pg_restore --clean --if-exists -d routara /var/backups/routara/routara-YYYY-MM-DD.dump
```

## Push notifications

Chat alerts need a Firebase service account file. Without one, messages still
work and alerts are skipped. To turn them on, set `FIREBASE_CREDENTIALS_PATH` in
`/opt/routara/backend/.env`.
