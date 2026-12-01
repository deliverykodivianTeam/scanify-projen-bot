"""
Phase 0 UI Control Inspector for Progen Desktop ERP.

Usage:
    python tools/inspect_progen.py --list-windows
    python tools/inspect_progen.py --title "Progen" --backend both --max-depth 6
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import ImageGrab


def list_visible_windows() -> list[dict[str, Any]]:
    """Enumerate visible top-level windows using Win32 API."""
    user32 = ctypes.windll.user32
    windows: list[dict[str, Any]] = []

    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        class_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_buf, 256)
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        windows.append(
            {
                "hwnd": hwnd,
                "pid": pid.value,
                "title": title_buf.value,
                "class_name": class_buf.value,
            }
        )
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    return windows


def _mask_sensitive_text(name: str, control_type: str, value: str | None) -> str | None:
    if value is None:
        return None
    lowered = f"{name} {control_type}".lower()
    if "password" in lowered or "passwd" in lowered or "secret" in lowered:
        return "***MASKED***"
    return value[:200]


def _dump_pywinauto_tree(
    wrapper: Any,
    depth: int,
    max_depth: int,
    counter: list[int],
    max_nodes: int = 8000,
    include_offscreen: bool = False,
) -> dict[str, Any]:
    counter[0] += 1
    elem_info = getattr(wrapper, "element_info", None)
    name = getattr(elem_info, "name", None) or wrapper.window_text() or ""
    auto_id = getattr(elem_info, "automation_id", None) or ""
    control_type = getattr(elem_info, "control_type", None) or ""
    class_name = getattr(elem_info, "class_name", None) or ""
    control_id = getattr(elem_info, "control_id", None)

    rect = None
    try:
        r = wrapper.rectangle()
        rect = {"left": r.left, "top": r.top, "right": r.right, "bottom": r.bottom}
    except Exception:
        pass

    text_val = None
    try:
        text_val = _mask_sensitive_text(str(name), str(control_type), wrapper.window_text())
    except Exception:
        pass

    node: dict[str, Any] = {
        "name": name,
        "automation_id": auto_id,
        "control_type": control_type,
        "class_name": class_name,
        "control_id": control_id,
        "rect": rect,
        "text": text_val,
        "children": [],
    }

    if (
        not include_offscreen
        and depth > 0
        and rect
        and (rect["right"] < -1000 or rect["bottom"] < -1000)
    ):
        node["skipped_offscreen"] = True
        return node

    if depth >= max_depth or counter[0] >= max_nodes:
        return node

    try:
        for child in wrapper.children():
            if counter[0] >= max_nodes:
                node["truncated"] = True
                break
            node["children"].append(
                _dump_pywinauto_tree(
                    child,
                    depth + 1,
                    max_depth,
                    counter,
                    max_nodes=max_nodes,
                    include_offscreen=include_offscreen,
                )
            )
    except Exception as exc:
        node["children_error"] = str(exc)

    return node


def _write_visible_summary(tree: dict[str, Any], out_txt: Path) -> None:
    visible: list[tuple[int, int, int, int, str, str, str]] = []

    def walk(node: dict[str, Any], path: str = "") -> None:
        ct = node.get("control_type", "")
        name = node.get("name", "")
        r = node.get("rect") or {}
        l, t, ri, b = r.get("left", -9999), r.get("top", -9999), r.get("right", -9999), r.get("bottom", -9999)
        curr_path = f"{path}/{name or ct}"
        if 0 <= l <= 3840 and 0 <= t <= 2160 and ri > l + 2 and b > t + 2 and ct not in ("Window", "Tab", "TabItem", "Group"):
            visible.append((t, l, ri - l, b - t, ct, name, path))
        for idx, child in enumerate(node.get("children", [])):
            walk(child, f"{curr_path}[{idx}]")

    walk(tree)
    visible.sort()
    lines = [f"Visible controls: {len(visible)}"]
    for t, l, w, h, ct, name, path in visible:
        lines.append(f"top={t:4d} left={l:4d} w={w:4d} h={h:3d} | {ct:11s} | name={name!r} | path={path}")
    out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _bring_window_to_front(hwnd: int) -> None:
    """Restore a minimized window and bring it to foreground before UIA inspection."""
    import time

    user32 = ctypes.windll.user32
    sw_restore = 9
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, sw_restore)
        time.sleep(0.4)
    try:
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)
    except Exception:
        pass


def inspect_window(
    title_pattern: str | None,
    pid: int | None,
    backend: str,
    max_depth: int,
    output_dir: Path,
    max_nodes: int = 8000,
    include_offscreen: bool = False,
    delay_seconds: float = 0.0,
) -> list[Path]:
    """Connect to the target window and write inspection JSON + screenshot."""
    import time

    if delay_seconds > 0:
        print(f"[INFO] Waiting {delay_seconds:.1f}s before capturing (switch to Progen now)...")
        time.sleep(delay_seconds)

    try:
        from pywinauto import Application
    except ImportError as exc:
        raise RuntimeError(
            "pywinauto is not installed. Run `pip install -r requirements.txt` first."
        ) from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    written_files: list[Path] = []

    backends = ["uia", "win32"] if backend == "both" else [backend]
    captured_rect: dict[str, int] | None = None

    resolved_pid = pid
    resolved_hwnd: int | None = None
    matched_title = title_pattern
    if resolved_pid is None and title_pattern:
        import re

        pat = re.compile(title_pattern, re.IGNORECASE)
        matches = [w for w in list_visible_windows() if pat.search(w["title"])]
        if matches:
            chosen = matches[0]
            resolved_pid = chosen["pid"]
            resolved_hwnd = chosen["hwnd"]
            matched_title = chosen["title"]
            print(
                f"[INFO] Matched window: PID={chosen['pid']} HWND={chosen['hwnd']} "
                f"CLASS={chosen['class_name']} TITLE={chosen['title']}"
            )
            _bring_window_to_front(resolved_hwnd)
        else:
            print(f"[WARN] No top-level window matched '{title_pattern}'. Run --list-windows to verify exact title.")

    for current_backend in backends:
        try:
            app = Application(backend=current_backend)
            if resolved_pid is not None:
                app.connect(process=resolved_pid)
                win_specs = list(app.windows())
                if not win_specs and resolved_hwnd is not None:
                    win_specs = [app.window(handle=resolved_hwnd)]
            elif title_pattern:
                app.connect(title_re=f"(?i).*{title_pattern}.*", found_index=0)
                win_specs = [app.top_window()]
            else:
                raise ValueError("Provide either --title or --pid when inspecting a window.")

            trees: list[dict[str, Any]] = []
            total_nodes = 0
            for idx, win_spec in enumerate(win_specs):
                try:
                    wrapper = win_spec.wrapper_object() if hasattr(win_spec, "wrapper_object") else win_spec
                    r = wrapper.rectangle()
                    if r.left >= -50 and r.top >= -50 and r.right > r.left and r.bottom > r.top and captured_rect is None:
                        captured_rect = {"left": r.left, "top": r.top, "right": r.right, "bottom": r.bottom}
                    counter = [0]
                    sub_tree = _dump_pywinauto_tree(
                        wrapper,
                        depth=0,
                        max_depth=max_depth,
                        counter=counter,
                        max_nodes=max_nodes,
                        include_offscreen=include_offscreen,
                    )
                    total_nodes += counter[0]
                    trees.append(sub_tree)
                except Exception as win_exc:
                    print(f"[WARN] Skipped window[{idx}] on '{current_backend}': {win_exc}", file=sys.stderr)

            tree: dict[str, Any] = (
                trees[0]
                if len(trees) == 1
                else {"name": matched_title or "ProcessWindows", "control_type": "DesktopGroup", "children": trees}
            )
            out_json = output_dir / f"progen_tree_{current_backend}_{timestamp}.json"
            out_json.write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding="utf-8")
            written_files.append(out_json)

            if current_backend == "uia":
                out_txt = output_dir / f"progen_visible_{timestamp}.txt"
                _write_visible_summary(tree, out_txt)
                written_files.append(out_txt)

            print(
                f"[INFO] Backend '{current_backend}': captured {total_nodes} node(s) across {len(trees)} window(s) "
                f"(title='{matched_title}') -> {out_json}"
            )
        except Exception as exc:
            print(f"[WARN] Backend '{current_backend}' failed: {exc}", file=sys.stderr)

    screenshot_path = output_dir / f"progen_screen_{timestamp}.png"
    try:
        if captured_rect and captured_rect["right"] > captured_rect["left"]:
            bbox = (
                captured_rect["left"],
                captured_rect["top"],
                captured_rect["right"],
                captured_rect["bottom"],
            )
            ImageGrab.grab(bbox=bbox).save(screenshot_path)
        else:
            ImageGrab.grab().save(screenshot_path)
        written_files.append(screenshot_path)
    except Exception as exc:
        print(f"[WARN] Could not capture screenshot: {exc}", file=sys.stderr)

    return written_files


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect Progen Desktop UI controls.")
    parser.add_argument("--list-windows", action="store_true", help="List visible window titles and PIDs.")
    parser.add_argument("--title", type=str, help="Partial window title regex (e.g. 'Medopharm').")
    parser.add_argument("--pid", type=int, help="Target process ID.")
    parser.add_argument("--backend", choices=["uia", "win32", "both"], default="uia")
    parser.add_argument("--max-depth", type=int, default=8)
    parser.add_argument("--max-nodes", type=int, default=8000)
    parser.add_argument("--include-offscreen", action="store_true", help="Include hidden off-screen sub-forms.")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds to wait before capturing.")
    parser.add_argument("--out", type=Path, default=Path("artifacts/inspection"))
    args = parser.parse_args()

    if args.list_windows:
        for win in list_visible_windows():
            print(f"PID={win['pid']:<7} CLASS={win['class_name']:<28} TITLE={win['title']}")
        return 0

    if not args.title and args.pid is None:
        parser.error("Use --list-windows, or specify --title or --pid.")

    files = inspect_window(
        title_pattern=args.title,
        pid=args.pid,
        backend=args.backend,
        max_depth=args.max_depth,
        output_dir=args.out,
        max_nodes=args.max_nodes,
        include_offscreen=args.include_offscreen,
        delay_seconds=args.delay,
    )
    for path in files:
        print(f"Saved: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
