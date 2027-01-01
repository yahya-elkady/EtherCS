# **EtherCS** 

EtherCS is a prototype peer-to-peer marketplace for CS2 (Counter-Strike 2) items, built with Flask and MySQL.

## Stack
- **Flask (Python)** backend in the `ethercs/` package: `auth`, `listings`, `orders`, `escrow`, `steam`, `catalog`, `admin`.
- **MySQL** for users, assets, listings and transactions.
- **Frontend:** HTML templates, HTML forms and JavaScript.
- **Web3:** a Solidity escrow contract, web3.py and any browser wallet (see [Escrow](#escrow)).
- **[Browser extension](https://github.com/yahya-elkady/EtherCS-Extension)** (separate repo): the My Sales page uses it to send Steam trade offers.

## Features
- Steam OpenID login and inventory fetching.
- List items, edit prices and delete listings.
- Marketplace showing active listings, sorted by price.
- Order states: *AwaitingPayment → Funded → SellerAccepted → OfferSent → InProtection → Released*, or *Refunded*, *Expired*, *Frozen*. Moves are defined in `ethercs/orders/machine.py` and logged in `order_events`.

## Escrow

Money moves through one interface, `ethercs/escrow/payments.py`. `PAYMENT_BACKEND` picks what is behind it.

- **`simulated`** (default): no money exists. Buying works only with `ALLOW_MOCK_PAYMENTS=1`.
- **`chain`**: the USDC escrow contract in [contracts/](contracts/README.md), on a **test network only**
  (Amoy or a local chain; mainnet is refused). The buyer signs one USDC authorisation and needs no POL;
  the server submits it. An order counts as paid or paid out only when the contract says so.

Settings for `chain`: `CHAIN_ID` (80002 or 31337), `CHAIN_RPC_URL`, `ESCROW_ADDRESS`, `USDC_ADDRESS`,
`CHAIN_VERIFIER_KEY` (a test key that holds gas), `CHAIN_BLOCK` (default `finalized`).

The worker compares the contract with the database. If they disagree, new orders stop and admins are
told; after finding the cause, run `flask --app app clear-mismatch`.

Not yet on chain: offers, buy orders and auctions. Only wallets that sign for themselves (EOAs) can be
linked, through the browser's injected wallet; WalletConnect and embedded wallets are not built.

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
