"""Extension install job for the web UI popup.

Wraps the reference automation (ext_core / ext_automation, copied from the
extension-auto-installer project) so the web app can scan a folder, list
profiles with their install status, and run a one-profile-at-a-time install in
a background thread that the popup polls.
"""

from __future__ import annotations

import json
import subprocess
import shutil
import threading
import time
import uuid
import re
from pathlib import Path
from typing import Any, Callable

from ext_core import (
    ChromeProfile,
    Extension,
    InstallerError,
    default_user_data_dir,
    find_chrome_executable,
    find_extensions,
    installation_state,
    is_installed,
    list_profiles,
)

MAX_LOG_LINES = 300
MANAGED_MARKER_NAME = "cpm-managed-install.json"


def _write_managed_markers(extensions: list[Extension]) -> None:
    for extension in extensions:
        marker = extension.path / MANAGED_MARKER_NAME
        marker.write_text(
            json.dumps(
                {
                    "managedBy": "BluelinkProfileManager",
                    "extension": extension.name,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


def _version_key(value: str) -> tuple[int, ...]:
    """Return a comparison key for Chrome manifest versions."""
    return tuple(int(part) for part in re.findall(r"\d+", value)) or (0,)


def copy_extension_folder(source: Path, destination: Path) -> None:
    """Copy an extension folder into an app-owned, persistent location.

    The destination path itself remains stable so Chrome keeps the same
    unpacked-extension ID.  Build the replacement beside the destination and
    swap directories only after the copy has completed successfully.
    """
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if source == destination:
        return
    if not source.is_dir():
        raise InstallerError(f"ไม่พบโฟลเดอร์: {source}")
    if source in destination.parents or destination in source.parents:
        raise InstallerError("โฟลเดอร์ต้นทางและโฟลเดอร์ถาวรต้องไม่ซ้อนอยู่ภายในกัน")

    destination.parent.mkdir(parents=True, exist_ok=True)
    suffix = uuid.uuid4().hex
    staging = destination.parent / f".{destination.name}.staging-{suffix}"
    backup = destination.parent / f".{destination.name}.backup-{suffix}"
    moved_old = False
    try:
        shutil.copytree(source, staging)
        # Validate the completed copy before replacing the working extension.
        staged_extensions = find_extensions(staging)
        _write_managed_markers(staged_extensions)
        if destination.exists():
            destination.rename(backup)
            moved_old = True
        staging.rename(destination)
    except (OSError, InstallerError) as exc:
        if moved_old and backup.exists() and not destination.exists():
            try:
                backup.rename(destination)
            except OSError:
                pass
        raise InstallerError(f"คัดลอก Extension ไปโฟลเดอร์ถาวรไม่สำเร็จ: {exc}") from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if backup.exists() and destination.exists():
            shutil.rmtree(backup, ignore_errors=True)


def pick_folder_dialog(initial: str = "") -> str:
    """Show the native Windows folder picker and return the chosen path ('' if cancelled)."""
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        "$d.Description = 'เลือกโฟลเดอร์ Extension';"
        "$d.ShowNewFolderButton = $false;"
        f"$d.SelectedPath = '{initial.replace(chr(39), chr(39) * 2)}';"
        "$f = New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
        "if ($d.ShowDialog($f) -eq 'OK') { [Console]::OutputEncoding=[Text.Encoding]::UTF8; $d.SelectedPath }"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
        capture_output=True,
        timeout=600,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.stdout.decode("utf-8", errors="replace").strip()


class ExtensionInstaller:
    def __init__(
        self,
        managed_folder: Path,
        bundled_folder: Path | None = None,
        *,
        begin_operation: Callable[[str], None] | None = None,
        end_operation: Callable[[str], None] | None = None,
        current_operation: Callable[[], str] | None = None,
    ) -> None:
        self.lock = threading.RLock()
        self._begin_operation = begin_operation or (lambda _name: None)
        self._end_operation = end_operation or (lambda _name: None)
        self._current_operation = current_operation or (lambda: "idle")
        self.user_data_dir = default_user_data_dir()
        self.managed_folder = managed_folder.expanduser().resolve()
        self.bundled_folder = bundled_folder.expanduser().resolve() if bundled_folder else None
        try:
            managed_extensions = find_extensions(self.managed_folder)
            managed_copy_is_valid = True
        except InstallerError:
            managed_extensions = []
            managed_copy_is_valid = False
        if self.bundled_folder is not None:
            try:
                bundled_extensions = find_extensions(self.bundled_folder)
            except InstallerError:
                bundled_extensions = []
            if not managed_copy_is_valid and bundled_extensions:
                copy_extension_folder(self.bundled_folder, self.managed_folder)
        try:
            _write_managed_markers(find_extensions(self.managed_folder))
        except (InstallerError, OSError):
            pass
        self.folder = str(self.managed_folder)
        self.extensions: dict[str, Extension] = {}
        self.update_state_path = self.managed_folder.parent / "extension_update_state.json"
        self.pending_reload_profiles: set[str] = set()
        self.pending_reload_version = ""
        self._load_update_state()
        self.stop_event = threading.Event()
        self.job: dict[str, Any] = self._idle_job()
        self.statuses: dict[str, dict[str, str]] = {}
        self.log_lines: list[str] = []
        self.revision = 0

    @property
    def pending_reload(self) -> bool:
        return bool(self.pending_reload_profiles)

    def _load_update_state(self) -> None:
        try:
            payload = json.loads(self.update_state_path.read_text(encoding="utf-8"))
            pending = payload.get("pendingProfiles", [])
            version = payload.get("version", "")
            if isinstance(pending, list) and isinstance(version, str):
                self.pending_reload_profiles = {str(item) for item in pending}
                self.pending_reload_version = version
        except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
            self.pending_reload_profiles = set()
            self.pending_reload_version = ""

    def _save_update_state(self) -> None:
        self.update_state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self.pending_reload_version,
            "pendingProfiles": sorted(self.pending_reload_profiles),
        }
        temporary = self.update_state_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(self.update_state_path)

    def _mark_managed_profiles_pending(self, extension: Extension) -> None:
        self.pending_reload_profiles = {
            profile.directory
            for profile in list_profiles(self.user_data_dir)
            if is_installed(self.user_data_dir, profile.directory, extension)
        }
        self.pending_reload_version = extension.version
        self._save_update_state()

    @staticmethod
    def _idle_job() -> dict[str, Any]:
        return {
            "action": "idle",
            "running": False,
            "total": 0,
            "completed": 0,
            "success": 0,
            "failed": 0,
            "stopping": False,
        }

    def _touch(self) -> None:
        self.revision += 1

    def log(self, message: str) -> None:
        with self.lock:
            self.log_lines.append(f"[{time.strftime('%H:%M:%S')}] {message}")
            self.log_lines = self.log_lines[-MAX_LOG_LINES:]
            self._touch()

    def _set_status(self, directory: str, text: str, kind: str) -> None:
        with self.lock:
            self.statuses[directory] = {"text": text, "kind": kind}
            self._touch()

    # ------------------------------------------------------------ folder --
    def scan(self, folder: str) -> list[Extension]:
        operation = "scanning_extension"
        self._begin_operation(operation)
        try:
            with self.lock:
                if self.job["running"]:
                    raise InstallerError("กำลังติดตั้งหรืออัปเดต Extension อยู่")
            text = folder.strip().strip('"')
            if not text:
                raise InstallerError("ยังไม่ได้เลือกโฟลเดอร์ Extension")
            source = Path(text).expanduser().resolve()
            # Validate the selected source before touching the persistent copy.
            find_extensions(source)
            if source != self.managed_folder:
                copy_extension_folder(source, self.managed_folder)
                copied = True
            else:
                copied = False
            found = find_extensions(self.managed_folder)
            _write_managed_markers(found)
            with self.lock:
                self.folder = str(self.managed_folder)
                self.extensions = {extension.id: extension for extension in found}
                if copied and len(found) == 1:
                    self._mark_managed_profiles_pending(found[0])
                self._touch()
            if copied:
                self.log(f"คัดลอก Extension ไปโฟลเดอร์ถาวร: {self.managed_folder}")
            self.log(f"พบ Extension {len(found)} ตัวใน {self.managed_folder}")
            return found
        finally:
            self._end_operation(operation)

    # ---------------------------------------------------------- snapshot --
    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            if not self.extensions and self.folder:
                try:
                    self.extensions = {e.id: e for e in find_extensions(Path(self.folder))}
                except InstallerError:
                    self.extensions = {}
            extensions = list(self.extensions.values())
            bundled_extensions: list[Extension] = []
            if self.bundled_folder is not None:
                try:
                    bundled_extensions = find_extensions(self.bundled_folder)
                except InstallerError:
                    pass
            current = extensions[0] if len(extensions) == 1 else None
            available = bundled_extensions[0] if len(bundled_extensions) == 1 else None
            update_available = bool(
                current
                and available
                and current.name == available.name
                and _version_key(available.version) > _version_key(current.version)
            )
            try:
                profiles = list_profiles(self.user_data_dir)
            except InstallerError:
                profiles = []
            rows = []
            for profile in profiles:
                states = [
                    installation_state(self.user_data_dir, profile.directory, extension)
                    for extension in extensions
                ]
                installed = states.count("managed")
                installed_other = states.count("other")
                installed_duplicate = states.count("duplicate")
                if installed_duplicate:
                    install_state = "duplicate"
                elif extensions and installed == len(extensions):
                    install_state = "managed"
                elif installed_other:
                    install_state = "other"
                else:
                    install_state = "missing"
                rows.append(
                    {
                        "directory": profile.directory,
                        "label": profile.label,
                        "email": profile.user_name,
                        "installed": installed,
                        "installedOther": installed_other,
                        "installedDuplicate": installed_duplicate,
                        "installState": install_state,
                        "status": self.statuses.get(profile.directory),
                    }
                )
            return {
                "folder": self.folder,
                "extensions": [
                    {"id": e.id, "name": e.name, "version": e.version, "path": str(e.path)}
                    for e in extensions
                ],
                "profiles": rows,
                "job": dict(self.job),
                "update": {
                    "currentVersion": current.version if current else "",
                    "availableVersion": available.version if available else "",
                    "available": update_available,
                    "pendingReload": self.pending_reload,
                    "pendingCount": len(self.pending_reload_profiles),
                    "pendingProfiles": sorted(self.pending_reload_profiles),
                },
                "log": list(self.log_lines),
                "revision": self.revision,
                "activeOperation": self._current_operation(),
            }

    # ----------------------------------------------------------- install --
    def start(
        self,
        extension_ids: list[str],
        directories: list[str],
        *,
        skip_installed: bool,
        close_on_success: bool,
        speed: int = 1,
    ) -> dict[str, Any]:
        with self.lock:
            if self.job["running"]:
                raise InstallerError("กำลังติดตั้งอยู่ กรุณารอให้เสร็จก่อน")
            self.speed = max(1, min(5, int(speed) if str(speed).isdigit() else 1))
            extensions = [self.extensions[i] for i in extension_ids if i in self.extensions]
            if not extensions:
                raise InstallerError("ยังไม่ได้เลือก Extension ที่จะติดตั้ง")
            profiles = {p.directory: p for p in list_profiles(self.user_data_dir)}
            chosen = [profiles[d] for d in directories if d in profiles]
            if not chosen:
                raise InstallerError("ยังไม่ได้เลือกโปรไฟล์")
            chrome = find_chrome_executable()

            jobs: list[tuple[ChromeProfile, list[Extension]]] = []
            skipped: list[ChromeProfile] = []
            needs_migration = False
            for profile in chosen:
                todo = extensions
                if skip_installed:
                    todo = [
                        e for e in extensions
                        if installation_state(
                            self.user_data_dir, profile.directory, e
                        ) != "managed"
                    ]
                if todo:
                    jobs.append((profile, todo))
                    needs_migration = needs_migration or any(
                        installation_state(self.user_data_dir, profile.directory, extension)
                        in {"other", "duplicate"}
                        for extension in todo
                    )
                else:
                    skipped.append(profile)
            if not jobs:
                for profile in skipped:
                    self.statuses[profile.directory] = {
                        "text": "ข้าม (ติดตั้งถาวรแล้ว)",
                        "kind": "ok",
                    }
                self._touch()
                self.log("ทุกโปรไฟล์ที่เลือกติดตั้งจาก path ถาวรแล้ว ไม่มีอะไรต้องทำ")
                return {
                    "message": "ทุกโปรไฟล์ที่เลือกติดตั้งจาก path ถาวรแล้ว",
                    "total": 0,
                }

            operation = "migrating_extension" if needs_migration else "installing_extension"
            self._begin_operation(operation)
            for profile, _todo in jobs:
                self.statuses[profile.directory] = {"text": "รอคิว", "kind": "busy"}
            for profile in skipped:
                self.statuses[profile.directory] = {
                    "text": "ข้าม (ติดตั้งถาวรแล้ว)",
                    "kind": "ok",
                }
            self.stop_event.clear()
            self.job = {
                "action": "install",
                "running": True,
                "total": len(jobs),
                "completed": 0,
                "success": 0,
                "failed": 0,
                "stopping": False,
            }
            self._touch()

        loads = sum(len(todo) for _, todo in jobs)
        self.log(
            f"เริ่มติดตั้ง {loads} รายการ ใน {len(jobs)} โปรไฟล์ — "
            "ระหว่างนี้อย่าใช้เมาส์/คีย์บอร์ดกับ Chrome"
        )
        worker = threading.Thread(
            target=self._run,
            args=(chrome, jobs, close_on_success, operation),
            name="extension-install",
            daemon=True,
        )
        try:
            worker.start()
        except Exception:
            with self.lock:
                self.job = self._idle_job()
                self._touch()
            self._end_operation(operation)
            raise
        return {"message": f"เริ่มติดตั้ง {len(jobs)} โปรไฟล์", "total": len(jobs)}

    def update_and_reload(
        self,
        directories: list[str],
        *,
        close_on_success: bool,
        speed: int = 1,
    ) -> dict[str, Any]:
        """Copy the bundled update and reload it in installed Chrome profiles."""
        operation = "updating_extension"
        self._begin_operation(operation)
        handed_to_worker = False
        try:
            with self.lock:
                if self.job["running"]:
                    raise InstallerError("มีงานติดตั้งหรืออัปเดตกำลังทำงานอยู่")
                if self.bundled_folder is None:
                    raise InstallerError("ไม่พบ Extension เวอร์ชันที่มากับโปรแกรม")
                bundled = find_extensions(self.bundled_folder)
                current = find_extensions(self.managed_folder)
                if len(bundled) != 1 or len(current) != 1:
                    raise InstallerError("ระบบอัปเดตรองรับ Extension ครั้งละ 1 ตัว")
                if bundled[0].name != current[0].name:
                    raise InstallerError("Extension ต้นทางไม่ตรงกับ Extension ที่ติดตั้งอยู่")

                profiles = list_profiles(self.user_data_dir)
                duplicate_profiles = [
                    profile.directory
                    for profile in profiles
                    if installation_state(
                        self.user_data_dir, profile.directory, current[0]
                    ) == "duplicate"
                ]
                if duplicate_profiles:
                    raise InstallerError(
                        f"พบ Extension ซ้ำ {len(duplicate_profiles)} โปรไฟล์ • "
                        "กรุณากดติดตั้ง/ย้ายเพื่อล้างตัวเก่าก่อนอัปเดต"
                    )

                update_available = (
                    _version_key(bundled[0].version) > _version_key(current[0].version)
                )
                if update_available:
                    copy_extension_folder(self.bundled_folder, self.managed_folder)
                    current = find_extensions(self.managed_folder)
                    _write_managed_markers(current)
                    self.extensions = {extension.id: extension for extension in current}
                    self._mark_managed_profiles_pending(current[0])
                    self.log(
                        f"อัปเดตไฟล์ Extension เป็น v{current[0].version} "
                        f"ที่ {self.managed_folder}"
                    )
                elif not self.pending_reload:
                    raise InstallerError("Extension เป็นเวอร์ชันล่าสุดแล้ว")

                extension = current[0]
                profile_by_directory = {profile.directory: profile for profile in profiles}
                # Drop profiles that no longer have the managed copy installed.
                self.pending_reload_profiles = {
                    directory
                    for directory in self.pending_reload_profiles
                    if directory in profile_by_directory
                    and is_installed(self.user_data_dir, directory, extension)
                }
                self.pending_reload_version = extension.version
                self._save_update_state()

                selected = set(directories)
                target_directories = self.pending_reload_profiles
                if selected:
                    target_directories = target_directories & selected
                installed_profiles = [
                    profile_by_directory[directory]
                    for directory in sorted(target_directories)
                    if directory in profile_by_directory
                ]
                if not installed_profiles:
                    self._touch()
                    remaining = len(self.pending_reload_profiles)
                    return {
                        "message": (
                            f"ไม่มีโปรไฟล์ที่เลือกซึ่งต้อง Reload • ยังเหลือ {remaining} โปรไฟล์"
                            if remaining
                            else f"อัปเดตเป็น v{extension.version} ครบแล้ว"
                        ),
                        "total": 0,
                        "remaining": remaining,
                    }

                self.speed = max(1, min(5, int(speed) if str(speed).isdigit() else 1))
                chrome = find_chrome_executable()
                for profile in installed_profiles:
                    self.statuses[profile.directory] = {"text": "รอ Reload", "kind": "busy"}
                self.stop_event.clear()
                self.job = {
                    "action": "update",
                    "running": True,
                    "total": len(installed_profiles),
                    "completed": 0,
                    "success": 0,
                    "failed": 0,
                    "stopping": False,
                }
                self._touch()

            self.log(
                f"เริ่ม Reload {extension.name} v{extension.version} ใน "
                f"{len(installed_profiles)} โปรไฟล์"
            )
            worker = threading.Thread(
                target=self._run_reload,
                args=(
                    chrome,
                    installed_profiles,
                    extension,
                    close_on_success,
                    operation,
                ),
                name="extension-update",
                daemon=True,
            )
            worker.start()
            handed_to_worker = True
            return {
                "message": f"เริ่มอัปเดตและ Reload {len(installed_profiles)} โปรไฟล์",
                "total": len(installed_profiles),
                "remaining": len(self.pending_reload_profiles),
            }
        finally:
            if not handed_to_worker:
                self._end_operation(operation)

    def stop(self) -> None:
        self.stop_event.set()
        with self.lock:
            if self.job["running"]:
                self.job["stopping"] = True
                self._touch()
        self.log("จะหยุดหลังจบโปรไฟล์ปัจจุบัน…")

    def _run(
        self,
        chrome: Path,
        jobs: list[tuple[ChromeProfile, list[Extension]]],
        close_on_success: bool,
        operation: str,
    ) -> None:
        ok_profiles = 0
        is_default_dir = self.user_data_dir == default_user_data_dir()
        try:
            import ext_automation  # imported here so COM is initialised on this thread

            ext_automation.init_com_for_thread()
            ext_automation.set_speed(getattr(self, "speed", 1))
            for index, (profile, extensions) in enumerate(jobs, start=1):
                if self.stop_event.is_set():
                    self.log("หยุดตามคำสั่ง")
                    break
                self._set_status(profile.directory, "กำลังติดตั้ง…", "busy")
                self.log(f"[{index}/{len(jobs)}] {profile.directory} — {profile.label}")
                try:
                    results = ext_automation.install_into_profile(
                        chrome=chrome,
                        user_data_dir=self.user_data_dir,
                        is_default_dir=is_default_dir,
                        profile=profile,
                        extensions=extensions,
                        close_on_success=close_on_success,
                        log=self.log,
                        stop=self.stop_event,
                    )
                    done = sum(v == "ok" for v in results.values())
                    failed = [e for e in extensions if e.id in results and results[e.id] != "ok"]
                    if done == len(extensions):
                        ok_profiles += 1
                        self._set_status(profile.directory, f"✔ ติดตั้งสำเร็จ {done}/{done}", "ok")
                    else:
                        detail = (
                            f" • {failed[0].name}: {results[failed[0].id]}" if failed else " • หยุดก่อนครบ"
                        )
                        self._set_status(
                            profile.directory, f"✘ สำเร็จ {done}/{len(extensions)}{detail}", "error"
                        )
                except Exception as exc:  # noqa: BLE001 - keep the queue going
                    self._set_status(profile.directory, f"✘ {exc}", "error")
                    self.log(f"  ✘ {exc}")
                with self.lock:
                    self.job["completed"] = index
                    self.job["success"] = ok_profiles
                    self._touch()
        except Exception as exc:  # noqa: BLE001 - e.g. pywinauto missing
            self.log(f"เกิดข้อผิดพลาด: {exc}")
        with self.lock:
            self.job["running"] = False
            self.job["stopping"] = False
            self._touch()
        self.log(f"เสร็จสิ้น: สำเร็จ {ok_profiles}/{len(jobs)} โปรไฟล์")
        if ok_profiles < len(jobs):
            self.log("โปรไฟล์ที่ไม่สำเร็จ หน้าต่าง Chrome จะเปิดค้างไว้ให้ดูข้อความ/ทำต่อเอง")
        self._end_operation(operation)

    def _run_reload(
        self,
        chrome: Path,
        profiles: list[ChromeProfile],
        extension: Extension,
        close_on_success: bool,
        operation: str,
    ) -> None:
        ok_profiles = 0
        is_default_dir = self.user_data_dir == default_user_data_dir()
        try:
            import ext_automation

            ext_automation.init_com_for_thread()
            ext_automation.set_speed(getattr(self, "speed", 1))
            for index, profile in enumerate(profiles, start=1):
                if self.stop_event.is_set():
                    self.log("หยุดอัปเดตตามคำสั่ง")
                    break
                self._set_status(profile.directory, "กำลัง Reload…", "busy")
                self.log(f"[{index}/{len(profiles)}] {profile.directory} — {profile.label}")
                try:
                    ext_automation.reload_in_profile(
                        chrome=chrome,
                        user_data_dir=self.user_data_dir,
                        is_default_dir=is_default_dir,
                        profile=profile,
                        extension=extension,
                        close_on_success=close_on_success,
                        log=self.log,
                    )
                    ok_profiles += 1
                    with self.lock:
                        self.pending_reload_profiles.discard(profile.directory)
                        self._save_update_state()
                    self._set_status(
                        profile.directory,
                        f"✔ อัปเดตเป็น v{extension.version}",
                        "ok",
                    )
                except Exception as exc:  # noqa: BLE001 - keep remaining profiles going
                    self._set_status(profile.directory, f"✘ Reload ไม่สำเร็จ: {exc}", "error")
                    self.log(f"  ✘ {exc}")
                with self.lock:
                    self.job["completed"] = index
                    self.job["success"] = ok_profiles
                    self.job["failed"] = index - ok_profiles
                    self._touch()
        except Exception as exc:  # noqa: BLE001
            self.log(f"เกิดข้อผิดพลาดระหว่างอัปเดต: {exc}")
        with self.lock:
            self.job["running"] = False
            self.job["stopping"] = False
            self._touch()
        self.log(f"อัปเดตเสร็จสิ้น: สำเร็จ {ok_profiles}/{len(profiles)} โปรไฟล์")
        if self.pending_reload:
            self.log(
                f"ยังเหลือ {len(self.pending_reload_profiles)} โปรไฟล์ที่ต้อง Reload "
                "Extension หรือ Restart Chrome"
            )
        self._end_operation(operation)
