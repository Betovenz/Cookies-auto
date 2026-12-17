"""Copy a shop Cookie directly from Bluelink without a matched Chrome profile."""

import threading
import unittest
from unittest.mock import patch

from ext_core import InstallerError
from web_app import AppState


class BluelinkCopyCookieTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = AppState.__new__(AppState)
        self.state.lock = threading.RLock()

    def test_copies_cookie_returned_by_shop_detail(self) -> None:
        self.state._call_bluelink = lambda operation: (operation("token"), "token")
        with (
            patch(
                "web_app.fetch_commission_shop",
                return_value={"shop_name": "B เช้า 01", "shop_cookie": "SPC_F=fresh"},
            ) as fetch,
            patch("web_app.set_clipboard_text") as clipboard,
        ):
            message = self.state.copy_bluelink_shop_cookie("584")
        fetch.assert_called_once_with("token", "584")
        clipboard.assert_called_once_with("SPC_F=fresh")
        self.assertIn("B เช้า 01", message)

    def test_rejects_shop_without_cookie(self) -> None:
        self.state._call_bluelink = lambda operation: ({"shop_name": "Empty"}, "token")
        with self.assertRaisesRegex(InstallerError, "ไม่มี Cookie"):
            self.state.copy_bluelink_shop_cookie("1")


if __name__ == "__main__":
    unittest.main()
