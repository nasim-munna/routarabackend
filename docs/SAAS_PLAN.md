# Routara SaaS: Phase 1 plan

Goal: one Routara system that many companies use at the same time, each seeing
only its own data, with self sign-up, plans and monthly billing. Today each
company needs its own copy (see `deploy/clients/`).

Estimated time: **5–6 weeks** of focused work, released in five steps. The demo
keeps working after every step.

## Decisions already made

| Question | Choice | Why |
|---|---|---|
| How companies are kept apart | One database, with a `company` on every company-owned table, filtered automatically | Simplest to run: one migration, one backup, and reports across companies for the owner. Separate databases or schemas per company make background jobs, live tracking and updates much harder. |
| Web address | One address for everyone, such as `app.routara.com`. The login decides the company. | No wildcard certificate or DNS work per company. Own subdomains can come later. |
| People in several companies | Yes, for admins and managers, with a company switcher in the panel. Field reps belong to one company. | This is what the owner asked for, and it keeps the phone app simple. |
| Phone app | Reps sign in with email and password only. The company comes from their account. | The company address field from version 1.1.0 is kept only for companies that stay on their own copy. |
| Existing demo | Becomes the first company, "Routara Demo", with all its data | Nothing is lost, and it stays the sales demo. |

## Decisions for the owner before building

1. **Product domain:** for example `routara.com.bd` or `routara.app`.
2. **Plans and prices:** a suggestion is Starter (up to 15 field users), Growth
   (up to 50) and Enterprise (custom), priced per field user per month.
3. **Trial:** 14 days with all features, up to 10 users?
4. **Payment gateway:** SSLCommerz (cards, bKash, Nagad and banks in one) needs a
   trade licence and a business bank account. A direct bKash merchant account is
   the other option. Until one is approved, payments can be marked as paid by hand
   in the owner console.
5. **Email sending:** for invitations and password resets, for example Brevo or
   Amazon SES, with the product domain verified.

## What changes in the code today

From the current backend:

- **Data:** about 45 tables need a company: everything except the shared
  divisions and districts of Bangladesh.
- **Views and queries:** about 80 API views and 108 direct database queries must
  only see the current company. Automatic filtering covers most of them.
- **Roles:** 42 places read `user.role`. Roles move to the user's membership in a
  company.
- **Rules unique across the whole system:** these must become unique within each
  company, or two companies couldn't both have a "Dhaka" region or a product with
  SKU "A100":
  - product SKUs, category names, region, area and territory codes
  - distributor codes, outlet codes and channels, beat codes
  - non-productive reasons, and indent, invoice, delivery and claim numbers
- **Company settings:** `FieldSettings` is a single row (`pk=1`) today and
  becomes one row per company.
- **Live map:** every position is sent to one `tracking_all` group. Groups must
  include the company, or admins would see other companies' reps.
- **Background jobs:** the snapshot flush and auto check-out run over everyone.
  They must work per company, using each company's own settings.
- **Numbers:** outlet codes come from the global row id (`OL000123`). They need a
  counter per company, so each company's outlets start at `OL000001`.
- **Photos:** uploads are saved under `visits/<year>/<month>/` and should be
  saved under each company's own folder.
- **Logins:** emails stay unique across the system, so one email is one person,
  who may belong to several companies.

## How data is kept apart

The most important part. One missed filter would show one company's data to
another, so the design closes by default:

1. **Current company:** every request has one. It comes from the signed-in
   user's chosen membership and is stored in the login token. The panel's company
   switcher asks for a new token.
2. **Automatic filtering:** company-owned tables use a manager that filters by the
   current company automatically. If no company is set, it raises an error instead
   of returning everything. Background jobs and the live tracking connection set
   the company themselves.
3. **New records:** these get the current company automatically. A company
   sent by a phone or the panel is ignored.
4. **Links between records** are checked: an order can't point at another
   company's outlet, product or distributor.
5. **Isolation tests:** two companies with the same kind of data. Every API
   endpoint is called as Company A and must never return, change or count
   Company B's records. This test lists all endpoints by itself, so a new endpoint
   without filtering fails the build.
6. **Database indexes:** `(company, …)` on the busy tables (orders, visits,
   snapshots, attendance), so filtering stays fast.

## Steps

### Step 1: Companies under the hood (weeks 1–2)
- **Data:** add the `Company` model (name, slug, status, plan, trial end, time zone,
  logo) and a `company` on every company-owned table.
- **Move the demo:** one migration creates "Routara Demo" and assigns all
  existing data to it.
- **Isolation:** the current-company context, automatic filtering,
  fail-closed default and the link checks.
- **Unique rules:** change to "unique within a company", with numbering per
  company.
- **Live map and jobs:** live-map groups per company, and per-company background
  jobs and settings.
- **Tests:** the isolation tests. All 137 current tests must still pass.

*Visible change: none. The demo works exactly as before. This is the riskiest
step, so it ships alone.*

### Step 2: People in several companies (week 3)
- **Memberships:** a `Membership` holds user, company, role, division, territory
  and manager. It replaces those fields on `User`.
- **Login and token:** login returns the user's companies, and the token carries
  the chosen one.
- **Panel:** a company switcher in the side bar, plus "Invite to company" for
  admins.
- **Phone app:** signs in without a company address, and shows a clear message
  if a rep has no active company.

### Step 3: Sign-up and onboarding (week 4)
- **Sign-up page:** company name, admin name, email, phone and password. The
  14-day trial starts at once.
- **Email:** confirmation, invitations and password reset.
- **First-run guide:** add a territory, a few products and outlets, invite reps
  and download the app. It can also load sample data to explore with.
- **Company settings page:** name, logo, time zone and field rules.

### Step 4: Owner console (week 5)
- **Access:** a separate area for the platform owner, at `/owner`, with its own
  role, outside all companies.
- **Companies list:** status, plan, trial end, field users, last activity, and
  orders this month.
- **Actions:** extend a trial, change plan, suspend or reactivate, and sign in as
  a company admin for support. Each of these actions is logged.
- **Plan limits:** adding a field user beyond the plan shows "upgrade". A
  suspended company's users see a payment message instead of the app.

### Step 5: Billing and launch (week 6)
- **Invoices:** monthly invoices based on the plan and number of field users,
  with a PDF and a payment link.
- **Payments:** through the chosen gateway, confirmed by its callback, plus
  marking an invoice paid by hand.
- **Overdue:** reminders on day 1, day 5 and day 10 after the due date, then the
  app locks. Data is kept, and paying unlocks at once.
- **Launch:**
  - the product domain and certificate
  - moving the demo
  - moving any clients on their own copies (export from their copy, import as a
    new company)
  - load test with 20 companies × 50 reps
  - checking off-server backups

## After Phase 1

Phase 2 (features that win deals): fake GPS detection, selfie check-in, a Bangla
app, promotion rules, order SMS to shops, bKash/Nagad at delivery and an
incentive calculator.

## Risks

| Risk | How it's handled |
|---|---|
| One company sees another's data | Filtering that closes by default, link checks, and the isolation tests that fail the build |
| Step 1 breaks the demo | Step 1 ships alone, after all tests pass, with a database backup taken just before |
| Slow pages as companies grow | Company indexes on busy tables, and the load test before launch |
| Payment gateway approval takes weeks | Apply early. Marking invoices paid by hand works meanwhile. |
| The server runs out of room | One copy uses far less memory than one copy per client. Moving to a bigger VPS is straightforward. |
