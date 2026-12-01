import os
import asyncio
import logging
import sqlite3
import time
from decimal import Decimal, ROUND_UP

import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
BTC_ADDRESS = os.environ["BTC_ADDRESS"]
PRICE_USD = Decimal(os.getenv("PRICE_USD", "100"))
DB_PATH = os.getenv("DB_PATH", "fire_zone.sqlite3")
ORDER_TTL_SECONDS = int(os.getenv("ORDER_TTL_SECONDS", "1800"))
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "20"))
CONFIRMATIONS_REQUIRED = int(os.getenv("CONFIRMATIONS_REQUIRED", "2"))

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO
)
log = logging.getLogger("fire-zone")

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            product_id INTEGER NOT NULL,
            usd_amount TEXT NOT NULL,
            btc_amount TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'awaiting_payment',
            txid TEXT UNIQUE
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS seen_txs (
            txid TEXT PRIMARY KEY,
            seen_at INTEGER NOT NULL
        )""")

async def btc_usd_price():
    # Public market quote. This is an indicative quote, not a guaranteed exchange rate.
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": "bitcoin", "vs_currencies": "usd"}
        )
        r.raise_for_status()
        return Decimal(str(r.json()["bitcoin"]["usd"]))

def fmt_btc(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.00000001"), rounding=ROUND_UP), "f")

def get_products():
    with db() as con:
        return con.execute(
            "SELECT * FROM products WHERE active=1 ORDER BY id"
        ).fetchall()

def is_admin(update: Update) -> bool:
    return bool(update.effective_user and update.effective_user.id == ADMIN_ID)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[InlineKeyboardButton("🛍 Voir les accès", callback_data="catalog")]]
    await update.message.reply_text(
        "🔥 Bienvenue sur FIRE ZONE\n\n"
        "Choisis un accès dans le catalogue. Prix affiché : 100 USD par accès.\n"
        "Paiement accepté : Bitcoin (BTC) uniquement.\n"
        "La livraison est effectuée manuellement après confirmation du paiement.",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def catalog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    products = get_products()
    if not products:
        await query.edit_message_text(
            "Le catalogue est momentanément vide. Réessaie plus tard."
        )
        return
    buttons = [
        [InlineKeyboardButton(f"{p['title']} — 100 USD", callback_data=f"buy:{p['id']}")]
        for p in products
    ]
    await query.edit_message_text(
        "🔥 FIRE ZONE — Catalogue\n\nSélectionne un accès :",
        reply_markup=InlineKeyboardMarkup(buttons)
    )

async def create_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    try:
        product_id = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await query.edit_message_text("Commande invalide.")
        return

    with db() as con:
        product = con.execute(
            "SELECT * FROM products WHERE id=? AND active=1", (product_id,)
        ).fetchone()
    if not product:
        await query.edit_message_text("Cet accès n'est plus disponible.")
        return

    try:
        price = await btc_usd_price()
    except Exception:
        log.exception("Impossible de récupérer le cours BTC/USD")
        await query.edit_message_text(
            "Impossible d'obtenir le cours BTC actuellement. Réessaie dans quelques minutes."
        )
        return

    # A unique 1–99 satoshi suffix helps distinguish simultaneous orders.
    with db() as con:
        next_id = con.execute("SELECT COALESCE(MAX(id),0)+1 AS n FROM orders").fetchone()["n"]
    usd = PRICE_USD
    base_btc = usd / price
    unique_offset = Decimal(next_id % 99 + 1) / Decimal("100000000")
    btc_amount = (base_btc + unique_offset).quantize(
        Decimal("0.00000001"), rounding=ROUND_UP
    )

    now = int(time.time())
    expires = now + ORDER_TTL_SECONDS
    user = query.from_user
    with db() as con:
        cur = con.execute(
            """INSERT INTO orders
            (user_id, username, product_id, usd_amount, btc_amount, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user.id, user.username or "", product_id, str(usd),
             fmt_btc(btc_amount), now, expires)
        )
        order_id = cur.lastrowid

    await query.edit_message_text(
        f"🧾 Commande #{order_id}\n"
        f"Produit : {product['title']}\n"
        f"Montant : {usd} USD\n"
        f"À envoyer : {fmt_btc(btc_amount)} BTC\n\n"
        f"Adresse Bitcoin :\n{BTC_ADDRESS}\n\n"
        f"Réseau : Bitcoin natif uniquement.\n"
        f"Expiration : 30 minutes.\n\n"
        "Envoie le montant exact en une seule transaction. "
        "La commande sera marquée payée après détection et confirmation sur la blockchain. "
        "La livraison sera ensuite effectuée manuellement par l'administrateur."
    )
    try:
        await context.bot.send_message(
            ADMIN_ID,
            f"Nouvelle commande #{order_id}\nClient: @{user.username or 'sans_username'} "
            f"(ID {user.id})\nProduit: {product['title']}\n"
            f"Montant attendu: {fmt_btc(btc_amount)} BTC"
        )
    except Exception:
        log.exception("Notification admin impossible")

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Utilise /start pour voir le catalogue.\n"
        "Pour une question sur une commande, contacte le support de la boutique."
    )

async def addproduct(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    raw = update.message.text.partition(" ")[2].strip()
    parts = raw.split("|", 1)
    if not parts[0].strip():
        await update.message.reply_text(
            "Format : /addproduct Nom du produit | Description"
        )
        return
    title = parts[0].strip()
    description = parts[1].strip() if len(parts) > 1 else ""
    with db() as con:
        cur = con.execute(
            "INSERT INTO products(title, description) VALUES (?, ?)",
            (title, description)
        )
        product_id = cur.lastrowid
    await update.message.reply_text(f"Produit #{product_id} ajouté au catalogue.")

async def products_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    products = get_products()
    if not products:
        await update.message.reply_text("Catalogue vide. Ajoute un produit avec /addproduct.")
        return
    await update.message.reply_text(
        "\n".join(f"#{p['id']} — {p['title']} ({p['description']})" for p in products)
    )

async def orders_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    with db() as con:
        rows = con.execute(
            """SELECT o.*, p.title FROM orders o JOIN products p ON p.id=o.product_id
            ORDER BY o.id DESC LIMIT 30"""
        ).fetchall()
    if not rows:
        await update.message.reply_text("Aucune commande.")
        return
    lines = [
        f"#{r['id']} | {r['title']} | {r['status']} | "
        f"{r['btc_amount']} BTC | client {r['user_id']}"
        for r in rows
    ]
    await update.message.reply_text("📋 Dernières commandes\n" + "\n".join(lines))

async def deliver(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    if len(context.args) < 2:
        await update.message.reply_text(
            "Format : /deliver NUMERO_COMMANDE message_ou_lien"
        )
        return
    try:
        order_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Numéro de commande invalide.")
        return
    delivery_text = " ".join(context.args[1:])
    with db() as con:
        order = con.execute(
            "SELECT * FROM orders WHERE id=?", (order_id,)
        ).fetchone()
        if not order or order["status"] != "paid":
            await update.message.reply_text(
                "Commande introuvable ou paiement non confirmé."
            )
            return
        con.execute(
            "UPDATE orders SET status='delivered' WHERE id=?", (order_id,)
        )
    await context.bot.send_message(
        order["user_id"],
        f"✅ Paiement confirmé — commande #{order_id}\n\n"
        f"Voici ton accès :\n{delivery_text}"
    )
    await update.message.reply_text(f"Commande #{order_id} marquée comme livrée.")

async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    with db() as con:
        total = con.execute("SELECT COUNT(*) n FROM orders").fetchone()["n"]
        paid = con.execute(
            "SELECT COUNT(*) n FROM orders WHERE status IN ('paid','delivered')"
        ).fetchone()["n"]
        delivered = con.execute(
            "SELECT COUNT(*) n FROM orders WHERE status='delivered'"
        ).fetchone()["n"]
        revenue = Decimal(str(paid)) * PRICE_USD
    await update.message.reply_text(
        f"📊 FIRE ZONE\nCommandes: {total}\nPayées: {paid}\n"
        f"Livrées: {delivered}\nCA brut confirmé: {revenue} USD"
    )

async def scan_bitcoin(app: Application):
    # mempool.space public Bitcoin Esplora API. Verify availability before production use.
    while True:
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                r = await client.get(f"https://mempool.space/api/address/{BTC_ADDRESS}/txs")
                r.raise_for_status()
                txs = r.json()
                tip_r = await client.get("https://mempool.space/api/blocks/tip/height")
                tip_r.raise_for_status()
                tip_height = int(tip_r.text.strip())

                for tx in txs:
                    txid = tx.get("txid")
                    if not txid:
                        continue
                    with db() as con:
                        already = con.execute(
                            "SELECT 1 FROM seen_txs WHERE txid=?", (txid,)
                        ).fetchone()
                        if already:
                            continue

                    status = tx.get("status", {})
                    block_height = status.get("block_height")
                    confirmations = (
                        tip_height - int(block_height) + 1
                        if status.get("confirmed") and block_height is not None else 0
                    )
                    if confirmations < CONFIRMATIONS_REQUIRED:
                        continue

                    outputs = tx.get("vout", [])
                    received_sats = sum(
                        int(v.get("value", 0))
                        for v in outputs
                        if v.get("scriptpubkey_address") == BTC_ADDRESS
                    )
                    received = Decimal(received_sats) / Decimal("100000000")
                    if received <= 0:
                        continue

                    # Match only exact order amount, with a small tolerance for display precision.
                    with db() as con:
                        pending = con.execute(
                            """SELECT * FROM orders WHERE status='awaiting_payment'
                            AND expires_at >= ? ORDER BY created_at""",
                            (int(time.time()),)
                        ).fetchall()
                        match = None
                        for order in pending:
                            expected = Decimal(order["btc_amount"])
                            if abs(received - expected) <= Decimal("0.00000001"):
                                match = order
                                break
                        if match:
                            con.execute(
                                "UPDATE orders SET status='paid', txid=? WHERE id=?",
                                (txid, match["id"])
                            )
                        con.execute(
                            "INSERT OR IGNORE INTO seen_txs(txid, seen_at) VALUES (?, ?)",
                            (txid, int(time.time()))
                        )
                    if match:
                        try:
                            await app.bot.send_message(
                                ADMIN_ID,
                                f"✅ PAIEMENT BTC CONFIRMÉ\nCommande #{match['id']}\n"
                                f"Client ID: {match['user_id']}\n"
                                f"Montant reçu: {received} BTC\n"
                                f"Confirmations: {confirmations}\nTX: {txid}\n"
                                f"À livrer manuellement avec /deliver {match['id']} VOTRE_LIEN"
                            )
                        except Exception:
                            log.exception("Notification paiement admin impossible")
                        try:
                            await app.bot.send_message(
                                match["user_id"],
                                f"✅ Paiement confirmé pour la commande #{match['id']}.\n"
                                "Ta commande est en cours de préparation. "
                                "La livraison sera effectuée par l'administrateur."
                            )
                        except Exception:
                            log.exception("Notification client impossible")
        except Exception:
            log.exception("Erreur pendant le contrôle de la blockchain Bitcoin")
        await asyncio.sleep(POLL_SECONDS)

async def post_init(app: Application):
    init_db()
    app.create_task(scan_bitcoin(app))

def main():
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("addproduct", addproduct))
    app.add_handler(CommandHandler("products", products_cmd))
    app.add_handler(CommandHandler("orders", orders_cmd))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("deliver", deliver))
    app.add_handler(CallbackQueryHandler(catalog, pattern="^catalog$"))
    app.add_handler(CallbackQueryHandler(create_order, pattern="^buy:"))
    app.run_polling()

if __name__ == "__main__":
    main()
