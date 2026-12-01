"""Desktop UI automation backends (real Pywinauto Windows UIA + Dry-Run simulator)."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .selectors import ControlSelector

logger = logging.getLogger(__name__)


class UiAutomationBackend(ABC):
    """Abstraction over Windows UI Automation so bot flows are unit-testable off-screen."""

    @abstractmethod
    def connect_or_launch(self, exe_path: str, title_re: str, timeout: int) -> None:
        """Attach to an already-running Progen window or launch the executable."""

    @abstractmethod
    def window_exists(self, title_re: str, timeout: float = 1.5) -> bool:
        """Check whether a window matching `title_re` is currently open."""

    @abstractmethod
    def focus_window(self, title_re: str, timeout: int = 10) -> None:
        """Bring matching window into focus."""

    @abstractmethod
    def control_exists(self, title_re: str, selector: ControlSelector, timeout: float = 1.5) -> bool:
        """Return True if control is visible/present."""

    @abstractmethod
    def set_text(
        self,
        title_re: str,
        selector: ControlSelector,
        value: str,
        timeout: int = 10,
        commit_key: str = "",
    ) -> None:
        """Set text into an Edit/input control and optionally send a commit key (e.g. '{TAB}')."""

    @abstractmethod
    def get_text(self, title_re: str, selector: ControlSelector, timeout: int = 10) -> str:
        """Read text from a control."""

    @abstractmethod
    def click(self, title_re: str, selector: ControlSelector, timeout: int = 10) -> None:
        """Click a button/menu item/control."""

    @abstractmethod
    def select_dropdown(self, title_re: str, selector: ControlSelector, option_text: str, timeout: int = 10) -> None:
        """Select an item in a ComboBox/dropdown."""

    @abstractmethod
    def send_keys(self, title_re: str, keys: str, timeout: int = 10) -> None:
        """Send keyboard input to the focused window."""

    @abstractmethod
    def handle_open_file_dialog(self, dialog_title_re: str, file_path: Path, timeout: int = 15) -> None:
        """Populate and confirm the standard Windows File Open dialog for PDF upload."""

    @abstractmethod
    def dismiss_optional_popups(self, button_titles: list[str], timeout: float = 1.5) -> list[str]:
        """Dismiss known confirmation/warning popups and return their text."""

    @abstractmethod
    def check_blocking_dialog(
        self,
        dialog_titles: list[str],
        button_titles: list[str],
        timeout: float = 0.8,
    ) -> str | None:
        """If a blocking validation/error dialog is open, capture its message, dismiss it, and return the text."""

    @abstractmethod
    def capture_screenshot(self, output_path: Path, title_re: str | None = None) -> Path:
        """Save a PNG screenshot for error diagnostics."""


class PywinautoBackend(UiAutomationBackend):
    """Real Windows desktop automation via pywinauto (`uia` or `win32`)."""

    def __init__(self, backend: str = "uia") -> None:
        self.backend = backend
        self._app: Any = None

    def _ensure_pywinauto(self):
        try:
            from pywinauto import Application, Desktop, keyboard
            return Application, Desktop, keyboard
        except ImportError as exc:
            raise RuntimeError(
                "pywinauto is not installed. Run `pip install -r requirements.txt` on Windows."
            ) from exc

    def _window(self, title_re: str, timeout: float = 10):
        _, Desktop, _ = self._ensure_pywinauto()
        if self._app is not None:
            try:
                win = self._app.window(title_re=title_re)
                win.wait("exists ready", timeout=timeout)
                return win
            except Exception:
                pass
        win = Desktop(backend=self.backend).window(title_re=title_re)
        win.wait("exists ready", timeout=timeout)
        return win

    def _control(self, title_re: str, selector: ControlSelector, timeout: float = 10):
        win = self._window(title_re, timeout=timeout)
        if not selector.has_region_filter():
            ctrl = win.child_window(**selector.to_pywinauto_kwargs())
            ctrl.wait("exists visible enabled", timeout=timeout)
            return ctrl

        wrapper = win.wrapper_object()
        kwargs = selector.to_pywinauto_kwargs(include_found_index=False)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            candidates = wrapper.descendants(**kwargs)
            matched = []
            for cand in candidates:
                try:
                    r = cand.rectangle()
                    if r.right <= 0 or r.bottom <= 0:
                        continue
                    if selector.matches_rect(r.left, r.top, r.right, r.bottom):
                        matched.append(cand)
                except Exception:
                    continue
            idx = selector.found_index or 0
            if len(matched) > idx:
                return matched[idx]
            time.sleep(0.25)

        raise TimeoutError(
            f"Timed out waiting for region-matched control {kwargs} "
            f"(top=[{selector.top_min},{selector.top_max}], left=[{selector.left_min},{selector.left_max}])."
        )

    def connect_or_launch(self, exe_path: str, title_re: str, timeout: int) -> None:
        Application, _, _ = self._ensure_pywinauto()
        app = Application(backend=self.backend)
        try:
            app.connect(title_re=title_re, timeout=3)
            self._app = app
            return
        except Exception:
            pass

        exe = Path(exe_path)
        if not exe.exists():
            raise FileNotFoundError(f"Progen executable not found at: {exe}")

        self._app = app.start(f'"{exe}"')
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.window_exists(title_re, timeout=1.0):
                return
            time.sleep(0.5)
        raise TimeoutError(f"Timed out waiting for Progen window matching '{title_re}'.")

    def window_exists(self, title_re: str, timeout: float = 1.5) -> bool:
        try:
            self._window(title_re, timeout=timeout)
            return True
        except Exception:
            return False

    def focus_window(self, title_re: str, timeout: int = 10) -> None:
        win = self._window(title_re, timeout=timeout)
        win.set_focus()

    def control_exists(self, title_re: str, selector: ControlSelector, timeout: float = 1.5) -> bool:
        try:
            self._control(title_re, selector, timeout=timeout)
            return True
        except Exception:
            return False

    def set_text(
        self,
        title_re: str,
        selector: ControlSelector,
        value: str,
        timeout: int = 10,
        commit_key: str = "",
    ) -> None:
        ctrl = self._control(title_re, selector, timeout=timeout)
        ctrl.set_focus()
        try:
            ctrl.set_edit_text(value)
        except Exception:
            ctrl.type_keys("^a{BACKSPACE}", set_foreground=False)
            ctrl.type_keys(value, with_spaces=True, set_foreground=False)
        if commit_key:
            _, _, keyboard = self._ensure_pywinauto()
            keyboard.send_keys(commit_key, with_spaces=True)

    def get_text(self, title_re: str, selector: ControlSelector, timeout: int = 10) -> str:
        ctrl = self._control(title_re, selector, timeout=timeout)
        try:
            return ctrl.window_text() or ""
        except Exception:
            return ""

    def click(self, title_re: str, selector: ControlSelector, timeout: int = 10) -> None:
        ctrl = self._control(title_re, selector, timeout=timeout)
        ctrl.click_input()

    def select_dropdown(self, title_re: str, selector: ControlSelector, option_text: str, timeout: int = 10) -> None:
        ctrl = self._control(title_re, selector, timeout=timeout)
        try:
            ctrl.select(option_text)
        except Exception:
            ctrl.set_focus()
            try:
                ctrl.expand()
            except Exception:
                ctrl.click_input()
            item = self._window(title_re, timeout=timeout).child_window(title=option_text, control_type="ListItem")
            item.wait("exists visible", timeout=timeout)
            item.click_input()

    def send_keys(self, title_re: str, keys: str, timeout: int = 10) -> None:
        _, _, keyboard = self._ensure_pywinauto()
        self.focus_window(title_re, timeout=timeout)
        keyboard.send_keys(keys, with_spaces=True)

    def handle_open_file_dialog(self, dialog_title_re: str, file_path: Path, timeout: int = 15) -> None:
        _, Desktop, _ = self._ensure_pywinauto()
        dialog = Desktop(backend="win32").window(title_re=dialog_title_re)
        dialog.wait("exists ready", timeout=timeout)
        file_edit = dialog.child_window(class_name="Edit", found_index=0)
        file_edit.set_edit_text(str(file_path.resolve()))
        open_btn = dialog.child_window(title_re="&?Open", class_name="Button")
        open_btn.click_input()

    def dismiss_optional_popups(self, button_titles: list[str], timeout: float = 1.5) -> list[str]:
        _, Desktop, _ = self._ensure_pywinauto()
        dismissed: list[str] = []
        desktop = Desktop(backend=self.backend)
        for btn_title in button_titles:
            for win in desktop.windows():
                try:
                    btn = win.child_window(title=btn_title, control_type="Button")
                    if btn.exists(timeout=0.2):
                        text = win.window_text() or btn_title
                        btn.click_input()
                        dismissed.append(text)
                except Exception:
                    continue
        return dismissed

    def check_blocking_dialog(
        self,
        dialog_titles: list[str],
        button_titles: list[str],
        timeout: float = 0.8,
    ) -> str | None:
        _, Desktop, _ = self._ensure_pywinauto()
        desktop = Desktop(backend=self.backend)
        lowered_targets = {t.lower() for t in dialog_titles}
        for win in desktop.windows():
            try:
                title = (win.window_text() or "").strip()
                if not title or title.lower() not in lowered_targets:
                    continue
                texts = [
                    (t.window_text() or "").strip()
                    for t in win.descendants(control_type="Text")
                    if (t.window_text() or "").strip()
                ]
                msg = f"{title}: {' '.join(texts)}" if texts else title
                for btn_title in button_titles:
                    try:
                        btn = win.child_window(title=btn_title, control_type="Button")
                        if btn.exists(timeout=timeout):
                            btn.click_input()
                            break
                    except Exception:
                        continue
                return msg
            except Exception:
                continue
        return None

    def capture_screenshot(self, output_path: Path, title_re: str | None = None) -> Path:
        from PIL import ImageGrab

        output_path.parent.mkdir(parents=True, exist_ok=True)
        if title_re:
            try:
                win = self._window(title_re, timeout=1.5)
                r = win.rectangle()
                ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom)).save(output_path)
                return output_path
            except Exception:
                pass
        ImageGrab.grab().save(output_path)
        return output_path


class DryRunUiBackend(UiAutomationBackend):
    """In-memory UI simulator for Phase 1 dry-run execution and automated tests."""

    def __init__(
        self,
        *,
        existing_vouchers: dict[tuple[str, str], str] | None = None,
        simulated_voucher: str = "PV-2026-0001",
        fail_at_step: str | None = None,
        blocking_dialog_at_step: tuple[str, str] | None = None,
    ) -> None:
        self.existing_vouchers: dict[tuple[str, str], str] = existing_vouchers or {}
        self.simulated_voucher = simulated_voucher
        self.fail_at_step = fail_at_step
        self.blocking_dialog_at_step = blocking_dialog_at_step
        self.actions: list[str] = []
        self.logged_in = False
        self.in_purchase_details = False
        self.field_values: dict[str, str] = {}
        self.attached_files: list[str] = []
        self._last_lookup_result = ""
        self._pending_blocking_dialog: str | None = None

    def _maybe_fail(self, marker: str) -> None:
        if self.fail_at_step == marker:
            raise RuntimeError(f"Simulated Progen UI failure at '{marker}'.")
        if self.blocking_dialog_at_step and self.blocking_dialog_at_step[0] == marker:
            self._pending_blocking_dialog = self.blocking_dialog_at_step[1]

    def _selector_key(self, selector: ControlSelector, default: str = "field") -> str:
        base = selector.auto_id or selector.title or default
        if selector.top_min is not None and base.startswith("Text"):
            if self.in_purchase_details:
                return f"PD:{base}@{selector.top_min}"
            return f"{base}@{selector.top_min}"
        return base

    def connect_or_launch(self, exe_path: str, title_re: str, timeout: int) -> None:
        self.actions.append(f"connect_or_launch:{exe_path}")

    def window_exists(self, title_re: str, timeout: float = 1.5) -> bool:
        if "Login" in title_re:
            return not self.logged_in
        return True

    def focus_window(self, title_re: str, timeout: int = 10) -> None:
        self.actions.append(f"focus_window:{title_re}")

    def control_exists(self, title_re: str, selector: ControlSelector, timeout: float = 1.5) -> bool:
        return True

    def set_text(
        self,
        title_re: str,
        selector: ControlSelector,
        value: str,
        timeout: int = 10,
        commit_key: str = "",
    ) -> None:
        key = self._selector_key(selector)
        self.field_values[key] = value
        masked = "***" if "password" in key.lower() else value
        suffix = f" [+{commit_key}]" if commit_key else ""
        self.actions.append(f"set_text:{key}={masked}{suffix}")
        if key in {"txtSearchInvoiceNo", "Text26@280"}:
            vendor_val = self.field_values.get("txtSearchVendor", "")
            self._last_lookup_result = self.existing_vouchers.get((vendor_val.upper(), value.upper()), "")
            if not self._last_lookup_result:
                for (_v, inv), voucher in self.existing_vouchers.items():
                    if inv.upper() == value.upper():
                        self._last_lookup_result = voucher
                        break
        if key in {"txtInvoiceNo", "Text26@280"}:
            self._maybe_fail("FILL_HEADER")

    def get_text(self, title_re: str, selector: ControlSelector, timeout: int = 10) -> str:
        key = self._selector_key(selector)
        if key == "lblFoundVoucherNo":
            return self._last_lookup_result
        if key in {"lblVoucherNo", "Text5@120"}:
            self._maybe_fail("READ_VOUCHER")
            return f"Voucher No: {self.simulated_voucher} saved successfully" if key == "lblVoucherNo" else self.simulated_voucher
        if key == "lblAttachedFile" and self.attached_files:
            return Path(self.attached_files[-1]).name
        return self.field_values.get(key, "")

    def click(self, title_re: str, selector: ControlSelector, timeout: int = 10) -> None:
        key = selector.auto_id or selector.title or "btn"
        self.actions.append(f"click:{key}")
        if key in {"btnLogin", "Login"}:
            self._maybe_fail("LOGIN")
            self.logged_in = True
        elif key == "Purchase Details":
            self.in_purchase_details = True
            self._maybe_fail("OPEN_PURCHASE_DETAILS")
        elif key == "Back":
            self.in_purchase_details = False
        elif key in {"btnAttachPdf", "Attachments"}:
            self._maybe_fail("ATTACH_PDF")
        elif key in {"btnSave", "Save"}:
            self._maybe_fail("SAVE_INVOICE")
            vendor = (self.field_values.get("txtVendor") or self.field_values.get("Text6@245") or "").upper()
            inv_no = (self.field_values.get("txtInvoiceNo") or self.field_values.get("Text26@280") or "").upper()
            if inv_no:
                self.existing_vouchers[(vendor, inv_no)] = self.simulated_voucher

    def select_dropdown(self, title_re: str, selector: ControlSelector, option_text: str, timeout: int = 10) -> None:
        key = self._selector_key(selector, "combo")
        self.field_values[key] = option_text
        self.actions.append(f"select:{key}={option_text}")

    def send_keys(self, title_re: str, keys: str, timeout: int = 10) -> None:
        self.actions.append(f"send_keys:{keys}")

    def handle_open_file_dialog(self, dialog_title_re: str, file_path: Path, timeout: int = 15) -> None:
        self.attached_files.append(str(file_path))
        self.actions.append(f"attach_file:{file_path.name}")

    def dismiss_optional_popups(self, button_titles: list[str], timeout: float = 1.5) -> list[str]:
        return []

    def check_blocking_dialog(
        self,
        dialog_titles: list[str],
        button_titles: list[str],
        timeout: float = 0.8,
    ) -> str | None:
        if self._pending_blocking_dialog:
            msg = self._pending_blocking_dialog
            self._pending_blocking_dialog = None
            self.actions.append(f"dismiss_blocking:{msg}")
            return msg
        return None

    def capture_screenshot(self, output_path: Path, title_re: str | None = None) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGB", (640, 240), color=(248, 250, 252))
        draw = ImageDraw.Draw(img)
        draw.text((24, 24), f"Kodivian Progen Bot Dry-Run Diagnostic\nTarget: {title_re or 'Desktop'}", fill=(30, 41, 59))
        img.save(output_path)
        return output_path
