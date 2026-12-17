"""Tkinter desktop UI for loading and opening local Chrome profiles."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import urlencode

from chrome_profiles import (
    ChromeProfile,
    ChromeProfileError,
    list_chrome_profiles,
    local_state_path,
    open_chrome_profile,
)
from profile_sync import ProfileSyncServer, ShopeeProfileData
from profile_store import ProfileStore
from shopee_session import CookieCheckResult, check_cookie_online
from windows_chrome_navigation import (
    chrome_window_handles,
    navigate_chrome_window,
    newest_chrome_window,
    set_clipboard_text,
)

SHOPEE_HOME_URL = "https://shopee.co.th/"
CHROME_EXTENSIONS_URL = "chrome://extensions"
EXTENSION_DIRECTORY = Path(__file__).resolve().parent / "shopee-cookie-copier"
PROFILE_LOG_PATH = Path(__file__).resolve().parent / "data" / "shopee_profile_log.json"


class ChromeProfileApp(tk.Tk):
    BG = "#f4f6fb"
    CARD = "#ffffff"
    TEXT = "#18212f"
    MUTED = "#667085"
    ACCENT = "#2563eb"
    ACCENT_ACTIVE = "#1d4ed8"
    BORDER = "#dfe3ea"

    def __init__(self) -> None:
        super().__init__()
        self.title("Bluelink Profile Manager 1.0.0")
        self.geometry("780x620")
        self.minsize(620, 430)
        self.configure(bg=self.BG)

        self.status_text = tk.StringVar(value="กำลังโหลดข้อมูล...")
        self.path_text = tk.StringVar(value=str(local_state_path()))
        self.profile_store = ProfileStore(PROFILE_LOG_PATH)
        self.profile_data = self.profile_store.load()
        self.cookie_buttons: dict[str, ttk.Button] = {}
        self.check_buttons: dict[str, ttk.Button] = {}
        self.channel_labels: dict[str, tk.Label] = {}
        self.sync_labels: dict[str, tk.Label] = {}
        self.cookie_status_labels: dict[str, tk.Label] = {}
        self.selection_vars: dict[str, tk.BooleanVar] = {}
        self.selected_directories: set[str] = set()
        self.install_button_text = tk.StringVar(
            value="เปิด chrome://extensions (เลือก 0)"
        )
        self.sync_queue: queue.SimpleQueue[tuple[str, ShopeeProfileData]] = queue.SimpleQueue()
        self.cookie_check_queue: queue.SimpleQueue[
            tuple[str, CookieCheckResult]
        ] = queue.SimpleQueue()
        self.sync_server = ProfileSyncServer(self._queue_profile_data)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build_styles()
        self._build_layout()
        self.after(100, self._drain_sync_queue)
        self.after(50, self.load_profiles)

    def _build_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Accent.TButton",
            font=("Segoe UI", 10, "bold"),
            foreground="white",
            background=self.ACCENT,
            padding=(16, 9),
            borderwidth=0,
        )
        style.map(
            "Accent.TButton",
            background=[("active", self.ACCENT_ACTIVE), ("pressed", self.ACCENT_ACTIVE)],
        )
        style.configure(
            "Open.TButton",
            font=("Segoe UI", 10),
            foreground=self.ACCENT,
            background="#eff6ff",
            padding=(14, 8),
            borderwidth=1,
        )
        style.map("Open.TButton", background=[("active", "#dbeafe")])
        style.configure(
            "Cookie.TButton",
            font=("Segoe UI", 9),
            foreground=self.ACCENT,
            background="#eff6ff",
            padding=(12, 8),
            borderwidth=1,
        )
        style.map(
            "Cookie.TButton",
            foreground=[("disabled", "#98a2b3")],
            background=[("disabled", "#f2f4f7"), ("active", "#dbeafe")],
        )

    def _build_layout(self) -> None:
        header = tk.Frame(self, bg=self.BG)
        header.pack(fill="x", padx=28, pady=(24, 14))

        title_block = tk.Frame(header, bg=self.BG)
        title_block.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_block,
            text="Chrome Profiles",
            font=("Segoe UI", 22, "bold"),
            fg=self.TEXT,
            bg=self.BG,
        ).pack(anchor="w")
        tk.Label(
            title_block,
            text="โหลดรายชื่อจาก Local State และเปิดโปรไฟล์ที่ต้องการ",
            font=("Segoe UI", 10),
            fg=self.MUTED,
            bg=self.BG,
        ).pack(anchor="w", pady=(3, 0))

        ttk.Button(
            header,
            text="↻  โหลดใหม่",
            style="Accent.TButton",
            command=self.load_profiles,
        ).pack(side="right", padx=(16, 0))
        ttk.Button(
            header,
            textvariable=self.install_button_text,
            style="Open.TButton",
            command=self.prepare_extension_install,
        ).pack(side="right", padx=(16, 0))

        path_box = tk.Frame(
            self,
            bg="#eef2f7",
            highlightbackground=self.BORDER,
            highlightthickness=1,
        )
        path_box.pack(fill="x", padx=28, pady=(0, 14))
        tk.Label(
            path_box,
            text="Local State",
            font=("Segoe UI", 9, "bold"),
            fg=self.MUTED,
            bg="#eef2f7",
        ).pack(anchor="w", padx=14, pady=(9, 1))
        tk.Label(
            path_box,
            textvariable=self.path_text,
            font=("Consolas", 9),
            fg=self.TEXT,
            bg="#eef2f7",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 9))

        list_container = tk.Frame(self, bg=self.BG)
        list_container.pack(fill="both", expand=True, padx=28)

        self.canvas = tk.Canvas(
            list_container, bg=self.BG, highlightthickness=0, borderwidth=0
        )
        scrollbar = ttk.Scrollbar(
            list_container, orient="vertical", command=self.canvas.yview
        )
        self.profile_list = tk.Frame(self.canvas, bg=self.BG)
        self.profile_window = self.canvas.create_window(
            (0, 0), window=self.profile_list, anchor="nw"
        )
        self.canvas.configure(yscrollcommand=scrollbar.set)

        self.profile_list.bind(
            "<Configure>",
            lambda _event: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda event: self.canvas.itemconfigure(self.profile_window, width=event.width),
        )
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        footer = tk.Frame(self, bg=self.BG)
        footer.pack(fill="x", padx=28, pady=(10, 18))
        tk.Label(
            footer,
            textvariable=self.status_text,
            font=("Segoe UI", 9),
            fg=self.MUTED,
            bg=self.BG,
        ).pack(anchor="w")

    def _on_mousewheel(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def load_profiles(self) -> None:
        """Re-read Local State and replace all profile cards with current data."""
        for child in self.profile_list.winfo_children():
            child.destroy()
        self.cookie_buttons.clear()
        self.check_buttons.clear()
        self.channel_labels.clear()
        self.sync_labels.clear()
        self.cookie_status_labels.clear()
        self.selection_vars.clear()

        self.path_text.set(str(local_state_path()))
        self.status_text.set("กำลังอ่าน Local State...")
        self.update_idletasks()

        try:
            profiles = list_chrome_profiles()
        except ChromeProfileError as exc:
            self._show_empty(str(exc), error=True)
            self.status_text.set("โหลดข้อมูลไม่สำเร็จ")
            return

        available_directories = {profile.directory for profile in profiles}
        self.selected_directories.intersection_update(available_directories)
        self.install_button_text.set(
            f"เปิด chrome://extensions (เลือก {len(self.selected_directories)})"
        )

        if not profiles:
            self._show_empty("ไม่พบโปรไฟล์ใน Local State")
        else:
            for index, profile in enumerate(profiles, start=1):
                self._add_profile_card(index, profile)

        loaded_at = datetime.now().strftime("%H:%M:%S")
        self.status_text.set(f"พบ {len(profiles)} โปรไฟล์ • โหลดล่าสุด {loaded_at}")
        self.canvas.yview_moveto(0)

    def _add_profile_card(self, index: int, profile: ChromeProfile) -> None:
        card = tk.Frame(
            self.profile_list,
            bg=self.CARD,
            highlightbackground=self.BORDER,
            highlightthickness=1,
        )
        card.pack(fill="x", pady=(0, 10), padx=(0, 4))

        selected = tk.BooleanVar(value=profile.directory in self.selected_directories)
        selector = ttk.Checkbutton(
            card,
            variable=selected,
            command=lambda item=profile, state=selected: self._toggle_profile_selection(
                item, state
            ),
        )
        selector.pack(side="left", padx=(12, 0), pady=14)
        self.selection_vars[profile.directory] = selected

        badge = tk.Label(
            card,
            text=str(index),
            font=("Segoe UI", 11, "bold"),
            fg=self.ACCENT,
            bg="#eff6ff",
            width=3,
            height=2,
        )
        badge.pack(side="left", padx=(8, 12), pady=14)

        details = tk.Frame(card, bg=self.CARD)
        details.pack(side="left", fill="both", expand=True, pady=13)
        tk.Label(
            details,
            text=profile.display_name,
            font=("Segoe UI", 12, "bold"),
            fg=self.TEXT,
            bg=self.CARD,
        ).pack(anchor="w")

        secondary = f"โฟลเดอร์โปรไฟล์: {profile.directory}"
        if profile.user_name:
            secondary += f"  •  {profile.user_name}"
        tk.Label(
            details,
            text=secondary,
            font=("Segoe UI", 9),
            fg=self.MUTED,
            bg=self.CARD,
        ).pack(anchor="w", pady=(3, 0))

        saved_data = self.profile_data.get(profile.directory)
        channel_text = (
            f"ช่อง Shopee: {saved_data.user_name}"
            if saved_data and saved_data.user_name
            else "ช่อง Shopee: ยังไม่ได้เชื่อมต่อ"
        )
        channel_label = tk.Label(
            details,
            text=channel_text,
            font=("Segoe UI", 9, "bold"),
            fg="#067647" if saved_data else self.MUTED,
            bg=self.CARD,
        )
        channel_label.pack(anchor="w", pady=(3, 0))
        self.channel_labels[profile.directory] = channel_label

        sync_text = (
            f"รับข้อมูลล่าสุด: {datetime.fromtimestamp(saved_data.received_at).strftime('%H:%M:%S')}"
            if saved_data and saved_data.received_at
            else "รับข้อมูลล่าสุด: —"
        )
        sync_label = tk.Label(
            details,
            text=sync_text,
            font=("Segoe UI", 8),
            fg=self.MUTED,
            bg=self.CARD,
        )
        sync_label.pack(anchor="w", pady=(2, 0))
        self.sync_labels[profile.directory] = sync_label

        cookie_status_text, cookie_status_color = self._cookie_status_display(saved_data)
        cookie_status_label = tk.Label(
            details,
            text=cookie_status_text,
            font=("Segoe UI", 8, "bold"),
            fg=cookie_status_color,
            bg=self.CARD,
        )
        cookie_status_label.pack(anchor="w", pady=(2, 0))
        self.cookie_status_labels[profile.directory] = cookie_status_label

        actions = tk.Frame(card, bg=self.CARD)
        actions.pack(side="right", padx=16, pady=16)
        cookie_button = ttk.Button(
            actions,
            text="Copy Shopee Cookies",
            style="Cookie.TButton",
            state="normal" if saved_data else "disabled",
            command=lambda directory=profile.directory: self.copy_profile_cookies(directory),
        )
        cookie_button.grid(row=0, column=0, padx=(0, 8), pady=(0, 7))
        self.cookie_buttons[profile.directory] = cookie_button
        check_button = ttk.Button(
            actions,
            text="เช็ค Cookie",
            style="Cookie.TButton",
            state="normal" if saved_data else "disabled",
            command=lambda directory=profile.directory: self.check_profile_cookie(directory),
        )
        check_button.grid(row=0, column=1, pady=(0, 7))
        self.check_buttons[profile.directory] = check_button
        ttk.Button(
            actions,
            text="เปิดหน้า Extension",
            style="Open.TButton",
            command=lambda selected=profile: self.open_profile_extensions(selected),
        ).grid(row=1, column=0, padx=(0, 8))
        ttk.Button(
            actions,
            text="เปิด Chrome",
            style="Open.TButton",
            command=lambda selected=profile: self.open_profile(selected),
        ).grid(row=1, column=1)

    def open_profile_extensions(self, profile: ChromeProfile) -> None:
        """Open chrome://extensions for one card's Chrome profile."""
        self._launch_extension_profile([profile], 0)

    def _cookie_status_display(
        self, data: ShopeeProfileData | None
    ) -> tuple[str, str]:
        if data is None:
            return "สถานะ Cookie: ยังไม่มีข้อมูล", self.MUTED
        checked = (
            datetime.fromtimestamp(data.last_checked_at).strftime("%H:%M:%S")
            if data.last_checked_at
            else "—"
        )
        if data.is_online is True:
            return f"สถานะ Cookie: ออนไลน์ • {checked}", "#067647"
        if data.is_online is False:
            return f"สถานะ Cookie: หมดอายุ • {checked}", "#b42318"
        if data.check_message:
            return f"สถานะ Cookie: {data.check_message} • {checked}", "#b54708"
        return "สถานะ Cookie: ยังไม่ได้ตรวจ", self.MUTED

    def check_profile_cookie(self, profile_directory: str) -> None:
        data = self.profile_data.get(profile_directory)
        if data is None:
            self.status_text.set(f"ยังไม่มี Cookie ของ {profile_directory}")
            return
        button = self.check_buttons.get(profile_directory)
        if button is not None:
            button.configure(state="disabled")
        label = self.cookie_status_labels.get(profile_directory)
        if label is not None:
            label.configure(text="สถานะ Cookie: กำลังตรวจ...", fg=self.MUTED)
        self.status_text.set(f"กำลังตรวจ Cookie ของ {profile_directory}...")
        threading.Thread(
            target=self._check_cookie_worker,
            args=(profile_directory, data.cookies),
            name=f"cookie-check-{profile_directory}",
            daemon=True,
        ).start()

    def _check_cookie_worker(self, profile_directory: str, cookies: str) -> None:
        result = check_cookie_online(cookies)
        self.cookie_check_queue.put((profile_directory, result))

    def _show_empty(self, message: str, *, error: bool = False) -> None:
        tk.Label(
            self.profile_list,
            text=message,
            font=("Segoe UI", 11),
            fg="#b42318" if error else self.MUTED,
            bg=self.BG,
            pady=40,
        ).pack(fill="x")

    def _toggle_profile_selection(
        self, profile: ChromeProfile, selected: tk.BooleanVar
    ) -> None:
        if selected.get():
            self.selected_directories.add(profile.directory)
        else:
            self.selected_directories.discard(profile.directory)
        self.install_button_text.set(
            f"เปิด chrome://extensions (เลือก {len(self.selected_directories)})"
        )

    def prepare_extension_install(self) -> None:
        if not self.selected_directories:
            messagebox.showinfo(
                "ยังไม่ได้เลือกโปรไฟล์",
                "ติ๊กช่องด้านซ้ายของ card อย่างน้อย 1 โปรไฟล์ก่อน",
                parent=self,
            )
            return

        manifest_path = EXTENSION_DIRECTORY / "manifest.json"
        if not manifest_path.is_file():
            messagebox.showerror(
                "ไม่พบ Extension",
                f"ไม่พบไฟล์ {manifest_path}",
                parent=self,
            )
            return

        try:
            profiles = list_chrome_profiles()
            selected_profiles = [
                profile
                for profile in profiles
                if profile.directory in self.selected_directories
            ]
            if not selected_profiles:
                raise ChromeProfileError("ไม่พบโปรไฟล์ที่เลือกใน Local State")

            self._launch_extension_profile(selected_profiles, 0)
        except (ChromeProfileError, OSError) as exc:
            messagebox.showerror("เปิดหน้าจัดการไม่สำเร็จ", str(exc), parent=self)
            self.status_text.set("เปิด chrome://extensions ไม่สำเร็จ")

    def _launch_extension_profile(
        self, profiles: list[ChromeProfile], index: int
    ) -> None:
        if index >= len(profiles):
            set_clipboard_text(str(EXTENSION_DIRECTORY))
            self.status_text.set(
                f"เปิด chrome://extensions ครบ {len(profiles)} โปรไฟล์แล้ว"
            )
            return

        profile = profiles[index]
        try:
            before = set(chrome_window_handles())
            open_chrome_profile(profile.directory, (), new_window=True)
            self.status_text.set(
                f"เปิด Chrome ใน {profile.display_name} • รอ 2 วินาที"
            )
            self.after(
                2_000,
                lambda: self._navigate_extension_profile(
                    profiles, index, before
                ),
            )
        except (ChromeProfileError, OSError) as exc:
            messagebox.showerror(
                "เปิด Chrome ไม่สำเร็จ",
                f"{profile.display_name}: {exc}",
                parent=self,
            )

    def _navigate_extension_profile(
        self,
        profiles: list[ChromeProfile],
        index: int,
        previous_handles: set[int],
    ) -> None:
        profile = profiles[index]
        try:
            hwnd = newest_chrome_window(previous_handles)
            if hwnd is None:
                raise ChromeProfileError("ไม่พบหน้าต่าง Chrome ที่เพิ่งเปิด")
            navigate_chrome_window(hwnd, CHROME_EXTENSIONS_URL)
            self.status_text.set(
                f"เปิด chrome://extensions ใน {profile.display_name} แล้ว"
            )
            self.after(
                700,
                lambda: self._launch_extension_profile(profiles, index + 1),
            )
        except (ChromeProfileError, OSError) as exc:
            messagebox.showerror(
                "เปิด chrome://extensions ไม่สำเร็จ",
                f"{profile.display_name}: {exc}",
                parent=self,
            )

    def open_profile(self, profile: ChromeProfile) -> None:
        try:
            token = self.sync_server.register_profile(profile.directory)
            sync_fragment = urlencode(
                {"cpm_port": self.sync_server.port, "cpm_token": token}
            )
            shopee_url = f"{SHOPEE_HOME_URL}#{sync_fragment}"
            open_chrome_profile(profile.directory, (shopee_url,), new_window=True)
            self.status_text.set(
                f"เปิด Shopee แล้ว • รอหน้าโหลดก่อนเข้า Creator ใน {profile.display_name}"
            )
        except ChromeProfileError as exc:
            messagebox.showerror("เปิด Chrome ไม่สำเร็จ", str(exc), parent=self)
            self.status_text.set("เปิด Chrome ไม่สำเร็จ")

    def _queue_profile_data(
        self, profile_directory: str, data: ShopeeProfileData
    ) -> None:
        self.sync_queue.put((profile_directory, data))

    def _drain_sync_queue(self) -> None:
        while True:
            try:
                profile_directory, data = self.sync_queue.get_nowait()
            except queue.Empty:
                break
            self._apply_profile_data(profile_directory, data)
        while True:
            try:
                profile_directory, result = self.cookie_check_queue.get_nowait()
            except queue.Empty:
                break
            self._apply_cookie_check(profile_directory, result)
        self.after(100, self._drain_sync_queue)

    def _apply_profile_data(
        self, profile_directory: str, data: ShopeeProfileData
    ) -> None:
        data = replace(
            data,
            last_checked_at=data.received_at,
            is_online=True,
            check_message="ออนไลน์",
        )
        self.profile_data[profile_directory] = data
        self._save_profile_data(log_profile=profile_directory)
        button = self.cookie_buttons.get(profile_directory)
        if button is not None:
            button.configure(state="normal")
        check_button = self.check_buttons.get(profile_directory)
        if check_button is not None:
            check_button.configure(state="normal")

        label = self.channel_labels.get(profile_directory)
        if label is not None:
            channel_name = data.user_name or "ไม่พบชื่อช่องจาก API"
            label.configure(text=f"ช่อง Shopee: {channel_name}", fg="#067647")

        sync_label = self.sync_labels.get(profile_directory)
        received_time = datetime.fromtimestamp(data.received_at).strftime("%H:%M:%S")
        if sync_label is not None:
            sync_label.configure(text=f"รับข้อมูลล่าสุด: {received_time}")

        self._refresh_cookie_status(profile_directory)

        account = f" • ช่อง {data.user_name}" if data.user_name else ""
        self.status_text.set(
            f"รับ Cookies ของ {profile_directory} แล้ว{account} • {received_time}"
        )

    def _apply_cookie_check(
        self, profile_directory: str, result: CookieCheckResult
    ) -> None:
        data = self.profile_data.get(profile_directory)
        if data is None:
            return
        checked_at = datetime.now().timestamp()
        updated = replace(
            data,
            user_name=result.user_name or data.user_name,
            user_id=result.user_id or data.user_id,
            last_checked_at=checked_at,
            is_online=result.is_online,
            check_message=result.message,
        )
        self.profile_data[profile_directory] = updated
        self._save_profile_data()
        self._refresh_cookie_status(profile_directory)
        button = self.check_buttons.get(profile_directory)
        if button is not None:
            button.configure(state="normal")
        channel_label = self.channel_labels.get(profile_directory)
        if channel_label is not None and updated.user_name:
            channel_label.configure(
                text=f"ช่อง Shopee: {updated.user_name}", fg="#067647"
            )
        self.status_text.set(
            f"ตรวจ Cookie ของ {profile_directory}: {result.message}"
        )

    def _refresh_cookie_status(self, profile_directory: str) -> None:
        label = self.cookie_status_labels.get(profile_directory)
        if label is None:
            return
        text, color = self._cookie_status_display(
            self.profile_data.get(profile_directory)
        )
        label.configure(text=text, fg=color)

    def _save_profile_data(self, *, log_profile: str | None = None) -> None:
        try:
            self.profile_store.save(self.profile_data, log_profile=log_profile)
        except OSError as exc:
            self.status_text.set(f"บันทึก log ไม่สำเร็จ: {exc}")

    def copy_profile_cookies(self, profile_directory: str) -> None:
        data = self.profile_data.get(profile_directory)
        if data is None:
            self.status_text.set(f"ยังไม่มี Cookies ของ {profile_directory}")
            return

        self.clipboard_clear()
        self.clipboard_append(data.cookies)
        self.update()
        account = f" ({data.user_name})" if data.user_name else ""
        self.status_text.set(f"คัดลอก Cookies ของ {profile_directory}{account} แล้ว")

    def _on_close(self) -> None:
        self.sync_server.close()
        self.destroy()


def main() -> None:
    app = ChromeProfileApp()
    app.mainloop()


if __name__ == "__main__":
    main()
