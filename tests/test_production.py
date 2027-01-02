"""What production needs from the app itself."""
import unittest
from unittest.mock import patch

from support import AppTestCase

from ethercs import create_app, monitoring


class Deployment(AppTestCase):

    def test_health_and_headers(self):
        response = self.app.test_client().get("/healthz")
        self.assertEqual(response.get_json(), {"ok": True})
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertNotIn("Strict-Transport-Security", response.headers)
        with patch.dict(self.app.config, {"BASE_URL": "https://example.test"}):
            self.assertIn("max-age", self.app.test_client().get("/healthz").headers["Strict-Transport-Security"])

    def test_forms_work_behind_the_https_proxy_only_when_it_is_trusted(self):
        headers = {"Origin": "https://example.test", "X-Forwarded-Proto": "https",
                   "X-Forwarded-Host": "example.test", "X-CSRF-Token": "token"}
        for trust, expected in ((False, 403), (True, 401)):
            config = {k: self.app.config[k] for k in ("SQLALCHEMY_DATABASE_URI", "SECRET_KEY", "FERNET_KEY")}
            app = create_app("test", {**config, "TRUST_PROXY": trust})
            client = app.test_client()
            with client.session_transaction() as session:
                session["csrf_token"] = "token"
            status = client.post("/api/buy-listing", json={}, headers=headers).status_code
            self.assertEqual(status, expected, trust)

    def test_launch_caps(self):
        def buy():
            return self.post(self.buyer, "/api/buy-listing", json={"listing_id": 1})

        with patch.dict(self.app.config, {"ORDER_LIMIT": 99}):
            self.assertEqual(buy().status_code, 409)
        with patch.dict(self.app.config, {"HELD_LIMIT": 99}):
            self.assertEqual(buy().status_code, 409)
        with patch.dict(self.app.config, {"ORDER_LIMIT": 100, "HELD_LIMIT": 100}):
            self.assertEqual(buy().status_code, 200)

    def test_error_reports_carry_no_secrets(self):
        event = monitoring.scrub({"request": {"url": "https://x/confirm-email/secret", "cookies": {"session": "a"},
                                              "headers": {"Authorization": "b"}, "query_string": "c", "data": "d"}})
        self.assertEqual(event["request"], {"url": "https://x/confirm-email/"})
        self.assertFalse(monitoring.init(None, "production"))


if __name__ == "__main__":
    unittest.main()
