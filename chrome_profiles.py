"""Discover local Google Chrome profiles without hard-coding a Windows username."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence


class ChromeProfileError(RuntimeError):
    """Raised when Chrome profile metadata cannot be located or read."""


@dataclass(frozen=True, slots=True)
class ChromeProfile:
    directory: str
    name: str
    user_name: str = ""
    gaia_name: str = ""
    is_using_default_name: bool = False

    @property
    def display_name(self) -> str:
        return self.name or self.gaia_name or self.user_name or self.directory


def chrome_user_data_dir() -> Path:
    """Return Chrome's per-user data directory using the current user's environment."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise ChromeProfileError("ไม่พบตัวแปรระบบ LOCALAPPDATA")
    return Path(local_app_data) / "Google" / "Chrome" / "User Data"


def local_state_path(user_data_dir: Path | None = None) -> Path:
    return (user_data_dir or chrome_user_data_dir()) / "Local State"


def read_local_state(user_data_dir: Path | None = None) -> dict[str, Any]:
    """Read and parse Chrome's Local State JSON file in read-only mode."""
    path = local_state_path(user_data_dir)
    if not path.is_file():
        raise ChromeProfileError(f"ไม่พบไฟล์ Chrome Local State: {path}")

    try:
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ChromeProfileError(f"อ่านไฟล์ Local State ไม่สำเร็จ: {exc}") from exc

    if not isinstance(data, dict):
        raise ChromeProfileError("รูปแบบข้อมูลใน Local State ไม่ถูกต้อง")
    return data


def list_chrome_profiles(user_data_dir: Path | None = None) -> list[ChromeProfile]:
    """Return the profiles recorded in Local State's profile.info_cache."""
    state = read_local_state(user_data_dir)
    info_cache = state.get("profile", {}).get("info_cache", {})
    if not isinstance(info_cache, dict):
        raise ChromeProfileError("ไม่พบ profile.info_cache ใน Local State")

    profiles: list[ChromeProfile] = []
    for directory, details in info_cache.items():
        if not isinstance(directory, str) or not isinstance(details, dict):
            continue
        profiles.append(
            ChromeProfile(
                directory=directory,
                name=str(details.get("name", "")),
                user_name=str(details.get("user_name", "")),
                gaia_name=str(details.get("gaia_name", "")),
                is_using_default_name=bool(details.get("is_using_default_name", False)),
            )
        )

    # Chrome normally stores Default first, followed by Profile 1, Profile 2, ...
    def sort_key(profile: ChromeProfile) -> tuple[int, int | str]:
        if profile.directory == "Default":
            return (0, 0)
        if profile.directory.startswith("Profile "):
            suffix = profile.directory.removeprefix("Profile ")
            if suffix.isdigit():
                return (1, int(suffix))
        return (2, profile.directory.casefold())

    return sorted(profiles, key=sort_key)


def find_chrome_executable() -> Path:
    """Find chrome.exe in the usual per-user and system installation locations."""
    candidates: list[Path] = []
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        root = os.environ.get(variable)
        if root:
            candidates.append(Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ChromeProfileError("ไม่พบ chrome.exe ในตำแหน่งติดตั้งมาตรฐาน")


def open_chrome_profile(
    profile_directory: str,
    urls: Sequence[str] = (),
    *,
    new_window: bool = False,
) -> None:
    """Open Chrome with a profile directory and optional pages."""
    if not profile_directory or any(char in profile_directory for char in "\r\n\0"):
        raise ChromeProfileError("ชื่อโฟลเดอร์โปรไฟล์ไม่ถูกต้อง")

    executable = find_chrome_executable()
    for url in urls:
        if not url.startswith(("https://", "http://")) and url not in {
            "chrome://extensions",
            "chrome://extensions/",
        }:
            raise ChromeProfileError(f"URL ไม่ถูกต้อง: {url}")

    try:
        # Passing an argument list (without shell=True) is the safe equivalent of:
        # start chrome.exe --profile-directory="Profile 2"
        command = [str(executable), f"--profile-directory={profile_directory}"]
        if new_window:
            command.append("--new-window")
        command.extend(urls)
        subprocess.Popen(command, close_fds=True)
    except OSError as exc:
        raise ChromeProfileError(f"เปิด Chrome ไม่สำเร็จ: {exc}") from exc
