# What still blocks a real launch (31 December 2026)

Nothing here is deployed. Tests pass and one sale works end to end with a pretend Steam and
simulated money. That is not the same as working with real Steam and real money.

## Blockers
- [ ] **No real payments.** Wallet checkout works against a local test chain only. It has not run on
      Amoy, and mainnet is refused in code. Production refuses purchases.
- [ ] **Server keys** are read from the environment. Mainnet needs a key management service.
- [ ] **Buyer's wallet:** only browser wallets. No WalletConnect or embedded wallet yet (both need
      third-party accounts).
- [ ] **The contract has not been audited**, and auctions need support the plan's contract lacks.
- [ ] **Legal (Step 12).** Money-handling licences, identity and sanctions checks, terms, privacy
      policy, age limit, tax records, and Valve's terms on third-party trading. Needs a lawyer.
- [ ] **Never tested with real Steam accounts.** Two accounts: a sale, a decline, an expiry, a
      reversal on day 6, and what the API reports for a protected item.
- [ ] **Extension** not tried in a real trade, not in any store, Firefox untested.
- [ ] **The old contract on mainnet** and its keys: decide what happens to it and any balance.

## Before taking users
- [ ] Merge the step branches into `main` after review (nothing has been merged).
- [ ] Check GitHub Actions is on: no CI run had appeared for the pushed branches.
- [ ] The repository is public. Review its history for anything that should not be there.
- [ ] Server, domain, and `.env.production` with new keys (not the development ones).
- [ ] Off-server encrypted backups, and one practised restore.
- [ ] Sentry DSN and an outside uptime check.
- [ ] SMTP account, if email alerts are wanted.
- [ ] Item catalogue import and a licensed price source.
- [ ] Float and seed reading checked against 100 real items.
- [ ] Who has staff roles, and who answers a case within 72 hours.
- [ ] Test on real phones, and with a screen reader.
- [ ] Confirm the numbers: 1.5% fee, strike limits, 72-hour wallet delay.
- [ ] Load test and an outside security review. Neither has been done.

## Launch documents
[Gates](docs/launch/GATES.md), [questions for a lawyer](docs/launch/LEGAL_QUESTIONS.md),
[audit scope](docs/launch/AUDIT.md), [recovery runbook](docs/launch/RUNBOOK.md) (not rehearsed).
