# Questions to take to a lawyer

This is not legal advice and answers nothing. Take it, with the plan's Step 12 and
`contracts/README.md`, to a lawyer before any real money. Answers may change the design.

## How the money works (tell them this first)
- A buyer pays USDC into a smart contract. It can only go to that buyer or that seller, less a 1.5% fee.
- EtherCS's server key says whether the item was delivered, and so decides which of the two is paid.
- A multisig held by EtherCS people can freeze an order for 30 days and decide it.
- EtherCS pays the network fee and submits the buyer's signed payment.
- Items are Steam accounts' CS2 skins, traded between users' Steam accounts.

## Questions
1. Which country should launch first, and what entity should run it?
2. Does the role above make EtherCS a money transmitter (US, per state) or need MiCA authorisation (EU)?
3. What identity checks and sanctions screening are required, at what amounts?
4. Minimum age, and how must it be checked?
5. What tax records and reports are owed on sales and fees?
6. What is the risk from Valve's terms on third-party trading, and what must users be told?
7. Are auctions, offers or buy orders regulated differently?
8. Terms of service: refunds, reversals, frozen orders, bans, limits of liability.
9. Privacy policy: Steam IDs, trade links, encrypted API keys, wallet addresses, email, logs, Sentry,
   backups; how long each is kept; deletion requests.
10. What licence and insurance should be in place before gate 3?

## Not built, likely to be needed
Terms and privacy pages, acceptance at sign-up, age check, identity checks, sanctions screening,
data export and deletion, tax reports.
