"""Chrome Extension Auto Installer: choose a folder, tick profiles, install.

Run:  python installer_app.py [--user-data-dir "<Chrome User Data folder>"]
"""

from __future__ import annotations

import argparse
import ctypes
import json
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk
from typing import Any

from ext_core import (
    ChromeProfile,
    Extension,
    InstallerError,
    default_user_data_dir,
    find_chrome_executable,
    find_extensions,
    is_installed,
    list_profiles,
)

APP_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = APP_DIR / "settings.json"
CHECKED, UNCHECKED = "☑", "☐"


def load_settings() -> dict[str, Any]:
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data: dict[str, Any]) -> None:
    try:
        SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


class CheckTree(ttk.Treeview):
    """Treeview whose first column is a checkbox toggled by clicking the row."""

    def __init__(self, master: tk.Misc, columns: list[tuple[str, str, int]], **kw: Any) -> None:
        ids = [c[0] for c in columns]
        super().__init__(master, columns=["check", *ids], show="headings", **kw)
        self.heading("check", text="")
        self.column("check", width=34, minwidth=34, stretch=False, anchor="center")
        for column_id, title, width in columns:
            self.heading(column_id, text=title, anchor="w")
            self.column(column_id, width=width, anchor="w", stretch=True)
        self.bind("<Button-1>", self._on_click)
        self.bind("<space>", self._on_space)
        self.enabled = True

    def _on_click(self, event: tk.Event) -> str | None:
        if self.identify_region(event.x, event.y) == "heading":
            return None
        row = self.identify_row(event.y)
        if row and self.enabled:
            self.toggle(row)
        return "break"

    def _on_space(self, _event: tk.Event) -> str:
        if self.enabled:
            for row in self.selection():
                self.toggle(row)
        return "break"

    def toggle(self, row: str) -> None:
        self.set_checked(row, not self.is_checked(row))
        self.event_generate("<<CheckChanged>>")

    def is_checked(self, row: str) -> bool:
        return self.set(row, "check") == CHECKED

    def set_checked(self, row: str, checked: bool) -> None:
        self.set(row, "check", CHECKED if checked else UNCHECKED)

    def set_all(self, checked: bool) -> None:
        for row in self.get_children():
            self.set_checked(row, checked)
        self.event_generate("<<CheckChanged>>")

    def checked_rows(self) -> list[str]:
        return [row for row in self.get_children() if self.is_checked(row)]


class InstallerApp:
    def __init__(self, root: tk.Tk, user_data_dir: Path) -> None:
        self.root = root
        self.user_data_dir = user_data_dir
        self.is_default_dir = user_data_dir == default_user_data_dir()
        self.settings = load_settings()
        self.extensions: dict[str, Extension] = {}
        self.profiles: dict[str, ChromeProfile] = {}
        self.events: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None

        root.title("Chrome Extension Auto Installer")
        root.geometry("920x720")
        root.minsize(760, 560)
        self._build_ui()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.folder_var.set(self.settings.get("folder", ""))
        self.reload_profiles()
        if self.folder_var.get():
            self.scan_folder(quiet=True)
        root.after(100, self._drain_events)

    # ------------------------------------------------------------------ UI --
    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": (8, 0)}
        outer = ttk.Frame(self.root, padding=(0, 0, 0, 10))
        outer.pack(fill="both", expand=True)

        # 1. extension folder
        box1 = ttk.LabelFrame(outer, text=" 1. โฟลเดอร์ Extension (unpacked) ", padding=8)
        box1.pack(fill="x", **pad)
        row = ttk.Frame(box1)
        row.pack(fill="x")
        self.folder_var = tk.StringVar()
        entry = ttk.Entry(row, textvariable=self.folder_var)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _e: self.scan_folder())
        self.browse_button = ttk.Button(row, text="เลือกโฟลเดอร์…", command=self.browse_folder)
        self.browse_button.pack(side="left", padx=(6, 0))
        self.scan_button = ttk.Button(row, text="สแกน", command=self.scan_folder)
        self.scan_button.pack(side="left", padx=(6, 0))
        ttk.Label(
            box1,
            text="เลือกโฟลเดอร์ที่มี manifest.json หรือโฟลเดอร์แม่ที่เก็บ Extension หลายตัวไว้เป็นโฟลเดอร์ย่อย",
            foreground="#666",
        ).pack(anchor="w", pady=(4, 4))
        self.ext_tree = CheckTree(
            box1,
            [("name", "Extension", 220), ("version", "เวอร์ชัน", 70), ("path", "Path", 420)],
            height=4,
            selectmode="browse",
        )
        self.ext_tree.pack(fill="x")
        self.ext_tree.bind("<<CheckChanged>>", lambda _e: self.refresh_profile_status())

        # 2. profiles
        box2 = ttk.LabelFrame(outer, text=" 2. เลือก Chrome Profile ", padding=8)
        box2.pack(fill="both", expand=True, **pad)
        tools = ttk.Frame(box2)
        tools.pack(fill="x", pady=(0, 6))
        self.all_button = ttk.Button(tools, text="เลือกทั้งหมด", command=lambda: self.profile_tree.set_all(True))
        self.all_button.pack(side="left")
        self.none_button = ttk.Button(tools, text="ไม่เลือกเลย", command=lambda: self.profile_tree.set_all(False))
        self.none_button.pack(side="left", padx=(6, 0))
        self.missing_button = ttk.Button(tools, text="เลือกเฉพาะที่ยังไม่ติดตั้ง", command=self.select_missing)
        self.missing_button.pack(side="left", padx=(6, 0))
        self.reload_button = ttk.Button(tools, text="โหลดรายชื่อใหม่", command=self.reload_profiles)
        self.reload_button.pack(side="right")
        self.profile_count = ttk.Label(tools, foreground="#666")
        self.profile_count.pack(side="right", padx=8)

        tree_frame = ttk.Frame(box2)
        tree_frame.pack(fill="both", expand=True)
        self.profile_tree = CheckTree(
            tree_frame,
            [("directory", "โฟลเดอร์โปรไฟล์", 120), ("name", "ชื่อ", 220), ("status", "สถานะ", 360)],
            height=8,
        )
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.profile_tree.yview)
        self.profile_tree.configure(yscrollcommand=scroll.set)
        self.profile_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="left", fill="y")
        self.profile_tree.tag_configure("ok", foreground="#1b7f3b")
        self.profile_tree.tag_configure("error", foreground="#c62828")
        self.profile_tree.tag_configure("busy", foreground="#1565c0")
        self.profile_tree.bind("<<CheckChanged>>", lambda _e: self._update_counts())

        # 3. install
        box3 = ttk.LabelFrame(outer, text=" 3. ติดตั้ง ", padding=8)
        box3.pack(fill="x", **pad)
        options = ttk.Frame(box3)
        options.pack(fill="x")
        self.skip_var = tk.BooleanVar(value=self.settings.get("skip_installed", True))
        self.close_var = tk.BooleanVar(value=self.settings.get("close_on_success", True))
        ttk.Checkbutton(options, text="ข้าม Extension ที่ติดตั้งในโปรไฟล์นั้นแล้ว", variable=self.skip_var).pack(side="left")
        ttk.Checkbutton(options, text="ปิดหน้าต่าง Chrome เมื่อติดตั้งสำเร็จ", variable=self.close_var).pack(side="left", padx=(16, 0))

        actions = ttk.Frame(box3)
        actions.pack(fill="x", pady=(8, 0))
        self.install_button = ttk.Button(actions, text="▶  ติดตั้ง", style="Accent.TButton", command=self.start_install)
        self.install_button.pack(side="left", ipadx=12, ipady=3)
        self.stop_button = ttk.Button(actions, text="หยุด", command=self.stop_install, state="disabled")
        self.stop_button.pack(side="left", padx=(6, 0), ipady=3)
        self.progress = ttk.Progressbar(actions, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0))

        # log
        log_frame = ttk.Frame(outer)
        log_frame.pack(fill="both", expand=False, padx=10, pady=(8, 0))
        self.log_text = tk.Text(log_frame, height=9, wrap="word", state="disabled", relief="solid", borderwidth=1)
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="left", fill="y")

    def log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{time.strftime('%H:%M:%S')}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    # ------------------------------------------------------------- folder --
    def browse_folder(self) -> None:
        initial = self.folder_var.get() or str(APP_DIR)
        folder = filedialog.askdirectory(parent=self.root, initialdir=initial, title="เลือกโฟลเดอร์ Extension")
        if folder:
            self.folder_var.set(str(Path(folder)))
            self.scan_folder()

    def scan_folder(self, quiet: bool = False) -> None:
        text = self.folder_var.get().strip().strip('"')
        self.ext_tree.delete(*self.ext_tree.get_children())
        self.extensions.clear()
        if not text:
            return
        try:
            found = find_extensions(Path(text))
        except InstallerError as exc:
            if not quiet:
                messagebox.showerror("โฟลเดอร์ไม่ถูกต้อง", str(exc), parent=self.root)
            self.log(f"สแกนไม่สำเร็จ: {exc}")
            self.refresh_profile_status()
            return
        for extension in found:
            self.extensions[extension.id] = extension
            self.ext_tree.insert("", "end", iid=extension.id,
                                 values=(CHECKED, extension.name, extension.version, str(extension.path)))
        self.settings["folder"] = text
        save_settings(self.settings)
        self.log(f"พบ Extension {len(found)} ตัวใน {text}")
        self.refresh_profile_status()

    def selected_extensions(self) -> list[Extension]:
        return [self.extensions[row] for row in self.ext_tree.checked_rows()]

    # ----------------------------------------------------------- profiles --
    def reload_profiles(self) -> None:
        checked = set(self.settings.get("profiles", []))
        if self.profile_tree.get_children():
            checked = set(self.profile_tree.checked_rows())
        self.profile_tree.delete(*self.profile_tree.get_children())
        self.profiles.clear()
        try:
            profiles = list_profiles(self.user_data_dir)
        except InstallerError as exc:
            self.log(str(exc))
            profiles = []
        for profile in profiles:
            self.profiles[profile.directory] = profile
            name = profile.label + (f"  ({profile.user_name})" if profile.user_name and profile.user_name != profile.label else "")
            self.profile_tree.insert("", "end", iid=profile.directory,
                                     values=(CHECKED if profile.directory in checked else UNCHECKED,
                                             profile.directory, name, ""))
        self.refresh_profile_status()

    def refresh_profile_status(self) -> None:
        extensions = self.selected_extensions()
        for directory in self.profile_tree.get_children():
            if not extensions:
                self._set_status(directory, "", "")
                continue
            count = sum(is_installed(self.user_data_dir, directory, e) for e in extensions)
            if count == len(extensions):
                self._set_status(directory, "ติดตั้งแล้ว" if count == 1 else f"ติดตั้งครบ {count}/{count}", "ok")
            else:
                self._set_status(directory, "ยังไม่ติดตั้ง" if count == 0 else f"ติดตั้งแล้ว {count}/{len(extensions)}", "")
        self._update_counts()

    def select_missing(self) -> None:
        extensions = self.selected_extensions()
        for directory in self.profile_tree.get_children():
            missing = any(not is_installed(self.user_data_dir, directory, e) for e in extensions)
            self.profile_tree.set_checked(directory, missing)
        self._update_counts()

    def _set_status(self, directory: str, text: str, tag: str) -> None:
        if self.profile_tree.exists(directory):
            self.profile_tree.set(directory, "status", text)
            self.profile_tree.item(directory, tags=(tag,) if tag else ())

    def _update_counts(self) -> None:
        total = len(self.profile_tree.get_children())
        self.profile_count.configure(text=f"เลือก {len(self.profile_tree.checked_rows())}/{total} โปรไฟล์")

    # ------------------------------------------------------------ install --
    def start_install(self) -> None:
        extensions = self.selected_extensions()
        directories = self.profile_tree.checked_rows()
        if not extensions:
            messagebox.showwarning("ยังไม่ได้เลือก Extension", "กรุณาเลือกโฟลเดอร์และติ๊ก Extension ที่จะติดตั้ง", parent=self.root)
            return
        if not directories:
            messagebox.showwarning("ยังไม่ได้เลือกโปรไฟล์", "กรุณาติ๊กอย่างน้อย 1 โปรไฟล์", parent=self.root)
            return
        try:
            chrome = find_chrome_executable()
        except InstallerError as exc:
            messagebox.showerror("ไม่พบ Chrome", str(exc), parent=self.root)
            return

        self.settings.update(profiles=directories, skip_installed=self.skip_var.get(),
                             close_on_success=self.close_var.get())
        save_settings(self.settings)

        jobs: list[tuple[ChromeProfile, list[Extension]]] = []
        for directory in directories:
            todo = extensions
            if self.skip_var.get():
                todo = [e for e in extensions if not is_installed(self.user_data_dir, directory, e)]
            if todo:
                jobs.append((self.profiles[directory], todo))
                self._set_status(directory, "รอคิว", "busy")
            else:
                self._set_status(directory, "ข้าม (ติดตั้งแล้ว)", "ok")

        if not jobs:
            self.log("ทุกโปรไฟล์ที่เลือกติดตั้งครบแล้ว ไม่มีอะไรต้องทำ")
            return

        loads = sum(len(todo) for _, todo in jobs)
        self.log(f"เริ่มติดตั้ง {loads} รายการ ใน {len(jobs)} โปรไฟล์ — "
                 "ระหว่างนี้อย่าใช้เมาส์/คีย์บอร์ดกับ Chrome")
        self.stop_event.clear()
        self._set_busy(True)
        self.progress.configure(maximum=len(jobs), value=0)
        self.worker = threading.Thread(
            target=self._run_jobs, args=(chrome, jobs, self.close_var.get()), daemon=True
        )
        self.worker.start()

    def stop_install(self) -> None:
        self.stop_event.set()
        self.stop_button.configure(state="disabled")
        self.log("จะหยุดหลังจบโปรไฟล์ปัจจุบัน…")

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for widget in (self.install_button, self.browse_button, self.scan_button, self.reload_button,
                       self.all_button, self.none_button, self.missing_button):
            widget.configure(state=state)
        self.stop_button.configure(state="normal" if busy else "disabled")
        self.ext_tree.enabled = self.profile_tree.enabled = not busy

    # Runs on the worker thread: only talk to Tk through self.events.
    def _run_jobs(self, chrome: Path, jobs: list[tuple[ChromeProfile, list[Extension]]], close_on_success: bool) -> None:
        emit = self.events.put
        ok_profiles = 0
        try:
            import ext_automation  # imported here so COM is set up on this thread

            ext_automation.init_com_for_thread()
            for index, (profile, extensions) in enumerate(jobs, start=1):
                if self.stop_event.is_set():
                    emit(("log", "หยุดตามคำสั่ง"))
                    break
                emit(("status", profile.directory, "กำลังติดตั้ง…", "busy"))
                emit(("log", f"[{index}/{len(jobs)}] {profile.directory} — {profile.label}"))
                try:
                    results = ext_automation.install_into_profile(
                        chrome=chrome,
                        user_data_dir=self.user_data_dir,
                        is_default_dir=self.is_default_dir,
                        profile=profile,
                        extensions=extensions,
                        close_on_success=close_on_success,
                        log=lambda m: emit(("log", m)),
                        stop=self.stop_event,
                    )
                    done = sum(v == "ok" for v in results.values())
                    failed = [e for e in extensions if e.id in results and results[e.id] != "ok"]
                    if done == len(extensions):
                        ok_profiles += 1
                        emit(("status", profile.directory, f"✔ ติดตั้งสำเร็จ {done}/{done}", "ok"))
                    else:
                        detail = f" • {failed[0].name}: {results[failed[0].id]}" if failed else " • หยุดก่อนครบ"
                        emit(("status", profile.directory, f"✘ สำเร็จ {done}/{len(extensions)}{detail}", "error"))
                except Exception as exc:  # noqa: BLE001 - keep the queue going
                    emit(("status", profile.directory, f"✘ {exc}", "error"))
                    emit(("log", f"  ✘ {exc}"))
                emit(("progress", index))
        except Exception as exc:  # noqa: BLE001 - e.g. pywinauto missing
            emit(("log", f"เกิดข้อผิดพลาด: {exc}"))
        emit(("done", ok_profiles, len(jobs)))

    def _drain_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "log":
                    self.log(event[1])
                elif kind == "status":
                    self._set_status(event[1], event[2], event[3])
                elif kind == "progress":
                    self.progress.configure(value=event[1])
                elif kind == "done":
                    self._set_busy(False)
                    self.log(f"เสร็จสิ้น: สำเร็จ {event[1]}/{event[2]} โปรไฟล์")
                    if event[1] < event[2]:
                        self.log("โปรไฟล์ที่ไม่สำเร็จ หน้าต่าง Chrome จะเปิดค้างไว้ให้ดูข้อความ/ทำต่อเอง")
        except queue.Empty:
            pass
        self.root.after(100, self._drain_events)

    def _on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("กำลังติดตั้ง", "ยังติดตั้งไม่เสร็จ ต้องการปิดโปรแกรมหรือไม่?", parent=self.root):
                return
            self.stop_event.set()
        self.settings["profiles"] = self.profile_tree.checked_rows()
        save_settings(self.settings)
        self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="ติดตั้ง Chrome Extension (unpacked) ลงหลายโปรไฟล์อัตโนมัติ")
    parser.add_argument("--user-data-dir", type=Path, help="โฟลเดอร์ Chrome User Data (ค่าเริ่มต้น: ของ Chrome ที่ติดตั้งในเครื่อง)")
    args = parser.parse_args()

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass

    root = tk.Tk()
    families = set(tkfont.families(root))
    family = next((f for f in ("Leelawadee UI", "Segoe UI", "Tahoma") if f in families), None)
    if family:
        for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
            tkfont.nametofont(name).configure(family=family, size=10)
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")
    style.configure("Treeview", rowheight=26)
    style.configure("Accent.TButton", font=(family or "TkDefaultFont", 10, "bold"))

    user_data_dir = args.user_data_dir.resolve() if args.user_data_dir else default_user_data_dir()
    InstallerApp(root, user_data_dir)
    root.mainloop()


if __name__ == "__main__":
    main()
