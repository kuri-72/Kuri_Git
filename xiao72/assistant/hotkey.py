"""全局按住式组合热键（Windows）。

用 GetAsyncKeyState 轮询，能拿到「松开」，窗口不需要有焦点。
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time

VK_LABELS = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl",
    0x12: "Alt", 0x13: "Pause", 0x1B: "Esc", 0x20: "Space", 0x21: "PgUp",
    0x22: "PgDn", 0x23: "End", 0x24: "Home", 0x25: "←", 0x26: "↑", 0x27: "→",
    0x28: "↓", 0x2C: "PrtSc", 0x2D: "Ins", 0x2E: "Del", 0x5B: "Win", 0x5C: "Win",
    0x5D: "Menu", 0x90: "NumLock", 0x91: "ScrollLock",
}
for _i, _ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    VK_LABELS[0x41 + _i] = _ch
for _i in range(10):
    VK_LABELS[0x30 + _i] = str(_i)
    VK_LABELS[0x60 + _i] = f"Num{_i}"
for _i in range(1, 13):
    VK_LABELS[0x70 + _i - 1] = f"F{_i}"


def vk_label(vk: int) -> str:
    return VK_LABELS.get(int(vk), f"0x{int(vk):02X}")


def combo_label(combo) -> str:
    return " + ".join(vk_label(v) for v in (combo or []))


class HotkeyListener(threading.Thread):
    """轮询组合键；组合由所有键同时按住构成。"""

    def __init__(self, get_combo, on_press=None, poll: float = 0.015):
        super().__init__(name="hotkey", daemon=True)
        self._get_combo = get_combo
        self._on_press = on_press
        self._poll = poll
        self._stop = threading.Event()
        self._user32 = ctypes.windll.user32 if sys.platform.startswith("win") else None

    def _down(self, vk: int) -> bool:
        if self._user32 is None:
            return False
        try:
            return bool(self._user32.GetAsyncKeyState(int(vk)) & 0x8000)
        except Exception:
            return False

    def held(self) -> bool:
        combo = self._get_combo() or []
        return bool(combo) and all(self._down(v) for v in combo)

    def run(self) -> None:
        prev = self.held()
        while not self._stop.is_set():
            h = self.held()
            if h and not prev and self._on_press is not None:
                try:
                    self._on_press()
                except Exception:
                    pass
            prev = h
            time.sleep(self._poll)

    def stop(self) -> None:
        self._stop.set()
