"""Exercise failed-shop retries without calling the BlueLink service."""

import threading
import unittest
from collections import Counter
from unittest.mock import patch

from bluelink_api import BluelinkApiError
from web_app import AppState, COOKIE_TEST_CONCURRENCY


class CookieTestRetryTests(unittest.TestCase):
    def test_retries_transient_errors_and_rechecks_only_failed_shops(self) -> None:
        state = AppState.__new__(AppState)
        state.lock = threading.RLock()
        state.bluelink_session_generation = 0
        state.bluelink_cookie_test = {"running": False, "shops": []}
        state.bluelink_cookie_test_source = []
        state.bluelink_cookie_test_stop = False
        state.bluelink_shops_cache = {}
        state.bluelink_shops_token = ""
        state.profile_data = {}
        state.profiles = []
        state.revision = 0
        state._call_bluelink = lambda operation: (operation("test-token"), "test-token")
        state._require_bluelink_token = lambda: "test-token"

        shops = [
            {"id": 1, "shop_name": "One", "shopee_username": "one"},
            {"id": 2, "shop_name": "Two", "shopee_username": "two"},
        ]
        calls = Counter()
        call_lock = threading.Lock()

        def status(_token: str, shop_id: str) -> dict:
            with call_lock:
                calls[shop_id] += 1
                attempt = calls[shop_id]
            if shop_id == "1" and attempt <= 2:
                raise BluelinkApiError("temporary failure")
            if shop_id == "2" and attempt <= 6:
                raise BluelinkApiError("temporary failure")
            return {"status": "valid", "valid": True}

        with (
            patch("web_app.fetch_all_commission_shops", return_value=shops),
            patch("web_app.fetch_shop_cookie_status", side_effect=status),
            patch("web_app.time.sleep"),
        ):
            first = state.test_bluelink_cookies()
            self.assertEqual(COOKIE_TEST_CONCURRENCY, 50)
            self.assertEqual(first["processed"], 2)
            self.assertEqual(first["errorCount"], 1)
            self.assertEqual(calls, {"1": 3, "2": 6})

            retried = state.test_bluelink_cookies(retry_errors=True)
            self.assertEqual(retried["processed"], 2)
            self.assertEqual(retried["errorCount"], 0)
            self.assertEqual(retried["validCount"], 2)
            self.assertEqual(calls, {"1": 3, "2": 7})
            self.assertEqual(set(state.bluelink_shops_cache), {"1", "2"})


if __name__ == "__main__":
    unittest.main()
