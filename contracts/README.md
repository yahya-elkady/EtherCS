# Escrow contract

`src/EtherCSEscrow.sol` holds native USDC for one sale at a time. It is **not deployed and not audited**.

## Test

```bash
sh install.sh
```

```bash
docker run --rm -v "$PWD:/work" -w /work --entrypoint forge ghcr.io/foundry-rs/foundry:stable test
```

## Test the site against a local chain

```bash
docker run --rm -p 127.0.0.1:8545:8545 --entrypoint anvil ghcr.io/foundry-rs/foundry:stable --host 0.0.0.0
```

After a `forge build`, in another terminal, the Python tests:

```bash
ANVIL_URL=http://127.0.0.1:8545 pytest tests/test_chain.py
```

And the wallet pages in a browser (the local chain's accounts stand in for a wallet):

```bash
DEMO_ANVIL=http://127.0.0.1:8545 python scripts/demo_server.py 3200
```

```bash
node scripts/e2e-chain.mjs
```

## Who can do what

| Caller | Can | Cannot |
|---|---|---|
| Anyone | Submit a buyer's signed payment; finish a freeze after 30 days | Choose where money goes |
| Verifier (a server key) | Mark delivered, release after 8 days, refund | Send money to anyone but the buyer or seller; touch a frozen order |
| Guardian (2-of-3 multisig) | Freeze once, decide a frozen order, pause new orders, replace the verifier, set the fee up to 5% | Withdraw, or stop refunds and payouts |
| Buyer | Take the money back if not delivered in 72 hours | |
| Seller | Take payment 3 days after the 8-day clock if the verifier is silent; cancel a listing | |

## Signing

- The seller signs a `Listing` with EIP-712 (domain `EtherCSEscrow`, version `1`).
- The buyer signs USDC `ReceiveWithAuthorization` (EIP-3009) for the price, with the nonce
  `paymentNonce(orderId, hashListing(listing))`. That ties the payment to one order and one listing,
  so it cannot be used for any other. `usdcAuth` is `abi.encode(validAfter, validBefore, signature)`.
- Both signatures work for smart-contract wallets (ERC-1271).

## For the auditor

- A stolen verifier key can pay the wrong one of the two parties. The 8-day wait is the time to freeze.
- If the verifier is offline for days, the default outcome (`claimRefund`, `claimRelease`) can be wrong.
- Order IDs are chosen by the caller. Someone who sees a pending `fund` can take its ID with their own
  listing and money, which makes that one purchase fail. It gains them nothing.
- USDC can block addresses, including this contract, which would stop every payout.
- A listing's `assetId` is recorded in the signature only; the contract cannot know which item moved.
- Auctions are not supported: held bids need their own functions.
- Tests use a stand-in for USDC. They have not run against the real token.

## Deploy to the Amoy testnet

Needs a funded testnet key, which you keep. Take the USDC address from Circle's documentation.

```bash
USDC_ADDRESS=0x... GUARDIAN=0x... VERIFIER=0x... FEE_RECIPIENT=0x... \
forge script script/Deploy.s.sol --rpc-url https://rpc-amoy.polygon.technology --interactives 1 --broadcast --verify
```
