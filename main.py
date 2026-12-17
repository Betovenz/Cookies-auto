"""Command-line entry point for Chrome profile discovery and launching."""

from __future__ import annotations

import argparse
import sys

from chrome_profiles import (
    ChromeProfileError,
    chrome_user_data_dir,
    list_chrome_profiles,
    local_state_path,
    open_chrome_profile,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="แสดงโปรไฟล์ Chrome จากไฟล์ Local State ของผู้ใช้ Windows ปัจจุบัน"
    )
    parser.add_argument(
        "--open",
        metavar="PROFILE_DIRECTORY",
        help='เปิด Chrome ด้วยชื่อโฟลเดอร์โปรไฟล์ เช่น "Default" หรือ "Profile 1"',
    )
    return parser


def main() -> int:
    # Redirected Windows consoles can default to cp1252, which cannot print Thai.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args()
    try:
        profiles = list_chrome_profiles()
        print(f"User Data : {chrome_user_data_dir()}")
        print(f"Local State: {local_state_path()}")
        print(f"จำนวนโปรไฟล์ Chrome: {len(profiles)}")
        print()

        for index, profile in enumerate(profiles, start=1):
            account = f" | account={profile.user_name}" if profile.user_name else ""
            print(f"{index:>2}. {profile.directory} | name={profile.display_name}{account}")

        if args.open:
            selected = next(
                (profile for profile in profiles if profile.directory == args.open), None
            )
            if selected is None:
                available = ", ".join(profile.directory for profile in profiles) or "(ไม่มี)"
                raise ChromeProfileError(
                    f"ไม่พบโปรไฟล์ {args.open!r}; โปรไฟล์ที่มี: {available}"
                )

            open_chrome_profile(selected.directory)
            print(f"เปิด Chrome โปรไฟล์: {selected.directory} ({selected.display_name})")

        return 0
    except ChromeProfileError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
