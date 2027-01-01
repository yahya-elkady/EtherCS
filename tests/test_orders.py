"""Step 3: every allowed move, every refused one, the deadlines, and random messages."""
import itertools
import random
import unittest
from datetime import timedelta
from unittest.mock import patch

from support import BUYER, SELLER, STRANGER, AppTestCase, Listing, Order, db, naive_now

from ethercs.models import OrderEvent, SimulatedPayment, User
from ethercs.orders import machine as m
from ethercs.orders import offers, service

STATES = (*m.OPEN, *m.FINAL)
ACTORS = ("buyer", "seller", "steam", "payment", "system", "arbiter")
ALLOWED = [(a, b, actor) for (a, b), actors in m.MOVES.items() for actor in sorted(actors)]


def offer(state=2, offer_id="99", assetid="555"):
    return {"tradeofferid": offer_id, "is_our_offer": True, "accountid_other": BUYER, "trade_offer_state": state,
            "items_to_give": [{"appid": 730, "assetid": assetid}]}


def steam(value):
    """Steam answering with this offer. None means Steam did not answer."""
    response = None if value is None else {"response": {"offer": value} if value else {}}
    return patch.object(offers, "fetch_trade_info", return_value=response)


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


class RandomMessages(AppTestCase):
    """Anyone sends anything, in any order, any number of times, while time passes."""

    def message(self, rng, order_id):
        # Weighted towards the seller and towards little time passing, so that sales also get far
        client = rng.choice((self.seller, self.seller, self.seller, self.buyer, self.stranger))
        offer_id = rng.choice(("98", "99", "99", "99"))
        choice = rng.choice((0, 1, 1, 2, 2, 2, 3, 3, 4, 5, 5, 6))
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
        elif rng.random() < 0.1:
            service.freeze(order_id, "test")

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
                    with steam(says):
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
