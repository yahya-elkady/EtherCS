# For the auditor and security tester

## Scope
1. `contracts/src/` (about 300 lines). Notes and known weaknesses: `contracts/README.md`.
2. The server's use of it: `ethercs/escrow/`, `ethercs/orders/`.
3. The web application: sign-in (`ethercs/auth/`), CSRF and rate limits (`ethercs/security.py`), staff
   panel (`ethercs/support/`), API keys (`ethercs/trading/routes.py`).
4. The browser extension (separate repository).

## Reproduce
`contracts/README.md` for the contract and local chain; `README.md` and `DEPLOY.md` for the app.

## What we most want attacked
- Any way to get money to an address that is not the order's buyer, seller or fee address.
- Any way to have an order counted as paid without the contract holding the money.
- Any way to be paid for an item that was not delivered, or was reversed.
- What each of a stolen verifier key, guardian key, server, database or Steam API key allows.

## Done so far
Unit, fuzz and invariant tests. No static analyser, no external review, no load test.
