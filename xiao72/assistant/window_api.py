"""窗口运行时：pywebview js_api、无边框拖拽缩放、位置记忆、亚克力开关。"""
from __future__ import annotations

import ctypes
import threading
import time

from . import settings as st
from .hotkey import combo_label

MIN_W, MIN_H = 380, 240


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _user32():
    u = ctypes.windll.user32
    try:
        u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
        u.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.SystemParametersInfoW.argtypes = [ctypes.c_uint, ctypes.c_uint,
                                            ctypes.c_void_p, ctypes.c_uint]
        u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        u.SetLayeredWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                                 ctypes.c_ubyte, ctypes.c_ulong]
        u.SetWindowRgn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool]
        gdi32 = ctypes.windll.gdi32
        gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gdi32.CreateRoundRectRgn.restype = ctypes.c_void_p
    except Exception:
        pass
    return u


CORNER_RADIUS_CSS = 18
WINDOW_ALPHA = 0.82


class AssistantRuntime:
    def __init__(self, core):
        self._core = core
        self._window = None

    # ------------------------------------------------------------ 窗口
    def attach_window(self, window) -> None:
        self._window = window

    def apply_frame_style(self) -> None:
        """圆角 + 整窗半透明。

        pywebview 的 WebView2 透明只做到「不画背景」，页面里的 rgba 会被
        拍平到黑底上（看起来不透明），所以这里改成窗口级 alpha + 圆角裁剪。
        """
        hwnd = self._hwnd()
        if hwnd is None:
            return
        try:
            u = _user32()
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x80000
            LWA_ALPHA = 0x2
            ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
            u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            alpha = float(self._core.settings.get("window_alpha", WINDOW_ALPHA))
            alpha = max(0.5, min(1.0, alpha))
            u.SetLayeredWindowAttributes(hwnd, 0, int(round(255 * alpha)), LWA_ALPHA)
            self._apply_round_region(hwnd)
        except Exception:
            pass

    def paint_form_dark(self) -> None:
        """把 WinForms 窗体底色也设成面板色，避免页面圆角外露出灰底。"""
        w = self._window
        if w is None:
            return
        try:
            import clr  # noqa: F401
            from System import Action
            from System.Drawing import Color

            form = w.native

            def apply():
                try:
                    form.BackColor = Color.FromArgb(17, 18, 24)
                except Exception:
                    pass

            if form.InvokeRequired:
                form.Invoke(Action(apply))
            else:
                apply()
        except Exception:
            pass

    def _apply_round_region(self, hwnd) -> None:
        try:
            u = _user32()
            rect = _RECT()
            u.GetWindowRect(hwnd, ctypes.byref(rect))
            w = max(1, rect.right - rect.left)
            h = max(1, rect.bottom - rect.top)
            radius = int(round(CORNER_RADIUS_CSS * self._scale(hwnd)))
            rgn = ctypes.windll.gdi32.CreateRoundRectRgn(
                0, 0, w + 1, h + 1, radius * 2, radius * 2)
            if rgn:
                u.SetWindowRgn(hwnd, rgn, True)
        except Exception:
            pass

    def _hwnd(self):
        w = self._window
        if w is None:
            return None
        try:
            return int(w.native.Handle.ToInt64())
        except Exception:
            return None

    def _scale(self, hwnd) -> float:
        try:
            dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
            return max(1.0, dpi / 96.0)
        except Exception:
            return 1.0

    def place_bottom_right(self) -> None:
        hwnd = self._hwnd()
        if hwnd is None:
            return
        try:
            u = _user32()
            rect = _RECT()
            u.GetWindowRect(hwnd, ctypes.byref(rect))
            work = _RECT()
            u.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA
            scale = self._scale(hwnd)
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            x = work.right - w - int(16 * scale)
            y = work.bottom - h - int(16 * scale)
            u.SetWindowPos(hwnd, 0, int(x), int(y), 0, 0, 0x0001 | 0x0004)  # NOSIZE|NOZORDER
        except Exception:
            pass

    def _save_geometry(self) -> None:
        hwnd = self._hwnd()
        if hwnd is None:
            return
        try:
            u = _user32()
            rect = _RECT()
            u.GetWindowRect(hwnd, ctypes.byref(rect))
            scale = self._scale(hwnd)
            x = int(round(rect.left / scale))
            y = int(round(rect.top / scale))
            w = int(round((rect.right - rect.left) / scale))
            h = int(round((rect.bottom - rect.top) / scale))
            self._core.apply_settings({"window": {"x": x, "y": y, "width": w, "height": h}})
        except Exception:
            pass

    # ------------------------------------------------------------ js_api
    def start_drag(self) -> dict:
        threading.Thread(target=self._drag_loop, daemon=True).start()
        return {"ok": True}

    def _drag_loop(self) -> None:
        hwnd = self._hwnd()
        if hwnd is None:
            return
        try:
            u = _user32()
            rect = _RECT()
            u.GetWindowRect(hwnd, ctypes.byref(rect))
            pt = _POINT()
            u.GetCursorPos(ctypes.byref(pt))
            sx, sy = pt.x, pt.y
            x0, y0 = rect.left, rect.top
            while u.GetAsyncKeyState(0x01) & 0x8000:
                u.GetCursorPos(ctypes.byref(pt))
                dx, dy = pt.x - sx, pt.y - sy
                u.SetWindowPos(hwnd, 0, int(x0 + dx), int(y0 + dy), 0, 0,
                               0x0001 | 0x0004 | 0x0010)  # NOSIZE|NOZORDER|NOACTIVATE
                time.sleep(0.008)
            self._save_geometry()
        except Exception:
            pass

    def start_resize(self, edge: str) -> dict:
        edge = str(edge or "")[:2]
        threading.Thread(target=self._resize_loop, args=(edge,), daemon=True).start()
        return {"ok": True}

    def _resize_loop(self, edge: str) -> None:
        hwnd = self._hwnd()
        if hwnd is None:
            return
        try:
            u = _user32()
            rect = _RECT()
            u.GetWindowRect(hwnd, ctypes.byref(rect))
            pt = _POINT()
            u.GetCursorPos(ctypes.byref(pt))
            sx, sy = pt.x, pt.y
            x0, y0, x1, y1 = rect.left, rect.top, rect.right, rect.bottom
            while u.GetAsyncKeyState(0x01) & 0x8000:
                u.GetCursorPos(ctypes.byref(pt))
                dx, dy = pt.x - sx, pt.y - sy
                x, y, w, h = x0, y0, x1 - x0, y1 - y0
                if "e" in edge:
                    w = max(MIN_W, x1 - x0 + dx)
                if "w" in edge:
                    nw = max(MIN_W, x1 - x0 - dx)
                    x = x1 - nw
                    w = nw
                if "s" in edge:
                    h = max(MIN_H, y1 - y0 + dy)
                if "n" in edge:
                    nh = max(MIN_H, y1 - y0 - dy)
                    y = y1 - nh
                    h = nh
                u.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h), 0x0004 | 0x0010)
                self._apply_round_region(hwnd)
                time.sleep(0.008)
            self._save_geometry()
        except Exception:
            pass

    def save_window(self) -> dict:
        self._save_geometry()
        return {"ok": True}

    def close_app(self) -> dict:
        def _close():
            time.sleep(0.15)
            try:
                self._save_geometry()
            except Exception:
                pass
            try:
                self._window.destroy()
            except Exception:
                pass
        threading.Thread(target=_close, daemon=True).start()
        return {"ok": True}

    # ------------------------------------------------------------ 给 HTTP 用
    def settings_payload(self) -> dict:
        s = self._core.settings
        outputs = []
        try:
            from voice.audio.devices import list_outputs, system_default_output

            try:
                default_idx = system_default_output()
            except Exception:
                default_idx = None
            for d in list_outputs():
                outputs.append({
                    "index": d.index,
                    "name": d.name,
                    "hostapi": d.hostapi,
                    "default": d.index == default_idx,
                })
        except Exception:
            pass
        return {
            "settings": s,
            "voices": st.VOICES,
            "font_tiers": st.FONT_TIERS,
            "outputs": outputs,
            "hotkey_label": combo_label(s.get("hotkey")),
            "asr_ready": self._core.asr_ready.is_set(),
            "chat_ready": bool(self._core.chat and self._core.chat.ready),
            "state": self._core.state,
        }

    def apply_settings(self, patch: dict) -> dict:
        data = self._core.apply_settings(patch)
        if "window_alpha" in patch:
            self.apply_frame_style()
        try:
            self._core.bus.publish({"t": "payload", "payload": self.settings_payload()})
        except Exception:
            pass
        return data
