"""Focused checks for app login and token renewal, without network calls."""

import base64
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bluelink_store import BluelinkCredentialsStore, BluelinkTokenData, BluelinkTokenStore
from web_app import AppState


def token_expiring_in(seconds: int) -> str:
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": int(time.time()) + seconds}).encode("utf-8")
    ).decode("ascii").rstrip("=")
    return f"header.{payload}.signature"


class AppLoginTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.state = AppState.__new__(AppState)
        self.state.lock = threading.RLock()
        self.state.bluelink_login_lock = threading.RLock()
        self.state.bluelink_store = BluelinkTokenStore(root / "token.json")
        self.state.bluelink_credentials_store = BluelinkCredentialsStore(root / "credentials.json")
        self.state.bluelink_token = BluelinkTokenData()
        self.state.bluelink_login_retry_at = 0.0
        self.state.bluelink_session_generation = 0
        self.state.bluelink_message = ""
        self.state.bluelink_shops_token = ""
        self.state.bluelink_shops_cache = {}
        self.state.bluelink_shops_date = ""
        self.state.bluelink_cookie_test_source = []
        self.state.bluelink_cookie_test_stop = False
        self.state.bluelink_pull = {}
        self.state.bluelink_cookie_test = {}
        self.state.collection_condition = threading.Condition(self.state.lock)
        self.state.collection_job = {"running": False}
        self.state.collection_should_stop = False
        self.state.status = ""
        self.state.status_kind = ""
        self.state.revision = 0

    def response(self, seconds: int = 3600, plan_end: str = "2027-06-18T00:00:00.000Z") -> dict:
        return {
            "token": token_expiring_in(seconds),
            "user": {
                "id": 44,
                "username": "test_user",
                "name": "Test User",
                "role": "user",
                "planCode": "INFINITE",
                "planName": "INFINITE",
                "planEndAt": plan_end,
            },
        }

    def test_login_persists_encrypted_credentials_and_metadata(self) -> None:
        with patch("web_app.login_bluelink_api", return_value=self.response()):
            result = self.state.login_bluelink(" test_user ", "secret")
        self.assertTrue(result["authenticated"])
        self.assertEqual(result["user"]["username"], "test_user")
        self.assertEqual(self.state.bluelink_credentials_store.load().password, "secret")
        self.assertNotIn("secret", self.state.bluelink_credentials_store.path.read_text(encoding="utf-8"))
        self.assertTrue(self.state.bluelink_token.expires_at > time.time())

    def test_expired_token_waits_for_manual_refresh(self) -> None:
        with patch("web_app.login_bluelink_api", side_effect=[self.response(2), self.response(7200)]) as request:
            self.state.login_bluelink("test_user", "secret")
            self.state.bluelink_token = BluelinkTokenData(
                token=token_expiring_in(-1),
                username="test_user",
                expires_at=time.time() - 1,
            )
            self.assertFalse(self.state.ensure_bluelink_login())
            self.assertIn("กรุณาเข้าระบบอีกครั้ง", self.state.bluelink_message)
            self.assertTrue(self.state.refresh_bluelink_login()["authenticated"])
        self.assertEqual(request.call_count, 2)

    def test_expired_plan_blocks_app_and_clears_saved_login(self) -> None:
        with patch("web_app.login_bluelink_api", return_value=self.response()):
            self.state.login_bluelink("test_user", "secret")
        self.state.bluelink_token = BluelinkTokenData(
            token=token_expiring_in(3600),
            username="test_user",
            plan_end_at=time.time() - 1,
        )
        self.assertFalse(self.state.ensure_bluelink_login())
        self.assertFalse(self.state.bluelink_credentials_store.path.exists())
        self.assertFalse(self.state.bluelink_token.token)

    def test_logout_clears_local_session_and_prevents_automatic_login(self) -> None:
        with patch("web_app.login_bluelink_api", return_value=self.response()) as request:
            self.state.login_bluelink("test_user", "secret")
            self.state.collection_job["running"] = True
            result = self.state.logout_bluelink()
            self.assertFalse(result["authenticated"])
            self.assertEqual(result["message"], "กรุณาเข้าสู่ระบบ")
            self.assertTrue(self.state.collection_should_stop)
            self.assertFalse(self.state.bluelink_store.path.exists())
            self.assertFalse(self.state.bluelink_credentials_store.path.exists())
            self.assertFalse(self.state.ensure_bluelink_login())
        self.assertEqual(request.call_count, 1)

    def test_logout_waits_for_in_flight_automatic_login(self) -> None:
        self.state.bluelink_credentials_store.save("test_user", "secret")
        started = threading.Event()
        release = threading.Event()

        def delayed_login(_username: str, _password: str) -> dict:
            started.set()
            self.assertTrue(release.wait(5))
            return self.response()

        with patch("web_app.login_bluelink_api", side_effect=delayed_login):
            automatic = threading.Thread(target=self.state.ensure_bluelink_login)
            automatic.start()
            self.assertTrue(started.wait(5))
            logout = threading.Thread(target=self.state.logout_bluelink)
            logout.start()
            release.set()
            automatic.join(5)
            logout.join(5)
        self.assertFalse(automatic.is_alive())
        self.assertFalse(logout.is_alive())
        self.assertFalse(self.state.ensure_bluelink_login())
        self.assertFalse(self.state.bluelink_credentials_store.path.exists())


if __name__ == "__main__":
    unittest.main()
