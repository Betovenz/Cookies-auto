"""Persist the Bluelink API token using the current Windows user's DPAPI key."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, replace
from pathlib import Path

from profile_store import protect_text, unprotect_text


@dataclass(frozen=True, slots=True)
class BluelinkTokenData:
    token: str = ""
    received_at: float = 0.0
    expires_at: float = 0.0
    user_id: str = ""
    username: str = ""
    display_name: str = ""
    role: str = ""
    plan_code: str = ""
    plan_name: str = ""
    plan_end_at: float = 0.0

    @property
    def expired(self) -> bool:
        return bool(self.token and (not self.expires_at or time.time() >= self.expires_at))

    @property
    def plan_expired(self) -> bool:
        return bool(self.plan_end_at and time.time() >= self.plan_end_at)


@dataclass(frozen=True, slots=True)
class BluelinkCredentials:
    username: str = ""
    password: str = ""


def jwt_expiry(token: str) -> float:
    """Read a JWT exp claim without logging or validating the secret value."""
    try:
        payload = token.split(".", 2)[1]
        payload += "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload.encode("ascii"))
        raw_exp = json.loads(decoded.decode("utf-8")).get("exp", 0)
        expiry = float(raw_exp or 0)
        return expiry if expiry > 0 else 0.0
    except (IndexError, ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        return 0.0


class BluelinkTokenStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> BluelinkTokenData:
        if not self.path.is_file():
            return BluelinkTokenData()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            protected = payload.get("tokenProtected")
            if not isinstance(protected, str):
                return BluelinkTokenData()
            data = BluelinkTokenData(
                token=unprotect_text(protected),
                received_at=float(payload.get("receivedAt", 0) or 0),
                expires_at=float(payload.get("expiresAt", 0) or 0),
                user_id=str(payload.get("userId", "")),
                username=str(payload.get("username", "")),
                display_name=str(payload.get("displayName", "")),
                role=str(payload.get("role", "")),
                plan_code=str(payload.get("planCode", "")),
                plan_name=str(payload.get("planName", "")),
                plan_end_at=float(payload.get("planEndAt", 0) or 0),
            )
            return data
        except (OSError, ValueError, TypeError, UnicodeError, json.JSONDecodeError):
            return BluelinkTokenData()

    def save(
        self,
        token: str,
        *,
        user: dict[str, object] | None = None,
    ) -> BluelinkTokenData:
        clean_token = token.strip()
        if clean_token.lower().startswith("bearer "):
            clean_token = clean_token[7:].strip()
        if not clean_token or "\r" in clean_token or "\n" in clean_token:
            raise ValueError("Bluelink token is invalid")
        user = user or {}
        plan_end_at = _iso_timestamp(user.get("planEndAt"))
        data = BluelinkTokenData(
            token=clean_token,
            received_at=time.time(),
            expires_at=jwt_expiry(clean_token),
            user_id=str(user.get("id", "")),
            username=str(user.get("username", "")),
            display_name=str(user.get("name", "")),
            role=str(user.get("role", "")),
            plan_code=str(user.get("planCode", "")),
            plan_name=str(user.get("planName", "")),
            plan_end_at=plan_end_at,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "tokenProtected": protect_text(clean_token),
            "receivedAt": data.received_at,
            "expiresAt": data.expires_at,
            "userId": data.user_id,
            "username": data.username,
            "displayName": data.display_name,
            "role": data.role,
            "planCode": data.plan_code,
            "planName": data.plan_name,
            "planEndAt": data.plan_end_at,
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)
        return data

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def invalidate(self, data: BluelinkTokenData) -> BluelinkTokenData:
        """Persist an unusable token as expired until the user refreshes it."""
        if not data.token:
            return data
        expired = replace(data, expires_at=min(data.expires_at or time.time(), time.time() - 1))
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            payload["expiresAt"] = expired.expires_at
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temporary.replace(self.path)
        except (OSError, ValueError, TypeError, UnicodeError, json.JSONDecodeError):
            # Keeping the in-memory token expired is still safer than retrying it.
            pass
        return expired


def _iso_timestamp(value: object) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        from datetime import datetime

        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, OverflowError):
        return 0.0


class BluelinkCredentialsStore:
    """Persist app-login credentials encrypted for the current Windows user."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> BluelinkCredentials:
        if not self.path.is_file():
            return BluelinkCredentials()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            return BluelinkCredentials(
                username=unprotect_text(str(payload.get("usernameProtected", ""))),
                password=unprotect_text(str(payload.get("passwordProtected", ""))),
            )
        except (OSError, ValueError, TypeError, UnicodeError, json.JSONDecodeError):
            return BluelinkCredentials()

    def save(self, username: str, password: str) -> BluelinkCredentials:
        data = BluelinkCredentials(username=username.strip(), password=password)
        if not data.username or not data.password:
            raise ValueError("Bluelink credentials are required")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "usernameProtected": protect_text(data.username),
            "passwordProtected": protect_text(data.password),
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)
        return data

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass
