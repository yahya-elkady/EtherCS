# Progress

The plan is `..\ETHERCS_PLAN.md` (one folder above this repo, not in git).
Order: 1, 2, 3, 6, 7, 8, 9, 10, 11. Steps 4, 5 and 12 wait for your go-ahead.

| Step | State | Branch |
|---|---|---|
| 1. Close the holes | Done (one bullet held, question 1) | `step-1-close-holes` |
| 2. Foundation | Next | – |
| 3, 6, 7, 8, 9, 10, 11 | Not started | – |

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

## Next: Step 2

Package layout, one baseline migration, background worker, inventory paging and caching, catalogue import script, Docker Compose, tests in CI, separate settings.

Approved on 31 December 2026: Step 2 may download Python packages from PyPI and Docker images.

## Questions for you

1. **Steam API key setting.** Step 1 says to delete it because nothing used it. The server now uses it to verify offers, so I kept it. My suggestion: delete it in Step 6, when the extension-based check replaces it. Is that all right, or should it go now (sales then cannot settle until Step 6)?
2. **The plan file.** Should I copy `ETHERCS_PLAN.md` into the repo so it is versioned with the work?
