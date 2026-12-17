"""Chrome profile / unpacked-extension helpers that need no UI automation.

Everything here only reads files (Local State, Preferences, manifest.json), so
it is safe to call from the Tk main thread.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class InstallerError(RuntimeError):
    """A problem that should be shown to the user as-is."""


# ---------------------------------------------------------------- Chrome ---

def default_user_data_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise InstallerError("ไม่พบตัวแปรระบบ LOCALAPPDATA")
    return Path(local_app_data) / "Google" / "Chrome" / "User Data"


def find_chrome_executable() -> Path:
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        root = os.environ.get(variable)
        if root:
            candidate = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if candidate.is_file():
                return candidate
    raise InstallerError("ไม่พบ chrome.exe ในตำแหน่งติดตั้งมาตรฐาน")


@dataclass(frozen=True, slots=True)
class ChromeProfile:
    directory: str
    name: str
    user_name: str = ""

    @property
    def label(self) -> str:
        return self.name or self.user_name or self.directory


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def list_profiles(user_data_dir: Path) -> list[ChromeProfile]:
    """Profiles recorded in Local State's profile.info_cache, Default first."""
    state = _read_json(user_data_dir / "Local State")
    if state is None:
        raise InstallerError(f"อ่านไฟล์ Local State ไม่ได้: {user_data_dir / 'Local State'}")
    info_cache = state.get("profile", {}).get("info_cache", {})
    if not isinstance(info_cache, dict):
        return []

    profiles = [
        ChromeProfile(
            directory=directory,
            name=str(details.get("name", "")),
            user_name=str(details.get("user_name", "")),
        )
        for directory, details in info_cache.items()
        if isinstance(details, dict)
    ]

    def sort_key(profile: ChromeProfile) -> tuple[int, int | str]:
        if profile.directory == "Default":
            return (0, 0)
        suffix = profile.directory.removeprefix("Profile ")
        if suffix != profile.directory and suffix.isdigit():
            return (1, int(suffix))
        return (2, profile.directory.casefold())

    return sorted(profiles, key=sort_key)


# ------------------------------------------------------------ Extensions ---

def _normalize(path: Path | str) -> str:
    """Absolute path with an upper-case drive letter, as Chrome stores it."""
    text = os.path.abspath(str(path))
    if len(text) > 1 and text[1] == ":":
        text = text[0].upper() + text[1:]
    return text


def unpacked_extension_id(path: Path | str) -> str:
    """ID Chrome assigns to an unpacked extension: SHA-256 of the UTF-16 path."""
    digest = hashlib.sha256(_normalize(path).encode("utf-16-le")).hexdigest()[:32]
    return "".join(chr(ord("a") + int(char, 16)) for char in digest)


@dataclass(frozen=True, slots=True)
class Extension:
    path: Path
    name: str
    version: str

    @property
    def id(self) -> str:
        return unpacked_extension_id(self.path)


def _localized(value: str, folder: Path, manifest: dict[str, Any]) -> str:
    """Resolve "__MSG_key__" names from _locales/<default_locale>/messages.json."""
    if not (value.startswith("__MSG_") and value.endswith("__")):
        return value
    key = value[6:-2]
    locale = str(manifest.get("default_locale", "en"))
    messages = _read_json(folder / "_locales" / locale / "messages.json") or {}
    for message_key, entry in messages.items():
        if message_key.casefold() == key.casefold() and isinstance(entry, dict):
            return str(entry.get("message", value))
    return value


def read_extension(folder: Path) -> Extension | None:
    manifest = _read_json(folder / "manifest.json")
    if manifest is None:
        return None
    name = _localized(str(manifest.get("name", folder.name)), folder, manifest)
    return Extension(
        path=Path(_normalize(folder)),
        name=name or folder.name,
        version=str(manifest.get("version", "")),
    )


def find_extensions(folder: Path) -> list[Extension]:
    """The folder itself if it holds a manifest.json, else its direct subfolders."""
    if not folder.is_dir():
        raise InstallerError(f"ไม่พบโฟลเดอร์: {folder}")
    own = read_extension(folder)
    if own is not None:
        return [own]
    found = [
        extension
        for child in sorted(folder.iterdir(), key=lambda p: p.name.casefold())
        if child.is_dir() and (extension := read_extension(child)) is not None
    ]
    if not found:
        raise InstallerError("ไม่พบ manifest.json ในโฟลเดอร์นี้หรือโฟลเดอร์ย่อย")
    return found


def installed_unpacked_paths(user_data_dir: Path, profile_directory: str) -> dict[str, str]:
    """Map extension ID -> load path for every unpacked extension in a profile.

    Chrome keeps extension entries in Secure Preferences (sometimes Preferences).
    A removed extension can leave a stub without "path", so those are skipped.
    """
    base = user_data_dir / profile_directory
    result: dict[str, str] = {}
    for file_name in ("Secure Preferences", "Preferences"):
        data = _read_json(base / file_name) or {}
        settings = data.get("extensions", {})
        settings = settings.get("settings", {}) if isinstance(settings, dict) else {}
        if not isinstance(settings, dict):
            continue
        for extension_id, info in settings.items():
            if isinstance(info, dict) and isinstance(info.get("path"), str) and info["path"]:
                result[str(extension_id)] = info["path"]
    return result


def is_installed(user_data_dir: Path, profile_directory: str, extension: Extension) -> bool:
    return installation_state(user_data_dir, profile_directory, extension) in {
        "managed",
        "duplicate",
    }


def matching_installations(
    user_data_dir: Path, profile_directory: str, extension: Extension
) -> dict[str, str]:
    """Return installed copies matching ``extension``, keyed by extension ID."""
    expected_name = extension.name.casefold()
    target = _normalize(extension.path).casefold()
    matches: dict[str, str] = {}
    for extension_id, raw_path in installed_unpacked_paths(
        user_data_dir, profile_directory
    ).items():
        normalized = _normalize(raw_path)
        if normalized.casefold() == target:
            matches[extension_id] = normalized
            continue
        installed = read_extension(Path(raw_path))
        if installed is not None and installed.name.casefold() == expected_name:
            matches[extension_id] = normalized
    return matches


def legacy_extension_ids(
    user_data_dir: Path, profile_directory: str, extension: Extension
) -> list[str]:
    """IDs for matching copies loaded outside the app-managed path."""
    target = _normalize(extension.path).casefold()
    return [
        extension_id
        for extension_id, path in matching_installations(
            user_data_dir, profile_directory, extension
        ).items()
        if path.casefold() != target
    ]


def installation_state(
    user_data_dir: Path, profile_directory: str, extension: Extension
) -> str:
    """Return ``managed``, ``other``, ``duplicate`` or ``missing``.

    ``managed`` deliberately means that Chrome loads the exact persistent path
    selected by this app.  An older project/temp copy is still detected as
    ``other`` so the UI can offer to migrate it instead of falsely reporting
    that nothing is installed.
    """
    paths = matching_installations(user_data_dir, profile_directory, extension)
    target = _normalize(extension.path).casefold()
    has_managed = any(path.casefold() == target for path in paths.values())
    has_legacy = any(path.casefold() != target for path in paths.values())
    if has_managed and has_legacy:
        return "duplicate"
    if has_managed:
        return "managed"
    if has_legacy:
        return "other"
    return "missing"
