# Progress

The plan is `..\ETHERCS_PLAN.md` (one folder above this repo, not in git).
Order: 1, 2, 3, 6, 7, 8, 9, 10, 11. Steps 4, 5 and 12 wait for your go-ahead.

| Step | State | Branch |
|---|---|---|
| 1. Close the holes | Done (one bullet held, question 1) | `step-1-close-holes` |
| 2. Foundation | Built; no CI run has appeared | `step-2-foundation` |
| 3. Order state machine | Done | `step-3-order-states` |
| 6. Prove the trade | Stage 1 built; needs two Steam test accounts | `step-6-prove-trade` |
| 7. Extension and seller flow | Built; needs a browser test with real accounts and store releases | `step-7-rebuild` (both repos) |
| 8. Item data | Built; needs 100 real items compared with the game | `step-8-item-data` |
| 9. Design and every page | Built; the 30-second test needs a person | `step-9-design` |
| 10. Trading tools | Done with simulated payments | `step-10-trading-tools` |
| 11. Trust and support | Done with simulated payments | `step-11-trust-support` |

Each step's branch is pushed to `origin` when the step ends (asked on 31 December 2026). Nothing is merged. Each step's branch starts from the previous step's branch.

## Extra requirements (added 31 December 2026)

**Frontend, in Step 9:** redesign every page, not only the market. First write `DESIGN.md` with colors, type, spacing and shared components, then use it everywhere. Dark theme, item images as the focus, works on phone and desktop. Every page needs loading, empty and error states. Check each page in a real browser at phone and desktop widths, and save screenshots. Do not copy another site's design.

**Final check, after Step 11:** production Docker setup, HTTPS settings, backups, error monitoring and `DEPLOY.md`. Test the full flow in a browser from login to completed order, with a fake Steam login that exists in test mode only. Then write `SHIP_CHECKLIST.md` listing what still blocks a real launch.

## Step 1: close the holes (31 December 2026)

**Changed**
- Only the seller can change a listing (403 otherwise). Delete marks it `Removed`.
- Item details come from the seller's Steam inventory. Only `steam://` inspect links. Prices use `Decimal`.
- Buying: `Active` listings only, not your own, trade link required, one winner. A conditional update locks the row, in place of `SELECT … FOR UPDATE`.
- Payments are simulated in `app_payments.py` (start, confirm, refund, release). Buy is refused unless `ALLOW_MOCK_PAYMENTS=1`.
- Trades move forward only. A sale settles from the offer Steam returns, not from what the browser says.
- Steam login checks `return_to`, `op_endpoint`, `claimed_id` and accepts each response once.
- CSRF tokens, rate limit (30 writes a minute), cookie flags, debug off, localhost only.
- Timestamps are set when a row is written. `raw_transaction` fixed.
- `BASE_URL` can be set in the environment. Cookies become `Secure` when it is https.

**Tests:** `venv\Scripts\python.exe -m unittest discover tests` ran 29, all passed.
The 16 tests in `tests/test_section4_bugs.py` were also run on the old code (`5020c36`): all 16 failed (15 failures, 1 error).
"Done when" is met.

**Database:** restarting the app added two empty tables to your local database, `used_nonces` and `simulated_payments`. Step 2's baseline migration has to include them.

**Needs you (real Steam accounts)**
- Sign out and in again.
- Save your trade link and Steam API key in Settings, then list, edit and delete one item.
- A full sale with a second account as buyer: set `ALLOW_MOCK_PAYMENTS=1`, reload the extension, buy, accept, send, accept on Steam. The offer check has never run against live Steam.

**Outside this repo:** in `EtherCS Web Extension`, `services/EtherCSAPI.js` has a one-line uncommitted fix (send the login cookie). Your own uncommitted change to `background.js` is untouched. Step 7 will need both sorted.

**Worth knowing**
- `app_web3.py` can now sign and send, and it is still set to Polygon mainnet (chain 137). Nothing in the app imports it. Step 5 removes it.
- A seller who records a wrong offer ID leaves the sale stuck in `TradeSent`. Step 3 adds the deadlines that fix this.
- The rate limit and its counters live in one process. Step 2 brings Redis.

## Step 2: foundation (31 December 2026)

**Changed**
- Code moved into `ethercs/`, one blueprint per area. `app.py` only starts it.
- Settings per environment (`APP_ENV`). `BASE_URL` and `DEVELOPER_IDS` come from the environment.
- One tracked baseline migration; `db.create_all()` removed. It reuses revision `8a7ca252a1ae`, and a read-only comparison showed your database matches the models, so it needs no action.
- Inventory: every page is read, cached for 2 minutes, and all Steam calls pause after a rate limit.
- `flask worker` checks sent trades on a timer. Redis holds the cache, rate limits and worker lock.
- `flask catalog import` and `flask seed`. Docker Compose, ruff, GitHub Actions. `web3.js` removed.

**Tests:** 37 passed, ruff clean. The baseline was applied, checked, downgraded and reapplied on a scratch MySQL. `docker compose up` served the market with four sample items. The old-code comparison for Step 1 no longer runs against the new layout; it was checked at `bcd285b`.

**Not met yet:** "every push runs the tests". The branches are pushed, but GitHub showed no workflow run. Check the repository's Actions tab and enable Actions if it is off. The workflow is in `.github/workflows/ci.yml`.

**Changes on your machine**
- The old migration files, including 8 that were never in git, are in `..\old_migrations`.
- `app_misc.py` is untouched but no longer runs, because it imports the old modules. `flask catalog import` replaces it. That new importer is in git.
- `DEVELOPER_IDS` is empty unless you set it, so `/debug` is closed.
- `redis`, `pytest` and `ruff` are installed in `venv`. Docker Desktop was started.

**Worth knowing**
- `python app.py` does not start the worker. If you run it, it calls Steam with sellers' saved API keys.
- Without `REDIS_URL`, the cache and rate limits live in one process.

## Step 3: order state machine (1 January 2027)

**Changed**
- `orders` and append-only `order_events` replace `transactions`. Only `ethercs/orders/machine.py` changes a status, and only the payment interface can set Funded, Released or Refunded.
- A reported offer ID changes nothing until Steam confirms the offer, item and buyer. A wrong one is cleared so the seller can report another.
- Deadlines: 15 minutes to pay, 12 hours from payment to send, 8 days of protection, 30 days of freeze. The worker applies them.
- Release needs Steam to confirm the offer again. If Steam stays silent for 3 days past a deadline, the order is frozen, not paid or refunded blind.
- `flask orders history`, `freeze` and `resolve`.

**Choices I made where the plan was silent**
- A new `Expired` state for unpaid orders.
- Accepting a sale now requires the seller's Steam API key, or delivery could not be verified.
- After a refund the item goes back on sale only if the offer was declined or expired. If the seller did not deliver or reversed, the listing is removed.

**Tests:** 53 passed, ruff clean. Every allowed move, every other combination refused, and 150 random runs of 60 messages each kept the history, money and listing consistent. "Done when" is met. The migration was applied with sample old sales, checked, downgraded and reapplied on a scratch MySQL.

**Your database is upgraded** (31 December 2026). Your one old sale, already a success, is in `orders` as `Released`; listings are unchanged and `transactions` is kept. A backup from just before is in `..\backups`.

**Limit until Step 6:** Steam's offer still looks accepted after a reversal, so this code can miss one. Money is simulated.

## Step 6: prove the trade (31 December 2026)

**Changed**
- After an offer is accepted the server watches the trade with `GetTradeStatus`, not only the offer. A reversal refunds the buyer and immediately checks both parties' other protected orders.
- Release needs the offer still accepted and the trade complete. Silence freezes the order after 3 days.
- If the item was seen in the buyer's inventory and then leaves it while protected, the order is frozen.
- A buyer can report "never arrived" or "reversed"; if Steam still says delivered, the order is frozen.
- Tests can no longer reach the real Steam.

**Tests:** 62 passed, including sale, decline, expiry and a day-6 reversal against a pretend Steam.

**Not done, needs you**
- Run a sale, decline, expiry and day-6 reversal with two real accounts. Check that a reversed trade really shows status 12, and whether a protected item appears in the buyer's public inventory.
- Stages 2 (TLSNotary) and 3 (independent verifiers) are not built. The plan allows stage 1 on testnet only, so they block real money.
- Matching float and seed on the delivered item follows Step 8.

## Step 7: extension (31 December 2026)

**Changed**
- The page can only name an order. The extension fetches it from EtherCS, shows item and buyer in its own window, fetches it again on Send and sends exactly one item.
- The three section 4 bugs are fixed, the Steam access token is kept in memory and never logged, and messages are accepted only from the site.
- Popup with order status; buyers are warned if an incoming offer does not match.
- `node scripts/build.mjs` makes HTTPS-only Chrome and Firefox builds.
- Sellers can send by hand (phone, no extension) and paste the offer number. Steam still has to confirm it.

**Tests:** 66 server tests and 6 extension tests passed.

**Not done, needs you**
- Reload the unpacked extension and complete one real sale. Check that the extension's requests carry your EtherCS login.
- Chrome Web Store and Firefox Add-ons releases need your developer accounts. Then set `EXTENSION_ID`.
- The Firefox build has not been run in Firefox.
- "A seller completes a sale without reading instructions" needs a real person.
- Your own uncommitted line in the extension's `background.js` is still uncommitted.

## Step 8: item data (31 December 2026)

**Changed**
- Listings keep float, paint seed, paint index, Doppler phase, wear, StatTrak, souvenir, stickers and charms, read from Steam's inventory "asset properties" and the item certificate. Nothing comes from the form.
- Inspect links have their blanks filled; a link that cannot be completed is dropped.
- The catalogue import now updates changed items. `CATALOG_REFRESH=1` lets the worker run it daily.
- Every released order is recorded in `sales`; the suggested price uses the median of the last 20, else the cheapest listing.
- A delivered item whose float or seed differs from the listing freezes the order.

**Tests:** 77 passed. Migration upgraded, downgraded and checked on a scratch MySQL.

**Not done, needs you**
- Compare float and seed with the game on 100 items ("Done when"). The certificate format and property IDs come from community sources, not Valve, and have not been checked against a live inventory.
- Existing listings have no item data; relist them.
- A licensed price feed needs an account with a provider.

## Step 9: design and pages (31 December 2026)

**Changed**
- `DESIGN.md` and a new stylesheet; every page rebuilt on them, with loading, empty and error states.
- Market search and filters kept in the URL, item and listing pages with price history and seller record, sell page for many items with suggested price and amount received, order page with a timeline, home page with held-versus-owed totals, cart and watchlist.
- A seller fee of 1.5% (`FEE_BPS`), fixed when an order is placed. This follows the plan's suggestion; say if you want another.
- No TypeScript or Vite: no page needed it.

**Screenshots:** `docs/screenshots/`, every page at 390 and 1280 pixels wide. They use a pretend Steam and drawn placeholder items (`python scripts/demo_server.py`, then `node scripts/screenshots.mjs`).

**Tests:** 86 passed. The screenshot run found no sideways scrolling, unlabelled fields, script errors or pages over 2 seconds.

**Not done, needs you**
- Time someone finding a 0.15–0.18 AK-47 Redline on a phone.
- Check the pages with your own inventory and real item images.
- Screen reader testing.

## Step 10: trading tools (31 December 2026)

**Changed**
- Price offers (24 hours, nothing paid until accepted), buy orders, watch alerts and saved searches, seller shop, bulk price changes, a read-only API with keys, and auctions.
- Every sale still becomes an ordinary order, and money only moves through the one payment interface. Auction bids are held while leading and returned when outbid; a bid in the last 5 minutes extends the auction.

**Tests:** 99 passed. "Done when" (same order states, one way of moving money) is met.

**For Step 5:** on chain, an offer becomes a signed USDC authorisation, and held auction bids need their own contract support, which the plan's contract does not have yet.

## Step 11: trust and support (31 December 2026)

**Changed**
- Notifications on the site, and by email or Discord once a user sets them (sent by the worker).
- Strikes for paid orders not accepted or sent in 90 days: warning, then 3 listings at most, then selling closes.
- Cases: opening one freezes the order, collects the evidence and gives staff 72 hours. Staff can only pay that order's seller or refund its buyer, must give a reason, and cannot decide their own order.
- Staff panel with support and admin roles and an append-only action log.
- Scam protection: official address and warnings in Settings and on orders; payouts wait 72 hours after a wallet change.

**Tests:** 111 passed, including a dispute from complaint to decision through the site only ("Done when" is met). Migration up and down on MySQL is clean. Screenshots of the new pages are in `docs/screenshots/`.

**Needs you:** an SMTP account for email (`SMTP_*` in `.env`); a real Discord webhook to try; decide who has staff roles; confirm the 72-hour decision time and the strike limits (1, 2, 3).

## Final check (31 December 2026), branch `final-check`

**Changed**
- `docker-compose.prod.yml` with Caddy (HTTPS), daily backups, health check, security headers, optional Sentry (`sentry-sdk` added to requirements).
- `DEPLOY.md`, `SHIP_CHECKLIST.md`, and `scripts/e2e.mjs`.

**Tests:** 114 passed. The production stack ran locally over HTTPS: health 200, http redirected, signed-out same-site POST 401, cross-site POST 403; a backup was made and restored; then the test containers and volumes were removed. The browser test took one sale from sign-in to complete (screenshots `docs/screenshots/flow-*.jpg`). Nothing was deployed.

## Step 4: escrow contract (31 December 2026), branch `step-4-contract`

**Changed:** `contracts/` with `EtherCSEscrow.sol` as the plan describes it (Foundry, OpenZeppelin 5.7.0, forge-std 1.9.7, fetched at fixed commits by `install.sh`; Docker image `ghcr.io/foundry-rs/foundry:stable`, solc 0.8.30). An Amoy deploy script, a CI job, and notes for an auditor in `contracts/README.md`.

**Tests:** 23 passed (unit, fuzz and two invariants), 97% of the contract's lines. USDC is a stand-in.

**Not met:** "verified source is live on the Amoy testnet". I have not deployed anything.

**Needs you:** a funded Amoy key, a guardian multisig, a verifier address and a fee address; then the command in `contracts/README.md`.

## Step 5: wallets and payments (31 December 2026), branch `step-5-wallets`

**Changed**
- Wallets are linked by signing a message (EIP-4361); saving any text is gone.
- `PAYMENT_BACKEND=chain`: the seller signs the listing, the buyer signs one USDC authorisation, the server submits it and pays the gas. Item ownership is checked just before.
- The worker reads contract state at finalized blocks (instead of following events: same result, nothing to lose on restart), resends stored payments, marks deliveries, follows on-chain exits, and stops new orders if the contract and database disagree.
- The old `app_web3` code is gone. Mainnet is refused.

**Tests:** all pass, 9 of them against a local chain: a buyer with no gas pays, a closed tab or failed send loses nothing, forged signatures create no paid order. The wallet pages were clicked through in a browser against the same chain.

**Not met:** "Done when" says testnet. Nothing has been sent to Amoy.

**Limits:** offers, buy orders and auctions are off in chain mode; no WalletConnect or embedded wallet; keys come from the environment, not a key management service; smart-contract wallets cannot be linked.

**Needs you:** deploy to Amoy (`contracts/README.md`), a test RPC address and a funded test key; then try a real wallet. Old `PRIVATE_KEY` and `INFURA_URL` lines in `.env` are no longer used.

## Step 12: launch preparation (31 December 2026), branch `step-12-launch`

**Changed:** caps on one order and on total money held (`ORDER_LIMIT`, `HELD_LIMIT`; production defaults 50 and 2000), and `docs/launch/`: gates, questions for a lawyer, audit scope, recovery runbook.

**Not met, and cannot be by me:** legal advice, an independent audit, the testnet and beta gates, a rehearsed recovery plan.

## Questions for you

1. **Steam API key setting.** Step 1 says to delete it because nothing used it. The server now uses it to verify offers, so I kept it. My suggestion: delete it in Step 6, when the extension-based check replaces it. Is that all right, or should it go now (sales then cannot settle until Step 6)?
2. **The plan file.** Should I copy `ETHERCS_PLAN.md` into the repo so it is versioned with the work?

## Black and gold design (branch `design-black-gold`, on top of `step-12-launch`)

- `DESIGN.md` replaced with the new design system and applied: palette, cards, filtering in place, "Load more", loading placeholders, submit buttons, timed-out purchases, order page.
- New endpoint `GET /api/listing-order/<listing id>`, used after a purchase that timed out.
- Not checked: the wallet payment timeout against a local chain, a screen reader, and a real phone.
