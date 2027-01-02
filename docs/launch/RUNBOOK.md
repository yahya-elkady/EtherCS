# When something goes wrong

**None of this has been rehearsed. The plan requires it before gate 4.**

Contract calls below are made by the guardian multisig, or with `cast send` on a test network.
In every case: write down what happened and when, and tell affected users.

## Stop new orders
- Contract: `pause()`. Refunds and payouts keep working.
- Site: set the flag the chain check uses: `INSERT INTO flags (name, detail, created_at) VALUES ('chain_mismatch', 'manual stop', UTC_TIMESTAMP());`
  Undo with `flask --app app clear-mismatch`.

## Verifier key stolen or lost
1. `pause()`.
2. `setVerifier(newAddress)`. The old key stops working at once.
3. Stolen: `freeze(orderId)` every open order you cannot vouch for, then `arbitrate` each one.
4. Put the new key in the server's settings, restart, check the chain flag, `unpause()`.

## Guardian key lost
- One of three: the other two replace it in the multisig.
- Two of three: no more freezing or deciding. The verifier, `claimRefund` and `claimRelease` still
  work. Deploy a new contract, point the site at it, and let old orders finish.

## Server or database compromised
Treat the verifier key, `FERNET_KEY`, `SECRET_KEY` and every stored Steam API key as stolen.
Replace keys, tell sellers to revoke their Steam API keys, restore from a backup taken before.

## Steam outage
- The server never refunds an order it cannot check, and freezes what stays unconfirmed for 3 days.
- The contract's clocks keep running: a buyer can `claimRefund` 72 hours after paying, and a seller can
  `claimRelease` 3 days after the 8-day clock. **If Steam is down for more than a day, freeze the open
  orders** so neither default pays the wrong side.

## Wrong payout
The contract cannot take money back. `pause()`, find every order affected, keep the evidence
(`flask --app app orders history <id>`, the case file, the chain events), make the user whole from
company funds, fix the cause, and write it up before `unpause()`.

## The contract and database disagree
The site has already stopped new orders. Read the reason with `flask --app app clear-mismatch` only
**after** you understand it, since that command also clears it. The log line `Reconciliation failed:` has
the same text.

## Rehearsals to record
| Scenario | Date | Who | What went wrong |
|---|---|---|---|
| Lost verifier key | | | |
| Steam outage | | | |
| Wrong payout | | | |
| Restore from backup | | | |
