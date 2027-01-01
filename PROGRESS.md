# Progress

The plan is `..\ETHERCS_PLAN.md` (one folder above this repo, not in git).
Order: 1, 2, 3, 6, 7, 8, 9, 10, 11. Steps 4, 5 and 12 wait for your go-ahead.

| Step | State | Branch |
|---|---|---|
| 1. Close the holes | Done (one bullet held, question 1) | `step-1-close-holes` |
| 2. Foundation | Built; CI has not run (nothing is pushed) | `step-2-foundation` |
| 3. Order state machine | Next | – |
| 6, 7, 8, 9, 10, 11 | Not started | – |

Nothing is pushed or merged. Each step's branch starts from the previous step's branch.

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

**Not met yet:** "every push runs the tests" needs a push. The workflow is in `.github/workflows/ci.yml`.

**Changes on your machine**
- The old migration files, including 8 that were never in git, are in `..\old_migrations`.
- `app_misc.py` is untouched but no longer runs, because it imports the old modules. `flask catalog import` replaces it. That new importer is in git.
- `DEVELOPER_IDS` is empty unless you set it, so `/debug` is closed.
- `redis`, `pytest` and `ruff` are installed in `venv`. Docker Desktop was started.

**Worth knowing**
- `python app.py` does not start the worker. If you run it, it calls Steam with sellers' saved API keys.
- Without `REDIS_URL`, the cache and rate limits live in one process.

## Questions for you

1. **Steam API key setting.** Step 1 says to delete it because nothing used it. The server now uses it to verify offers, so I kept it. My suggestion: delete it in Step 6, when the extension-based check replaces it. Is that all right, or should it go now (sales then cannot settle until Step 6)?
2. **The plan file.** Should I copy `ETHERCS_PLAN.md` into the repo so it is versioned with the work?
