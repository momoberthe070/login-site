const PRICE_USD = 100;
const SATS = 100000000;
const TTL = 1800;

const reply = (data, status = 200) => new Response(JSON.stringify(data), {status, headers:{"content-type":"application/json"}});

async function telegram(env, method, payload) {
  const r = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
    method: "POST", headers: {"content-type":"application/json"}, body: JSON.stringify(payload)
  });
  const data = await r.json();
  if (!r.ok || !data.ok) throw new Error(`Telegram ${method} failed: ${JSON.stringify(data)}`);
  return data.result;
}
const send = (env, chat_id, text, reply_markup) => telegram(env, "sendMessage", {chat_id, text, ...(reply_markup ? {reply_markup} : {})});
const btc = sats => (Number(sats) / SATS).toFixed(8);

async function getProducts(db) {
  const r = await db.prepare("SELECT id,title,description FROM products WHERE active=1 ORDER BY id").all();
  return r.results || [];
}

async function handleMessage(update, env, db) {
  const m = update.message;
  if (!m?.text) return;
  const [raw, ...args] = m.text.trim().split(/\s+/);
  const command = (raw || "").split("@")[0];
  const isAdmin = String(m.from?.id) === String(env.ADMIN_ID);

  if (command === "/start") {
    await send(env, m.chat.id,
      "🔥 Bienvenue sur FIRE ZONE\n\nChoisis un accès dans le catalogue. Prix : 100 USD par accès.\nPaiement accepté : Bitcoin (BTC) uniquement.\nLivraison manuelle après confirmation.",
      {inline_keyboard:[[{text:"🛍 Voir les accès",callback_data:"catalog"}]]});
    return;
  }
  if (command === "/help") {
    await send(env, m.chat.id, "Utilise /start pour voir le catalogue. Pour une question sur une commande, contacte le support.");
    return;
  }
  if (!isAdmin) return;

  if (command === "/addproduct") {
    const [title, description = ""] = args.join(" ").split("|");
    if (!title?.trim()) return send(env, m.chat.id, "Format : /addproduct Nom du produit | Description");
    const r = await db.prepare("INSERT INTO products(title,description) VALUES(?,?)").bind(title.trim(), description.trim()).run();
    return send(env, m.chat.id, `Produit #${r.meta.last_row_id} ajouté.`);
  }
  if (command === "/products") {
    const ps = await getProducts(db);
    return send(env, m.chat.id, ps.length ? ps.map(p=>`#${p.id} — ${p.title} (${p.description||""})`).join("\n") : "Catalogue vide. Utilise /addproduct.");
  }
  if (command === "/orders") {
    const r = await db.prepare("SELECT o.id,o.status,o.btc_sats,o.user_id,p.title FROM orders o JOIN products p ON p.id=o.product_id ORDER BY o.id DESC LIMIT 30").all();
    const rows = r.results || [];
    return send(env, m.chat.id, rows.length ? "📋 Dernières commandes\n"+rows.map(o=>`#${o.id} | ${o.title} | ${o.status} | ${btc(o.btc_sats)} BTC | client ${o.user_id}`).join("\n") : "Aucune commande.");
  }
  if (command === "/stats") {
    const s = await db.prepare("SELECT COUNT(*) total,SUM(status IN ('paid','delivered')) paid,SUM(status='delivered') delivered FROM orders").first();
    const paid = Number(s.paid || 0);
    return send(env, m.chat.id, `📊 FIRE ZONE\nCommandes: ${s.total||0}\nPayées: ${paid}\nLivrées: ${s.delivered||0}\nCA brut confirmé: ${paid*PRICE_USD} USD`);
  }
  if (command === "/deliver") {
    if (args.length < 2) return send(env, m.chat.id, "Format : /deliver NUMERO_COMMANDE lien-ou-message");
    const id = Number(args[0]);
    const order = await db.prepare("SELECT * FROM orders WHERE id=?").bind(id).first();
    if (!order || order.status !== "paid") return send(env, m.chat.id, "Commande introuvable ou paiement non confirmé.");
    const access = args.slice(1).join(" ");
    await send(env, order.user_id, `✅ Paiement confirmé — commande #${id}\n\nVoici ton accès :\n${access}`);
    await db.prepare("UPDATE orders SET status='delivered' WHERE id=?").bind(id).run();
    return send(env, m.chat.id, `Commande #${id} marquée comme livrée.`);
  }
}

async function handleCallback(q, env, db) {
  await telegram(env, "answerCallbackQuery", {callback_query_id:q.id});
  const chat_id = q.message.chat.id, message_id = q.message.message_id;
  if (q.data === "catalog") {
    const ps = await getProducts(db);
    if (!ps.length) return telegram(env,"editMessageText",{chat_id,message_id,text:"Le catalogue est momentanément vide."});
    const keyboard = ps.map(p=>[{text:`${p.title} — ${PRICE_USD} USD`,callback_data:`buy:${p.id}`}]);
    return telegram(env,"editMessageText",{chat_id,message_id,text:"🔥 FIRE ZONE — Catalogue\n\nSélectionne un accès :",reply_markup:{inline_keyboard:keyboard}});
  }
  const match = /^buy:(\d+)$/.exec(q.data || "");
  if (!match) return;
  const product = await db.prepare("SELECT id,title FROM products WHERE id=? AND active=1").bind(Number(match[1])).first();
  if (!product) return telegram(env,"editMessageText",{chat_id,message_id,text:"Cet accès n'est plus disponible."});
  const quote = await fetch("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd");
  if (!quote.ok) return telegram(env,"editMessageText",{chat_id,message_id,text:"Cours BTC indisponible. Réessaie plus tard."});
  const price = Number((await quote.json()).bitcoin?.usd);
  if (!Number.isFinite(price) || price <= 0) throw new Error("Invalid BTC quote");
  const next = await db.prepare("SELECT COALESCE(MAX(id),0)+1 n FROM orders").first();
  const id = Number(next.n), amount = Math.ceil(PRICE_USD/price*SATS)+(id%99+1);
  const now = Math.floor(Date.now()/1000);
  await db.prepare("INSERT INTO orders(user_id,username,product_id,usd_amount,btc_sats,created_at,expires_at,status) VALUES(?,?,?,?,?,?,?,'awaiting_payment')")
    .bind(String(q.from.id),q.from.username||"",product.id,String(PRICE_USD),amount,now,now+TTL).run();
  await telegram(env,"editMessageText",{chat_id,message_id,text:
    `🧾 Commande #${id}\nProduit : ${product.title}\nMontant : ${PRICE_USD} USD\nÀ envoyer : ${btc(amount)} BTC\n\nAdresse Bitcoin :\n${env.BTC_ADDRESS}\n\nRéseau : Bitcoin natif uniquement.\nExpiration : 30 minutes.\n\nEnvoie le montant exact en une seule transaction. La commande sera marquée payée après deux confirmations. La livraison sera ensuite effectuée manuellement par l'administrateur.`});
  try { await send(env,env.ADMIN_ID,`Nouvelle commande #${id}\nClient ID: ${q.from.id}\nProduit: ${product.title}\nMontant attendu: ${btc(amount)} BTC`); } catch(e) { console.error(e); }
}

async function processUpdate(request, env, db) {
  const update = await request.json();
  if (update.callback_query) return handleCallback(update.callback_query,env,db);
  return handleMessage(update,env,db);
}

async function scanBitcoin(env, db) {
  const [tr, tip] = await Promise.all([
    fetch(`https://mempool.space/api/address/${env.BTC_ADDRESS}/txs`),
    fetch("https://mempool.space/api/blocks/tip/height")
  ]);
  if (!tr.ok || !tip.ok) throw new Error("mempool.space API unavailable");
  const txs = await tr.json(), height = Number((await tip.text()).trim()), now = Math.floor(Date.now()/1000);
  for (const tx of txs) {
    if (!tx.txid) continue;
    const seen = await db.prepare("SELECT txid FROM seen_txs WHERE txid=?").bind(tx.txid).first();
    if (seen) continue;
    const st = tx.status || {};
    const conf = st.confirmed && st.block_height ? height-Number(st.block_height)+1 : 0;
    if (conf < Number(env.CONFIRMATIONS_REQUIRED || 2)) continue;
    const received = (tx.vout||[]).reduce((sum,v)=>sum+(v.scriptpubkey_address===env.BTC_ADDRESS?Number(v.value||0):0),0);
    if (received <= 0) continue;
    const pending = await db.prepare("SELECT * FROM orders WHERE status='awaiting_payment' AND expires_at>=? ORDER BY created_at").bind(now).all();
    const order = (pending.results||[]).find(o=>Math.abs(received-Number(o.btc_sats))<=1);
    if (order) {
      const changed = await db.prepare("UPDATE orders SET status='paid',txid=? WHERE id=? AND status='awaiting_payment'").bind(tx.txid,order.id).run();
      if (changed.meta.changes) {
        await send(env,env.ADMIN_ID,`✅ PAIEMENT BTC CONFIRMÉ\nCommande #${order.id}\nClient ID: ${order.user_id}\nMontant reçu: ${btc(received)} BTC\nConfirmations: ${conf}\nTX: ${tx.txid}\nÀ livrer manuellement avec /deliver ${order.id} VOTRE_LIEN`);
        await send(env,order.user_id,`✅ Paiement confirmé pour la commande #${order.id}.\nTa commande est en préparation. La livraison sera effectuée par l'administrateur.`);
      }
    }
    await db.prepare("INSERT OR IGNORE INTO seen_txs(txid,seen_at) VALUES(?,?)").bind(tx.txid,now).run();
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/") return new Response("FIRE_ZONE Worker is running.");
    if (request.method === "GET" && url.pathname === "/register-webhook") {
      if (!env.SETUP_KEY || url.searchParams.get("key") !== env.SETUP_KEY) return new Response("Unauthorized",{status:401});
      const webhook = `${url.origin}/telegram/${env.WEBHOOK_PATH}`;
      const try {
  const result = await telegram(env,"setWebhook",{
    url:webhook,
    secret_token:env.TELEGRAM_WEBHOOK_SECRET,
    allowed_updates:["message","callback_query"]
  });
  return reply({ok:true,webhook,result});
} catch(e) {
  console.error("WEBHOOK ERROR:", e);
  return reply({ok:false,error:String(e.message || e)},500);
});
    }
    if (request.method === "POST" && url.pathname === `/telegram/${env.WEBHOOK_PATH}`) {
      if (request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.TELEGRAM_WEBHOOK_SECRET) return new Response("Unauthorized",{status:401});
      try { await processUpdate(request,env,env.DB); return reply({ok:true}); }
      catch(e) { console.error("Telegram update error",e); return reply({ok:false},500); }
    }
    return new Response("Not found",{status:404});
  },
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(scanBitcoin(env,env.DB).catch(e=>console.error("BTC scan failed",e)));
  }
};
