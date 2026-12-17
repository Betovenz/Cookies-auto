"""Validate a saved Shopee Cookie header against Creator userInfo."""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


USER_INFO_URL = "https://creator.shopee.co.th/supply/api/lm/sellercenter/userInfo"


@dataclass(frozen=True, slots=True)
class CookieCheckResult:
    is_online: bool | None
    message: str
    user_name: str = ""
    user_id: str = ""


def check_cookie_online(cookie_header: str, timeout: float = 15) -> CookieCheckResult:
    request = Request(
        USER_INFO_URL,
        method="GET",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Cookie": cookie_header,
            "Language": "en",
            "Referer": "https://creator.shopee.co.th/insight/live/list",
            "X-Env": "live",
            "X-Region": "th",
            "X-Region-Domain": "co.th",
            "X-Region-Timezone": "+0700",
            "User-Agent": "Mozilla/5.0 Bluelink Profile Manager/1.0.0",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in {401, 403}:
            return CookieCheckResult(False, f"หมดอายุ (HTTP {exc.code})")
        return CookieCheckResult(None, f"ตรวจไม่ได้ (HTTP {exc.code})")
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return CookieCheckResult(None, f"เชื่อมต่อไม่ได้: {reason}")
    except (UnicodeError, json.JSONDecodeError):
        return CookieCheckResult(None, "API ตอบกลับไม่ใช่ JSON")

    if payload.get("code") == 0 and isinstance(payload.get("data"), dict):
        data = payload["data"]
        user_name = str(data.get("userName", ""))
        user_id = str(data.get("userId", ""))
        return CookieCheckResult(True, "ออนไลน์", user_name, user_id)
    return CookieCheckResult(False, str(payload.get("msg") or "Cookie ใช้งานไม่ได้"))
