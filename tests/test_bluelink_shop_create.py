"""Local preparation checks for adding saved profiles to BlueLink."""

import threading
import unittest

from chrome_profiles import ChromeProfile, ChromeProfileError
from profile_sync import ShopeeProfileData
from web_app import AppState, InstallerError


class BluelinkShopCreateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = AppState.__new__(AppState)
        self.state.lock = threading.RLock()
        self.state.bluelink_session_generation = 0
        self.state.profiles = [ChromeProfile(directory="Profile 1", name="ร้านตัวอย่าง")]
        self.state.profile_data = {
            "Profile 1": ShopeeProfileData(cookies="SPC_F=latest", received_at=1234.0)
        }
        self.state._require_bluelink_token = lambda: "current-token"

    def test_uses_profile_name_and_latest_saved_cookie(self) -> None:
        request = self.state.prepare_bluelink_shop_create("Profile 1")["request"]
        self.assertEqual(request["url"], "https://videofindapi.bluelink.asia/api/commission/shops")
        self.assertEqual(request["apiToken"], "current-token")
        self.assertEqual(request["shopName"], "ร้านตัวอย่าง")
        self.assertEqual(request["shopCookie"], "SPC_F=latest")
        self.assertEqual(request["cookieReceivedAt"], 1234.0)

    def test_rejects_missing_or_blank_cookie(self) -> None:
        self.state.profile_data.clear()
        with self.assertRaises(InstallerError):
            self.state.prepare_bluelink_shop_create("Profile 1")
        self.state.profile_data["Profile 1"] = ShopeeProfileData(cookies="  ")
        with self.assertRaises(InstallerError):
            self.state.prepare_bluelink_shop_create("Profile 1")

    def test_rejects_unknown_profile(self) -> None:
        with self.assertRaises(ChromeProfileError):
            self.state.prepare_bluelink_shop_create("Profile 99")

    def test_presence_matches_remote_shop_name_and_username(self) -> None:
        self.state.profiles.extend([
            ChromeProfile(directory="Profile 2", name="ชื่อไม่ตรง"),
            ChromeProfile(directory="Profile 3", name="ร้านใหม่"),
            ChromeProfile(directory="Profile 4", name="ร้านใหม่อีกโปรไฟล์"),
            ChromeProfile(directory="Profile 5", name="ยังไม่มีชื่อช่อง"),
            ChromeProfile(directory="Profile 6", name="ชื่อไม่ตรงอีกโปรไฟล์"),
        ])
        self.state.profile_data["Profile 1"] = ShopeeProfileData(
            cookies="SPC_F=latest", received_at=1234.0, user_name="channel-one"
        )
        self.state.profile_data["Profile 2"] = ShopeeProfileData(
            cookies="SPC_F=other", user_name="@channel-two"
        )
        self.state.profile_data["Profile 3"] = ShopeeProfileData(cookies="", user_name="new-channel")
        self.state.profile_data["Profile 4"] = ShopeeProfileData(cookies="", user_name="@NEW-CHANNEL")
        self.state.profile_data["Profile 6"] = ShopeeProfileData(cookies="", user_name="CHANNEL-TWO")
        self.state._call_bluelink = lambda operation: ([
            {"shop_name": " ร้านตัวอย่าง ", "shopee_username": "channel-one"},
            {"shop_name": "อีกร้าน", "shopee_username": "CHANNEL-TWO"},
        ], "current-token")

        result = self.state.get_bluelink_shop_presence()
        self.assertEqual(result["existingDirectories"], ["Profile 1", "Profile 2", "Profile 6"])
        self.assertEqual(result["missingDirectories"], ["Profile 3", "Profile 4"])
        self.assertEqual(result["totalShops"], 2)
        self.assertEqual(result["missingCount"], 1)


if __name__ == "__main__":
    unittest.main()
