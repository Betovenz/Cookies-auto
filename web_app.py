"""Local HTML UI for Bluelink Profile Manager."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
import time
import traceback
import webbrowser
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

from chrome_profiles import (
    ChromeProfile,
    ChromeProfileError,
    list_chrome_profiles,
    local_state_path,
    chrome_user_data_dir,
    open_chrome_profile,
)
from profile_store import ProfileStore
from profile_sync import ProfileSyncServer, ShopeeProfileData
from bluelink_api import (
    BluelinkApiError,
    fetch_all_commission_shops,
    fetch_commission_shop,
    fetch_commission_shops,
    fetch_shop_cookie_status,
    login as login_bluelink_api,
)
from bluelink_store import (
    BluelinkCredentialsStore,
    BluelinkTokenData,
    BluelinkTokenStore,
)
from shopee_session import check_cookie_online
from windows_chrome_navigation import (
    chrome_window_handles,
    close_chrome_window,
    navigate_chrome_window,
    newest_chrome_window,
    set_clipboard_text,
)
from installer_service import ExtensionInstaller, pick_folder_dialog
from ext_core import InstallerError, installation_state, read_extension


SOURCE_ROOT = Path(__file__).resolve().parent
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else SOURCE_ROOT
ASSET_ROOT = Path(getattr(sys, "_MEIPASS", SOURCE_ROOT))
WEB_ROOT = ASSET_ROOT / "web"
BUNDLED_EXTENSION_DIRECTORY = ROOT / "shopee-cookie-copier"


def _data_dir() -> Path:
    """A stable per-user data folder that survives restarts.

    The Electron build runs this backend from a fresh temp folder each launch,
    so ROOT is not persistent there; %LOCALAPPDATA% is.
    """
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "ChromeProfileManager" if base else ROOT / "data"


DATA_DIR = _data_dir()
PROFILE_LOG_PATH = DATA_DIR / "shopee_profile_log.json"
BLUELINK_TOKEN_PATH = DATA_DIR / "bluelink_token.json"
BLUELINK_CREDENTIALS_PATH = DATA_DIR / "bluelink_credentials.json"
EXTENSION_DIRECTORY = DATA_DIR / "extensions" / "shopee-cookie-copier"


def _migrate_old_log() -> None:
    """Carry over data saved next to the exe by earlier versions, once."""
    old = ROOT / "data" / "shopee_profile_log.json"
    if old == PROFILE_LOG_PATH or PROFILE_LOG_PATH.exists() or not old.is_file():
        return
    try:
        import shutil

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(old, PROFILE_LOG_PATH)
    except OSError:
        pass


_migrate_old_log()
SHOPEE_HOME_URL = "https://shopee.co.th/"
MAX_BODY_BYTES = 64 * 1024
COOKIE_SYNC_TIMEOUT_SECONDS = 40
CHROME_CLOSE_TIMEOUT_SECONDS = 20
SHOPEE_LINK_WAIT_SECONDS = 3.0
COOKIE_TEST_CONCURRENCY = 50
COOKIE_TEST_RETRIES = 5


class AppState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.store = ProfileStore(PROFILE_LOG_PATH)
        self.profile_data = self.store.load()
        self.bluelink_store = BluelinkTokenStore(BLUELINK_TOKEN_PATH)
        self.bluelink_credentials_store = BluelinkCredentialsStore(BLUELINK_CREDENTIALS_PATH)
        self.bluelink_token = self.bluelink_store.load()
        # Legacy tokens without app-user metadata must not bypass the login gate.
        if self.bluelink_token.token and not self.bluelink_token.username:
            self.bluelink_store.clear()
            self.bluelink_token = BluelinkTokenData()
        self.bluelink_login_lock = threading.RLock()
        self.bluelink_login_retry_at = 0.0
        self.bluelink_session_generation = 0
        self.bluelink_message = ""
        self.bluelink_shops_cache: dict[str, dict[str, Any]] = {}
        self.bluelink_shops_date = ""
        self.bluelink_shops_token = ""
        self.bluelink_pull: dict[str, Any] = {
            "running": False,
            "processed": 0,
            "total": 0,
            "expired": 0,
            "message": "",
            "shops": [],
        }
        self.bluelink_cookie_test: dict[str, Any] = {
            "running": False,
            "processed": 0,
            "total": 0,
            "valid": 0,
            "invalid": 0,
            "errors": 0,
            "concurrency": COOKIE_TEST_CONCURRENCY,
            "stopped": False,
            "message": "",
            "shops": [],
        }
        self.bluelink_cookie_test_source: list[dict[str, Any]] = []
        self.bluelink_cookie_test_stop = False
        self.profiles: list[ChromeProfile] = []
        self.local_state_error = ""
        self.extension_status: dict[str, str] = {}
        self.collection_condition = threading.Condition(self.lock)
        self.collection_events: dict[str, dict[str, Any]] = {}
        self.collection_serial = 0
        self.collection_profiles: dict[str, dict[str, Any]] = {}
        self.collection_job: dict[str, Any] = {
            "running": False,
            "total": 0,
            "completed": 0,
            "success": 0,
            "failed": 0,
            "currentDirectory": "",
            "startedAt": 0,
            "finishedAt": 0,
            "message": "",
            "paused": False,
            "openWindows": 0,
            "mode": "batch",
            "batchSize": 10,
        }
        # Live controls for the running collection (guarded by collection_condition).
        self.collection_should_stop = False
        self.collection_paused = False
        self.collection_resume = False
        self.collection_skip = False
        self.collection_open_windows: list[int] = []
        self.collection_mode = "batch"
        self.collection_batch_size = 10
        self.active_operation = "idle"
        self.installer = ExtensionInstaller(
            EXTENSION_DIRECTORY,
            BUNDLED_EXTENSION_DIRECTORY,
            begin_operation=self._begin_operation,
            end_operation=self._end_operation,
            current_operation=self._current_operation,
        )
        self.loaded_at = time.time()
        self.status = "กำลังโหลดข้อมูล..."
        self.status_kind = "busy"
        self.revision = 0
        self.sync_server = ProfileSyncServer(
            self.receive_profile_data,
            self.receive_profile_status,
        )
        self.reload_profiles()

    def close(self) -> None:
        self.sync_server.close()

    def _touch(self) -> None:
        self.revision += 1

    def _current_operation(self) -> str:
        with self.lock:
            return self.active_operation

    def _begin_operation(self, operation: str) -> None:
        labels = {
            "collecting_cookies": "กำลังดึง Cookies",
            "installing_extension": "กำลังติดตั้ง Extension",
            "migrating_extension": "กำลังย้าย Extension",
            "updating_extension": "กำลังอัปเดต Extension",
            "scanning_extension": "กำลังคัดลอก/สแกน Extension",
        }
        with self.lock:
            if self.active_operation != "idle":
                current = labels.get(self.active_operation, self.active_operation)
                raise InstallerError(f"เริ่มงานใหม่ไม่ได้ • {current}")
            self.active_operation = operation
            self._touch()

    def _end_operation(self, operation: str) -> None:
        with self.lock:
            if self.active_operation == operation:
                self.active_operation = "idle"
                self._touch()

    def set_status(self, message: str, kind: str = "ok") -> None:
        with self.lock:
            self.status = message
            self.status_kind = kind
            self._touch()

    def reload_profiles(self) -> None:
        with self.lock:
            try:
                self.profiles = list_chrome_profiles()
                self.local_state_error = ""
                self.loaded_at = time.time()
                self.status = f"พร้อมใช้งาน • พบ {len(self.profiles)} โปรไฟล์"
                self.status_kind = "ok"
            except ChromeProfileError as exc:
                self.profiles = []
                self.local_state_error = str(exc)
                self.loaded_at = time.time()
                self.status = "อ่าน Chrome Local State ไม่สำเร็จ"
                self.status_kind = "error"
            self._touch()
            available = {profile.directory for profile in self.profiles}
            self.extension_status = {
                directory: installed
                for directory, installed in self.extension_status.items()
                if directory in available
            }

    def get_profile(self, directory: str) -> ChromeProfile:
        with self.lock:
            profile = next((item for item in self.profiles if item.directory == directory), None)
        if profile is None:
            raise ChromeProfileError(f"ไม่พบโปรไฟล์ {directory!r}")
        return profile

    def snapshot(self) -> dict[str, Any]:
        authenticated = self.ensure_bluelink_login()
        with self.lock:
            profiles = []
            for profile in self.profiles if authenticated else []:
                saved = self.profile_data.get(profile.directory)
                extension_state = self.extension_status.get(profile.directory)
                profiles.append(
                    {
                        "directory": profile.directory,
                        "name": profile.display_name,
                        "email": profile.user_name,
                        "userName": saved.user_name if saved else "",
                        "userId": saved.user_id if saved else "",
                        "extensionVersion": saved.extension_version if saved else "",
                        "receivedAt": saved.received_at if saved else 0,
                        "lastCheckedAt": saved.last_checked_at if saved else 0,
                        "isOnline": saved.is_online if saved else None,
                        "checkMessage": saved.check_message if saved else "",
                        "hasCookie": bool(saved and saved.cookies),
                        "extensionInstalled": (
                            None if extension_state is None else extension_state != "missing"
                        ),
                        "extensionInstallState": extension_state,
                        "collection": self.collection_profiles.get(profile.directory),
                    }
                )
            return {
                "profiles": profiles,
                "localStatePath": str(local_state_path()),
                "localStateError": self.local_state_error,
                "loadedAt": self.loaded_at,
                "status": self.status,
                "statusKind": self.status_kind,
                "revision": self.revision,
                "cookieCollection": dict(self.collection_job),
                "activeOperation": self.active_operation,
                "bluelink": self._bluelink_snapshot(),
                "appAuth": self._app_auth_snapshot(authenticated),
                "bluelinkPull": dict(self.bluelink_pull),
                "bluelinkCookieTest": dict(self.bluelink_cookie_test),
            }

    def _app_auth_snapshot(self, authenticated: bool | None = None) -> dict[str, Any]:
        data = self.bluelink_token
        if authenticated is None:
            authenticated = bool(data.token and not data.expired and not data.plan_expired)
        return {
            "authenticated": authenticated,
            "message": self.bluelink_message,
            "user": {
                "id": data.user_id,
                "username": data.username,
                "name": data.display_name,
                "role": data.role,
                "planCode": data.plan_code,
                "planName": data.plan_name,
                "planEndAt": data.plan_end_at,
            } if authenticated else None,
        }

    def _bluelink_snapshot(self) -> dict[str, Any]:
        data = self.bluelink_token
        if data.token and not data.expired and not data.plan_expired:
            state = "online"
            message = "Bluelink ออนไลน์"
        else:
            state = "offline"
            message = self.bluelink_message or "Bluelink ออฟไลน์"
        return {
            "state": state,
            "message": message,
            "receivedAt": data.received_at,
            "expiresAt": data.expires_at,
        }

    @staticmethod
    def _normalize_shop_username(value: object) -> str:
        return str(value or "").strip().lstrip("@").casefold()

    def _require_bluelink_token(self) -> str:
        if not self.ensure_bluelink_login():
            with self.lock:
                message = self.bluelink_message or "กรุณาเข้าสู่ระบบ"
            raise InstallerError(message)
        with self.lock:
            data = self.bluelink_token
            if not data.token:
                raise InstallerError("กรุณาเข้าสู่ระบบ")
            return data.token

    def _call_bluelink(self, operation: Any) -> Any:
        token = self._require_bluelink_token()
        try:
            return operation(token), token
        except BluelinkApiError as exc:
            self._handle_bluelink_api_error(exc)
            raise

    def _handle_bluelink_api_error(self, exc: BluelinkApiError) -> None:
        if not exc.unauthorized:
            return
        with self.lock:
            self.bluelink_token = self.bluelink_store.invalidate(self.bluelink_token)
            self.bluelink_shops_token = ""
            self.bluelink_message = "Token หมดอายุ • กรุณาเข้าระบบอีกครั้ง"
            self.status = self.bluelink_message
            self.status_kind = "error"
            self._touch()

    def mark_bluelink_token_expired(self) -> dict[str, Any]:
        with self.lock:
            self.bluelink_token = self.bluelink_store.invalidate(self.bluelink_token)
            self.bluelink_shops_token = ""
            self.bluelink_message = "Token หมดอายุ • กรุณาเข้าระบบอีกครั้ง"
            self.status = self.bluelink_message
            self.status_kind = "error"
            self._touch()
            return self._bluelink_snapshot()

    def get_bluelink_expired_shops(self, date_text: str = "") -> dict[str, Any]:
        if date_text:
            try:
                selected_date = datetime.strptime(date_text, "%Y-%m-%d").date().isoformat()
            except ValueError as exc:
                raise ValueError("วันที่ต้องอยู่ในรูปแบบ YYYY-MM-DD") from exc
        else:
            # Commission data is finalized for the previous Bangkok day. Using
            # today would temporarily mark every shop as expired before that run.
            selected_date = (
                datetime.now(timezone(timedelta(hours=7))).date() - timedelta(days=1)
            ).isoformat()

        with self.lock:
            generation = self.bluelink_session_generation
            self.bluelink_pull = {
                "running": True,
                "processed": 0,
                "total": 0,
                "expired": 0,
                "message": "กำลังเชื่อมต่อ Bluelink API",
                "shops": [],
            }
            self._touch()

        try:
            (shops, token) = self._call_bluelink(
                lambda active_token: fetch_commission_shops(
                    active_token, selected_date, selected_date
                )
            )
        except BluelinkApiError as exc:
            self._handle_bluelink_api_error(exc)
            with self.lock:
                self.bluelink_pull.update({"running": False, "message": str(exc)})
                self._touch()
            raise
        except (InstallerError, ValueError) as exc:
            with self.lock:
                self.bluelink_pull.update({"running": False, "message": str(exc)})
                self._touch()
            raise

        with self.lock:
            if generation != self.bluelink_session_generation:
                raise InstallerError("ออกจากระบบแล้ว")
            local_matches: dict[str, list[tuple[str, ShopeeProfileData]]] = {}
            for directory, saved in self.profile_data.items():
                username = self._normalize_shop_username(saved.user_name)
                if username:
                    local_matches.setdefault(username, []).append((directory, saved))

            profiles_by_directory = {item.directory: item for item in self.profiles}
            self.bluelink_pull.update(
                {
                    "total": len(shops),
                    "message": "กำลังดึงข้อมูลจาก Bluelink 0 ช่อง",
                }
            )
            self._touch()

        rows: list[dict[str, Any]] = []
        cache: dict[str, dict[str, Any]] = {}
        for index, shop in enumerate(shops, start=1):
            # Bluelink is the sole source of expiration state on this page.
            if "commission_ymd" in shop and shop.get("commission_ymd") is None:
                shop_id = str(shop.get("id", "")).strip()
                if shop_id:
                    username = str(shop.get("shopee_username", "") or "").strip()
                    candidates = local_matches.get(self._normalize_shop_username(username), [])
                    directory = ""
                    saved: ShopeeProfileData | None = None
                    if candidates:
                        directory, saved = max(candidates, key=lambda item: item[1].received_at)
                    profile = profiles_by_directory.get(directory)
                    shop_name = str(
                        shop.get("shop_name", "") or username or f"ร้าน {shop_id}"
                    )
                    cache[shop_id] = {
                        "id": shop_id,
                        "shopName": shop_name,
                        "shopeeUsername": username,
                        "profileDirectory": directory,
                    }
                    rows.append(
                        {
                            "id": shop_id,
                            "shopName": shop_name,
                            "shopeeUsername": username,
                            "status": str(shop.get("status", "") or ""),
                            "lastSyncAt": str(shop.get("last_sync_at", "") or ""),
                            "commissionYmd": None,
                            "matched": saved is not None,
                            "hasCookie": bool(saved and saved.cookies),
                            "profileDirectory": directory,
                            "profileName": profile.display_name if profile else directory,
                            "profileUserName": saved.user_name if saved else "",
                            "cookieReceivedAt": saved.received_at if saved else 0,
                        }
                    )
            with self.lock:
                if generation != self.bluelink_session_generation:
                    raise InstallerError("ออกจากระบบแล้ว")
                self.bluelink_pull.update(
                    {
                        "processed": index,
                        "expired": len(rows),
                        "message": f"กำลังดึงข้อมูลจาก Bluelink {index} ช่อง",
                        "shops": list(rows),
                    }
                )
                self._touch()
            # Yield briefly so the UI can display meaningful per-account progress.
            if len(shops) > 25:
                time.sleep(0.004)

        with self.lock:
            if generation != self.bluelink_session_generation:
                raise InstallerError("ออกจากระบบแล้ว")
            self.bluelink_shops_cache = cache
            self.bluelink_shops_date = selected_date
            # Keep the exact token that successfully read these shops. Syncing
            # a card must use the same account even if the connection status is
            # refreshed between the GET and the button click.
            self.bluelink_shops_token = token
            self.bluelink_pull.update(
                {
                    "running": False,
                    "processed": len(shops),
                    "total": len(shops),
                    "expired": len(rows),
                    "message": f"ดึงข้อมูล Bluelink ครบ {len(shops)} ร้าน",
                    "shops": list(rows),
                }
            )
            self._touch()

        return {
            "date": selected_date,
            "total": len(shops),
            "expiredCount": len(rows),
            "matchedCount": sum(1 for row in rows if row["matched"]),
            "shops": rows,
        }

    def stop_bluelink_cookie_test(self) -> dict[str, Any]:
        with self.lock:
            self.bluelink_cookie_test_stop = True
            running = bool(self.bluelink_cookie_test.get("running"))
            if running:
                self.bluelink_cookie_test["message"] = "กำลังหยุดการทดสอบ Cookie…"
            self._touch()
        return {"message": "สั่งหยุดการทดสอบ Cookie แล้ว" if running else "ไม่มีงานทดสอบที่กำลังทำงาน"}

    def test_bluelink_cookies(
        self, *, remaining: bool = False, retry_errors: bool = False
    ) -> dict[str, Any]:
        with self.lock:
            generation = self.bluelink_session_generation
            if self.bluelink_cookie_test.get("running"):
                raise InstallerError("กำลังทดสอบ Cookie จาก Bluelink อยู่")
            if (remaining or retry_errors) and not self.bluelink_cookie_test_source:
                raise InstallerError("ยังไม่มีรายการเดิม • กดเริ่มดึงใหม่ก่อน")
            self.bluelink_cookie_test_stop = False

            if remaining or retry_errors:
                previous_rows: list[dict[str, Any]] = list(
                    self.bluelink_cookie_test.get("shops", [])
                )
                source_shops = list(self.bluelink_cookie_test_source)
                if retry_errors:
                    error_ids = {
                        str(row.get("id", "") or "")
                        for row in previous_rows
                        if row.get("valid") is None and row.get("error")
                    }
                    if not error_ids:
                        raise InstallerError("ไม่มีร้านที่ผิดพลาดให้ดึงซ้ำ")
                    rows = [
                        row for row in previous_rows
                        if str(row.get("id", "") or "") not in error_ids
                    ]
                    shops = [
                        shop for shop in source_shops
                        if str(shop.get("id", "") or "") in error_ids
                    ]
                    if not shops:
                        raise InstallerError("ไม่พบร้านที่ผิดพลาดในรายการเดิม")
                else:
                    rows = previous_rows
                    completed_ids = {str(row.get("id", "")) for row in rows}
                    shops = [
                        shop for shop in source_shops
                        if str(shop.get("id", "") or "") not in completed_ids
                    ]
                valid_count = sum(row.get("valid") is True for row in rows)
                invalid_count = sum(row.get("valid") is False for row in rows)
                error_count = sum(bool(row.get("error")) for row in rows)
                self.bluelink_cookie_test.update(
                    {
                        "running": True,
                        "processed": len(rows),
                        "total": len(source_shops),
                        "valid": valid_count,
                        "invalid": invalid_count,
                        "errors": error_count,
                        "stopped": False,
                        "message": (
                            f"กำลังดึงซ้ำร้านที่ผิดพลาด {len(shops)} ร้าน"
                            if retry_errors
                            else f"กำลังดึงร้านที่เหลือ {len(rows)}/{len(source_shops)} ร้าน"
                        ),
                    }
                )
            else:
                rows = []
                shops = []
                source_shops = []
                valid_count = 0
                invalid_count = 0
                error_count = 0
                self.bluelink_cookie_test = {
                    "running": True,
                    "processed": 0,
                    "total": 0,
                    "valid": 0,
                    "invalid": 0,
                    "errors": 0,
                    "concurrency": COOKIE_TEST_CONCURRENCY,
                    "stopped": False,
                    "message": "กำลังดึงร้านทั้งหมดจาก Bluelink",
                    "shops": [],
                }
            self._touch()

        try:
            if not remaining and not retry_errors:
                (source_shops, token) = self._call_bluelink(fetch_all_commission_shops)
                shops = list(source_shops)
                with self.lock:
                    if generation != self.bluelink_session_generation:
                        raise InstallerError("ออกจากระบบแล้ว")
                    self.bluelink_cookie_test_source = list(source_shops)
            else:
                token = self._require_bluelink_token()
        except (BluelinkApiError, InstallerError) as exc:
            if isinstance(exc, BluelinkApiError):
                self._handle_bluelink_api_error(exc)
            with self.lock:
                self.bluelink_cookie_test.update({"running": False, "message": str(exc)})
                self._touch()
            raise

        with self.lock:
            if generation != self.bluelink_session_generation:
                raise InstallerError("ออกจากระบบแล้ว")
            local_matches: dict[str, list[tuple[str, ShopeeProfileData]]] = {}
            for directory, saved in self.profile_data.items():
                username = self._normalize_shop_username(saved.user_name)
                if username:
                    local_matches.setdefault(username, []).append((directory, saved))
            profiles_by_directory = {item.directory: item for item in self.profiles}
            total_count = len(source_shops)
            self.bluelink_cookie_test.update(
                {
                    "total": total_count,
                    "message": f"กำลังทดสอบ Cookie {len(rows)}/{total_count} ร้าน",
                }
            )
            self._touch()

        cache: dict[str, dict[str, Any]] = (
            dict(self.bluelink_shops_cache) if remaining or retry_errors else {}
        )
        stopped = False
        fatal_error: BluelinkApiError | None = None

        def fetch_status(shop: dict[str, Any]) -> dict[str, Any]:
            shop_id = str(shop.get("id", "") or "").strip()
            if not shop_id:
                raise BluelinkApiError("ร้านนี้ไม่มี ID")
            for retry in range(COOKIE_TEST_RETRIES + 1):
                with self.lock:
                    if self.bluelink_cookie_test_stop or generation != self.bluelink_session_generation:
                        raise BluelinkApiError("หยุดการเช็ค Cookies แล้ว")
                try:
                    result, _active_token = self._call_bluelink(
                        lambda active_token: fetch_shop_cookie_status(active_token, shop_id)
                    )
                    return result
                except BluelinkApiError as exc:
                    if exc.unauthorized or retry >= COOKIE_TEST_RETRIES:
                        raise
                    time.sleep(min(0.2 * (retry + 1), 1.0))
            raise BluelinkApiError("เช็ค Cookies ไม่สำเร็จ")

        shop_iterator = iter(shops)
        executor = ThreadPoolExecutor(
            max_workers=COOKIE_TEST_CONCURRENCY,
            thread_name_prefix="bluelink-cookie-test",
        )
        pending: dict[Any, dict[str, Any]] = {}

        def submit_until_full() -> None:
            while len(pending) < COOKIE_TEST_CONCURRENCY:
                with self.lock:
                    if self.bluelink_cookie_test_stop:
                        return
                try:
                    shop = next(shop_iterator)
                except StopIteration:
                    return
                pending[executor.submit(fetch_status, shop)] = shop

        submit_until_full()
        try:
            while pending:
                with self.lock:
                    if self.bluelink_cookie_test_stop:
                        stopped = True
                        break
                done, _ = wait(
                    tuple(pending),
                    timeout=0.2,
                    return_when=FIRST_COMPLETED,
                )
                if not done:
                    continue
                for future in done:
                    shop = pending.pop(future)
                    try:
                        status_data = future.result()
                        status_error: BluelinkApiError | None = None
                    except BluelinkApiError as exc:
                        status_data = {}
                        status_error = exc
                        if exc.unauthorized:
                            fatal_error = exc
                            break

                    with self.lock:
                        if self.bluelink_cookie_test_stop:
                            stopped = True
                            break

                    shop_id = str(shop.get("id", "") or "").strip()
                    username = str(shop.get("shopee_username", "") or "").strip()
                    shop_name = str(shop.get("shop_name", "") or username or f"ร้าน {shop_id}")
                    candidates = local_matches.get(self._normalize_shop_username(username), [])
                    directory = ""
                    saved: ShopeeProfileData | None = None
                    if candidates:
                        directory, saved = max(candidates, key=lambda item: item[1].received_at)
                    profile = profiles_by_directory.get(directory)
                    if shop_id:
                        cache[shop_id] = {
                            "id": shop_id,
                            "shopName": shop_name,
                            "shopeeUsername": username,
                            "profileDirectory": directory,
                        }

                    cookie_status = "error"
                    is_valid: bool | None = None
                    check_source = ""
                    shopee_message = ""
                    error_message = ""
                    if status_error is not None:
                        error_message = str(status_error)
                        error_count += 1
                    else:
                        cookie_status = str(status_data.get("status", "") or "").strip().casefold()
                        is_valid = status_data.get("valid") is True or cookie_status == "valid"
                        check_source = str(status_data.get("check_source", "") or "")
                        shopee_message = str(status_data.get("shopee_message", "") or "")
                        if is_valid:
                            valid_count += 1
                        else:
                            invalid_count += 1

                    rows.append(
                        {
                            "id": shop_id,
                            "shopName": shop_name,
                            "shopeeUsername": username,
                            "shopStatus": str(shop.get("status", "") or ""),
                            "lastSyncAt": str(shop.get("last_sync_at", "") or ""),
                            "cookieStatus": cookie_status,
                            "valid": is_valid,
                            "checkSource": check_source,
                            "shopeeMessage": shopee_message,
                            "error": error_message,
                            "matched": saved is not None,
                            "hasCookie": bool(saved and saved.cookies),
                            "profileDirectory": directory,
                            "profileName": profile.display_name if profile else directory,
                            "cookieReceivedAt": saved.received_at if saved else 0,
                        }
                    )
                    with self.lock:
                        if generation != self.bluelink_session_generation:
                            stopped = True
                            break
                        self.bluelink_cookie_test.update(
                            {
                                "processed": len(rows),
                                "valid": valid_count,
                                "invalid": invalid_count,
                                "errors": error_count,
                                "message": f"กำลังทดสอบ Cookie {len(rows)}/{total_count} ร้าน",
                                "shops": list(rows),
                            }
                        )
                        self._touch()

                if fatal_error is not None or stopped:
                    break
                submit_until_full()
        finally:
            cancel_pending = stopped or fatal_error is not None
            if cancel_pending:
                for future in pending:
                    future.cancel()
            executor.shutdown(wait=not cancel_pending, cancel_futures=cancel_pending)

        if fatal_error is not None:
            self._handle_bluelink_api_error(fatal_error)
            with self.lock:
                self.bluelink_cookie_test.update(
                    {
                        "running": False,
                        "processed": len(rows),
                        "valid": valid_count,
                        "invalid": invalid_count,
                        "errors": error_count,
                        "message": str(fatal_error),
                        "shops": list(rows),
                    }
                )
                self._touch()
            raise fatal_error

        with self.lock:
            if generation != self.bluelink_session_generation:
                raise InstallerError("ออกจากระบบแล้ว")
            self.bluelink_shops_cache = cache
            self.bluelink_shops_token = token
            self.bluelink_cookie_test.update(
                {
                    "running": False,
                    "processed": len(rows),
                    "total": total_count,
                    "valid": valid_count,
                    "invalid": invalid_count,
                    "errors": error_count,
                    "stopped": stopped,
                    "message": (
                        f"หยุดแล้วที่ {len(rows)}/{total_count} ร้าน"
                        if stopped
                        else f"ทดสอบ Cookie ครบ {total_count} ร้าน"
                    ),
                    "shops": list(rows),
                }
            )
            self._touch()

        return {
            "total": total_count,
            "validCount": valid_count,
            "invalidCount": invalid_count,
            "errorCount": error_count,
            "concurrency": COOKIE_TEST_CONCURRENCY,
            "processed": len(rows),
            "stopped": stopped,
            "shops": rows,
        }

    def sync_bluelink_shop(self, shop_id: str, directory: str) -> dict[str, Any]:
        token = self._require_bluelink_token()
        with self.lock:
            shop = self.bluelink_shops_cache.get(str(shop_id))
            if not shop:
                raise InstallerError("ไม่พบร้านในผลลัพธ์ล่าสุด • กดโหลดคุกกี้หมดอายุใหม่")
            expected_directory = str(shop.get("profileDirectory", ""))
            if not expected_directory or directory != expected_directory:
                raise InstallerError("ร้านนี้ยังจับคู่กับ Chrome Profile ไม่สำเร็จ")
            saved = self.profile_data.get(directory)
            if not saved or not saved.cookies:
                raise InstallerError("Profile ที่จับคู่ยังไม่มี Cookie สำหรับ Sync")
            if self._normalize_shop_username(saved.user_name) != self._normalize_shop_username(
                shop.get("shopeeUsername")
            ):
                raise InstallerError("ชื่อช่องไม่ตรงกับร้าน Bluelink • กรุณาดึง Cookie ใหม่")
            cookie_header = saved.cookies
            shop_name = str(shop.get("shopName", ""))

        # The Chromium renderer performs this request with window.fetch because
        # Cloudflare rejects urllib's TLS/browser signature. The shop id/name
        # come from the same commission response used to match this profile.
        return {
            "request": {
                "url": (
                    "https://videofindapi.bluelink.asia/api/commission/shops/"
                    f"{quote(str(shop_id), safe='')}"
                ),
                "apiToken": token,
                "shopName": shop_name,
                "shopCookie": cookie_header,
            }
        }

    def copy_bluelink_shop_cookie(self, shop_id: str) -> str:
        clean_id = str(shop_id or "").strip()
        if not clean_id:
            raise InstallerError("ไม่พบ Shop ID สำหรับคัดลอก Cookie")
        try:
            shop, _token = self._call_bluelink(
                lambda active_token: fetch_commission_shop(active_token, clean_id)
            )
        except BluelinkApiError as exc:
            self._handle_bluelink_api_error(exc)
            raise
        cookie = str(shop.get("shop_cookie") or shop.get("shopCookie") or "").strip()
        if not cookie:
            raise InstallerError("ร้านนี้ไม่มี Cookie ใน Bluelink")
        set_clipboard_text(cookie)
        shop_name = str(shop.get("shop_name") or shop.get("shopName") or clean_id)
        return f"คัดลอก Cookie ของ {shop_name} จาก Bluelink แล้ว"

    def prepare_bluelink_shop_create(self, directory: str) -> dict[str, Any]:
        token = self._require_bluelink_token()
        with self.lock:
            profile = next((item for item in self.profiles if item.directory == directory), None)
            if profile is None:
                raise ChromeProfileError("ไม่พบ Chrome Profile ที่เลือก")
            saved = self.profile_data.get(directory)
            if not saved or not saved.cookies.strip():
                raise InstallerError("โปรไฟล์นี้ยังไม่มี Cookie ที่บันทึกไว้")
            return {
                "request": {
                    "url": "https://videofindapi.bluelink.asia/api/commission/shops",
                    "apiToken": token,
                    "shopName": profile.display_name,
                    "shopCookie": saved.cookies,
                    "cookieReceivedAt": saved.received_at,
                }
            }

    def get_bluelink_shop_presence(self) -> dict[str, Any]:
        with self.lock:
            generation = self.bluelink_session_generation
        try:
            shops, _token = self._call_bluelink(fetch_all_commission_shops)
        except BluelinkApiError as exc:
            self._handle_bluelink_api_error(exc)
            raise

        normalize_name = lambda value: " ".join(str(value or "").split()).casefold()
        names = {
            normalize_name(shop.get("shop_name") or shop.get("shopName"))
            for shop in shops
        }
        usernames = {
            self._normalize_shop_username(
                shop.get("shopee_username") or shop.get("shopeeUsername")
            )
            for shop in shops
        }
        names.discard("")
        usernames.discard("")
        with self.lock:
            if generation != self.bluelink_session_generation:
                raise InstallerError("ออกจากระบบแล้ว")
            grouped_profiles: dict[str, list[ChromeProfile]] = {}
            for profile in self.profiles:
                saved = self.profile_data.get(profile.directory)
                username = self._normalize_shop_username(saved.user_name if saved else "")
                if username:
                    grouped_profiles.setdefault(username, []).append(profile)
            existing: list[str] = []
            missing: list[str] = []
            missing_count = 0
            for username, profiles in grouped_profiles.items():
                profile_name_matches = any(
                    normalize_name(profile.display_name) in names for profile in profiles
                )
                remote_match = (
                    username in usernames or username in names or profile_name_matches
                )
                directories = [profile.directory for profile in profiles]
                if remote_match:
                    existing.extend(directories)
                else:
                    missing.extend(directories)
                    missing_count += 1
        return {
            "existingDirectories": existing,
            "missingDirectories": missing,
            "totalShops": len(shops),
            "missingCount": missing_count,
        }

    def login_bluelink(self, username: str, password: str, *, remember: bool = True) -> dict[str, Any]:
        with self.bluelink_login_lock:
            result = login_bluelink_api(username, password)
            saved = self.bluelink_store.save(
                str(result["token"]),
                user=result["user"],
            )
            if saved.expired:
                self.bluelink_store.clear()
                raise BluelinkApiError("Token ที่ได้รับหมดอายุแล้ว")
            if not saved.expires_at:
                self.bluelink_store.clear()
                raise BluelinkApiError("Token ที่ได้รับไม่มีเวลาหมดอายุ")
            if saved.plan_expired:
                self.bluelink_store.clear()
                self.bluelink_credentials_store.clear()
                with self.lock:
                    self.bluelink_token = BluelinkTokenData()
                    self.bluelink_message = "บัญชีหมดอายุการใช้งานแล้ว"
                    self._touch()
                raise BluelinkApiError("บัญชีหมดอายุการใช้งานแล้ว")
            if remember:
                self.bluelink_credentials_store.save(username, password)
            with self.lock:
                if self.bluelink_token.user_id and self.bluelink_token.user_id != saved.user_id:
                    self.bluelink_session_generation += 1
                self.bluelink_token = saved
                self.bluelink_shops_token = ""
                self.bluelink_shops_cache = {}
                self.bluelink_login_retry_at = 0.0
                self.bluelink_message = f"เข้าสู่ระบบแล้ว • {saved.display_name or saved.username}"
                self.status = self.bluelink_message
                self.status_kind = "ok"
                self._touch()
                return self._app_auth_snapshot(True)

    def ensure_bluelink_login(self, *, force: bool = False) -> bool:
        with self.bluelink_login_lock:
            with self.lock:
                data = self.bluelink_token
                if data.plan_expired:
                    self.bluelink_store.clear()
                    self.bluelink_credentials_store.clear()
                    self.bluelink_token = BluelinkTokenData()
                    self.bluelink_shops_token = ""
                    self.bluelink_message = "บัญชีหมดอายุการใช้งานแล้ว"
                    self._touch()
                    return False
                if data.token and data.expired:
                    self.bluelink_message = "Token หมดอายุ • กรุณาเข้าระบบอีกครั้ง"
                    self.status = self.bluelink_message
                    self.status_kind = "error"
                    self._touch()
                    return False
                if data.token and not data.expired and not force:
                    return True
                if not force and time.time() < self.bluelink_login_retry_at:
                    return False
            credentials = self.bluelink_credentials_store.load()
            if not credentials.username or not credentials.password:
                with self.lock:
                    if not self.bluelink_message:
                        self.bluelink_message = "กรุณาเข้าสู่ระบบ"
                return False
            try:
                self.login_bluelink(credentials.username, credentials.password, remember=False)
                return True
            except BluelinkApiError as exc:
                with self.lock:
                    self.bluelink_login_retry_at = time.time() + 30
                    self.bluelink_message = f"ต่ออายุ Login ไม่สำเร็จ • {exc}"
                    self.status = self.bluelink_message
                    self.status_kind = "error"
                    self._touch()
                return False

    def refresh_bluelink_login(self) -> dict[str, Any]:
        with self.bluelink_login_lock:
            credentials = self.bluelink_credentials_store.load()
            if not credentials.username or not credentials.password:
                raise BluelinkApiError("ไม่พบข้อมูล Login ที่บันทึกไว้ กรุณา Login ใหม่")
            return self.login_bluelink(
                credentials.username,
                credentials.password,
                remember=False,
            )

    def logout_bluelink(self) -> dict[str, Any]:
        with self.bluelink_login_lock:
            if hasattr(self, "installer") and self.installer.job.get("running"):
                self.installer.stop()
            with self.collection_condition:
                if self.collection_job.get("running"):
                    self.collection_should_stop = True
                    self.collection_condition.notify_all()
            with self.lock:
                self.bluelink_session_generation += 1
                self.bluelink_cookie_test_stop = True
                self.bluelink_store.clear()
                self.bluelink_credentials_store.clear()
                if self.bluelink_store.path.exists() or self.bluelink_credentials_store.path.exists():
                    raise OSError("ลบข้อมูล Login ในเครื่องไม่สำเร็จ")
                self.bluelink_token = BluelinkTokenData()
                self.bluelink_login_retry_at = 0.0
                self.bluelink_shops_token = ""
                self.bluelink_shops_cache = {}
                self.bluelink_shops_date = ""
                self.bluelink_cookie_test_source = []
                self.bluelink_pull = {
                    "running": False, "processed": 0, "total": 0,
                    "expired": 0, "message": "", "shops": [],
                }
                self.bluelink_cookie_test = {
                    "running": False, "processed": 0, "total": 0,
                    "valid": 0, "invalid": 0, "errors": 0,
                    "concurrency": COOKIE_TEST_CONCURRENCY,
                    "stopped": True, "message": "", "shops": [],
                }
                self.bluelink_message = "กรุณาเข้าสู่ระบบ"
                self.status = self.bluelink_message
                self.status_kind = "ok"
                self._touch()
                return self._app_auth_snapshot(False)

    def receive_profile_data(self, directory: str, data: ShopeeProfileData) -> None:
        with self.lock:
            current = self.profile_data.get(directory)
            # Treat every Extension delivery as a full Cookie replacement.
            # Never merge with or fall back to the previous Cookie header;
            # even identical text is a new collection round with a new time.
            if current is not None:
                self.profile_data[directory] = replace(current, cookies="")
            updated = replace(
                data,
                # A collection result may contain cookies before Shopee has
                # resolved the account name. Never erase the last known name;
                # replace it only when the new collection supplies one.
                user_name=data.user_name.strip()
                or (current.user_name if current else ""),
                user_id=data.user_id.strip() or (current.user_id if current else ""),
                extension_version=data.extension_version.strip()
                or (current.extension_version if current else ""),
                last_checked_at=data.received_at,
                is_online=True,
                check_message="ออนไลน์",
            )
            self.profile_data[directory] = updated
            self.store.save(self.profile_data, log_profile=directory)
            channel = f" • ช่อง {updated.user_name}" if updated.user_name else ""
            self.status = f"รับ Cookies ของ {directory} แล้ว{channel}"
            self.status_kind = "ok"
            self.collection_events[directory] = {
                "state": "received",
                "message": "รับ Cookies แล้ว",
                "receivedAt": updated.received_at,
            }
            # A profile left open for login reports "login_required" and the
            # queue has already moved on. When its cookies finally arrive, flip
            # the card to success so the deferred result is visible.
            existing = self.collection_profiles.get(directory)
            if existing and existing.get("state") == "login_required":
                self.collection_profiles[directory] = {
                    "state": "success",
                    "message": "เข้าสู่ระบบแล้ว • รับ Cookies และปิด Chrome",
                    "updatedAt": updated.received_at,
                }
            self._touch()
            self.collection_condition.notify_all()

    def receive_profile_status(self, directory: str, state: str, message: str) -> None:
        with self.lock:
            received_at = time.time()
            self.collection_events[directory] = {
                "state": state,
                "message": message,
                "receivedAt": received_at,
            }
            if state == "login_required":
                self.status = f"{directory}: กรุณาเข้าสู่ระบบ Shopee"
                self.status_kind = "error"
            else:
                self.status = f"{directory}: {message}"
                self.status_kind = "error"
            self._touch()
            self.collection_condition.notify_all()

    def _extension_install_state(self, directory: str) -> str:
        extension = read_extension(EXTENSION_DIRECTORY)
        if extension is None:
            return "missing"
        return installation_state(chrome_user_data_dir(), directory, extension)

    def _extension_is_installed(self, directory: str) -> bool:
        return self._extension_install_state(directory) in {"managed", "other", "duplicate"}

    def _managed_extension_id(self) -> str:
        extension = read_extension(EXTENSION_DIRECTORY)
        if extension is None:
            raise ChromeProfileError("ไม่พบ Extension ใน path ถาวร")
        return extension.id

    def _set_collection_profile(self, directory: str, state: str, message: str) -> None:
        with self.lock:
            self.collection_profiles[directory] = {
                "state": state,
                "message": message,
                "updatedAt": time.time(),
            }
            self._touch()

    def _remaining_directories(self) -> list[str]:
        """Profiles that have not received new cookies since local midnight."""
        now = time.localtime()
        today_start = time.mktime(
            (now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1)
        )
        with self.lock:
            remaining: list[str] = []
            for profile in self.profiles:
                saved = self.profile_data.get(profile.directory)
                received_at = saved.received_at if saved else 0
                if not received_at or received_at < today_start:
                    remaining.append(profile.directory)
            return remaining

    def start_remaining_cookie_collection(
        self, mode: str = "batch", batch_size: int = 10
    ) -> dict[str, Any]:
        remaining = self._remaining_directories()
        if not remaining:
            message = "ทุกโปรไฟล์รับ Cookies แล้ววันนี้"
            self.set_status(message)
            return {"message": message, "total": 0, "remaining": 0}
        result = self.start_cookie_collection(remaining, mode, batch_size)
        return {**result, "remaining": len(remaining)}



    def stop_cookie_collection(self) -> dict[str, Any]:
        with self.collection_condition:
            if not self.collection_job.get("running"):
                raise ChromeProfileError("ไม่มีการดึง Cookies ที่กำลังทำงาน")
            self.collection_should_stop = True
            self.collection_condition.notify_all()
        return {"message": "กำลังหยุดดึง Cookies…"}

    def resume_cookie_collection(self) -> dict[str, Any]:
        with self.collection_condition:
            if not self.collection_job.get("running"):
                raise ChromeProfileError("ไม่มีการดึง Cookies ที่กำลังทำงาน")
            self.collection_resume = True
            self.collection_condition.notify_all()
        return {"message": "ดึง Cookies ต่อ"}

    def skip_cookie_collection(self) -> dict[str, Any]:
        with self.collection_condition:
            if not self.collection_job.get("running"):
                raise ChromeProfileError("ไม่มีการดึง Cookies ที่กำลังทำงาน")
            self.collection_skip = True
            self.collection_condition.notify_all()
        return {"message": "ข้ามไปคิวถัดไป"}

    def _batch_pause_wait(self, job_id: int) -> bool:
        """Pause the queue when too many login windows are open. Returns True to stop."""
        with self.collection_condition:
            live = set(chrome_window_handles())
            self.collection_open_windows = [h for h in self.collection_open_windows if h in live]
            count = len(self.collection_open_windows)
            self.collection_job["openWindows"] = count
            if count < self.collection_batch_size:
                return False

            # Threshold reached: latch pause until the user resumes or skips.
            self.collection_paused = True
            self.collection_resume = False
            self.collection_skip = False
            self.collection_job["paused"] = True
            self.collection_job["message"] = (
                f"พักไว้ • เปิดค้าง {count} หน้าต่าง • ล็อกอินแล้วกด 'ดึงคุกกี้ต่อ' "
                f"หรือ 'ข้ามไปคิวถัดไป' ({self.collection_job['completed']}/{self.collection_job['total']})"
            )
            self.status = self.collection_job["message"]
            self.status_kind = "busy"
            self._touch()
            while (
                not self.collection_resume
                and not self.collection_skip
                and not self.collection_should_stop
                and self.collection_job.get("id") == job_id
            ):
                live = set(chrome_window_handles())
                self.collection_open_windows = [h for h in self.collection_open_windows if h in live]
                self.collection_job["openWindows"] = len(self.collection_open_windows)
                self._touch()
                self.collection_condition.wait(timeout=0.7)
            if self.collection_should_stop or self.collection_job.get("id") != job_id:
                return True
            if self.collection_skip:
                # Leave the un-logged-in windows open and stop counting them, so
                # the next 10 stuck windows start a fresh batch.
                self.collection_open_windows = []
                self.collection_job["openWindows"] = 0
            self.collection_resume = False
            self.collection_skip = False
            self.collection_paused = False
            self.collection_job["paused"] = False
            self._touch()
            return False

    def start_cookie_collection(
        self, directories: list[str], mode: str = "batch", batch_size: int = 10
    ) -> dict[str, Any]:
        with self.lock:
            if self.installer.job.get("running"):
                raise ChromeProfileError("กำลังติดตั้ง Extension อยู่ กรุณารอให้เสร็จก่อน")
            if self.collection_job.get("running"):
                raise ChromeProfileError("กำลังดึง Cookies อยู่ กรุณารอให้รายการปัจจุบันเสร็จก่อน")

            self.collection_mode = "batch" if mode == "batch" else "once"
            try:
                self.collection_batch_size = max(1, min(200, int(batch_size)))
            except (TypeError, ValueError):
                self.collection_batch_size = 10
            self.collection_should_stop = False
            self.collection_paused = False
            self.collection_resume = False
            self.collection_skip = False
            self.collection_open_windows = []

            selected = set(directories)
            profiles = [
                profile
                for profile in self.profiles
                if not selected or profile.directory in selected
            ]
            if not profiles:
                raise ChromeProfileError("ไม่พบโปรไฟล์ที่เลือก")

            operation = "collecting_cookies"
            self._begin_operation(operation)
            self.collection_serial += 1
            job_id = self.collection_serial
            self.collection_profiles = {
                profile.directory: {
                    "state": "pending",
                    "message": "รอดำเนินการ",
                    "updatedAt": time.time(),
                }
                for profile in profiles
            }
            self.collection_job = {
                "id": job_id,
                "running": True,
                "total": len(profiles),
                "completed": 0,
                "success": 0,
                "failed": 0,
                "currentDirectory": "",
                "startedAt": time.time(),
                "finishedAt": 0,
                "message": f"เริ่มดึง Cookies {len(profiles)} โปรไฟล์",
                "paused": False,
                "openWindows": 0,
                "mode": self.collection_mode,
                "batchSize": self.collection_batch_size,
            }
            self.status = f"เริ่มดึง Cookies 0/{len(profiles)} โปรไฟล์"
            self.status_kind = "busy"
            self._touch()

        worker = threading.Thread(
            target=self._cookie_collection_worker,
            args=(job_id, profiles, operation),
            name=f"cookie-collection-{job_id}",
            daemon=True,
        )
        try:
            worker.start()
        except Exception:
            with self.lock:
                self.collection_job["running"] = False
                self._touch()
            self._end_operation(operation)
            raise
        return {
            "message": f"เริ่มดึง Cookies {len(profiles)} โปรไฟล์",
            "total": len(profiles),
        }

    def _cookie_collection_worker(
        self, job_id: int, profiles: list[ChromeProfile], operation: str
    ) -> None:
        try:
            self._run_cookie_collection(job_id, profiles)
        except Exception as exc:  # noqa: BLE001 - always release the global job gate
            with self.lock:
                self.collection_job["running"] = False
                self.collection_job["paused"] = False
                self.collection_job["finishedAt"] = time.time()
                self.collection_job["message"] = f"ดึง Cookies หยุดเพราะข้อผิดพลาด: {exc}"
                self.status = self.collection_job["message"]
                self.status_kind = "error"
                self._touch()
        finally:
            self._end_operation(operation)

    _FAILED_STATES = (
        "timeout",
        "temporary_error",
        "login_required",
        "missing_extension",
        "error",
        "close_timeout",
    )
    MAX_TIMEOUT_ATTEMPTS = 10  # retry each timed-out profile up to this many times
    MAX_TEMPORARY_ERROR_ATTEMPTS = 3

    def _recount_collection(self) -> None:
        with self.lock:
            states = [st.get("state") for st in self.collection_profiles.values()]
            success = states.count("success")
            failed = sum(1 for s in states if s in self._FAILED_STATES)
            self.collection_job["success"] = success
            self.collection_job["failed"] = failed
            self.collection_job["completed"] = success + failed
            self._touch()

    def _collect_one_profile(self, profile: ChromeProfile) -> str:
        """Collect one profile. Returns its outcome state."""
        extension_state = self._extension_install_state(profile.directory)
        installed = extension_state in {"managed", "other", "duplicate"}
        with self.lock:
            self.extension_status[profile.directory] = extension_state
            self._touch()
        if not installed:
            self._set_collection_profile(
                profile.directory, "missing_extension", "ข้ามรายการ: ยังไม่ได้ติดตั้ง Extension"
            )
            return "missing_extension"

        self._set_collection_profile(profile.directory, "opening", "กำลังเปิด Chrome")
        received_after = time.time()
        with self.lock:
            self.collection_events.pop(profile.directory, None)
        window_handle: int | None = None
        try:
            before_handles = set(chrome_window_handles())
            token = self.sync_server.register_profile(profile.directory)
            fragment_data = {
                "cpm_port": self.sync_server.port,
                "cpm_token": token,
            }
            # Only name the permanent copy when it is actually installed.
            # An extension loaded from another path has a different Chrome ID;
            # omitting this field lets that valid copy receive the sync token.
            if extension_state in {"managed", "duplicate"}:
                fragment_data["cpm_extension_id"] = self._managed_extension_id()
            fragment = urlencode(fragment_data)
            # Open shopee.co.th (which does not redirect) so the content script
            # reliably stores the sync token first; the content script then
            # navigates itself to Creator in-page. This avoids typing the URL in
            # the address bar, which sometimes left the tab stuck on shopee.co.th
            # until it timed out.
            open_chrome_profile(
                profile.directory,
                (f"{SHOPEE_HOME_URL}#{fragment}",),
                new_window=True,
            )
            link_deadline = time.monotonic() + SHOPEE_LINK_WAIT_SECONDS
            while time.monotonic() < link_deadline:
                if window_handle is None:
                    window_handle = newest_chrome_window(before_handles)
                time.sleep(0.2)
            self._set_collection_profile(
                profile.directory, "waiting", "เปิด Chrome แล้ว • กำลังรอ Cookies"
            )

            deadline = time.monotonic() + COOKIE_SYNC_TIMEOUT_SECONDS
            received = False
            event_state = ""
            while time.monotonic() < deadline:
                if window_handle is None:
                    window_handle = newest_chrome_window(before_handles)
                with self.collection_condition:
                    if self.collection_should_stop:
                        return "stopped"
                    event = self.collection_events.get(profile.directory)
                    if event and float(event.get("receivedAt", 0)) >= received_after:
                        received = True
                        event_state = str(event.get("state", ""))
                        break
                    self.collection_condition.wait(timeout=0.3)

            if not received:
                if window_handle is not None:
                    try:
                        close_chrome_window(window_handle)
                    except OSError:
                        pass
                self._set_collection_profile(
                    profile.directory,
                    "timeout",
                    "หมดเวลารอ Cookies • จะวนกลับมาเก็บซ้ำ",
                )
                with self.lock:
                    # A timed-out shop counts as an expired cookie for the filter.
                    checked_at = time.time()
                    current = self.profile_data.get(profile.directory)
                    if current is not None:
                        self.profile_data[profile.directory] = replace(
                            current,
                            is_online=False,
                            last_checked_at=checked_at,
                            check_message="หมดเวลารอ Cookies (หมดอายุ)",
                        )
                    else:
                        self.profile_data[profile.directory] = ShopeeProfileData(
                            cookies="",
                            is_online=False,
                            last_checked_at=checked_at,
                            check_message="หมดเวลารอ Cookies (หมดอายุ)",
                        )
                    self.store.save(self.profile_data)
                    self._touch()
                return "timeout"

            if event_state == "temporary_error":
                if window_handle is not None:
                    try:
                        close_chrome_window(window_handle)
                    except OSError:
                        pass
                self._set_collection_profile(
                    profile.directory,
                    "temporary_error",
                    "Shopee API ขัดข้องชั่วคราว • จะวนกลับมาลองใหม่",
                )
                return "temporary_error"

            if event_state == "login_required":
                self._set_collection_profile(
                    profile.directory,
                    "login_required",
                    "กรุณาเข้าสู่ระบบ • เปิดหน้าต่างค้างไว้ • ทำรายการถัดไปต่อ",
                )
                with self.lock:
                    if window_handle is not None:
                        self.collection_open_windows.append(window_handle)
                    self._touch()
                return "login_required"

            self._set_collection_profile(
                profile.directory, "closing", "รับ Cookies แล้ว • กำลังรอ Chrome ปิด"
            )
            closed = False
            close_deadline = time.monotonic() + CHROME_CLOSE_TIMEOUT_SECONDS
            while time.monotonic() < close_deadline:
                current_handles = set(chrome_window_handles())
                if window_handle is None:
                    window_handle = next(
                        (handle for handle in current_handles if handle not in before_handles),
                        None,
                    )
                    if window_handle is None:
                        closed = True
                        break
                elif window_handle not in current_handles:
                    closed = True
                    break
                time.sleep(0.3)

            if closed:
                self._set_collection_profile(
                    profile.directory, "success", "รับ Cookies และปิด Chrome แล้ว"
                )
            else:
                if window_handle is not None:
                    try:
                        close_chrome_window(window_handle)
                    except OSError:
                        pass
                self._set_collection_profile(
                    profile.directory, "success", "รับ Cookies แล้ว • ปิดหน้าต่างที่ค้างให้แล้ว"
                )
            return "success"
        except (ChromeProfileError, OSError) as exc:
            self._set_collection_profile(profile.directory, "error", str(exc))
            return "error"

    def _run_cookie_collection(self, job_id: int, profiles: list[ChromeProfile]) -> None:
        stopped_by_user = False
        work = list(profiles)
        round_no = 0
        attempts: dict[str, int] = {}

        while work and not stopped_by_user:
            round_no += 1
            for index, profile in enumerate(work, start=1):
                with self.collection_condition:
                    if self.collection_job.get("id") != job_id:
                        return
                    if self.collection_should_stop:
                        stopped_by_user = True
                        break
                if self.collection_mode == "batch":
                    if self._batch_pause_wait(job_id):
                        stopped_by_user = True
                        break
                with self.lock:
                    if self.collection_job.get("id") != job_id:
                        return
                    prefix = f"วนเก็บซ้ำรอบ {round_no} • " if round_no > 1 else ""
                    self.collection_job["currentDirectory"] = profile.directory
                    self.collection_job["message"] = (
                        f"{prefix}กำลังดึง {index}/{len(work)}: {profile.display_name}"
                    )
                    self.status = self.collection_job["message"]
                    self.status_kind = "busy"
                    self._touch()

                outcome = self._collect_one_profile(profile)
                attempts[profile.directory] = attempts.get(profile.directory, 0) + 1
                if outcome == "stopped":
                    stopped_by_user = True
                    break
                self._recount_collection()

            if stopped_by_user:
                break

            # Re-run the shops that timed out, up to MAX_TIMEOUT_ATTEMPTS tries
            # each (per profile), until none are left or all have hit the cap.
            with self.lock:
                retryable = {
                    directory: st.get("state")
                    for directory, st in self.collection_profiles.items()
                    if st.get("state") in {"timeout", "temporary_error"}
                }
            work = [
                profile
                for profile in profiles
                if profile.directory in retryable
                and attempts.get(profile.directory, 0)
                < (
                    self.MAX_TEMPORARY_ERROR_ATTEMPTS
                    if retryable[profile.directory] == "temporary_error"
                    else self.MAX_TIMEOUT_ATTEMPTS
                )
            ]
            if not work:
                break

        with self.lock:
            states = [st.get("state") for st in self.collection_profiles.values()]
            success = states.count("success")
            failed = sum(1 for s in states if s in self._FAILED_STATES)
            timed_left = states.count("timeout")
            temporary_left = states.count("temporary_error")
            self.collection_job.update(
                {
                    "running": False,
                    "paused": False,
                    "openWindows": 0,
                    "completed": success + failed,
                    "success": success,
                    "failed": failed,
                    "currentDirectory": "",
                    "finishedAt": time.time(),
                }
            )
            self.collection_paused = False
            if stopped_by_user:
                message = f"หยุดดึง Cookies แล้ว • สำเร็จ {success} • ไม่สำเร็จ {failed}"
                kind = "error"
            elif timed_left or temporary_left:
                message = (
                    f"ดึง Cookies เสร็จ • สำเร็จ {success} • ไม่สำเร็จ {failed} "
                    f"• Time out {timed_left} • API ขัดข้อง {temporary_left}"
                )
                kind = "error"
            else:
                message = f"ดึง Cookies เสร็จแล้ว • สำเร็จ {success} • ไม่สำเร็จ {failed}"
                kind = "ok" if failed == 0 else "error"
            self.collection_job["message"] = message
            self.status = message
            self.status_kind = kind
            self._touch()

    def open_profile(self, directory: str) -> str:
        profile = self.get_profile(directory)
        token = self.sync_server.register_profile(profile.directory)
        fragment_data = {"cpm_port": self.sync_server.port, "cpm_token": token}
        if self._extension_install_state(directory) in {"managed", "duplicate"}:
            fragment_data["cpm_extension_id"] = self._managed_extension_id()
        fragment = urlencode(fragment_data)
        open_chrome_profile(
            directory,
            (f"{SHOPEE_HOME_URL}#{fragment}",),
            new_window=True,
        )
        self.set_status(
            f"เปิด Shopee ใน {profile.display_name} แล้ว • รอหน้าโหลดก่อนเข้า Creator",
            "busy",
        )
        return f"เปิด Chrome ใน {profile.display_name} แล้ว"

    def open_extensions(self, directories: list[str]) -> str:
        profiles = [self.get_profile(directory) for directory in directories]
        for index, profile in enumerate(profiles, start=1):
            self.set_status(f"กำลังเปิด {index}/{len(profiles)}: {profile.display_name}", "busy")
            before = set(chrome_window_handles())
            open_chrome_profile(profile.directory, (), new_window=True)
            time.sleep(2)
            hwnd = newest_chrome_window(before)
            if hwnd is None:
                raise ChromeProfileError(f"ไม่พบหน้าต่าง Chrome ของ {profile.display_name}")
            navigate_chrome_window(hwnd, "chrome://extensions")
            time.sleep(0.7)
        set_clipboard_text(str(EXTENSION_DIRECTORY))
        message = f"เปิด chrome://extensions ครบ {len(profiles)} โปรไฟล์แล้ว"
        self.set_status(message)
        return message

    def check_extensions(self, directories: list[str]) -> dict[str, Any]:
        with self.lock:
            selected = set(directories)
            profiles = [
                profile
                for profile in self.profiles
                if not selected or profile.directory in selected
            ]
        if not profiles:
            raise ChromeProfileError("ไม่พบโปรไฟล์ที่เลือก")

        managed_count = 0
        other_count = 0
        duplicate_count = 0
        for index, profile in enumerate(profiles, start=1):
            self.set_status(
                f"กำลังตรวจ Extension {index}/{len(profiles)}: {profile.display_name}",
                "busy",
            )
            extension_state = self._extension_install_state(profile.directory)
            with self.lock:
                self.extension_status[profile.directory] = extension_state
                self._touch()
            managed_count += int(extension_state == "managed")
            other_count += int(extension_state == "other")
            duplicate_count += int(extension_state == "duplicate")

        installed_count = managed_count + other_count + duplicate_count
        missing_count = len(profiles) - installed_count
        message = (
            f"ตรวจ Extension ครบ {len(profiles)} โปรไฟล์ • "
            f"ติดตั้งถาวร {managed_count} • path อื่น {other_count} • "
            f"ซ้ำ {duplicate_count} • "
            f"ยังไม่ติดตั้ง {missing_count}"
        )
        self.set_status(
            message,
            "ok" if other_count == 0 and duplicate_count == 0 and missing_count == 0 else "error",
        )
        return {
            "message": message,
            "checked": len(profiles),
            "installed": installed_count,
            "managed": managed_count,
            "other": other_count,
            "duplicate": duplicate_count,
            "missing": missing_count,
        }

    def copy_cookie(self, directory: str) -> str:
        self.get_profile(directory)
        with self.lock:
            data = self.profile_data.get(directory)
        if data is None or not data.cookies:
            raise ChromeProfileError(f"ยังไม่มี Cookie ของ {directory}")
        set_clipboard_text(data.cookies)
        message = f"คัดลอก Cookies ของ {directory} แล้ว"
        self.set_status(message)
        return message

    def check_cookie(self, directory: str) -> dict[str, Any]:
        self.get_profile(directory)
        with self.lock:
            data = self.profile_data.get(directory)
        if data is None or not data.cookies:
            raise ChromeProfileError(f"ยังไม่มี Cookie ของ {directory}")

        self.set_status(f"กำลังตรวจ Cookie ของ {directory}...", "busy")
        result = check_cookie_online(data.cookies)
        checked_at = time.time()
        with self.lock:
            current = self.profile_data.get(directory, data)
            updated = replace(
                current,
                user_name=result.user_name or current.user_name,
                user_id=result.user_id or current.user_id,
                last_checked_at=checked_at,
                is_online=result.is_online,
                check_message=result.message,
            )
            self.profile_data[directory] = updated
            self.store.save(self.profile_data)
            self.status = f"ตรวจ Cookie ของ {directory}: {result.message}"
            self.status_kind = "ok" if result.is_online else "error" if result.is_online is False else "busy"
            self._touch()
        return {"message": result.message, "isOnline": result.is_online}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, state: AppState, session_token: str, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), RequestHandler)
        self.app_state = state
        self.session_token = session_token
        self.last_request = time.monotonic()
        self.had_client = False


class RequestHandler(BaseHTTPRequestHandler):
    server: LocalServer

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _common_headers(self, content_type: str, length: int) -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self' https://videofindapi.bluelink.asia; frame-ancestors 'none'",
        )

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self._common_headers(content_type, len(body))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _note_request(self) -> None:
        self.server.last_request = time.monotonic()
        self.server.had_client = True

    def _authorized(self) -> bool:
        return secrets.compare_digest(
            self.headers.get("X-Session-Token", ""),
            self.server.session_token,
        )

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Content-Length ไม่ถูกต้อง") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("Request มีขนาดใหญ่เกินไป")
        if length == 0:
            return {}
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Request body ต้องเป็น object")
        return payload

    def do_GET(self) -> None:
        self._note_request()
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            return self._serve_file("index.html", "text/html; charset=utf-8")
        if path == "/styles.css":
            return self._serve_file("styles.css", "text/css; charset=utf-8")
        if path == "/app.js":
            return self._serve_file("app.js", "text/javascript; charset=utf-8")
        if path == "/logo.svg":
            return self._serve_file("logo.svg", "image/svg+xml")
        if path == "/session.js":
            body = f"window.CPM_SESSION={json.dumps(self.server.session_token)};".encode("utf-8")
            return self._send_bytes(200, body, "text/javascript; charset=utf-8")
        if path == "/health":
            return self._send_json(200, {"ok": True})
        if path == "/api/profiles":
            if not self._authorized():
                return self._send_json(403, {"error": "session token ไม่ถูกต้อง"})
            return self._send_json(200, self.server.app_state.snapshot())
        if path == "/api/install":
            if not self._authorized():
                return self._send_json(403, {"error": "session token ไม่ถูกต้อง"})
            if not self.server.app_state.ensure_bluelink_login():
                return self._send_json(401, {"error": "กรุณาเข้าสู่ระบบ"})
            return self._send_json(200, self.server.app_state.installer.snapshot())
        if path == "/api/bluelink/commission-shops":
            if not self._authorized():
                return self._send_json(403, {"error": "session token ไม่ถูกต้อง"})
            if not self.server.app_state.ensure_bluelink_login():
                return self._send_json(401, {"error": "กรุณาเข้าสู่ระบบ"})
            try:
                query = parse_qs(parsed.query)
                date_text = str(query.get("date", [""])[0])
                result = self.server.app_state.get_bluelink_expired_shops(date_text)
                return self._send_json(200, {"ok": True, **result})
            except (BluelinkApiError, InstallerError, ValueError) as exc:
                self.server.app_state.set_status(str(exc), "error")
                return self._send_json(400, {"error": str(exc)})
        if path == "/api/bluelink/shops/presence":
            if not self._authorized():
                return self._send_json(403, {"error": "session token ไม่ถูกต้อง"})
            if not self.server.app_state.ensure_bluelink_login():
                return self._send_json(401, {"error": "กรุณาเข้าสู่ระบบ"})
            try:
                result = self.server.app_state.get_bluelink_shop_presence()
                return self._send_json(200, {"ok": True, **result})
            except (BluelinkApiError, InstallerError) as exc:
                return self._send_json(400, {"error": str(exc)})
        if path == "/api/bluelink/cookie-test":
            if not self._authorized():
                return self._send_json(403, {"error": "session token ไม่ถูกต้อง"})
            if not self.server.app_state.ensure_bluelink_login():
                return self._send_json(401, {"error": "กรุณาเข้าสู่ระบบ"})
            try:
                query = parse_qs(parsed.query)
                mode = str(query.get("mode", ["restart"])[0]).casefold()
                if mode not in {"restart", "remaining", "errors"}:
                    raise ValueError("โหมดทดสอบ Cookie ไม่ถูกต้อง")
                result = self.server.app_state.test_bluelink_cookies(
                    remaining=mode == "remaining",
                    retry_errors=mode == "errors",
                )
                return self._send_json(200, {"ok": True, **result})
            except (BluelinkApiError, InstallerError, ValueError) as exc:
                self.server.app_state.set_status(str(exc), "error")
                return self._send_json(400, {"error": str(exc)})
        self._send_json(404, {"error": "not found"})

    def _serve_file(self, name: str, content_type: str) -> None:
        path = WEB_ROOT / name
        try:
            body = path.read_bytes()
        except OSError:
            return self._send_json(404, {"error": "ไม่พบไฟล์ UI"})
        self._send_bytes(200, body, content_type)

    def do_POST(self) -> None:
        self._note_request()
        if not self._authorized():
            return self._send_json(403, {"error": "session token ไม่ถูกต้อง"})
        path = urlparse(self.path).path
        try:
            if path == "/api/auth/login":
                payload = self._read_json()
                result = self.server.app_state.login_bluelink(
                    str(payload.get("username", "")),
                    str(payload.get("password", "")),
                )
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/auth/logout":
                result = self.server.app_state.logout_bluelink()
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/bluelink/refresh":
                result = self.server.app_state.refresh_bluelink_login()
                return self._send_json(
                    200,
                    {"ok": True, "message": "รับ Token ใหม่แล้ว", **result},
                )
            if path == "/api/bluelink/token-expired":
                result = self.server.app_state.mark_bluelink_token_expired()
                return self._send_json(
                    200,
                    {"ok": True, "message": "Token หมดอายุ • กรุณาเข้าระบบอีกครั้ง", "bluelink": result},
                )
            if not self.server.app_state.ensure_bluelink_login():
                return self._send_json(401, {"error": "กรุณาเข้าสู่ระบบ"})
            if path == "/api/reload":
                self.server.app_state.reload_profiles()
                return self._send_json(200, {"ok": True, "message": "โหลดข้อมูลใหม่แล้ว"})
            if path == "/api/bluelink/cookie-test/stop":
                result = self.server.app_state.stop_bluelink_cookie_test()
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/bluelink/shops/create":
                payload = self._read_json()
                directory = str(payload.get("directory", ""))
                result = self.server.app_state.prepare_bluelink_shop_create(directory)
                return self._send_json(200, {"ok": True, **result})
            parts = path.strip("/").split("/")
            if (
                len(parts) == 5
                and parts[:3] == ["api", "bluelink", "shops"]
                and parts[4] == "sync"
            ):
                payload = self._read_json()
                directory = str(payload.get("directory", ""))
                result = self.server.app_state.sync_bluelink_shop(unquote(parts[3]), directory)
                return self._send_json(200, {"ok": True, **result})
            if (
                len(parts) == 5
                and parts[:3] == ["api", "bluelink", "shops"]
                and parts[4] == "copy-cookie"
            ):
                message = self.server.app_state.copy_bluelink_shop_cookie(unquote(parts[3]))
                return self._send_json(200, {"ok": True, "message": message})
            if path == "/api/profiles/extensions":
                payload = self._read_json()
                directories = payload.get("directories")
                if not isinstance(directories, list) or not directories:
                    raise ValueError("ยังไม่ได้เลือกโปรไฟล์")
                clean = [str(item) for item in directories[:50]]
                message = self.server.app_state.open_extensions(clean)
                return self._send_json(200, {"ok": True, "message": message})
            if path == "/api/profiles/check-extension":
                payload = self._read_json()
                directories = payload.get("directories", [])
                if not isinstance(directories, list):
                    raise ValueError("directories ต้องเป็น array")
                clean = [str(item) for item in directories[:50]]
                result = self.server.app_state.check_extensions(clean)
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/profiles/collect-cookies":
                payload = self._read_json()
                directories = payload.get("directories", [])
                if not isinstance(directories, list):
                    raise ValueError("directories ต้องเป็น array")
                clean = [str(item) for item in directories]
                result = self.server.app_state.start_cookie_collection(
                    clean,
                    str(payload.get("mode", "batch")),
                    payload.get("batchSize", 10),
                )
                return self._send_json(202, {"ok": True, **result})
            if path == "/api/profiles/collect-remaining":
                payload = self._read_json()
                result = self.server.app_state.start_remaining_cookie_collection(
                    str(payload.get("mode", "batch")),
                    payload.get("batchSize", 10),
                )
                status = 202 if result.get("total") else 200
                return self._send_json(status, {"ok": True, **result})
            if path == "/api/profiles/collect-stop":
                result = self.server.app_state.stop_cookie_collection()
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/profiles/collect-resume":
                result = self.server.app_state.resume_cookie_collection()
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/profiles/collect-skip":
                result = self.server.app_state.skip_cookie_collection()
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/install/browse":
                installer = self.server.app_state.installer
                folder = pick_folder_dialog(installer.folder)
                if not folder:
                    return self._send_json(200, {"ok": True, "cancelled": True})
                found = installer.scan(folder)
                return self._send_json(
                    200,
                    {"ok": True, "folder": installer.folder, "count": len(found)},
                )
            if path == "/api/install/scan":
                payload = self._read_json()
                folder = payload.get("folder", "")
                if not isinstance(folder, str):
                    raise ValueError("folder ต้องเป็นข้อความ")
                found = self.server.app_state.installer.scan(folder)
                return self._send_json(200, {"ok": True, "count": len(found)})
            if path == "/api/install/start":
                payload = self._read_json()
                extension_ids = payload.get("extensionIds", [])
                directories = payload.get("directories", [])
                if not isinstance(extension_ids, list) or not isinstance(directories, list):
                    raise ValueError("extensionIds และ directories ต้องเป็น array")
                result = self.server.app_state.installer.start(
                    [str(item) for item in extension_ids],
                    [str(item) for item in directories],
                    skip_installed=bool(payload.get("skipInstalled", True)),
                    close_on_success=bool(payload.get("closeOnSuccess", True)),
                    speed=payload.get("speed", 1),
                )
                return self._send_json(202, {"ok": True, **result})
            if path == "/api/install/update":
                if self.server.app_state.collection_job.get("running"):
                    raise InstallerError("กำลังดึง Cookies อยู่ กรุณารอให้เสร็จก่อน")
                payload = self._read_json()
                directories = payload.get("directories", [])
                if not isinstance(directories, list):
                    raise ValueError("directories ต้องเป็น array")
                result = self.server.app_state.installer.update_and_reload(
                    [str(item) for item in directories],
                    close_on_success=bool(payload.get("closeOnSuccess", True)),
                    speed=payload.get("speed", 1),
                )
                status = 202 if result.get("total") else 200
                return self._send_json(status, {"ok": True, **result})
            if path == "/api/install/stop":
                self.server.app_state.installer.stop()
                return self._send_json(200, {"ok": True})

            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["api", "profiles"]:
                directory = unquote(parts[2])
                action = parts[3]
                state = self.server.app_state
                if action == "open":
                    message = state.open_profile(directory)
                    return self._send_json(200, {"ok": True, "message": message})
                if action == "extensions":
                    message = state.open_extensions([directory])
                    return self._send_json(200, {"ok": True, "message": message})
                if action == "copy-cookie":
                    message = state.copy_cookie(directory)
                    return self._send_json(200, {"ok": True, "message": message})
                if action == "check-cookie":
                    result = state.check_cookie(directory)
                    return self._send_json(200, {"ok": True, **result})
            self._send_json(404, {"error": "not found"})
        except (
            BluelinkApiError,
            ChromeProfileError,
            InstallerError,
            OSError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            self.server.app_state.set_status(str(exc), "error")
            self._send_json(400, {"error": str(exc)})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bluelink Profile Manager HTML UI")
    parser.add_argument("--no-browser", action="store_true", help="ไม่เปิด browser อัตโนมัติ")
    parser.add_argument("--port", type=int, default=0, help="กำหนด local port")
    return parser


def run() -> None:
    args = build_parser().parse_args()
    state = AppState()
    server = LocalServer(state, secrets.token_urlsafe(32), args.port)
    port = int(server.server_address[1])
    url = f"http://127.0.0.1:{port}/"

    if not args.no_browser:
        timer = threading.Timer(0.35, webbrowser.open_new_tab, args=(url,))
        timer.daemon = True
        timer.start()

    try:
        server.serve_forever(poll_interval=0.3)
    finally:
        server.server_close()
        state.close()


if __name__ == "__main__":
    try:
        run()
    except Exception:
        error_path = DATA_DIR / "web_app_error.log"
        error_path.parent.mkdir(parents=True, exist_ok=True)
        error_path.write_text(traceback.format_exc(), encoding="utf-8")
        raise
