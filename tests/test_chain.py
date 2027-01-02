"""
Step 5 against a real EVM: a throwaway local chain, never a public one. Skipped unless
ANVIL_URL is set. See contracts/README.md.
"""
import json
import os
import secrets
import unittest
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from eth_account import Account
from eth_account.messages import encode_defunct, encode_typed_data
from support import BUYER, SELLER, AppTestCase, Listing, Order, User, db, naive_now
from web3 import Web3

from ethercs.escrow import chain as c
from ethercs.escrow import sync
from ethercs.models import ChainPayment, Flag
from ethercs.orders import service

ANVIL = os.getenv("ANVIL_URL")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
START = 1_000 * 10**6


def artifact(name):
    with open(os.path.join(ROOT, "contracts", "out", f"{name}.sol", f"{name}.json")) as f:
        data = json.load(f)
    return data["abi"], data["bytecode"]["object"]


@unittest.skipUnless(ANVIL, "needs a local chain (ANVIL_URL) and `forge build`")
class OnChain(AppTestCase):

    def setUp(self):
        super().setUp()
        self.w3 = Web3(Web3.HTTPProvider(ANVIL))
        self.assertEqual(self.w3.eth.chain_id, 31337)
        # Tests move the chain's clock; put it back for the next one
        snapshot = self.w3.provider.make_request("evm_snapshot", [])["result"]
        self.addCleanup(self.w3.provider.make_request, "evm_revert", [snapshot])
        self.admin = self.w3.eth.accounts[0]
        self.seller_key, self.buyer_key, self.verifier = (Account.create() for _ in range(3))
        # The server's key pays gas. The buyer and seller have none at all
        self.w3.provider.make_request("anvil_setBalance", [self.verifier.address, hex(10**20)])

        self.usdc = self.deploy("TestUSDC")
        self.escrow = self.deploy("EtherCSEscrow", self.usdc.address, self.admin, self.verifier.address,
                                  Account.create().address, 150)
        self.send(self.usdc.functions.mint(self.buyer_key.address, START))

        settings = {"PAYMENT_BACKEND": "chain", "CHAIN_ID": 31337, "CHAIN_RPC_URL": ANVIL,
                    "ESCROW_ADDRESS": self.escrow.address, "USDC_ADDRESS": self.usdc.address,
                    "CHAIN_VERIFIER_KEY": self.verifier.key.hex(), "CHAIN_BLOCK": "latest"}
        patcher = patch.dict(self.app.config, settings)
        patcher.start()
        self.addCleanup(patcher.stop)
        inventory = patch("ethercs.escrow.routes.fetch_inventory", return_value=None)
        inventory.start()
        self.addCleanup(inventory.stop)

    def deploy(self, name, *args):
        abi, bytecode = artifact(name)
        tx = self.w3.eth.contract(abi=abi, bytecode=bytecode).constructor(*args).transact({"from": self.admin})
        return self.w3.eth.contract(address=self.w3.eth.wait_for_transaction_receipt(tx)["contractAddress"], abi=abi)

    def send(self, call, sender=None):
        self.w3.eth.wait_for_transaction_receipt(call.transact({"from": sender or self.admin}))

    def balance(self, who):
        return self.usdc.functions.balanceOf(who).call()

    def api(self, client, path, **json_body):
        response = self.post(client, path, json=json_body)
        return response.status_code, response.get_json()

    def link(self, client, key):
        _, data = self.api(client, "/api/wallet/challenge", address=key.address)
        signed = key.sign_message(encode_defunct(text=data["message_to_sign"]))
        return self.api(client, "/api/wallet/link", signature="0x" + signed.signature.hex())[0]

    def sign(self, key, typed):
        return "0x" + key.sign_message(encode_typed_data(full_message=typed)).signature.hex()

    def sign_listing(self):
        self.assertEqual(self.link(self.seller, self.seller_key), 200)
        typed = self.get(self.seller, "/api/listings/1/sign-data").get_json()["typed_data"]
        status, _ = self.api(self.seller, "/api/listings/1/signature", signature=self.sign(self.seller_key, typed))
        self.assertEqual(status, 200)

    def start_order(self):
        self.sign_listing()
        self.assertEqual(self.link(self.buyer, self.buyer_key), 200)
        status, data = self.api(self.buyer, "/api/buy-listing", listing_id=1)
        self.assertEqual((status, data["pay_url"]), (200, "/orders/1"))
        return self.get(self.buyer, "/api/orders/1/payment-data").get_json()["typed_data"]

    def paid_order(self):
        typed = self.start_order()
        status, data = self.api(self.buyer, "/api/orders/1/pay", signature=self.sign(self.buyer_key, typed))
        self.assertEqual((status, data.get("paid")), (200, True), data)

    def test_a_buyer_with_no_gas_pays_with_one_signature(self):
        self.paid_order()
        self.assertEqual(self.row(Order).status, "Funded")
        self.assertEqual(self.balance(self.escrow.address), 100 * 10**6)
        self.assertEqual(self.w3.eth.get_balance(self.buyer_key.address), 0)
        sync.run()
        self.assertIsNone(db.session.get(Flag, c.MISMATCH))

    def test_the_whole_sale_ends_with_the_seller_paid_less_the_fee(self):
        self.paid_order()
        db.session.get(Order, 1).status = "InProtection"
        db.session.get(Order, 1).delivered_at = naive_now() - timedelta(days=9)
        db.session.commit()
        sync.run()  # tells the contract it was delivered
        self.assertEqual(c.Chain().order(self.row(Order).payment_reference)[4], c.DELIVERED)
        self.assertFalse(service.follow_chain(1, "InProtection", "release"))  # the chain's clock
        self.w3.provider.make_request("evm_increaseTime", [8 * 24 * 3600 + 1])
        self.w3.provider.make_request("evm_mine", [])
        self.assertTrue(service.follow_chain(1, "InProtection", "release"))
        self.assertEqual(self.row(Order).status, "Released")
        self.assertEqual(self.balance(self.seller_key.address), 98_500_000)

    def test_a_closed_tab_loses_nothing(self):
        typed = self.start_order()
        # The signature arrives, but sending it fails, as if the node were down
        with patch("ethercs.escrow.chain.Chain.send", return_value=False):
            status, _ = self.api(self.buyer, "/api/orders/1/pay", signature=self.sign(self.buyer_key, typed))
        self.assertEqual((status, self.row(Order).status), (409, "AwaitingPayment"))
        sync.run()  # the worker sends it
        sync.run()
        self.assertEqual(self.row(Order).status, "Funded")
        self.assertEqual(self.balance(self.escrow.address), 100 * 10**6)

    def test_refund_and_the_buyers_own_exit(self):
        self.paid_order()
        self.w3.provider.make_request("anvil_setBalance", [self.buyer_key.address, hex(10**18)])
        self.w3.provider.make_request("evm_increaseTime", [72 * 3600 + 1])
        self.w3.provider.make_request("evm_mine", [])
        reference = bytes.fromhex(self.row(Order).payment_reference[2:])
        transaction = self.escrow.functions.claimRefund(reference).build_transaction({
            "from": self.buyer_key.address, "nonce": 0, "chainId": 31337})
        sent = self.w3.eth.send_raw_transaction(self.buyer_key.sign_transaction(transaction).raw_transaction)
        self.w3.eth.wait_for_transaction_receipt(sent)
        sync.run()  # the server notices it happened without it
        self.assertEqual((self.row(Order).status, self.row(Listing).status), ("Refunded", "Removed"))
        self.assertEqual(self.balance(self.buyer_key.address), START)

    def test_fake_calls_cannot_create_a_paid_order(self):
        typed = self.start_order()
        other = Account.create()
        forged = self.sign(other, typed)
        for signature in (forged, "0x" + secrets.token_hex(65), "", None):
            status, _ = self.api(self.buyer, "/api/orders/1/pay", signature=signature)
            self.assertEqual(status, 400)
        self.assertEqual(self.api(self.seller, "/api/orders/1/pay", signature=forged)[0], 409)
        self.assertFalse(service.check_payment(1))
        sync.run()
        self.assertEqual((self.row(Order).status, self.balance(self.escrow.address)), ("AwaitingPayment", 0))

    def test_someone_elses_payment_under_the_same_id_does_not_count(self):
        self.start_order()
        payment = db.session.get(ChainPayment, self.row(Order).payment_reference)
        # The terms the server expects differ from what anyone else could put on chain
        with patch.object(c.Chain, "order", return_value=(
                Account.create().address, payment.price_units, payment.seller_wallet, 150, c.FUNDED, 1, 0, 0)):
            self.assertFalse(service.check_payment(1))

    def test_a_changed_price_needs_a_new_signature(self):
        self.sign_listing()
        self.assertEqual(self.link(self.buyer, self.buyer_key), 200)
        db.session.get(Listing, 1).price = Decimal("90")
        db.session.commit()
        status, data = self.api(self.buyer, "/api/buy-listing", listing_id=1)
        self.assertEqual(status, 409, data)

    def test_a_disagreement_stops_new_orders(self):
        self.paid_order()
        db.session.get(Order, 1).status = "Released"  # claims a payout the chain never made
        db.session.commit()
        sync.run()
        self.assertIn("released here", db.session.get(Flag, c.MISMATCH).detail)
        db.session.get(Listing, 1).status = "Active"
        db.session.commit()
        self.assertEqual(self.api(self.buyer, "/api/buy-listing", listing_id=1)[0], 503)

    def test_mainnet_is_refused(self):
        with patch.dict(self.app.config, {"CHAIN_ID": 137}):
            with self.assertRaises(ValueError):
                c.Chain()


class WalletLinking(AppTestCase):
    """Needs no chain."""

    def post_json(self, path, **body):
        return self.post(self.buyer, path, json=body)

    def test_only_a_signature_links_a_wallet(self):
        key = Account.create()
        message = self.post_json("/api/wallet/challenge", address=key.address).get_json()["message_to_sign"]
        self.assertIn("ethercs.com:3000 wants you to sign in", message)
        wrong = Account.create().sign_message(encode_defunct(text=message)).signature.hex()
        self.assertEqual(self.post_json("/api/wallet/link", signature="0x" + wrong).status_code, 400)
        right = "0x" + key.sign_message(encode_defunct(text=message)).signature.hex()
        # the failed attempt used up that message
        self.assertEqual(self.post_json("/api/wallet/link", signature=right).status_code, 400)
        message = self.post_json("/api/wallet/challenge", address=key.address).get_json()["message_to_sign"]
        right = "0x" + key.sign_message(encode_defunct(text=message)).signature.hex()
        self.assertEqual(self.post_json("/api/wallet/link", signature=right).status_code, 200)
        user = self.row(User, BUYER)
        self.assertEqual((user.wallet_address, user.wallet_changed_at is not None), (key.address, True))
        self.assertIsNone(self.row(User, SELLER).wallet_address)

    def test_the_old_way_of_saving_any_text_is_gone(self):
        data = {"setting": "wallet_address", "value": "0x" + "1" * 40}
        self.assertEqual(self.post_json("/api/me/save-settings", **data).status_code, 400)
        self.assertIsNone(self.row(User, BUYER).wallet_address)


if __name__ == "__main__":
    unittest.main()
