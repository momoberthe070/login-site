# FIRE ZONE — bot Telegram (prototype)

Configuration prévue :
- prix fixe : **100 USD par accès** ;
- paiement **Bitcoin (BTC) uniquement** ;
- adresse de réception : `bc1qtekpr48lpwjj8tv0pf0cjfd5gy8dnuvyk4emrr` ;
- conversion indicative USD/BTC via CoinGecko ;
- détection des transactions via l’API publique Esplora de mempool.space ;
- seuil de confirmation configuré à 2 ;
- livraison manuelle par l’administrateur ;
- catalogue et commandes stockés dans SQLite.

## Avertissement important

Ce code est un prototype, pas un système de paiement audité. Ne l’utilisez pas pour accepter de vrais paiements avant des tests complets et une revue indépendante. Les API publiques peuvent être indisponibles ou limiter les requêtes. Le taux USD/BTC est indicatif et peut varier entre la création de la commande et l’envoi du paiement.

Toutes les commandes utilisent la même adresse BTC. Le bot ajoute un petit décalage en satoshis pour différencier les montants, mais cela ne garantit pas une attribution sans erreur, notamment en cas de paiements simultanés ou de paiement fractionné. Pour une activité réelle, privilégiez une adresse unique par commande ou un prestataire de paiement reconnu. Vérifiez chaque paiement dans un explorateur indépendant.

Ne mettez jamais de clé privée ou de phrase de récupération dans le bot, GitHub ou les variables d’environnement. Seule une adresse publique de réception est nécessaire.

## Variables d’environnement

Copiez `env.example.txt` dans les variables d’environnement de l’hébergeur et renseignez le vrai `BOT_TOKEN` de BotFather. Ne publiez jamais un fichier `.env` contenant un vrai token.

- `BOT_TOKEN` : token Telegram secret.
- `ADMIN_ID` : identifiant Telegram de l’administrateur.
- `BTC_ADDRESS` : adresse publique de réception Bitcoin.
- `PRICE_USD=100` : prix fixe par accès.
- `POLL_SECONDS=20` : intervalle de vérification.
- `CONFIRMATIONS_REQUIRED=2` : confirmations exigées.
- `DB_PATH=fire_zone.sqlite3` : fichier SQLite.

## Installation locale

Python 3.11 ou plus récent :

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows
.venv\Scripts\activate
pip install -r requirements.txt
python bot.py
```

Le bot utilise `python-telegram-bot` en mode polling. Il doit donc tourner sur un hébergement qui accepte un processus Python persistant. Un stockage persistant est nécessaire pour conserver la base SQLite. Un Cloudflare Worker standard n’exécute pas directement ce programme Python en polling sans adaptation en webhook/architecture compatible.

## Commandes administrateur

- `/addproduct Nom du produit | Description` — ajoute un produit.
- `/products` — affiche le catalogue.
- `/orders` — affiche les 30 dernières commandes.
- `/stats` — statistiques.
- `/deliver NUMERO_COMMANDE lien-ou-message` — livre manuellement une commande payée.

Seul l’identifiant configuré dans `ADMIN_ID` peut utiliser ces commandes.
