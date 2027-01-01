# **EtherCS** 

EtherCS is a prototype peer-to-peer marketplace for CS2 (Counter-Strike 2) items, built with Flask and MySQL.

## Stack
- **Flask (Python)** backend, with the `.py` files at the root.
- **MySQL** for users, assets, listings and transactions.
- **Frontend:** HTML templates, HTML forms and JavaScript.
- **Web3:** web3.py and MetaMask (see [Escrow](#escrow)).
- **[Browser extension](https://github.com/yahya-elkady/EtherCS-Extension)** (separate repo): the My Sales page uses it to send Steam trade offers.

## Features
- Steam OpenID login and inventory fetching.
- List items, edit prices and delete listings.
- Marketplace showing active listings, sorted by price.
- Transaction statuses: *PendingAcceptance → AwaitingSellerAction → TradeSent → Success / Failed*.

## Escrow

Escrow is not part of checkout yet.

**Prototyped**
- **Contract:** `app_web3.py` holds its ABI and address (chain ID 137, Polygon). The Solidity source is not in this repo.
- **web3.py functions:** balance lookup, `markSuccess`, `markFailed` and `withdrawFees`. The app does not import them, and there is none for `initiateTransaction`.
- **MetaMask:** the Settings page connects a wallet and saves its address.

**Not connected yet**
- Checkout uses a mock payment that always succeeds. The server does not verify any payment and records a placeholder transaction hash.

## Setup

You need Python 3.12+ and a MySQL database.

1. Install the dependencies. `pywin32` is Windows-only, so on macOS or Linux delete its line from `requirements.txt` first. `mysqlclient` may need the MySQL client libraries.

   ```bash
   pip install -r requirements.txt
   ```

2. Create a `.env` file in the root with these variables:
   - `DB_URI` (SQLAlchemy database URI)
   - `SECRET_KEY`
   - `FERNET_KEY` (a Fernet encryption key)
   - `STEAM_API_KEY`
   - `PRIVATE_KEY` and `INFURA_URL` (only for `app_web3.py`)

3. Create the log folder.

   ```bash
   mkdir logs
   ```

4. Steam login redirects to `http://ethercs.com:3000`, so for local use point `ethercs.com` to `127.0.0.1` in your hosts file.

5. Start the app and open `http://ethercs.com:3000`.

   ```bash
   python app.py
   ```

Tables are created on startup. The `assets` table starts empty, and items can't be listed until it is filled. This repo has no script that runs the import.
