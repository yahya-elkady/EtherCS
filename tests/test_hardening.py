"""The rest of Step 1, and the checks added before it."""
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from support import SELLER, SITE, STEAM_ID, AppTestCase, Listing, Order, db, inventory

from ethercs.auth import openid
from ethercs.escrow import payments as escrow
from ethercs.listings import routes as listing_routes
from ethercs.models import SimulatedPayment, naive_now
from ethercs.orders import offers, service

CLAIMED = f"https://steamcommunity.com/openid/id/{STEAM_ID[SELLER]}"


def login_response(issued=None, **changes):
    issued = issued or datetime.now(UTC)
    args = {"openid.mode": "id_res", "openid.op_endpoint": openid.STEAM_OPENID_URL,
            "openid.claimed_id": CLAIMED, "openid.identity": CLAIMED,
            "openid.return_to": f"{SITE}/after-login",
            "openid.response_nonce": issued.strftime("%Y-%m-%dT%H:%M:%SZ") + "abc",
            "openid.signed": "signed,op_endpoint,claimed_id,identity,return_to,response_nonce"}
    return {**args, **changes}


EXTENSION_ORIGIN = "chrome-extension://knfiljkpnoalgndfebfmninnafckckbf"


class Login(AppTestCase):

    def verify(self, args):
        with self.app.test_request_context(base_url=SITE), patch.object(openid.requests, "post") as steam:
            steam.return_value.text = "ns:x\nis_valid:true\n"
            return openid.verify_steam_login(args)

    def test_genuine_response_works_once(self):
        args = login_response()
        self.assertEqual(self.verify(args), str(STEAM_ID[SELLER]))
        self.assertIsNone(self.verify(args))

    def test_rejects_other_site_old_or_altered_responses(self):
        for args in (login_response(**{"openid.return_to": "http://evil.test/after-login"}),
                     login_response(**{"openid.op_endpoint": "http://evil.test/"}),
                     login_response(**{"openid.identity": "x/1"}),
                     login_response(**{"openid.signed": "claimed_id,identity"}),
                     login_response(issued=datetime.now(UTC) - timedelta(minutes=10))):
            self.assertIsNone(self.verify(args), args)


class RequestProtection(AppTestCase):

    def delete(self, **kwargs):
        return self.post(self.seller, "/my-listings/delete", data={"listing_id": 1}, **kwargs)

    def test_writes_need_this_origin_and_the_token(self):
        for kwargs in ({"origin": "http://evil.test"}, {"token": None}, {"token": "wrong"},
                       {"origin": EXTENSION_ORIGIN, "token": None}):
            self.assertEqual(self.delete(**kwargs).status_code, 403, kwargs)
        self.assertEqual(self.row(Listing).status, "Active")
        self.assertEqual(self.delete().status_code, 302)

    def test_forms_carry_the_token(self):
        page = self.get(self.seller, "/my-listings/").get_data(as_text=True)
        self.assertGreaterEqual(page.count('method="post"'), 3)
        self.assertEqual(page.count('name="csrf_token" value="token"'), page.count('method="post"'))

    def test_rate_limit(self):
        with patch.dict(self.app.config, {"RATE_LIMIT_PER_MINUTE": 3}):
            codes = [self.post(self.seller, "/api/accept-trade/9").status_code for _ in range(4)]
        self.assertEqual(codes, [403, 403, 403, 429])

    def test_cookie_settings(self):
        self.assertTrue(self.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(self.app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertFalse(self.app.debug)


class ListingsAndPages(AppTestCase):

    def test_item_details_come_from_steam(self):
        with patch.object(listing_routes, "fetch_inventory", return_value=inventory(link="steam://run/730")):
            self.post(self.seller, "/inventory/list",
                      data={"assetid": "777", "price": "5", "icon_url": "form", "inspect_link": "x"})
        listing = Listing.query.filter_by(assetid=777).one()
        self.assertTrue(listing.icon_url.endswith("/real"))
        self.assertEqual(listing.inspect_link, "steam://run/730")

    def test_bad_prices(self):
        for price in ("0", "nan", "inf", "1.001", "abc", "1e20"):
            response = self.post(self.seller, "/my-listings/edit", data={"listing_id": 1, "new_price": price})
            self.assertEqual(response.status_code, 400, price)

    def test_pages_render(self):
        for path in ("/", "/market", "/market/item/1/", "/my-listings/", "/my-sales", "/my-purchases", "/settings"):
            self.assertEqual(self.get(self.seller, path).status_code, 200, path)


class PaymentsAndTrades(AppTestCase):

    def payment(self):
        db.session.expire_all()
        return SimulatedPayment.query.one()

    def buy(self):
        return self.post(self.buyer, "/api/buy-listing", json={"listing_id": 1})

    def test_unconfirmed_payment_reserves_then_expires(self):
        with patch.object(escrow.payments, "confirm", return_value=False):
            self.assertEqual(self.buy().status_code, 402)
            self.assertEqual((self.row(Listing).status, self.row(Order).status), ("Locked", "AwaitingPayment"))
            service.advance(1, at=naive_now() + timedelta(minutes=16))
        self.assertEqual((self.row(Listing).status, self.row(Order).status), ("Active", "Expired"))

    def test_money_goes_one_way_only(self):
        self.buy()
        reference = self.payment().reference
        self.assertTrue(escrow.payments.release(reference))
        self.assertTrue(escrow.payments.release(reference)) # repeat changes nothing
        self.assertFalse(escrow.payments.refund(reference))
        self.assertEqual(self.payment().state, "released")

    def run_offer(self, client, steam_offer):
        with patch.object(offers, "fetch_trade_info", return_value={"response": {"offer": steam_offer}}):
            self.post(client, "/api/me/process-matching-offers", origin=EXTENSION_ORIGIN,
                      token=None, json=[{"offer_id": "99", "state": 3}])
        return self.row(Order).status

    def send_offer(self):
        self.buy()
        self.assertEqual(self.post(self.seller, "/api/accept-trade/1").status_code, 200)
        sent = {"transaction_id": "1", "trade_offer_id": "99", "status": "success"}
        offer = {"tradeofferid": "99", "is_our_offer": True, "accountid_other": 2,
                 "items_to_give": [{"appid": 730, "assetid": "555"}], "trade_offer_state": 2, "tradeid": "5000"}
        with patch.object(offers, "fetch_trade_info", return_value={"response": {"offer": offer}}):
            self.assertEqual(self.post(self.seller, "/api/send-trade-response", json=sent).status_code, 200)
        self.assertEqual(self.row(Order).status, "OfferSent")
        return offer

    def test_sale_is_settled_by_what_steam_says(self):
        offer = self.send_offer()
        self.assertEqual(self.run_offer(self.seller, offer), "OfferSent")  # client claims accepted
        accepted = {**offer, "trade_offer_state": 3}
        wrong_item = {**accepted, "items_to_give": [{"appid": 730, "assetid": "1"}]}
        self.assertEqual(self.run_offer(self.seller, wrong_item), "OfferSent")
        self.assertEqual(self.run_offer(self.seller, accepted), "InProtection")
        self.assertEqual((self.row(Listing).status, self.payment().state), ("Sold", "held"))

    def test_declined_offer_refunds_the_buyer(self):
        offer = self.send_offer()
        self.assertEqual(self.run_offer(self.seller, {**offer, "trade_offer_state": 7}), "Refunded")
        self.assertEqual((self.row(Listing).status, self.payment().state), ("Active", "refunded"))


if __name__ == "__main__":
    unittest.main()
