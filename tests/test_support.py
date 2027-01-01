"""Step 11: notifications, penalties, disputes and the staff panel."""
import unittest
from datetime import timedelta
from unittest.mock import patch

from support import BUYER, SELLER, STRANGER, AppTestCase, Listing, Order, User, db, naive_now

from ethercs import notifications
from ethercs.models import AdminLog, Case, Notification, SimulatedPayment
from ethercs.orders import machine as m
from ethercs.orders import service
from ethercs.support import standing

HOOK = "https://discord.com/api/webhooks/123/abc-def"


class Notifications(AppTestCase):

    def test_both_sides_hear_about_a_sale_and_reading_clears_the_count(self):
        self.post(self.buyer, "/api/buy-listing", json={"listing_id": 1})
        self.assertEqual({n.user_id for n in Notification.query}, {BUYER, SELLER})
        self.assertIn(b"Alerts <span", self.get(self.seller, "/market").data)
        self.assertIn(b"12 hours", self.get(self.seller, "/notifications").data)
        self.assertNotIn(b"Alerts <span", self.get(self.seller, "/market").data)

    def save(self, **values):
        return self.post(self.buyer, "/settings/alerts", data={"csrf_token": "token", **values})

    def test_only_discord_addresses_are_accepted(self):
        for bad in ("http://discord.com/api/webhooks/1/a", "https://evil.example/api/webhooks/1/a",
                    "https://discord.com.evil.example/api/webhooks/1/a", HOOK + "/../../x"):
            self.assertEqual(self.save(discord_webhook=bad).status_code, 400, bad)
        self.assertEqual(self.save(discord_webhook=HOOK).status_code, 302)
        self.assertNotIn(HOOK.encode(), self.row(User, BUYER).discord_webhook)
        self.assertNotIn(b"abc-def", self.get(self.buyer, "/settings").data)

    def test_sends_once_and_only_to_a_confirmed_email(self):
        self.save(discord_webhook=HOOK, email="a@example.com")
        notifications.notify(BUYER, "hello", "/trading")
        db.session.commit()
        with (patch.object(notifications, "send_discord") as discord,
              patch.object(notifications, "send_email") as email):
            notifications.send_pending()
            notifications.send_pending()
        discord.assert_called_once_with(HOOK, "hello\nhttp://ethercs.com:3000/trading")
        email.assert_not_called()

    def test_confirming_an_email(self):
        with patch("ethercs.support.routes.send_email", return_value=True) as send:
            self.save(email="a@example.com")
        link = send.call_args.args[2].split("\n")[1]
        self.assertFalse(self.row(User, BUYER).email_confirmed)
        self.assertEqual(self.get(self.buyer, link + "x").status_code, 400)
        self.get(self.buyer, link)
        self.assertTrue(self.row(User, BUYER).email_confirmed)


class Penalties(AppTestCase):

    def fail_a_sale(self, number):
        db.session.add(Listing(id=10 + number, seller_id=SELLER, asset_id=1, assetid=1000 + number, price=5,
                               icon_url="i"))
        db.session.commit()
        _, order_id = service.place_order(10 + number, BUYER)
        service.advance(order_id, at=naive_now() + timedelta(hours=13))

    def test_warning_then_limit_then_ban(self):
        self.fail_a_sale(1)
        self.assertEqual((standing.strikes(SELLER), standing.selling_problem(SELLER)), (1, None))
        self.fail_a_sale(2)
        self.assertIsNone(standing.selling_problem(SELLER))
        self.assertIn("3 listings", standing.selling_problem(SELLER, adding=3))
        self.fail_a_sale(3)
        self.assertIn("closed", standing.selling_problem(SELLER))
        self.assertEqual(self.row(Listing).status, "Removed")

    def test_a_declined_offer_is_not_a_strike(self):
        self.sale(m.OFFER_SENT)
        service._settle(1, m.OFFER_SENT, "refund", "declined")
        self.assertEqual(standing.strikes(SELLER), 0)

    def test_new_wallet_delays_the_payout(self):
        self.sale(m.IN_PROTECTION, trade_offer_id=99, delivered_at=naive_now())
        later = naive_now() + timedelta(days=9)
        db.session.get(User, SELLER).wallet_changed_at = later - timedelta(hours=1)
        db.session.commit()
        with patch.object(service, "_check_delivered", return_value="confirmed"):
            service.advance(1, at=later)
            self.assertEqual(self.row(Order).status, "InProtection")
            service.advance(1, at=later + timedelta(days=3))
        self.assertEqual(self.row(Order).status, "Released")


class Disputes(AppTestCase):
    """A dispute from start to finish, through the site only."""

    def setUp(self):
        super().setUp()
        self.sale(m.OFFER_SENT, trade_offer_id=99)
        db.session.get(User, STRANGER).role = "support"
        db.session.commit()
        self.staff = self.client(STRANGER)
        self.app.config["DEVELOPER_IDS"] = set()

    def tearDown(self):
        self.app.config["DEVELOPER_IDS"] = {1}
        super().tearDown()

    def form(self, client, path, **data):
        return self.post(client, path, data={"csrf_token": "token", **data})

    def test_from_complaint_to_decision(self):
        self.assertEqual(self.form(self.buyer, "/orders/1/case", reason="short").status_code, 400)
        self.assertEqual(self.form(self.buyer, "/orders/1/case", reason="The offer had the wrong item").status_code,
                         302)
        case = Case.query.one()
        self.assertEqual((self.row(Order).status, case.evidence["trade_offer_id"]), ("Frozen", "99"))
        self.form(self.seller, "/cases/1/note", text="I sent the right one")

        page = self.get(self.staff, "/admin/cases/1").data
        self.assertIn(b"I sent the right one", page)
        self.assertEqual(self.form(self.staff, "/admin/cases/1/decide", move="refund", reason="").status_code, 409)
        self.assertEqual(self.form(self.staff, "/admin/cases/1/decide", move="refund",
                                   reason="Wrong item shown").status_code, 302)
        self.assertEqual((self.row(Order).status, db.session.get(SimulatedPayment, "sim_1").state),
                         ("Refunded", "refunded"))
        case = Case.query.one()
        self.assertEqual((case.status, case.decided_by, case.decision), ("decided", STRANGER, "refund"))
        self.assertEqual(AdminLog.query.one().action, "case.refund")
        self.assertIn(b"Wrong item shown", self.get(self.buyer, "/orders/1").data)

    def test_ordinary_users_cannot_see_or_use_the_panel(self):
        self.form(self.buyer, "/orders/1/case", reason="The offer had the wrong item")
        for client in (self.buyer, self.seller):
            self.assertEqual(self.get(client, "/admin").status_code, 404)
            self.assertEqual(self.form(client, "/admin/cases/1/decide", move="release", reason="x").status_code, 404)
        self.assertEqual(self.form(self.staff, "/admin/users/1", action="ban", reason="x").status_code, 404)

    def test_staff_cannot_decide_their_own_order_and_admin_actions_are_logged(self):
        db.session.get(User, BUYER).role = "admin"
        db.session.commit()
        self.form(self.buyer, "/orders/1/case", reason="The offer had the wrong item")
        self.assertEqual(self.form(self.buyer, "/admin/cases/1/decide", move="refund", reason="me").status_code, 409)
        self.assertEqual(self.form(self.buyer, "/admin/users/1", action="ban", reason="scam").status_code, 302)
        self.assertTrue(self.row(User, SELLER).banned)
        entry = AdminLog.query.one()
        entry.detail = "changed"
        with self.assertRaises(ValueError):
            db.session.commit()
        db.session.rollback()

    def test_staff_freeze(self):
        self.assertEqual(self.form(self.staff, "/admin/freeze", order_id=1, reason="Looks odd").status_code, 302)
        self.assertEqual((self.row(Order).status, Case.query.count()), ("Frozen", 1))
        self.assertEqual(self.get(self.staff, "/admin").status_code, 200)
        self.assertEqual(self.get(self.staff, "/admin/users/1").status_code, 200)

    def test_an_automatic_freeze_opens_a_case(self):
        service.freeze(1, "Steam could not confirm", "system")
        self.assertEqual(Case.query.one().opened_by, None)


if __name__ == "__main__":
    unittest.main()
