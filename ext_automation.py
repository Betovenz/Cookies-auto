"""Drive chrome://extensions with Windows UI Automation to "Load unpacked".

Chrome has no external API that installs an unpacked extension into an
existing profile (--load-extension is ignored by branded Chrome 137+, and
remote debugging is disabled for the default user data dir), so this does
exactly what a person would do, in a visible window:

1. open a new window of the profile and go to chrome://extensions
2. turn on Developer mode (element id ``devMode``) if it is off
3. press Load unpacked (element id ``loadUnpacked``)
4. type the folder into the Windows folder picker and press Select Folder
5. confirm a new extension card appears (or the profile's Preferences list
   it), or report the text of Chrome's "Failed to load extension" dialog

Elements are located by their HTML id, which Chrome exposes as the UIA
AutomationId, so it works regardless of Chrome's UI language or window size.

Import this module from a worker thread only: pywinauto initialises COM on
import, which must not happen on the Tk thread that shows the folder dialog.
"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

import pythoncom
import win32api
import win32con
import win32gui
from pywinauto import Desktop, keyboard
from pywinauto.findwindows import ElementNotFoundError

from ext_core import (
    ChromeProfile,
    Extension,
    InstallerError,
    installation_state,
    is_installed,
    legacy_extension_ids,
)

EXTENSIONS_URL = "chrome://extensions/"
WINDOW_TIMEOUT = 15.0
PAGE_TIMEOUT = 15.0
DIALOG_TIMEOUT = 8.0
VERIFY_TIMEOUT = 20.0

# Speed control. _SCALE shrinks the fixed idle waits and the poll interval only;
# the timeouts above (the safety maxima) never shrink, and every action polls for
# its target, so a higher speed cannot outrun the UI and break the flow.
_SCALE = 1.0


def set_speed(multiplier: int) -> None:
    """1 = default; 2..5 make the idle waits proportionally shorter."""
    global _SCALE
    try:
        factor = int(multiplier)
    except (TypeError, ValueError):
        factor = 1
    _SCALE = 1.0 / max(1, min(5, factor))


def _d(seconds: float) -> float:
    """A fixed idle delay scaled by the current speed, with a small floor."""
    return max(0.03, seconds * _SCALE)


Log = Callable[[str], None]


def init_com_for_thread() -> None:
    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
    except pythoncom.com_error:
        pass  # already initialised on this thread


# ---------------------------------------------------------------- windows ---

def _chrome_windows() -> set[int]:
    handles: set[int] = set()

    def callback(hwnd: int, _: object) -> bool:
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd).startswith(
            "Chrome_WidgetWin"
        ) and win32gui.GetWindowText(hwnd):
            handles.add(hwnd)
        return True

    win32gui.EnumWindows(callback, None)
    return handles


def _owned_dialog(owner: int) -> int | None:
    """A visible Windows common dialog (#32770) owned by the Chrome window."""
    found: list[int] = []

    def callback(hwnd: int, _: object) -> bool:
        if (
            win32gui.IsWindowVisible(hwnd)
            and win32gui.GetClassName(hwnd) == "#32770"
            and win32gui.GetWindow(hwnd, win32con.GW_OWNER) == owner
        ):
            found.append(hwnd)
        return True

    win32gui.EnumWindows(callback, None)
    return found[0] if found else None


def _wait(condition: Callable[[], object], timeout: float, step: float | None = None) -> object:
    poll = _d(0.25) if step is None else step
    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(poll)


def close_window(hwnd: int) -> None:
    if win32gui.IsWindow(hwnd):
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)


class ExtensionsPage:
    """One Chrome window showing chrome://extensions for a profile."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self.window = Desktop(backend="uia").window(handle=hwnd)

    # -- opening ------------------------------------------------------------
    @classmethod
    def open(
        cls, chrome: Path, user_data_dir: Path, profile: ChromeProfile, is_default_dir: bool
    ) -> "ExtensionsPage":
        before = _chrome_windows()
        command = [str(chrome)]
        if not is_default_dir:
            command += [f"--user-data-dir={user_data_dir}", "--no-first-run"]
        command += [f"--profile-directory={profile.directory}", "--new-window"]
        subprocess.Popen(command, close_fds=True)

        hwnd = _wait(lambda: next(iter(_chrome_windows() - before), None), WINDOW_TIMEOUT)
        if not hwnd:
            raise InstallerError("ไม่พบหน้าต่าง Chrome ใหม่")
        page = cls(int(hwnd))
        page._navigate()
        return page

    def _navigate(self) -> None:
        # A chrome:// URL on the command line is not reliably opened by an
        # already-running Chrome, so type it into the address bar instead.
        time.sleep(_d(0.8))
        for _ in range(2):
            self.window.set_focus()
            time.sleep(_d(0.2))
            # Ctrl+L by virtual-key code so it works with a Thai keyboard layout;
            # the URL itself is typed as Unicode (VK_PACKET) for the same reason.
            win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
            win32api.keybd_event(ord("L"), 0, 0, 0)
            win32api.keybd_event(ord("L"), 0, win32con.KEYEVENTF_KEYUP, 0)
            win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
            time.sleep(_d(0.2))
            # {DELETE} drops any inline autocomplete, e.g. .../shortcuts
            keyboard.send_keys(EXTENSIONS_URL + "{DELETE}{ENTER}", pause=0.02)
            time.sleep(_d(0.2))
            if _wait(lambda: self._find("devMode"), PAGE_TIMEOUT / 2):
                return
        raise InstallerError("เปิดหน้า chrome://extensions ไม่สำเร็จ")

    # -- elements -----------------------------------------------------------
    def _find(self, auto_id: str):
        try:
            return self.window.child_window(auto_id=auto_id).wrapper_object()
        except (ElementNotFoundError, RuntimeError):
            return None

    def card_names(self) -> list[str]:
        """Names on the extension cards (each card's title has id="name")."""
        try:
            return [
                text.window_text()
                for text in self.window.descendants(control_type="Text")
                if text.element_info.automation_id == "name"
            ]
        except Exception:  # noqa: BLE001 - page may be re-rendering
            return []

    def _error_dialog(self):
        # Chrome's "Failed to load extension" dialog: <cr-dialog id="dialog">
        # with a title element id="title"; its buttons (Cancel, Retry) have no id.
        dialog = self._find("dialog")
        if dialog is None or dialog.element_info.control_type != "Window":
            return None
        return dialog

    def load_error_text(self) -> str | None:
        """Text of Chrome's "Failed to load extension" dialog, if it is showing."""
        dialog = self._error_dialog()
        if dialog is None:
            return None
        try:
            texts = [t.window_text().strip() for t in dialog.descendants(control_type="Text")]
            texts = [t for t in texts if t]
            # title, "File", <path>, "Error", <messages...>
            messages = texts[4:] if len(texts) > 4 else texts[1:]
            return "โหลดไม่สำเร็จ: " + " ".join(messages)
        except Exception:  # noqa: BLE001 - best effort text only
            return "Chrome แจ้งว่าโหลด Extension ไม่สำเร็จ"

    def dismiss_load_error(self) -> None:
        dialog = self._error_dialog()
        if dialog is None:
            return
        try:
            dialog.descendants(control_type="Button")[0].invoke()  # Cancel
        except Exception:  # noqa: BLE001
            pass
        _wait(lambda: self._error_dialog() is None, 3)

    # -- actions ------------------------------------------------------------
    def ensure_developer_mode(self, log: Log) -> None:
        toggle = self._find("devMode")
        if toggle is None:
            raise InstallerError("ไม่พบสวิตช์ Developer mode")
        if toggle.get_toggle_state() == 1:
            return
        log("  เปิด Developer mode")
        toggle.toggle()
        if not _wait(lambda: toggle.get_toggle_state() == 1, 5):
            raise InstallerError("เปิด Developer mode ไม่สำเร็จ")

    def load_unpacked(self, folder: Path) -> None:
        # Wait for the button rather than probing once: it slides in a moment
        # after Developer mode turns on, so this stays reliable at any speed.
        button = _wait(lambda: self._find("loadUnpacked"), PAGE_TIMEOUT)
        if button is None:
            raise InstallerError("ไม่พบปุ่ม Load unpacked")

        button.invoke()
        dialog = _wait(lambda: _owned_dialog(self.hwnd), DIALOG_TIMEOUT)
        if not dialog:
            # Fallback: a real mouse click on the button.
            self.window.set_focus()
            button.click_input()
            dialog = _wait(lambda: _owned_dialog(self.hwnd), DIALOG_TIMEOUT)
        if not dialog:
            raise InstallerError("หน้าต่างเลือกโฟลเดอร์ไม่เปิดขึ้นมา")
        self._pick_folder(int(dialog), folder)

    def reload_unpacked(self, extension_id: str, extension_name: str) -> None:
        """Reload the exact unpacked extension card by ID."""
        current = self._extension_card(extension_id)
        if current is None:
            raise InstallerError(f"ไม่พบ Extension: {extension_name} ({extension_id})")
        reload_button = None
        # Walk up only far enough to reach this extension card. Stopping at the
        # first ancestor with a reload button prevents reloading another card.
        for _ in range(7):
            try:
                buttons = current.descendants(control_type="Button")
            except Exception:  # noqa: BLE001
                buttons = []
            reload_button = next(
                (
                    button
                    for button in buttons
                    if button.element_info.automation_id == "dev-reload-button"
                ),
                None,
            )
            if reload_button is not None:
                break
            try:
                current = current.parent()
            except Exception:  # noqa: BLE001
                break

        if reload_button is None:
            raise InstallerError(
                f"ไม่พบปุ่ม Reload ของ {extension_name} • ตรวจว่าเปิด Developer mode แล้ว"
            )
        reload_button.invoke()
        time.sleep(_d(0.5))
        error = self.load_error_text()
        if error:
            self.dismiss_load_error()
            raise InstallerError(error)

    def _extension_card(self, extension_id: str):
        """Find the card containing Chrome's displayed unpacked-extension ID."""
        needle = extension_id.casefold()
        try:
            id_text = next(
                (
                    text
                    for text in self.window.descendants(control_type="Text")
                    if needle in text.window_text().casefold()
                ),
                None,
            )
        except Exception as exc:  # noqa: BLE001 - UI tree may be re-rendering
            raise InstallerError(f"อ่าน ID Extension ไม่สำเร็จ: {exc}") from exc
        if id_text is None:
            return None

        current = id_text
        for _ in range(8):
            try:
                buttons = current.descendants(control_type="Button")
            except Exception:  # noqa: BLE001
                buttons = []
            if any(
                button.element_info.automation_id in {"removeButton", "dev-reload-button"}
                for button in buttons
            ):
                return current
            try:
                current = current.parent()
            except Exception:  # noqa: BLE001
                break
        return None

    def remove_extension(self, extension_id: str) -> None:
        """Remove exactly one extension card by ID and confirm Chrome's dialog."""
        card = self._extension_card(extension_id)
        if card is None:
            raise InstallerError(f"ไม่พบการ์ด Extension ID {extension_id}")
        try:
            remove_button = next(
                button
                for button in card.descendants(control_type="Button")
                if button.element_info.automation_id == "removeButton"
            )
            remove_button.invoke()
        except Exception as exc:  # noqa: BLE001
            raise InstallerError(f"กดปุ่ม Remove ของ {extension_id} ไม่สำเร็จ: {exc}") from exc

        dialog = _wait(lambda: self._find("dialog"), DIALOG_TIMEOUT)
        if dialog is None:
            raise InstallerError(f"หน้าต่างยืนยันการลบ {extension_id} ไม่ปรากฏ")
        try:
            buttons = dialog.descendants(control_type="Button")
            confirm = next(
                (
                    button
                    for button in buttons
                    if button.element_info.automation_id == "confirm"
                    or button.window_text().strip().casefold() in {"remove", "ลบ"}
                ),
                None,
            )
            if confirm is None:
                confirm = next(
                    (
                        button
                        for button in reversed(buttons)
                        if button.element_info.automation_id not in {"cancel", "close"}
                        and button.window_text().strip().casefold()
                        not in {"cancel", "ยกเลิก"}
                    ),
                    None,
                )
            if confirm is None:
                raise InstallerError("ไม่พบปุ่มยืนยัน Remove")
            confirm.invoke()
        except InstallerError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise InstallerError(f"ยืนยันการลบ {extension_id} ไม่สำเร็จ: {exc}") from exc

        if not _wait(lambda: self._extension_card(extension_id) is None, VERIFY_TIMEOUT):
            raise InstallerError(f"Chrome ยังแสดง Extension ID {extension_id} หลังสั่งลบ")

    def extension_version(self, extension_id: str) -> str | None:
        """Read the version shown on one exact extension card when UIA exposes it."""
        card = self._extension_card(extension_id)
        if card is None:
            return None
        try:
            version = next(
                (
                    text.window_text().strip()
                    for text in card.descendants(control_type="Text")
                    if text.element_info.automation_id == "version"
                ),
                "",
            )
        except Exception:  # noqa: BLE001
            return None
        return version or None

    def _pick_folder(self, dialog_hwnd: int, folder: Path) -> None:
        dialog = Desktop(backend="uia").window(handle=dialog_hwnd)
        try:
            # 1152 = "Folder:" edit, 1 = "Select Folder" (IDOK), 2 = Cancel.
            edit = dialog.child_window(auto_id="1152", control_type="Edit")
            edit.wait("exists ready", timeout=5)
            edit.set_edit_text(str(folder))
            ok = dialog.child_window(auto_id="1", control_type="Button")
            for _ in range(3):
                ok.invoke()
                if _wait(lambda: not win32gui.IsWindow(dialog_hwnd)
                         or not win32gui.IsWindowVisible(dialog_hwnd), 3):
                    return
        except Exception as exc:  # noqa: BLE001
            self._cancel_dialog(dialog_hwnd)
            raise InstallerError(f"กรอกโฟลเดอร์ในหน้าต่างเลือกโฟลเดอร์ไม่สำเร็จ: {exc}") from exc
        self._cancel_dialog(dialog_hwnd)
        raise InstallerError("หน้าต่างเลือกโฟลเดอร์ไม่ยอมปิด (path อาจไม่ถูกต้อง)")

    @staticmethod
    def _cancel_dialog(dialog_hwnd: int) -> None:
        if win32gui.IsWindow(dialog_hwnd):
            win32gui.PostMessage(dialog_hwnd, win32con.WM_COMMAND, win32con.IDCANCEL, 0)


# ------------------------------------------------------------------ job ---

def install_into_profile(
    *,
    chrome: Path,
    user_data_dir: Path,
    is_default_dir: bool,
    profile: ChromeProfile,
    extensions: list[Extension],
    close_on_success: bool,
    log: Log,
    stop: threading.Event,
) -> dict[str, str]:
    """Install each extension into one profile. Returns {extension id: result}.

    Result values: "ok", or an error message. The window is left open when
    anything failed so the user can see Chrome's message and finish by hand.
    """
    results: dict[str, str] = {}
    page = ExtensionsPage.open(chrome, user_data_dir, profile, is_default_dir)
    page.ensure_developer_mode(log)

    for extension in extensions:
        if stop.is_set():
            break
        log(f"  ตรวจและย้าย: {extension.name}")
        try:
            before_state = installation_state(user_data_dir, profile.directory, extension)
            if before_state not in {"managed", "duplicate"}:
                cards_before = page.card_names().count(extension.name)
                page.load_unpacked(extension.path)

                def settled() -> str | None:
                    if page.card_names().count(extension.name) > cards_before or is_installed(
                        user_data_dir, profile.directory, extension
                    ):
                        return "ok"
                    return page.load_error_text()

                outcome = _wait(settled, VERIFY_TIMEOUT, step=0.5)
                if outcome != "ok":
                    if outcome:
                        page.dismiss_load_error()
                    raise InstallerError(
                        str(outcome or "ยืนยันการติดตั้งไม่ได้ภายในเวลาที่กำหนด")
                    )
                log(f"  ✔ โหลด path ถาวรแล้ว ({extension.id})")

            legacy_ids = legacy_extension_ids(
                user_data_dir, profile.directory, extension
            )
            for legacy_id in legacy_ids:
                log(f"  ถอนสำเนาเก่า: {legacy_id}")
                page.remove_extension(legacy_id)

            final_state = _wait(
                lambda: installation_state(
                    user_data_dir, profile.directory, extension
                ) == "managed",
                VERIFY_TIMEOUT,
                step=0.5,
            )
            if not final_state:
                raise InstallerError("ย้ายแล้วแต่ยังพบ Extension ซ้ำหรือ path เก่า")
            results[extension.id] = "ok"
            log(f"  ✔ เหลือ Extension path ถาวรเพียงตัวเดียว ({extension.id})")
        except InstallerError as exc:
            results[extension.id] = str(exc)
            log(f"  ✘ {exc}")

    if close_on_success and results and all(v == "ok" for v in results.values()):
        time.sleep(_d(0.5))
        close_window(page.hwnd)
    return results


def reload_in_profile(
    *,
    chrome: Path,
    user_data_dir: Path,
    is_default_dir: bool,
    profile: ChromeProfile,
    extension: Extension,
    close_on_success: bool,
    log: Log,
) -> None:
    """Open one profile, reload an installed unpacked extension, and verify its path."""
    page = ExtensionsPage.open(chrome, user_data_dir, profile, is_default_dir)
    page.ensure_developer_mode(log)
    log(f"  Reload: {extension.name} v{extension.version}")
    page.reload_unpacked(extension.id, extension.name)
    def reloaded() -> bool:
        if not is_installed(user_data_dir, profile.directory, extension):
            return False
        displayed_version = page.extension_version(extension.id)
        return displayed_version is None or extension.version in displayed_version

    if not _wait(reloaded, VERIFY_TIMEOUT, step=0.5):
        raise InstallerError("Reload แล้วแต่ยืนยัน Extension ใน Preferences ไม่สำเร็จ")
    log(f"  ✔ Reload สำเร็จ ({extension.id})")
    if close_on_success:
        time.sleep(_d(0.5))
        close_window(page.hwnd)
