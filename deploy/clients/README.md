# One copy of Routara per client

Each client company gets its own copy of Routara on this server: its own web
address, database, photos, services and admin login. Clients never see each
other's data, and one client's problem doesn't affect the others.

The demo at `track.peoplehr.cloud` is separate and is not changed by anything here.

| Each client gets | Name or place |
|---|---|
| Web panel and API | `https://<their domain>` |
| Files | `/var/www/routara-<client>/{backend,web}` |
| Linux user | `routara-<client>` |
| Database and role | `routara_<client>` |
| Services | `routara-{api,ws,worker,beat,panel}@<client>` |
| Ports and domain | `/etc/routara/clients/<client>.conf` |
| First admin login | `/etc/routara/clients/<client>.admin` (root only) |
| Backups | `/var/backups/routara-clients/<client>`, nightly, 14 days |

## Adding a client

1. **Domain.** Ask the client for a subdomain, such as `sfa.acme.com.bd`, and an
   A record pointing it at `72.61.169.128`. A subdomain of yours, such as
   `acme.peoplehr.cloud`, also works. Wait until it resolves:

   ```bash
   nslookup sfa.acme.com.bd
   ```

2. **Upload the release** from a PC with both repositories (the same code goes
   to every client):

   ```bash
   ssh root@72.61.169.128 "mkdir -p /var/www/routara-release/backend /var/www/routara-release/web"
   git -C peopletracker archive main | ssh root@72.61.169.128 "tar -x -C /var/www/routara-release/backend"
   git -C web-admin archive main | ssh root@72.61.169.128 "tar -x -C /var/www/routara-release/web"
   ```

3. **Create the client.** It takes about five minutes:

   ```bash
   ssh root@72.61.169.128 "bash /var/www/routara-release/backend/deploy/clients/new-client.sh acme sfa.acme.com.bd admin@acme.com.bd"
   ```

   The client name is short: lowercase letters and digits, starting with a
   letter. The script checks everything first and stops before changing anything
   if the domain, name or database is already in use.

4. **Hand over.** Read the admin login with
   `ssh root@72.61.169.128 "cat /etc/routara/clients/acme.admin"`, give it to the
   client, and ask them to change the password. Their reps install the same
   Routara app and type the client's domain as the **company address**.

## Updating clients

Upload the release (step 2 above), then update one client or all of them:

```bash
ssh root@72.61.169.128 "bash /var/www/routara-release/backend/deploy/clients/update-client.sh acme"
ssh root@72.61.169.128 "bash /var/www/routara-release/backend/deploy/clients/update-client.sh all"
```

## Checking on a client

```bash
systemctl status 'routara-*@acme'
journalctl -u routara-api@acme -n 50
```

## Removing a client

This keeps a final backup in `/var/backups/routara-clients/<client>`, then removes
the client's services, database, files, sites and certificate. It asks you to
type the client name to confirm.

```bash
ssh -t root@72.61.169.128 "bash /var/www/routara-release/backend/deploy/clients/remove-client.sh acme"
```

## What it changes outside the client's own parts

- **nginx.conf:** one line in the `stream` map, for example
  `sfa.acme.com.bd 127.0.0.1:8601;`, so the domain reaches the client's own nginx
  site. A copy is saved as `nginx.conf.before-<client>-<date>`, and the change is
  undone if `nginx -t` fails.
- **Apache:** a port 80 site for the domain, used to issue the certificate and
  redirect to https.
- **Certificates:** a hook that reloads nginx after each renewal, so it picks up
  the renewed certificate.
- **Backups:** a nightly cron job, `/etc/cron.d/routara-clients-backup`.
- **Redis:** shared, with each client's keys under its own prefix (`acme:`).

## How many clients fit

Each client uses about 600–700 MB of memory. With 8 GB and the other sites
running, this server has room for about **4 clients**. After that, move clients to
a second VPS, or upgrade this one. Copy `/var/backups/routara-clients` off the
server regularly.
