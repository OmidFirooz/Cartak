# Cartak (کارتک) — automatic internet-card shop

Buyers open your website, pick a package, pay with **HesabPay**, and the card (username + password) appears on screen right after the payment is confirmed. You only add cards and watch the dashboard.

Stack: Django 5 (Python), TiDB for hosted data, SQLite for local development, gunicorn, Caddy (automatic HTTPS). Dari/Pashto/English, mobile-first and installable.

## How it works
1. Buyer picks a package + enters a phone number → the app **reserves one card** (15 min) and creates a HesabPay payment session.
2. Buyer pays on HesabPay's hosted page.
3. HesabPay calls `https://YOUR-DOMAIN/webhooks/hesabpay/`. The app checks the call with HesabPay's own verify endpoint, checks the amount, then marks the order paid and **hands over the reserved card**. The buyer's receipt page updates by itself.
4. Unpaid orders expire after 15 minutes and the card goes back to stock.

Safety built in: a card can never be given to two buyers; a repeated webhook never gives a second card; a wrong amount or forged webhook never gives a card; card passwords are encrypted in the database; an order link is a long random secret; limits stop one person from reserving all your stock.

## Try it on your computer (no money involved)
```
cd site
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export DEBUG=1 HESAB_MODE=mock                          # Windows: set DEBUG=1 & set HESAB_MODE=mock
python manage.py migrate
python manage.py seed_packages --demo                   # 5 packages + a few fake cards
python manage.py createsuperuser                        # your owner login
python manage.py runserver
```
Shop: http://localhost:8000 — Owner panel: http://localhost:8000/manage/ — Django admin: http://localhost:8000/admin-panel/
In mock mode the "HesabPay" page is a fake with a "successful payment" button.

## Go live (VPS + domain)
You need: a small VPS (1 vCPU / 1 GB is enough), a domain name pointing to it (A record), Docker.
1. Copy this `site` folder to the server. `cp .env.example .env` and fill it (SECRET_KEY, ALLOWED_HOSTS, SITE_URL, ADMIN_PATH, HESAB_API_KEY, and the TiDB connection values). Put your domain in `Caddyfile`.
2. HesabPay dashboard: create an **API key**, add your **domain** and complete HesabPay's DNS verification (production requires a verified domain), and register the **webhook URL** `https://YOUR-DOMAIN/webhooks/hesabpay/`.
3. Start with `HESAB_MODE=sandbox` and test a payment end to end, then change to `live`.
4. `docker compose up -d --build` then `docker compose exec app python manage.py createsuperuser`.
5. Open `https://YOUR-DOMAIN/manage/`, log in, and set your WhatsApp number, public text, and package names. Package records describe data sizes; per-card prices and costs are entered when you import stock.

## Deploy on Render with TiDB

Render runs the Django container directly; TiDB holds durable application data outside Render's temporary filesystem. Render Free services can sleep and take time to wake, so upgrade the web service for reliable daily checkout. Do not rely on a sleeping service for time-sensitive live payments.

1. In Render, create a Docker web service for this repository. Render supplies HTTPS and an `onrender.com` hostname; Caddy and `docker-compose.yml` are not used for this service.
2. Before deploying, add `TIDB_HOST`, `TIDB_PORT`, `TIDB_USER`, `TIDB_PASSWORD`, and `TIDB_DB_NAME` from TiDB Cloud's **Connect → General** panel. Set `TIDB_SSL_MODE=REQUIRED`; if you have a CA certificate, mount it and set `TIDB_CA_PATH` plus `TIDB_SSL_MODE=VERIFY_IDENTITY`.
3. Also set `DEBUG=0`, `HESAB_MODE=live`, `HESAB_API_KEY`, `SECRET_KEY`, a hard-to-guess `ADMIN_PATH`, `BOOTSTRAP_ADMIN_USERNAME`, and `BOOTSTRAP_ADMIN_PASSWORD`. Optionally set `BOOTSTRAP_ADMIN_EMAIL`. Enter secrets in Render only; never commit them. Preserve the existing `SECRET_KEY` and `FIELD_KEY` when reusing an inventory database. If `FIELD_KEY` was empty when cards were imported, keep it empty and retain the same `SECRET_KEY`. The image binds Gunicorn to Render's `PORT`. `SITE_URL` and `ALLOWED_HOSTS` default to Render's hostname when available; override if needed. Production startup refuses to use SQLite on Render if TiDB settings are missing.
4. Open the Render URL and sign in at `/manage/`. Default package sizes are seeded automatically; add ISPs and import your card stock.
5. In HesabPay's Production Developer portal, register `https://YOUR-SERVICE.onrender.com/webhooks/hesabpay/` for payment success (and optionally failure). Use the exact HTTPS URL. If HesabPay requires domain verification for the Render hostname, use a domain you control or ask HesabPay whether it accepts Render's domain.
6. Place one test order only after confirming that 10 AFN is allowed and understanding the real charge and gateway fees.
The existing Render service can deploy the new commit with its current environment. For a new service, the repository also includes a Render Blueprint (`render.yaml`). Check the TiDB database name before deploying. The container applies migrations at startup, including the serial number column for existing inventory.

## Test a deployment on Vercel

1. Import the repository and select the directory containing the current `manage.py`. Use the Django preset and its default static asset build. Vercel detects `config.wsgi.application`.
2. Give the Vercel trial its own TiDB database and set the same TiDB connection variables listed above. Use the stable project hostname in `SITE_URL=https://YOUR-PROJECT.vercel.app` and `ALLOWED_HOSTS=YOUR-PROJECT.vercel.app`. Set `DEBUG=0`. Set `HESAB_MODE=sandbox` with sandbox credentials for a provider trial, or `live` with a production key for a real purchase. Scope credentials to the intended deployment environment.
3. From a trusted environment configured for the target TiDB database, run `python manage.py migrate --noinput`, `python manage.py createcachetable cartak_cache`, and `python manage.py seed_packages`. For a new database, run `python manage.py createsuperuser`. These are setup commands, separate from the Vercel build.
4. Register the public HTTPS webhook and configure the merchant domain for the host you are testing. Use a separate merchant integration for an independent test environment or test the hosts one at a time with the corresponding receiver. Verify the portal can reach the receiver through deployment protection.
5. Open `/healthz`, then open the homepage and sign in to `/manage/` to confirm database access. Import one real card for an enabled ISP with a positive margin. Choose the package, submit a phone number, and pay through HesabPay. Confirm the same transaction and amount in the merchant portal and Cartak. Refresh the receipt and confirm the same card is shown and stock fell by one. FMFB transfers use WhatsApp and owner confirmation.

## Daily use
- **Manage ISPs:** Owner panel → **ISPs**: add each provider and optional contact details. Open an ISP account to see cards imported, cards sold by package, sales revenue, purchase cost, payments made, and the remaining balance. Payments are tracked separately for each ISP.
- Existing cards and payments without an ISP recorded are migrated to an inactive **Other / Unknown** account. Assign the old cards and payments to the correct ISP in Django admin to include them in the right account and make old stock available to customers.
- **Add cards:** Owner panel → **Import cards**: choose the package size and ISP, enter the customer price and what you paid per card, then paste credentials or upload a UTF-8 CSV with `username,password` columns. Preview and confirm the import. Each card keeps its own ISP and prices. If cards have different prices or costs, import them as separate batches. Customers can filter by package or ISP.
- **Manual bank/card delivery:** Owner panel → **Manual delivery**: verify the direct deposit in your bank first, select a card, enter the customer phone, amount, method, and reference, then record the sale. The order page reveals that card and opens a WhatsApp chat with the buyer. Cartak does not automatically verify direct bank transfers.
- **Customer help:** The homepage explains HesabPay checkout, lists payment methods as options that may appear in HesabPay, links to account sign-up help, explains manual bank-transfer steps, and displays the WhatsApp/call contact number.
- **Database check:** The owner dashboard shows the active database. On Render it should say `TiDB · cartak`; the app now refuses to start with SQLite on Render even if `DEBUG=1`.
- **Dashboard:** today / 7 / 30 day profit, stock with low-stock warnings, what you owe the ISP, recent sales.
- **Problem orders** (red banner): money arrived but no card was available, or the amount did not match. Open the order → add cards, then "confirm manually", or replace/close it.
- **Bad card:** order page → "replace card": the old card is marked bad and the buyer sees the new one on the same link.
- **Paid at HesabPay but order still pending** (webhook lost): open the order → paste the HesabPay transaction number → confirm manually.
- **Paying the ISP:** "حساب با شرکت" → record each payment; the owed amount updates.

## Backups (important)
TiDB stores application records outside the Render service, so redeploys and free-service spin-downs do not erase orders, ISP accounts, packages, or card stock. Configure TiDB backups and retain the `SECRET_KEY` / `FIELD_KEY` values: without the encryption key, stored card passwords cannot be read. Keep Render environment secrets private.

Cartak includes a mobile install manifest and service worker. On supported mobile browsers, use the **Install Cartak** control or the browser's **Add to Home Screen** menu. The installed app needs an internet connection for checkout and account management.

## Not verified yet (I could not test these against the real service)
- Real HesabPay calls: written from HesabPay's public documentation and tested against a local stand-in server, not against HesabPay itself. Test in `sandbox` first.
- HesabPay fees, minimum amounts and exact webhook retry behaviour in your account.
- The Docker/Caddy files were not run here.
- The app has no SMS/WhatsApp sending; the buyer sees the card on the page (and the order link stays valid).

## Batch inventory and manual sales

Open Batches to add a delivery from one ISP, with the receipt date and memo. Set the purchase and selling prices per package. Enter a username and password and click **+ Add card**, or upload a CSV with the header `username,password`. The list can be edited before saving. Its count and totals update as you add or remove cards. Cartak assigns a support serial to each saved card. Staff can search for this serial in Cards or Orders when helping a customer.

Open a batch to inspect its ISP, package, price and status breakdown or change the selling price of its available cards. Open Cards for individual editing and deletion, or filter by ISP, package, batch, status and sale date. Sold and reserved cards retain their financial records. Deleting unused cards removes their cost from stock accounting. A batch with sales or reservations is retained.

Manual sales lists available cards. Filter and select a card, copy its credentials, verify the bank payment, then click Record paid. Copying alone leaves a card available to checkout, so verify and record promptly. Customer phone numbers identify distinct customers in reports. ISP accounts retain purchase, sales and payment totals separately.

The Render container runs database migrations at startup. For other deployments, apply migrations through `0011_optional_manual_momo` before using these screens. Under **Manage → Settings → Operations & Fees**, set the FMFB minimum order in AFN. The initial value is 100. Set it to 0 to offer FMFB for every package.
