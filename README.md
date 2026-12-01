# FIRE_ZONE — Cloudflare Worker (BTC only)

Cloudflare rewrite of the supplied Telegram bot. It uses Telegram webhooks, Cloudflare D1 instead of SQLite, BTC only at 100 USD/access, a CoinGecko indicative BTC/USD quote, mempool.space transaction checks, 2 confirmations, and manual admin delivery.

## Files
- `src/worker.js`: Worker code
- `schema.sql`: D1 tables
- `wrangler.toml`: Worker, D1 binding and one-minute Cron schedule

## Adresse BTC configurée

`BTC_ADDRESS` est déjà configurée dans `wrangler.toml` : `bc1qtrnfq9rxe8vrd0fpf70pewlek2ap3jdeuahl5f`. C’est une adresse publique, elle n’est pas à ajouter comme secret.

## Required Worker secrets
- `BOT_TOKEN`: secret from BotFather
- `ADMIN_ID`: Telegram numeric admin ID
- `WEBHOOK_PATH`: long random URL path segment
- `TELEGRAM_WEBHOOK_SECRET`: 32–256 chars using A-Z, a-z, 0-9, underscore or hyphen
- `SETUP_KEY`: random secret used to register the webhook once

## Deploy outline
1. Create a D1 database named `fire-zone-db` and execute `schema.sql` in its console.
2. Replace `REPLACE_WITH_D1_DATABASE_ID` in `wrangler.toml` with the ID Cloudflare gives you.
3. Deploy this Worker from the repository root.
4. Add the five secrets listed above in Worker Settings > Variables and Secrets.
5. Open `https://YOUR-WORKER.YOUR-SUBDOMAIN.workers.dev/register-webhook?key=YOUR_SETUP_KEY` once. It should return `ok: true`.
6. Add at least one product in D1, for example:
   `INSERT INTO products (title, description) VALUES ('Accès', 'Description');`
7. Test `/start`, `/products`, an order and admin commands before accepting any real payment.

## Admin commands
- `/addproduct Nom | Description`
- `/products`
- `/orders`
- `/stats`
- `/deliver NUMERO_COMMANDE lien-ou-message`

Only the Telegram account whose ID matches `ADMIN_ID` can use admin commands.

## Important limitations and safety
This is a prototype, not an audited payment system. Do not accept real payments before complete testing and independent review. All orders share one BTC address. The small satoshi suffix helps distinguish amounts but cannot guarantee attribution, especially for split payments or collisions. The scanner checks only the latest 25 transactions returned by mempool.space, so a busy address could have older payments missed. Prefer a unique receiving address per order or a reputable payment processor for production. Verify payments independently. Public APIs can be unavailable or rate-limited, and the USD/BTC quote can change before payment.

The scheduled scan runs once per minute, not every 20 seconds. Cloudflare Free has quotas and CPU limits; check current dashboard usage. Do not store private keys or recovery phrases in this project.
