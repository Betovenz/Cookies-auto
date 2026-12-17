"""Persist Shopee profile data with Windows DPAPI-protected cookies."""

from __future__ import annotations

import base64
import ctypes
import json
from ctypes import wintypes
from pathlib import Path

from profile_sync import ShopeeProfileData


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
crypt32.CryptProtectData.argtypes = [
    ctypes.POINTER(_DataBlob),
    wintypes.LPCWSTR,
    ctypes.POINTER(_DataBlob),
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(_DataBlob),
]
crypt32.CryptProtectData.restype = wintypes.BOOL
crypt32.CryptUnprotectData.argtypes = [
    ctypes.POINTER(_DataBlob),
    ctypes.POINTER(wintypes.LPWSTR),
    ctypes.POINTER(_DataBlob),
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(_DataBlob),
]
crypt32.CryptUnprotectData.restype = wintypes.BOOL
kernel32.LocalFree.argtypes = [ctypes.c_void_p]
kernel32.LocalFree.restype = ctypes.c_void_p


def _blob_from_bytes(value: bytes) -> tuple[_DataBlob, ctypes.Array[ctypes.c_char]]:
    buffer = ctypes.create_string_buffer(value)
    blob = _DataBlob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    return blob, buffer


def protect_text(value: str) -> str:
    raw = value.encode("utf-8")
    input_blob, _buffer = _blob_from_bytes(raw)
    output_blob = _DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(input_blob),
        "Shopee Cookie Header",
        None,
        None,
        None,
        0,
        ctypes.byref(output_blob),
    ):
        raise OSError(ctypes.get_last_error(), "CryptProtectData failed")
    try:
        encrypted = ctypes.string_at(output_blob.pbData, output_blob.cbData)
        return base64.b64encode(encrypted).decode("ascii")
    finally:
        kernel32.LocalFree(output_blob.pbData)


def unprotect_text(value: str) -> str:
    encrypted = base64.b64decode(value, validate=True)
    input_blob, _buffer = _blob_from_bytes(encrypted)
    output_blob = _DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(input_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(output_blob),
    ):
        raise OSError(ctypes.get_last_error(), "CryptUnprotectData failed")
    try:
        raw = ctypes.string_at(output_blob.pbData, output_blob.cbData)
        return raw.decode("utf-8")
    finally:
        kernel32.LocalFree(output_blob.pbData)


class ProfileStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.history: list[dict[str, object]] = []

    def load(self) -> dict[str, ShopeeProfileData]:
        if not self.path.is_file():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            profiles = payload.get("profiles", {})
            profile_names = payload.get("profileNames", {})
            history = payload.get("history", [])
            self.history = history if isinstance(history, list) else []
            if not isinstance(profiles, dict):
                profiles = {}
            if not isinstance(profile_names, dict):
                profile_names = {}

            result: dict[str, ShopeeProfileData] = {}
            directories = set(profiles) | set(profile_names)
            for directory in directories:
                if not isinstance(directory, str):
                    continue
                item = profiles.get(directory, {})
                if not isinstance(item, dict):
                    item = {}
                encrypted = item.get("cookiesProtected")
                cookies = ""
                if isinstance(encrypted, str) and encrypted:
                    try:
                        cookies = unprotect_text(encrypted)
                    except (OSError, ValueError, UnicodeError):
                        # The shop name is still useful even when cookies were
                        # encrypted by another Windows account or are damaged.
                        cookies = ""
                stored_name = item.get("userName")
                if not isinstance(stored_name, str) or not stored_name.strip():
                    stored_name = profile_names.get(directory, "")
                raw_online = item.get("isOnline")
                is_online = raw_online if isinstance(raw_online, bool) else None
                result[directory] = ShopeeProfileData(
                    cookies=cookies,
                    user_name=str(stored_name or ""),
                    user_id=str(item.get("userId", "")),
                    extension_version=str(item.get("extensionVersion", "")),
                    received_at=float(item.get("receivedAt", 0) or 0),
                    last_checked_at=float(item.get("lastCheckedAt", 0) or 0),
                    is_online=is_online,
                    check_message=str(item.get("checkMessage", "")),
                )
            return result
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
            return {}

    def save(
        self,
        profiles: dict[str, ShopeeProfileData],
        *,
        log_profile: str | None = None,
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if log_profile and log_profile in profiles:
            data = profiles[log_profile]
            self.history.append(
                {
                    "profile": log_profile,
                    "userName": data.user_name,
                    "userId": data.user_id,
                    "receivedAt": data.received_at,
                }
            )
            self.history = self.history[-500:]

        serialized_profiles: dict[str, dict[str, object]] = {}
        profile_names: dict[str, str] = {}
        for directory, data in profiles.items():
            profile_names[directory] = data.user_name
            serialized_profiles[directory] = {
                "cookiesProtected": protect_text(data.cookies),
                "userName": data.user_name,
                "userId": data.user_id,
                "extensionVersion": data.extension_version,
                "receivedAt": data.received_at,
                "lastCheckedAt": data.last_checked_at,
                "isOnline": data.is_online,
                "checkMessage": data.check_message,
            }

        payload = {
            "version": 2,
            # Keep names separately from encrypted cookies. This lets the UI
            # retain shop names across restarts and app-version changes even
            # when an old cookie cannot be decrypted anymore.
            "profileNames": profile_names,
            "profiles": serialized_profiles,
            "history": self.history,
        }
        temporary_path = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_path.replace(self.path)
