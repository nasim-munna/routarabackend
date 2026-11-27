# Deploying Routara

Routara runs at `https://salestracker.metaboxsoft.com`, from `/var/www/peopletrack`,
on a server it shares with other sites. The old address `track.peoplehr.cloud`
still reaches it, for phones that have the old app; it shares the certificate. Change only what belongs to Routara:

| Routara's | Not Routara's, leave alone |
|---|---|
| `/var/www/peopletrack`, database and role `routara`, user `routara` | Everything else in `/var/www`, other databases, MySQL |
| `routara-*` services, ports 3000, 8000 and 8001 | Other services, Docker, the `adms` supervisor job |
| `/etc/nginx/sites-available/salestracker.metaboxsoft.com`, its two lines in the `stream` map, Apache's `salestracker.metaboxsoft.com.conf` and `track.peoplehr.cloud.conf` | The rest of `nginx.conf`, other Apache sites |

The panel is at `/`, the API at `/api/v1/`, and live tracking at `/ws/`.

To give a paying client their own copy at their own address, see
[clients/README.md](clients/README.md).

## Updating

Run these from a PC with both repositories, then run `update.sh` on the server.

```bash
git -C peopletracker archive main | ssh root@72.61.169.128 "tar -x -C /var/www/peopletrack/backend"
git -C web-admin archive main | ssh root@72.61.169.128 "tar -x -C /var/www/peopletrack/web"
ssh root@72.61.169.128 "bash /var/www/peopletrack/backend/deploy/update.sh"
```

## Checking on it

```bash
systemctl status routara-api routara-ws routara-worker routara-beat routara-panel
journalctl -u routara-worker -n 50
```

## Backups

The database and photos are saved to `/var/backups/routara` at 03:30 Dhaka time,
for 14 days. That's the same server, so copy them elsewhere too.

```bash
sudo -u postgres pg_restore --clean --if-exists -d routara /var/backups/routara/routara-YYYY-MM-DD.dump
```

## Push notifications

Chat alerts need a Firebase service account file. Without one, messages still
work and alerts are skipped. To turn them on, set `FIREBASE_CREDENTIALS_PATH` in
`/var/www/peopletrack/backend/.env`.
