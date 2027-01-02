# **EtherCS** 

EtherCS is a prototype peer-to-peer marketplace for CS2 (Counter-Strike 2) items, built with Flask and MySQL.

## Stack
- **Flask (Python)** backend in the `ethercs/` package: `auth`, `listings`, `orders`, `escrow`, `steam`, `catalog`, `admin`.
- **MySQL** for users, assets, listings and transactions.
- **Frontend:** HTML templates, HTML forms and JavaScript.
- **Web3:** web3.py and MetaMask (see [Escrow](#escrow)).
- **[Browser extension](https://github.com/yahya-elkady/EtherCS-Extension)** (separate repo): the My Sales page uses it to send Steam trade offers.

## Features
- Steam OpenID login and inventory fetching.
- List items, edit prices and delete listings.
- Marketplace showing active listings, sorted by price.
- Order states: *AwaitingPayment → Funded → SellerAccepted → OfferSent → InProtection → Released*, or *Refunded*, *Expired*, *Frozen*. Moves are defined in `ethercs/orders/machine.py` and logged in `order_events`.

## Escrow

Escrow is not part of checkout yet.

**Prototyped**
- **Contract:** `ethercs/escrow/chain.py` holds its ABI and address (chain ID 137, Polygon). The Solidity source is not in this repo.
- **web3.py functions:** balance lookup, `markSuccess`, `markFailed` and `withdrawFees`. The app does not import them, and there is none for `initiateTransaction`.
- **MetaMask:** the Settings page connects a wallet and saves its address.

**Not connected yet**
- The server cannot verify payments yet, so purchases are refused unless `ALLOW_MOCK_PAYMENTS=1` is set. Mock purchases record a placeholder transaction hash.

## Trade verification

A sale is settled only after the server reads the trade offer from Steam with the seller's Web API key (saved in Settings).

## Run with Docker

```bash
docker compose up
```

Open `http://localhost:3000`. The database is migrated and four sample listings are added. Keys are generated into a Docker volume.

Optional, from your shell: `ETHERCS_STEAM_API_KEY` (needed to finish a Steam login), `ETHERCS_MOCK_PAYMENTS=1` (lets Buy succeed), `ETHERCS_PORT`.

## Run without Docker

You need Python 3.12+ and a MySQL database. Redis is optional: without `REDIS_URL`, values are cached in memory.

1. Install: `pip install -r requirements-dev.txt`
2. Create `.env` in the root with `DB_URI`, `SECRET_KEY`, `FERNET_KEY` and `STEAM_API_KEY`.
3. Create the tables: `flask --app app db upgrade`
4. Fill the item catalogue: `flask --app app catalog import` (or `--file all.json`). Items can't be listed until it is filled.
5. Point `ethercs.com` to `127.0.0.1` in your hosts file, or set `BASE_URL`.
6. Start: `python app.py`, then open `http://ethercs.com:3000`.
7. Run the worker: `flask --app app worker`. It applies order deadlines and checks trade offers with each seller's API key.

## Orders

```bash
flask --app app orders history 1
```

`flask --app app orders freeze 1 --reason "..."` stops an order, and `orders resolve 1 release` or `refund` (with `--reason`) decides it.

## Settings

| Variable | Meaning |
|---|---|
| `APP_ENV` | `development` (default), `staging`, `production` or `test`. Staging and production require https, Redis and all secrets |
| `BASE_URL` | The site's address, used for Steam login |
| `REDIS_URL` | Cache, rate limits and the worker lock |
| `DEVELOPER_IDS` | Comma-separated user IDs that may open `/debug` in development |
| `ALLOW_MOCK_PAYMENTS` | `1` lets Buy succeed with a simulated payment. Ignored in production |
| `LOG_FILE` | Defaults to `logs/app.log`; `-` logs to the console |

## Tests

```bash
pytest
```

```bash
ruff check .
```

After changing `ethercs/models.py`, add a migration with `flask --app app db migrate -m "what changed"`.

## Browser extension

The extension lives in its own repository. Set `EXTENSION_ID` if yours differs from the unpacked development ID. Sellers without it can send the offer by hand from My Sales.

## Staff and alerts

Give a user a staff role with `flask --app app make-staff <user-id> admin` (or `support`, or `none`).
The panel is at `/admin`. Support staff can freeze orders and decide cases; only admins can ban,
clear strikes and set roles. Every staff action is logged.

Email alerts need `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD` and `MAIL_FROM` in `.env`.
Leave `SMTP_HOST` empty to turn email off. Discord alerts need no setting here.

## Deploying

See [DEPLOY.md](DEPLOY.md) and what still blocks a launch in [SHIP_CHECKLIST.md](SHIP_CHECKLIST.md).
