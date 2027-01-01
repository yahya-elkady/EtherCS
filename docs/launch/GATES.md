# Launch gates

From the plan, in order. A gate is passed only when a person has checked it.

| Gate | Limits | Move on when | State |
|---|---|---|---|
| 1. Public testnet | Test money | 200 orders, no mismatches, all failure cases tried | Not started: nothing is on Amoy |
| 2. Independent contract audit and web security test | – | All critical and high issues fixed | Not started ([AUDIT.md](AUDIT.md)) |
| 3. Invite-only beta | `ORDER_LIMIT=50`, `HELD_LIMIT=2000` | 100 real orders past day 8, no wrong payouts | Blocked: mainnet is refused in code |
| 4. Open launch | `ORDER_LIMIT=250`, raised slowly | 30 days without a serious incident | – |

Counting for gate 1 (run on the testnet server's database):

```sql
SELECT status, COUNT(*) FROM orders GROUP BY status;
SELECT * FROM flags;
```

Failure cases to try: expiry unpaid, seller never accepts, offer declined, wrong offer reported,
reversal on day 6, buyer report, freeze and both decisions, freeze left for 30 days, buyer's
`claimRefund`, seller's `claimRelease`, blocked payout and `claim`, worker stopped for a day, RPC down.

Beta is invite-only, but the app has no invite list yet: decide how to restrict sign-in before gate 3.
