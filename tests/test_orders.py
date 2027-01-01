"""Step 3: every allowed move, every refused one, the deadlines, and random messages."""
import contextlib
import itertools
import random
import unittest
from datetime import timedelta
from unittest.mock import patch

from support import BUYER, SELLER, STEAM_ID, STRANGER, AppTestCase, Listing, Order, db, naive_now

from ethercs.models import Asset, OrderEvent, SimulatedPayment, User
from ethercs.orders import machine as m
from ethercs.orders import offers, service

STATES = (*m.OPEN, *m.FINAL)
ACTORS = ("buyer", "seller", "steam", "payment", "system", "arbiter")
ALLOWED = [(a, b, actor) for (a, b), actors in m.MOVES.items() for actor in sorted(actors)]


def offer(state=2, offer_id="99", assetid="555"):
    return {"tradeofferid": offer_id, "is_our_offer": True, "accountid_other": BUYER, "trade_offer_state": state,
            "tradeid": "5000", "items_to_give": [{"appid": 730, "assetid": assetid}]}


def trade(status=3):
    return {"response": {"trades": [{"tradeid": "5000", "steamid_other": str(STEAM_ID[BUYER]), "status": status,
                                     "assets_given": [{"assetid": "555", "new_assetid": "8555"}]}]}}


@contextlib.contextmanager
def steam(value, status=3, buyer_has=("8555",)):
    """
    Steam answering with this offer, trade status and buyer inventory. None means no answer
    to any question (or, for buyer_has, a private inventory).
    """
    response = None if value is None else {"response": {"offer": value} if value else {}}
    held = None if buyer_has is None else {"assets": [{"assetid": a} for a in buyer_has], "descriptions": []}
    with (patch.object(offers, "fetch_trade_info", return_value=response),
          patch.object(offers, "fetch_trade_status", return_value=None if value is None else trade(status)),
          patch.object(service, "fetch_inventory", return_value=held)):
        yield


class Moves(AppTestCase):

    def fresh(self, status):
        OrderEvent.query.delete()  # bulk delete, only to reset the test database
        Order.query.delete()
        SimulatedPayment.query.delete()
        db.session.commit()
        self.sale(status)

    def test_every_allowed_move_works_once(self):
        for from_status, to_status, actor in ALLOWED:
            with self.subTest(move=(from_status, to_status, actor)):
                self.fresh(from_status)
                self.assertTrue(m.transition(1, from_status, to_status, actor))
                self.assertFalse(m.transition(1, from_status, to_status, actor))  # repeated
                db.session.commit()
                self.assertEqual(self.row(Order).status, to_status)
                self.assertEqual(OrderEvent.query.count(), 1)

    def test_every_other_move_is_refused(self):
        self.fresh(m.FUNDED)
        for move in itertools.product(STATES, STATES, ACTORS):
            if move not in ALLOWED:
                with self.subTest(move=move), self.assertRaises(m.IllegalMove):
                    m.transition(1, *move)
        self.assertEqual(self.row(Order).status, m.FUNDED)

    def test_only_payment_sets_money_states(self):
        for (_, to_status), actors in m.MOVES.items():
            if to_status in m.MONEY_STATES:
                self.assertEqual(actors, {"payment"})

    def test_history_cannot_be_rewritten(self):
        self.fresh(m.FUNDED)
        m.transition(1, m.FUNDED, m.SELLER_ACCEPTED, "seller")
        db.session.commit()
        event = OrderEvent.query.one()
        event.note = "changed"
        with self.assertRaises(ValueError):
            db.session.commit()
        db.session.rollback()
        db.session.delete(OrderEvent.query.one())
        with self.assertRaises(ValueError):
            db.session.commit()
        db.session.rollback()


class Deadlines(AppTestCase):

    def run_clock(self, status, later, steam_says=None, **values):
        self.sale(status, **values)
        with steam(steam_says):
            service.advance(1, at=naive_now() + later)
        return self.row(Order).status, self.row(Listing).status, db.session.get(SimulatedPayment, "sim_1").state

    def test_seller_does_not_accept(self):
        self.assertEqual(self.run_clock(m.FUNDED, timedelta(hours=13)), ("Refunded", "Removed", "refunded"))

    def test_nothing_happens_before_the_deadline(self):
        self.assertEqual(self.run_clock(m.FUNDED, timedelta(hours=11)), ("Funded", "Locked", "held"))

    def test_offer_not_sent(self):
        self.assertEqual(self.run_clock(m.SELLER_ACCEPTED, timedelta(hours=13)), ("Refunded", "Removed", "refunded"))

    def test_unconfirmable_offer_is_not_refunded_blind_but_frozen_later(self):
        self.assertEqual(self.run_clock(m.SELLER_ACCEPTED, timedelta(hours=13), trade_offer_id=99)[0],
                         "SellerAccepted")
        with steam(None):
            service.advance(1, at=naive_now() + timedelta(days=4))
        self.assertEqual(self.row(Order).status, "Frozen")

    def test_accepted_offer_found_at_the_deadline_is_not_refunded(self):
        self.assertEqual(self.run_clock(m.SELLER_ACCEPTED, timedelta(hours=13), offer(3), trade_offer_id=99),
                         ("InProtection", "Sold", "held"))

    def test_release_only_after_protection_and_a_second_check(self):
        delivered = {"trade_offer_id": 99, "delivered_at": naive_now()}
        self.assertEqual(self.run_clock(m.IN_PROTECTION, timedelta(days=7), offer(3), **delivered)[0],
                         "InProtection")
        with steam(offer(3)):
            service.advance(1, at=naive_now() + timedelta(days=8, minutes=1))
        self.assertEqual((self.row(Order).status, db.session.get(SimulatedPayment, "sim_1").state),
                         ("Released", "released"))

    def test_reversal_refunds(self):
        self.assertEqual(self.run_clock(m.IN_PROTECTION, timedelta(days=1), offer(6),
                                        trade_offer_id=99, delivered_at=naive_now()),
                         ("Refunded", "Removed", "refunded"))

    def test_silent_steam_never_releases(self):
        delivered = {"trade_offer_id": 99, "delivered_at": naive_now()}
        self.assertEqual(self.run_clock(m.IN_PROTECTION, timedelta(days=9), **delivered)[0], "InProtection")
        with steam(None):
            service.advance(1, at=naive_now() + timedelta(days=12))
        self.assertEqual(self.row(Order).status, "Frozen")

    def test_freeze_with_no_decision(self):
        self.assertEqual(self.run_clock(m.FROZEN, timedelta(days=31), frozen_at=naive_now())[0], "Refunded")

    def test_freeze_after_delivery_pays_the_seller(self):
        result = self.run_clock(m.FROZEN, timedelta(days=31), frozen_at=naive_now(), delivered_at=naive_now())
        self.assertEqual(result, ("Released", "Sold", "released"))

    def test_wrong_offer_can_be_replaced(self):
        self.sale(m.SELLER_ACCEPTED)
        with steam({}):
            self.assertTrue(service.record_offer(1, 12))
            service.check_steam(1)
        self.assertIsNone(self.row(Order).trade_offer_id)
        with steam(offer()):
            self.assertTrue(service.record_offer(1, 99))
            service.check_steam(1)
        self.assertEqual(self.row(Order).status, "OfferSent")


class ProveTheTrade(AppTestCase):
    """Step 6: a sale, a decline, an expiry and a reversal on day 6, against a pretend Steam."""

    def deliver(self):
        self.sale(m.SELLER_ACCEPTED)
        with steam(offer(3)):
            service.record_offer(1, 99)
            service.check_steam(1)
        self.assertEqual(self.row(Order).status, "InProtection")
        self.assertEqual((self.row(Order).trade_id, self.row(Order).received_assetid), ("5000", 8555))

    def later(self, days, **steam_says):
        with steam(steam_says.pop("offer", offer(3)), **steam_says):
            service.advance(1, at=naive_now() + timedelta(days=days))
        return self.row(Order).status, db.session.get(SimulatedPayment, "sim_1").state

    def test_sale(self):
        self.deliver()
        self.assertEqual(self.later(8.1), ("Released", "released"))

    def test_decline(self):
        self.sale(m.OFFER_SENT, trade_offer_id=99)
        self.assertEqual(self.later(0, offer=offer(7)), ("Refunded", "refunded"))

    def test_expiry(self):
        self.sale(m.SELLER_ACCEPTED)
        self.assertEqual(self.later(1), ("Refunded", "refunded"))

    def test_reversal_on_day_6_while_the_offer_still_looks_accepted(self):
        self.deliver()
        self.assertEqual(self.later(6, status=12), ("Refunded", "refunded"))

    def test_trade_status_silent_means_no_payment(self):
        self.deliver()
        self.assertEqual(self.later(8.1, status=1), ("InProtection", "held"))
        self.assertEqual(self.later(12, status=1), ("Frozen", "held"))

    def test_item_leaving_the_buyer_freezes(self):
        self.deliver()  # the item is seen in the buyer's inventory
        self.assertEqual(self.later(3, buyer_has=()), ("Frozen", "held"))

    def test_item_never_seen_or_private_says_nothing(self):
        self.sale(m.OFFER_SENT, trade_offer_id=99)
        self.assertEqual(self.later(1, buyer_has=())[0], "InProtection")
        self.assertEqual(self.later(2, buyer_has=None)[0], "InProtection")

    def test_one_reversal_checks_the_sellers_other_sales_at_once(self):
        self.deliver()
        db.session.add(Listing(id=2, seller_id=SELLER, asset_id=db.session.query(Asset).first().id,
                               assetid=555, price=100, icon_url="i", status="Sold"))
        db.session.add(SimulatedPayment(reference="sim_2", buyer_id=BUYER, seller_id=SELLER, amount=100,
                                        state="held"))
        db.session.add(Order(id=2, buyer_id=BUYER, seller_id=SELLER, listing_id=2, amount=100,
                             payment_reference="sim_2", status=m.IN_PROTECTION, trade_offer_id=98,
                             trade_id="5000", funded_at=naive_now(), delivered_at=naive_now()))
        db.session.commit()
        with steam(offer(3), status=12):
            service.advance(1)
        self.assertEqual((self.row(Order).status, self.row(Order, 2).status), ("Refunded", "Refunded"))

    def test_buyer_report_freezes_only_their_own_delivered_order(self):
        self.deliver()
        report = {"reason": "not_received"}
        with steam(offer(3)):
            self.assertEqual(self.post(self.seller, "/api/report-problem/1", json=report).status_code, 403)
            self.assertEqual(self.post(self.buyer, "/api/report-problem/1", json={"reason": "x"}).status_code, 400)
            self.assertEqual(self.post(self.buyer, "/api/report-problem/1", json=report).status_code, 200)
        self.assertEqual(self.row(Order).status, "Frozen")
        self.assertEqual(db.session.get(SimulatedPayment, "sim_1").state, "held")
        self.assertIn(b"Frozen", self.get(self.buyer, "/my-purchases").data)


class ExtensionEndpoints(AppTestCase):
    """Step 7: what the extension may ask and do."""
    ORIGIN = "chrome-extension://knfiljkpnoalgndfebfmninnafckckbf"

    def report(self, client, origin=ORIGIN, **kwargs):
        with steam(offer(2)):
            return self.post(client, "/api/me/trade-sent", origin=origin, token=None,
                             json={"order_id": 1, "trade_offer_id": "99"}, **kwargs)

    def test_extension_reports_an_offer_and_steam_decides(self):
        self.sale(m.SELLER_ACCEPTED)
        self.assertEqual(self.report(self.buyer).status_code, 403)
        self.assertEqual(self.report(self.seller, origin="chrome-extension://other").status_code, 403)
        self.assertEqual(self.report(self.seller, origin="https://evil.example").status_code, 403)
        self.assertEqual(self.report(self.seller, origin="moz-extension://random").status_code, 403)
        self.assertEqual(self.report(self.seller).status_code, 200)
        self.assertEqual(self.row(Order).status, "OfferSent")

    def test_trade_details_are_only_for_the_seller(self):
        self.sale(m.SELLER_ACCEPTED)
        self.assertEqual(self.get(self.buyer, "/api/get-trade-payload/1").status_code, 403)
        payload = self.get(self.seller, "/api/get-trade-payload/1").get_json()["payload"]
        self.assertEqual((payload["order_id"], payload["item_assetid"], payload["seller_steam_id"]),
                         (1, "555", str(STEAM_ID[SELLER])))

    def test_status_shows_each_side_only_their_own_orders(self):
        self.sale(m.OFFER_SENT, trade_offer_id=99)
        buyer = self.get(self.buyer, "/api/me/extension-status").get_json()
        self.assertEqual((buyer["sales"], buyer["purchases"][0]["offer_id"]), ([], "99"))
        other = self.get(self.stranger, "/api/me/extension-status").get_json()
        self.assertEqual((other["sales"], other["purchases"]), ([], []))

    def test_sales_page_offers_the_manual_way(self):
        self.sale(m.SELLER_ACCEPTED)
        page = self.get(self.seller, "/my-sales").data
        self.assertIn(b"Send by hand", page)
        self.assertNotIn(b"token=abc", page)  # the buyer's link is only fetched when asked for


class RandomMessages(AppTestCase):
    """Anyone sends anything, in any order, any number of times, while time passes."""

    def message(self, rng, order_id):
        # Weighted towards the seller and towards little time passing, so that sales also get far
        client = rng.choice((self.seller, self.seller, self.seller, self.buyer, self.stranger))
        offer_id = rng.choice(("98", "99", "99", "99"))
        choice = rng.choice((0, 1, 1, 2, 2, 2, 3, 3, 4, 5, 5, 6, 7))
        if choice == 0:
            self.post(client, "/api/buy-listing", json={"listing_id": 1})
        elif choice == 1:
            self.post(client, f"/api/accept-trade/{order_id}")
        elif choice == 2:
            self.post(client, "/api/send-trade-response",
                      json={"transaction_id": order_id, "trade_offer_id": offer_id,
                            "status": rng.choice(("success", "success", "error"))})
        elif choice == 3:
            self.post(client, "/api/me/process-matching-offers",
                      json=[{"offer_id": offer_id, "state": rng.choice((2, 3, 7))}])
        elif choice == 4:
            self.post(client, "/my-listings/delete", data={"listing_id": 1})
        elif choice == 5:
            service.advance(order_id, at=naive_now() + timedelta(hours=rng.choice((0, 0, 0, 0, 13, 200, 300, 800))))
        elif choice == 6 and rng.random() < 0.1:
            service.freeze(order_id, "test")
        elif choice == 7 and rng.random() < 0.2:
            self.post(client, f"/api/report-problem/{order_id}", json={"reason": "reverted"})

    def check_invariants(self):
        db.session.expire_all()
        open_orders = 0
        for order in Order.query.all():
            history = OrderEvent.query.filter_by(order_id=order.id).order_by(OrderEvent.id).all()
            self.assertEqual(history[0].to_status, m.AWAITING_PAYMENT)
            for before, event in zip(history, history[1:], strict=False):
                self.assertEqual(event.from_status, before.to_status)
                if event.from_status != event.to_status:
                    self.assertIn(event.actor, m.MOVES[(event.from_status, event.to_status)])
            self.assertEqual(history[-1].to_status, order.status)

            state = db.session.get(SimulatedPayment, order.payment_reference).state
            expected = {m.RELEASED: "released", m.REFUNDED: "refunded",
                        m.AWAITING_PAYMENT: "started", m.EXPIRED: "started"}.get(order.status, "held")
            self.assertEqual(state, expected, order.status)
            open_orders += order.status not in m.FINAL
        self.assertLessEqual(open_orders, 1)  # one listing cannot be sold twice
        self.assertEqual(self.row(Listing).status == "Locked",
                         any(o.status not in (*m.FINAL, m.IN_PROTECTION) and not o.delivered_at
                             for o in Order.query.all()))

    def test_random_messages_cannot_make_an_illegal_state(self):
        seen = set()
        for seed in range(150):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                self.tearDown()
                self.setUp()
                self.app.config["RATE_LIMIT_PER_MINUTE"] = 10_000
                for _ in range(60):
                    latest = db.session.query(db.func.max(Order.id)).scalar() or 1
                    says = rng.choice((None, {}, offer(2), offer(2), offer(3), offer(3), offer(7), offer(9),
                                       offer(3, assetid="1")))
                    with steam(says, status=rng.choice((3, 3, 3, 3, 12, 1)),
                               buyer_has=rng.choice((("8555",), ("8555",), (), None))):
                        if Order.query.count() or rng.random() < 0.5:
                            if db.session.get(Order, latest):
                                self.message(rng, latest)
                            else:
                                self.post(self.buyer, "/api/buy-listing", json={"listing_id": 1})
                    self.check_invariants()
                    seen.update(o.status for o in Order.query.all())
        self.app.config["RATE_LIMIT_PER_MINUTE"] = 30
        self.assertGreaterEqual(seen, {m.FUNDED, m.SELLER_ACCEPTED, m.OFFER_SENT, m.IN_PROTECTION,
                                       m.RELEASED, m.REFUNDED, m.FROZEN})
        self.assertEqual({SELLER, BUYER, STRANGER}, {u.id for u in User.query.all()})


if __name__ == "__main__":
    unittest.main()
