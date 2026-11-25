# Launching Routara as SaaS

One copy of Routara serves every company: they sign up at one address, each
sees only its own data, and you run them all from the owner console. This
replaces giving each client their own copy (`deploy/clients/`), which still
works for clients who want their own server.

## 1. Things to arrange first

| What | Why | Where it goes |
|---|---|---|
| **Domain**, e.g. `app.routara.com.bd` | The address everyone uses: panel, app and payment returns | DNS A record to the server, `PANEL_URL` |
| **Email service**, e.g. Brevo (free tier) | Invitations, password resets, invoices, reminders | `EMAIL_*`, `DEFAULT_FROM_EMAIL` |
| **SSLCommerz merchant account** | Online payment by card, bKash, Nagad, bank | `SSLCOMMERZ_*` |
| **Prices per field user** | Invoices | `PLAN_PRICES` in `config/settings/base.py`, or per company in the owner console |
| **Your business details** | Printed on invoices | `BILLING_SELLER_NAME`, `BILLING_SELLER_DETAILS` |

SSLCommerz needs a trade licence and a business bank account, and approval can
take a few weeks. Until then, companies pay by bank transfer and you click
**Mark paid** in the owner console. Nothing else waits on it.

## 2. Settings

Add to `backend/.env` (full list in `.env.example`):

```bash
PANEL_URL=https://app.routara.com.bd
DJANGO_ALLOWED_HOSTS=app.routara.com.bd
CSRF_TRUSTED_ORIGINS=https://app.routara.com.bd

EMAIL_HOST=smtp-relay.brevo.com
EMAIL_PORT=587
EMAIL_HOST_USER=<from Brevo>
EMAIL_HOST_PASSWORD=<from Brevo>
DEFAULT_FROM_EMAIL=Routara <no-reply@routara.com.bd>

SSLCOMMERZ_STORE_ID=<from SSLCommerz>
SSLCOMMERZ_STORE_PASSWORD=<from SSLCommerz>
SSLCOMMERZ_SANDBOX=true   # false once live keys are working

BILLING_SELLER_NAME=Routara
BILLING_SELLER_DETAILS=Your company, address, trade licence no.
```

Django's own admin site (`/admin/`) is off on servers. It gives full access to
every company, so only switch it on (`DJANGO_ADMIN_ENABLED=true`) for a short
maintenance job, then switch it off again.

In SSLCommerz's merchant panel, set the IPN address to
`https://app.routara.com.bd/api/v1/billing/sslcommerz/ipn`.

## 3. Upgrading a server that already runs Routara

The upgrade turns the server's existing data into the first company, "Main
company", with no user limit. Nothing is lost.

1. **Back up the database** and photos (`deploy/backup.sh`), and copy the backup off the server.
2. Upload the code and run `deploy/update.sh` as usual. It runs the migrations.
3. Rename the first company if you like: sign in as its admin and use **Company** under Sales setup.
4. Create your owner login. It asks for a password:

   ```bash
   cd /var/www/peopletrack/backend
   sudo -u routara env DJANGO_SETTINGS_MODULE=config.settings.prod .venv/bin/python manage.py create_owner you@routara.com.bd
   ```

5. Restart: `systemctl restart routara-api routara-ws routara-worker routara-beat routara-panel`.

The daily billing job runs at 09:00 Dhaka time on its own, through the
scheduler service (`routara-beat`).

## 4. Check before telling anyone

- [ ] Sign up a test company at `/signup`. The welcome email arrives.
- [ ] Add a rep. The invitation arrives, and its link sets a password.
- [ ] The rep signs in to the mobile app with the domain as the company address.
- [ ] "Forgot your password?" sends a working link.
- [ ] Sign in as the owner: `/owner` lists the test company.
- [ ] Mark it as paying: invoice INV-… appears under its Billing, and by email.
- [ ] With sandbox keys, **Pay online** opens SSLCommerz, a test card payment
      returns to Billing as paid, and the invoice shows "Paid online".
- [ ] Suspend the test company: its panel shows the paused screen. Activate it again.
- [ ] Cancel the test company's invoice, then suspend it so it stays out of the way.

## 5. How billing works

- A company is billed from the day you **Mark as paying**: the first invoice
  straight away, then one every month on that date.
- Amount = field users (reps and managers, at least 1) x price per field user.
  Price comes from the plan unless you set the company's own price.
- Invoices are due after 7 days. Reminders go on days 1, 5 and 10 after the due
  date. On day 11 the company is paused, and it opens again as soon as it pays,
  online or recorded by you.
- A company you suspend yourself stays suspended when it pays. Activate it to reopen.

## 6. Still to do after launch

- Copy backups off the server every day (another server or cloud storage).
- Watch memory and CPU as companies join, and move to a bigger VPS before it's tight.
- Mobile app: once everyone is on the one address, the app can stop asking for
  the company address.
