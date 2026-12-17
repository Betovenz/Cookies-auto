"""Small server-side client for the Bluelink APIs used by the desktop app."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


API_ROOT = "https://videofindapi.bluelink.asia/api"


class BluelinkApiError(RuntimeError):
    def __init__(self, message: str, *, unauthorized: bool = False) -> None:
        super().__init__(message)
        self.unauthorized = unauthorized


def _read_json(response: Any) -> Any:
    try:
        raw = response.read()
        if not raw.strip():
            return {}
        return json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise BluelinkApiError("Bluelink API ส่งข้อมูลไม่ถูกต้อง") from exc


def _open(request: urllib.request.Request, timeout: float = 20.0) -> Any:
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise BluelinkApiError(
                "Bluelink Token หมดอายุหรือไม่มีสิทธิ์",
                unauthorized=True,
            ) from exc
        raise BluelinkApiError(f"Bluelink API ตอบกลับ HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise BluelinkApiError(f"เชื่อมต่อ Bluelink API ไม่สำเร็จ: {exc}") from exc


def login(username: str, password: str) -> dict[str, Any]:
    """Authenticate an app user and return the token plus user metadata."""
    clean_username = username.strip()
    if not clean_username or not password:
        raise BluelinkApiError("กรุณากรอก Username และ Password")
    body = json.dumps(
        {"username": clean_username, "password": password},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{API_ROOT}/auth/login",
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Referer": "https://tools.bluelink.asia/",
            "User-Agent": "BluelinkProfileManager/1.0.0 (Windows)",
        },
        method="POST",
    )
    try:
        with _open(request) as response:
            payload = _read_json(response)
    except BluelinkApiError as exc:
        if exc.unauthorized:
            raise BluelinkApiError("Username หรือ Password ไม่ถูกต้อง") from exc
        raise
    if not isinstance(payload, dict):
        raise BluelinkApiError("ข้อมูล Login จาก Bluelink ไม่ถูกต้อง")
    token = str(payload.get("token", "")).strip()
    user = payload.get("user")
    if not token or not isinstance(user, dict):
        raise BluelinkApiError("Bluelink ไม่ได้ส่ง Token หรือข้อมูลผู้ใช้กลับมา")
    return {"token": token, "user": user}


def _shop_list(payload: Any) -> list[dict[str, Any]]:
    value = payload
    if isinstance(value, dict):
        for key in ("shops", "data", "items", "list"):
            candidate = value.get(key)
            if isinstance(candidate, list):
                value = candidate
                break
            if isinstance(candidate, dict):
                for nested_key in ("shops", "items", "list", "rows"):
                    nested = candidate.get(nested_key)
                    if isinstance(nested, list):
                        value = nested
                        break
                if isinstance(value, list):
                    break
    if not isinstance(value, list):
        raise BluelinkApiError("ไม่พบรายการร้านในข้อมูลจาก Bluelink")
    return [item for item in value if isinstance(item, dict)]


def fetch_commission_shops(token: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"startDate": start_date, "endDate": end_date})
    request = urllib.request.Request(
        f"{API_ROOT}/commission/shops?{query}",
        headers={
            "Accept": "*/*",
            "Authorization": f"Bearer {token}",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "User-Agent": "BluelinkProfileManager/1.0.0",
        },
        method="GET",
    )
    with _open(request) as response:
        return _shop_list(_read_json(response))


def fetch_all_commission_shops(token: str) -> list[dict[str, Any]]:
    request = urllib.request.Request(
        f"{API_ROOT}/commission/shops",
        headers={
            "Accept": "*/*",
            "Authorization": f"Bearer {token}",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "User-Agent": "BluelinkProfileManager/1.0.0",
        },
        method="GET",
    )
    with _open(request) as response:
        return _shop_list(_read_json(response))


def fetch_commission_shop(token: str, shop_id: str) -> dict[str, Any]:
    safe_id = urllib.parse.quote(str(shop_id), safe="")
    request = urllib.request.Request(
        f"{API_ROOT}/commission/shops/{safe_id}",
        headers={
            "Accept": "*/*",
            "Authorization": f"Bearer {token}",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "User-Agent": "BluelinkProfileManager/1.0.0",
        },
        method="GET",
    )
    with _open(request) as response:
        payload = _read_json(response)
    if not isinstance(payload, dict):
        raise BluelinkApiError("ข้อมูลร้านจาก Bluelink ไม่ถูกต้อง")
    return payload


def fetch_shop_cookie_status(token: str, shop_id: str) -> dict[str, Any]:
    safe_id = urllib.parse.quote(str(shop_id), safe="")
    request = urllib.request.Request(
        f"{API_ROOT}/shopee/shops/{safe_id}/cookie-status",
        headers={
            "Accept": "*/*",
            "Authorization": f"Bearer {token}",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "User-Agent": "BluelinkProfileManager/1.0.0",
        },
        method="GET",
    )
    with _open(request) as response:
        payload = _read_json(response)
    if not isinstance(payload, dict):
        raise BluelinkApiError("ข้อมูลสถานะ Cookie จาก Bluelink ไม่ถูกต้อง")
    return payload
