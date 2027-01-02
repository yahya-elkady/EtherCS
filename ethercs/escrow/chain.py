"""
The escrow contract behind the payment interface, on a test network only.

The chain is the truth: an order counts as paid, released or refunded only when the contract
says so at a finalized block. Sending a transaction proves nothing, so every move is safe to
repeat, and the worker repeats it until the chain agrees.
"""
import json
import logging
import os
import secrets

from eth_abi import encode
from eth_account import Account
from eth_account.messages import encode_typed_data
from flask import current_app
from web3 import Web3

from ethercs.models import ChainPayment, Flag, db

# Polygon Amoy and a local development chain. Real money waits for the audit and the legal work.
TEST_CHAINS = {80002, 31337}
NONE, FUNDED, DELIVERED, FROZEN, RELEASED, REFUNDED = range(6)
MISMATCH = "chain_mismatch"

with open(os.path.join(os.path.dirname(__file__), "abi.json")) as f:
    ABI = json.load(f)


class Chain:
    """One connection. Raises if the network is not a test network."""

    def __init__(self):
        config = current_app.config
        self.w3 = Web3(Web3.HTTPProvider(config["CHAIN_RPC_URL"], request_kwargs={"timeout": 15}))
        self.id = self.w3.eth.chain_id
        if self.id != config["CHAIN_ID"] or self.id not in TEST_CHAINS:
            raise ValueError(f"Chain {self.id} is not the configured test network")
        self.escrow = self.w3.eth.contract(address=config["ESCROW_ADDRESS"], abi=ABI["escrow"])
        self.usdc = self.w3.eth.contract(address=config["USDC_ADDRESS"], abi=ABI["usdc"])

    def order(self, reference):
        """(buyer, price, seller, feeBps, state, fundedAt, releaseAfter, frozenUntil)."""
        return self.escrow.functions.orders(bytes.fromhex(reference[2:])).call(
            block_identifier=current_app.config["CHAIN_BLOCK"])

    def send(self, call):
        """Submits a contract call from the server's key. False if it would fail right now."""
        account = Account.from_key(current_app.config["CHAIN_VERIFIER_KEY"])
        try:
            call.call({"from": account.address}, block_identifier="pending")  # do not pay for a revert
            transaction = call.build_transaction({
                "from": account.address, "chainId": self.id,
                "nonce": self.w3.eth.get_transaction_count(account.address, "pending")})
            signed = account.sign_transaction(transaction)
            self.w3.eth.send_raw_transaction(signed.raw_transaction)
        except Exception as e:  # the error can carry the RPC address, which may hold a key
            logging.warning("Chain call %s not sent: %s", call.fn_name, type(e).__name__)
            return False
        return True


def _id(reference):
    return bytes.fromhex(reference[2:])


def listing_typed_data(chain_id, escrow, wallet, asset_id, price_units, fee_bps, expiry, nonce):
    return {
        "domain": {"name": "EtherCSEscrow", "version": "1", "chainId": chain_id, "verifyingContract": escrow},
        "primaryType": "Listing",
        "types": {
            "EIP712Domain": _DOMAIN_TYPE,
            "Listing": [{"name": n, "type": t} for n, t in (
                ("seller", "address"), ("assetId", "uint64"), ("price", "uint96"), ("feeBps", "uint16"),
                ("expiry", "uint64"), ("nonce", "bytes32"))],
        },
        "message": {"seller": wallet, "assetId": asset_id, "price": price_units, "feeBps": fee_bps,
                    "expiry": expiry, "nonce": nonce},
    }


def payment_typed_data(chain, buyer, price_units, valid_before, payment_nonce):
    """USDC's own ReceiveWithAuthorization. The nonce ties it to one order and one listing."""
    return {
        "domain": {"name": chain.usdc.functions.name().call(), "version": chain.usdc.functions.version().call(),
                   "chainId": chain.id, "verifyingContract": chain.usdc.address},
        "primaryType": "ReceiveWithAuthorization",
        "types": {
            "EIP712Domain": _DOMAIN_TYPE,
            "ReceiveWithAuthorization": [{"name": n, "type": t} for n, t in (
                ("from", "address"), ("to", "address"), ("value", "uint256"), ("validAfter", "uint256"),
                ("validBefore", "uint256"), ("nonce", "bytes32"))],
        },
        "message": {"from": buyer, "to": chain.escrow.address, "value": price_units, "validAfter": 0,
                    "validBefore": valid_before, "nonce": payment_nonce},
    }


_DOMAIN_TYPE = [{"name": n, "type": t} for n, t in (
    ("name", "string"), ("version", "string"), ("chainId", "uint256"), ("verifyingContract", "address"))]


def signer_of(typed_data, signature):
    """The address that signed, or None."""
    try:
        return Account.recover_message(encode_typed_data(full_message=typed_data), signature=signature)
    except Exception:
        return None


class ChainPayments:

    def available(self):
        config = current_app.config
        ready = all(config.get(k) for k in ("CHAIN_RPC_URL", "ESCROW_ADDRESS", "USDC_ADDRESS",
                                            "CHAIN_VERIFIER_KEY"))
        return ready and config.get("CHAIN_ID") in TEST_CHAINS and not db.session.get(Flag, MISMATCH)

    def start(self, buyer_id, seller_id, amount):
        """The order's ID on chain. Nothing is paid until the buyer signs."""
        return "0x" + secrets.token_hex(32)

    def submit(self, reference):
        """Sends the buyer's stored authorisation to the contract. Safe to repeat."""
        payment = db.session.get(ChainPayment, reference)
        if not payment or not payment.usdc_auth:
            return False
        chain = Chain()
        if chain.order(reference)[4] != NONE:
            return True
        return chain.send(chain.escrow.functions.fund(
            _id(reference), payment.listing_terms(), bytes.fromhex(payment.seller_signature[2:]),
            payment.buyer_wallet,
            encode(["uint256", "uint256", "bytes"],
                   [0, payment.valid_before, bytes.fromhex(payment.usdc_auth[2:])])))

    def confirm(self, reference):
        """True once the contract holds this order's money, on exactly the agreed terms."""
        payment = db.session.get(ChainPayment, reference)
        if not payment:
            return False
        order = self._read(reference)
        if not order or order[4] not in (FUNDED, DELIVERED, FROZEN):
            return False
        # Anyone may call the contract, so an order ID alone is not proof
        return (order[0], order[1], order[2], order[3]) == (
            payment.buyer_wallet, payment.price_units, payment.seller_wallet, payment.fee_bps)

    def release(self, reference):
        """Pays the seller. False until the chain shows it; the worker asks again."""
        return self._settle(reference, RELEASED, lambda chain, order_id, state: (
            chain.escrow.functions.release(order_id) if state == DELIVERED
            else chain.escrow.functions.markDelivered(order_id, bytes(32)) if state == FUNDED else None))

    def refund(self, reference):
        """Returns the money to the buyer. A frozen order is the guardian's to decide."""
        return self._settle(reference, REFUNDED, lambda chain, order_id, state: (
            chain.escrow.functions.refund(order_id, bytes(32)) if state in (FUNDED, DELIVERED) else None))

    def _read(self, reference):
        try:
            return Chain().order(reference)
        except Exception as e:
            logging.warning("Could not read the chain: %s", type(e).__name__)
            return None

    def _settle(self, reference, wanted, next_call):
        order = self._read(reference)
        if not order:
            return False
        if order[4] != wanted:
            chain = Chain()
            call = next_call(chain, _id(reference), order[4])
            if call is None or not chain.send(call):
                return False
            order = self._read(reference)  # already final on a local chain, later elsewhere
        return bool(order) and order[4] == wanted
