"""One test for each bug in section 4 of ETHERCS_PLAN.md. All of them failed on commit 5020c36 (checked at commit bcd285b,
before the code moved into the ethercs package)."""
import time
import unittest
from unittest.mock import patch

from support import BUYER, SELLER, STRANGER, AppTestCase, Listing, Transaction, User, db, inventory

from ethercs.escrow import chain
from ethercs.listings import routes as listing_routes


class Section4Bugs(AppTestCase):

    def buy(self, client, listing_id=1):
        return self.post(client, "/api/buy-listing", json={"listing_id": listing_id})

    def list_item(self, assetid, price="5", link="", steam=None):
        form = {"assetid": assetid, "price": price, "market_name": "AK", "icon_url": "form", "inspect_link": link}
        with patch.object(listing_routes, "fetch_inventory", return_value=steam or inventory()):
            return self.post(self.seller, "/inventory/list", data=form)

    def test_bug_01_stranger_cannot_change_a_price(self):
        response = self.post(self.stranger, "/my-listings/edit",
                             data={"listing_id": 1, "new_price": "0.01", "seller_id": STRANGER})
        self.assertEqual(self.row(Listing).price, 100)
        self.assertEqual(response.status_code, 403)

    def test_bug_02_stranger_cannot_delete_a_listing(self):
        self.sale("PendingAcceptance")
        response = self.post(self.stranger, "/my-listings/delete", data={"listing_id": 1, "seller_id": STRANGER})
        self.assertIsNotNone(self.row(Listing))
        self.assertEqual(self.row(Listing).status, "Locked")
        self.assertEqual(response.status_code, 403)

    def test_bug_03_stranger_cannot_mark_a_trade_successful(self):
        self.sale("TradeSent", trade_offer_id=99)
        self.post(self.stranger, "/api/me/process-matching-offers", json=[{"offer_id": 99, "state": 3}])
        self.assertEqual(self.row(Transaction).status, "TradeSent")

    def test_bug_04_nothing_is_bought_without_payment(self):
        self.app.config["ALLOW_MOCK_PAYMENTS"] = False
        self.buy(self.buyer)
        self.assertEqual(Transaction.query.count(), 0)
        self.assertEqual(self.row(Listing).status, "Active")

    def test_bug_05_a_listing_sells_only_once(self):
        self.buy(self.buyer)
        self.buy(self.stranger)
        self.assertEqual(Transaction.query.count(), 1)

    def test_bug_06_cannot_list_an_item_you_do_not_own(self):
        self.list_item("888")
        self.assertIsNone(Listing.query.filter_by(assetid=888).first())

    def test_bug_07_script_links_are_neither_saved_nor_shown(self):
        bad = "javascript:alert(1)"
        self.list_item("777", link=bad, steam=inventory(link=bad))
        saved = Listing.query.filter_by(assetid=777).one()
        self.assertIsNone(saved.inspect_link)

        db.session.get(Listing, 1).inspect_link = bad # a row saved by the old code
        db.session.commit()
        page = self.get(self.buyer, "/market/item/1/").get_data(as_text=True)
        self.assertNotIn('href="javascript:', page)

    def test_bug_08_negative_price_rejected(self):
        self.list_item("777", price="-5")
        self.post(self.seller, "/my-listings/edit", data={"listing_id": 1, "new_price": "-5", "seller_id": SELLER})
        self.assertEqual([listing.price for listing in Listing.query.all() if listing.price <= 0], [])

    def test_bug_09_finished_trade_cannot_move_back(self):
        self.sale("Success")
        self.post(self.seller, "/api/accept-trade/1")
        self.assertEqual(self.row(Transaction).status, "Success")

    def test_bug_10_failed_offer_is_not_saved_as_sent(self):
        self.sale("AwaitingSellerAction")
        self.post(self.seller, "/api/send-trade-response",
                  json={"transaction_id": 1, "trade_offer_id": "99", "status": "error"})
        self.assertEqual(self.row(Transaction).status, "AwaitingSellerAction")

    def test_bug_11_seller_cannot_buy_own_item(self):
        self.buy(self.seller)
        self.assertEqual(Transaction.query.count(), 0)

    def test_bug_12_missing_listing_or_trade_link_is_not_a_server_error(self):
        self.assertLess(self.buy(self.buyer, listing_id=12345).status_code, 500)

        self.sale("AwaitingSellerAction")
        db.session.get(User, BUYER).trade_link = None
        db.session.commit()
        self.assertLess(self.get(self.seller, "/api/get-trade-payload/1").status_code, 500)

    def test_bug_13_trade_link_and_wallet_are_validated(self):
        before = self.row(User, SELLER).trade_link
        for setting in ("trade_link", "wallet_address"):
            self.post(self.seller, "/api/me/save-settings", json={"setting": setting, "value": "anything"})
        self.assertEqual(self.row(User, SELLER).trade_link, before)
        self.assertIsNone(self.row(User, SELLER).wallet_address)

    def test_bug_14_setting_without_a_column_is_not_reported_saved(self):
        response = self.post(self.seller, "/api/me/save-settings",
                             json={"setting": "trade_access_token", "value": "abc"})
        self.assertEqual(response.status_code, 400)

    def test_bug_15_rows_get_the_time_they_were_written(self):
        for assetid in (1, 2):
            time.sleep(0.05)
            db.session.add(Listing(seller_id=SELLER, asset_id=1, assetid=assetid, price=1, icon_url="i"))
            db.session.commit()
        first, second = (Listing.query.filter_by(assetid=a).one().created_at for a in (1, 2))
        self.assertLess(first, second)

    def test_bug_16_signed_transactions_can_be_sent(self):
        # signs with the throwaway test key; nothing leaves this machine
        built = {"to": "0x" + "22" * 20, "value": 0, "gas": 21000, "gasPrice": 1, "nonce": 0,
                 "chainId": 137, "data": "0x"}
        with patch.object(chain, "contract") as contract, \
             patch.object(chain.w3.eth, "get_transaction_count", return_value=0), \
             patch.object(chain.w3.eth, "send_raw_transaction", return_value=b"\x01" * 32) as send:
            for name in ("markSuccess", "markFailed", "withdrawFees"):
                getattr(contract.functions, name).return_value.build_transaction.return_value = built
            chain.mark_success(1)
            chain.mark_failed(1)
            chain.withdraw_fees("0x" + "22" * 20)
        self.assertEqual(send.call_count, 3)


if __name__ == "__main__":
    unittest.main()
