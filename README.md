# CartYar (کارت‌یار) — automatic internet-card shop

Buyers open your website, pick a package, pay with **HesabPay**, and the card (username + password) appears on screen right after the payment is confirmed. You only add cards and watch the dashboard.

Stack: Django 5 (Python), SQLite, gunicorn, Caddy (automatic HTTPS). Persian RTL, mobile-first.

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
1. Copy this `site` folder to the server. `cp .env.example .env` and fill it (SECRET_KEY, ALLOWED_HOSTS, SITE_URL, ADMIN_PATH, HESAB_API_KEY). Put your domain in `Caddyfile`.
2. HesabPay dashboard: create an **API key**, add your **domain** and complete HesabPay's DNS verification (production requires a verified domain), and register the **webhook URL** `https://YOUR-DOMAIN/webhooks/hesabpay/`.
3. Start with `HESAB_MODE=sandbox` and test a payment end to end, then change to `live`.
4. `docker compose up -d --build` then `docker compose exec app python manage.py createsuperuser`.
5. Open `https://YOUR-DOMAIN/manage/`, log in, and set your WhatsApp number, public text, and package names. Package records describe data sizes; per-card prices and costs are entered when you import stock.

## Render temporary payment test (not for live sales)

The free Render web service is suitable only for a short integration test. It sleeps after inactivity and has an ephemeral filesystem: the SQLite database, orders, and card stock are lost when it spins down, restarts, or redeploys. Do not load customer inventory or rely on it for real sales.

1. Create a Render Web Service from this repository and use its Dockerfile. Render supplies HTTPS and an onrender.com hostname; Caddy and docker-compose.yml are not used for this single-service test.
2. In the service Environment settings, set DEBUG=0, HESAB_MODE=live, HESAB_API_KEY, SECRET_KEY, a hard-to-guess ADMIN_PATH, BOOTSTRAP_ADMIN_USERNAME, and BOOTSTRAP_ADMIN_PASSWORD. Optionally set BOOTSTRAP_ADMIN_EMAIL. Enter secrets in Render only; never commit them. Leave FIELD_KEY unset so the app derives a valid stable encryption key from SECRET_KEY; never change SECRET_KEY after importing cards. The image binds Gunicorn to Render's PORT. SITE_URL and ALLOWED_HOSTS default to the Render hostname when Render provides RENDER_EXTERNAL_HOSTNAME; override them only if needed. Leave DB_PATH unset for this temporary test.
3. Open the Render URL once to wake the service and sign in to `/manage/`. The **Packages & prices** tab lets you manage package sizes, names, and public text. The **Django admin** tab opens `/<ADMIN_PATH>/`. Default package sizes are seeded automatically, but no cards are.
4. In **Packages & prices → Public site text**, add translated shop names, support messages, and homepage notices. The public language selector offers Dari (default), Pashto, and English. Blank translations fall back to Dari.
5. In HesabPay's Production Developer portal, register https://YOUR-SERVICE.onrender.com/webhooks/hesabpay/ for payment_success (and optionally payment_failure). Use the exact HTTPS URL. If HesabPay requires DNS ownership for the shared Render hostname, use a domain you control or ask HesabPay about an exemption.
6. Place one test order yourself only after confirming that 10 AFN is allowed and understanding the real charge and any gateway fees.

Render Free storage is temporary and its free Postgres database expires after 30 days. For ongoing sales, use paid persistent storage or a durable database and a plan that does not discard this app's data.
## Daily use
- **Manage ISPs:** Owner panel → **ISPs**: add each provider and optional contact details. Open an ISP account to see cards imported, cards sold by package, sales revenue, purchase cost, payments made, and the remaining balance. Payments are tracked separately for each ISP.
- Existing cards and payments without an ISP recorded are migrated to an inactive **Other / Unknown** account. Assign the old cards and payments to the correct ISP in Django admin to include them in the right account and make old stock available to customers.
- **Add cards:** Owner panel → **Import cards**: choose the package size and ISP, enter the customer price and what you paid per card, then paste card credentials (one per line), preview, and import. Each card keeps its own ISP and prices. If cards in one purchase have different prices or costs, import them as separate batches. Customers can filter by package or ISP.
- **Dashboard:** today / 7 / 30 day profit, stock with low-stock warnings, what you owe the ISP, recent sales.
- **Problem orders** (red banner): money arrived but no card was available, or the amount did not match. Open the order → add cards, then "confirm manually", or replace/close it.
- **Bad card:** order page → "replace card": the old card is marked bad and the buyer sees the new one on the same link.
- **Paid at HesabPay but order still pending** (webhook lost): open the order → paste the HesabPay transaction number → confirm manually.
- **Paying the ISP:** "حساب با شرکت" → record each payment; the owed amount updates.

## Backups (important)
Back up the Docker volume `data` (the SQLite file) **and** your `.env` (especially `SECRET_KEY` / `FIELD_KEY`). Without the key, stored card passwords cannot be read. Copy `db.sqlite3` somewhere safe daily.

## Not verified yet (I could not test these against the real service)
- Real HesabPay calls: written from HesabPay's public documentation and tested against a local stand-in server, not against HesabPay itself. Test in `sandbox` first.
- HesabPay fees, minimum amounts and exact webhook retry behaviour in your account.
- The Docker/Caddy files were not run here.
- The app has no SMS/WhatsApp sending; the buyer sees the card on the page (and the order link stays valid).
