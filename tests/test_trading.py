"""Step 10: offers, buy orders, alerts, auctions, shop and API, all on the same orders."""
import re
import unittest
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from support import BUYER, SELLER, STRANGER, AppTestCase, Listing, Order, db, naive_now

from ethercs.escrow.payments import payments
from ethercs.models import ApiKey, Bargain, Bid, BuyOrder, Notification, SavedSearch, SimulatedPayment, Watch
from ethercs.orders.queries import escrow_totals
from ethercs.trading import alerts, auctions, bargains


def states():
    return sorted((p.buyer_id, int(p.amount), p.state) for p in SimulatedPayment.query)


class Bargaining(AppTestCase):

    def offer(self, client, amount="80"):
        return self.post(client, "/offers", data={"listing_id": 1, "amount": amount, "csrf_token": "token"})

    def answer(self, client, action, offer_id=1):
        return self.post(client, f"/offers/{offer_id}/{action}", data={"csrf_token": "token"})

    def test_nothing_is_paid_until_the_seller_accepts(self):
        self.assertEqual(self.offer(self.seller).status_code, 409)
        self.assertEqual(self.offer(self.buyer, "100").status_code, 409)
        self.assertEqual(self.offer(self.buyer).status_code, 302)
        self.assertEqual((states(), self.row(Listing).status), ([], "Active"))
        self.assertEqual(self.answer(self.stranger, "accept").status_code, 409)
        self.assertEqual(self.answer(self.seller, "accept").status_code, 302)
        self.assertEqual((self.row(Order).status, int(self.row(Order).amount)), ("Funded", 80))
        self.assertEqual(states(), [(BUYER, 80, "held")])
        self.assertEqual(self.answer(self.seller, "accept").status_code, 409)  # repeated

    def test_expired_or_withdrawn_offers_cannot_be_accepted(self):
        self.offer(self.buyer)
        self.assertEqual(self.answer(self.stranger, "withdraw").status_code, 409)
        self.row(Bargain).expires_at = naive_now() - timedelta(seconds=1)
        db.session.commit()
        self.assertEqual(self.answer(self.seller, "accept").status_code, 409)
        bargains.expire()
        self.assertEqual(self.row(Bargain).status, "expired")

    def test_a_buyer_who_cannot_pay_leaves_the_item_listed(self):
        self.offer(self.buyer)
        with patch.object(payments, "confirm", return_value=False):
            self.assertEqual(self.answer(self.seller, "accept").status_code, 409)
        self.assertEqual((self.row(Listing).status, self.row(Order).status), ("Active", "Expired"))


class BuyOrdersAndAlerts(AppTestCase):

    def test_best_fitting_buy_order_wins(self):
        db.session.get(Listing, 1).float_value = 0.2
        db.session.add_all([
            BuyOrder(user_id=STRANGER, asset_id=1, max_price=200, float_max=0.1),  # float does not fit
            BuyOrder(user_id=STRANGER, asset_id=1, max_price=100),
            BuyOrder(user_id=BUYER, asset_id=1, max_price=150),
            BuyOrder(user_id=SELLER, asset_id=1, max_price=500),  # the seller's own
        ])
        db.session.commit()
        alerts.on_listed(1)
        self.assertEqual((self.row(Order).buyer_id, int(self.row(Order).amount)), (BUYER, 100))
        self.assertEqual([o.status for o in BuyOrder.query.order_by(BuyOrder.id)],
                         ["active", "active", "filled", "active"])

    def test_unpayable_buy_order_is_paused(self):
        db.session.add(BuyOrder(user_id=BUYER, asset_id=1, max_price=150))
        db.session.commit()
        with patch.object(payments, "confirm", return_value=False):
            alerts.on_listed(1)
        self.assertEqual((self.row(BuyOrder).status, self.row(Listing).status), ("paused", "Active"))

    def test_watches_and_saved_searches_are_told_once(self):
        db.session.add(Watch(user_id=BUYER, asset_id=1, max_price=120))
        db.session.add(SavedSearch(user_id=BUYER, name="a", query_string="price_max=150"))
        db.session.add(SavedSearch(user_id=STRANGER, name="cheap", query_string="price_max=50"))
        db.session.commit()
        alerts.on_listed(1)
        self.assertEqual([n.user_id for n in Notification.query], [BUYER])


class Auctions(AppTestCase):

    def setUp(self):
        super().setUp()
        self.assertTrue(auctions.start(1, SELLER, 24))

    def test_bids_are_held_and_returned_when_outbid(self):
        self.assertIsNotNone(auctions.bid(1, SELLER, Decimal("100")))
        self.assertIsNotNone(auctions.bid(1, BUYER, Decimal("99")))
        self.assertIsNone(auctions.bid(1, BUYER, Decimal("100")))
        self.assertIn("105.00", auctions.bid(1, STRANGER, Decimal("104.99")))
        self.assertIsNone(auctions.bid(1, STRANGER, Decimal("105")))
        self.assertEqual(states(), [(BUYER, 100, "refunded"), (STRANGER, 105, "held")])
        self.assertTrue(escrow_totals()["matches"])

    def test_winner_gets_a_paid_order(self):
        auctions.bid(1, BUYER, Decimal("120"))
        auctions.settle()
        self.assertEqual(Order.query.count(), 0)  # not over yet
        auctions.settle(at=naive_now() + timedelta(hours=25))
        self.assertEqual((self.row(Order).status, int(self.row(Order).amount)), ("Funded", 120))
        self.assertEqual((self.row(Bid).state, states()), ("won", [(BUYER, 120, "held")]))
        self.assertTrue(escrow_totals()["matches"])
        auctions.settle(at=naive_now() + timedelta(hours=26))
        self.assertEqual(Order.query.count(), 1)

    def test_an_auction_cannot_be_bought_edited_or_withdrawn_after_a_bid(self):
        self.assertEqual(self.post(self.buyer, "/api/buy-listing", json={"listing_id": 1}).status_code, 409)
        form = {"listing_id": 1, "new_price": "1", "csrf_token": "token"}
        self.assertEqual(self.post(self.seller, "/my-listings/edit", data=form).status_code, 409)
        auctions.bid(1, BUYER, Decimal("100"))
        self.assertEqual(self.post(self.seller, "/my-listings/delete", data=form).status_code, 409)

    def test_late_bid_extends_and_no_bids_returns_to_fixed_price(self):
        listing = db.session.get(Listing, 1)
        listing.auction_ends_at = naive_now() + timedelta(seconds=30)
        db.session.commit()
        auctions.bid(1, BUYER, Decimal("100"))
        self.assertGreater(self.row(Listing).auction_ends_at - naive_now(), timedelta(minutes=4))
        Bid.query.delete()
        db.session.commit()
        auctions.settle(at=naive_now() + timedelta(days=1))
        self.assertEqual((self.row(Listing).auction_ends_at, self.row(Listing).status), (None, "Active"))


class ShopBulkAndApi(AppTestCase):

    def test_pages(self):
        for path in ("/trading", "/shop/1", "/listing/1", "/market/item/1/", "/my-listings/", "/settings",
                     "/market?price_max=500"):
            self.assertEqual(self.get(self.buyer, path).status_code, 200, path)
        auctions.start(1, SELLER, 24)
        self.assertIn(b"Place bid", self.get(self.buyer, "/listing/1").data)

    def test_bulk_price_change_is_only_for_your_own(self):
        data = {"listing_id": 1, "percent": "-10", "csrf_token": "token"}
        self.assertEqual(self.post(self.buyer, "/my-listings/bulk", data=data).status_code, 403)
        self.assertEqual(self.post(self.seller, "/my-listings/bulk", data=data).status_code, 302)
        self.assertEqual(self.row(Listing).price, Decimal("90.00"))

    def test_api_needs_a_key_and_is_limited(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/api/v1/listings").status_code, 401)
        self.post(self.buyer, "/api-keys", data={"csrf_token": "token"})
        page = self.get(self.buyer, "/settings").get_data(as_text=True)
        key = re.search(r"ecs_[\w-]{20,}", page).group(0)
        self.assertNotIn(key, [k.key_hash for k in ApiKey.query])
        header = {"Authorization": f"Bearer {key}"}
        self.assertEqual(anonymous.get("/api/v1/listings", headers=header).get_json()["total"], 1)
        self.assertEqual(anonymous.get("/api/v1/items/1/sales", headers=header).status_code, 200)
        with patch.dict(self.app.config, {"API_LIMIT_PER_MINUTE": 2}):
            self.assertEqual(anonymous.get("/api/v1/listings", headers=header).status_code, 429)


if __name__ == "__main__":
    unittest.main()
