"""小72 语音助手（悬浮窗版）入口。

按住 方向键下 + 方向键右 说话 → 松开发送 → 本地 ASR → 流式 LLM → 边播边显示。
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 先读 .env（API key / 模型路径等）
from host.config import load_dotenv  # noqa: E402

load_dotenv()

from assistant import settings as st  # noqa: E402
from assistant.core import AssistantCore  # noqa: E402
from assistant.server import create_app  # noqa: E402
from assistant.window_api import AssistantRuntime  # noqa: E402
from ui.events import Bus  # noqa: E402

HOST = "127.0.0.1"
PORT = 8730


def _after_start(runtime, window):
    """GUI 起来后：放右下角（首次运行）并应用玻璃设置。"""
    try:
        window.events.shown.wait(15)
    except Exception:
        pass
    try:
        geo = runtime._core.settings.get("window", {})
        if geo.get("x") is None or geo.get("y") is None:
            runtime.place_bottom_right()
        else:
            # pywebview 建窗时对无边框窗的尺寸换算会少一圈，这里按保存的逻辑尺寸再校一次
            window.move(int(geo["x"]), int(geo["y"]))
            window.resize(int(geo.get("width") or 640), int(geo.get("height") or 440))
    except Exception:
        pass
    try:
        runtime.paint_form_dark()
    except Exception:
        pass
    try:
        runtime.apply_frame_style()
    except Exception:
        pass


def main() -> int:
    import webview

    bus = Bus()
    core = AssistantCore(bus, st.load())
    runtime = AssistantRuntime(core)

    app = create_app(runtime)

    def serve():
        app.run(host=HOST, port=PORT, threaded=True, use_reloader=False)

    threading.Thread(target=serve, daemon=True, name="flask").start()
    core.start()
    time.sleep(0.6)

    geo = core.settings.get("window", {})
    width = int(geo.get("width") or 640)
    height = int(geo.get("height") or 440)
    x, y = geo.get("x"), geo.get("y")

    # 拖动由我们自己的 js_api 处理（pywebview 自带的拖动在透明窗上不可靠）
    webview.settings["DRAG_REGION_SELECTOR"] = ".dsh-no-drag-region"

    icon = ROOT / "assets" / "xiao72.ico"
    window = webview.create_window(
        "小72助手",
        f"http://{HOST}:{PORT}/",
        width=width,
        height=height,
        x=x,
        y=y,
        frameless=True,
        transparent=True,
        on_top=True,
        easy_drag=False,
        resizable=True,
        background_color="#000000",
        js_api=runtime,
    )
    runtime.attach_window(window)

    webview.start(_after_start, (runtime, window),
                  icon=str(icon) if icon.exists() else None)
    core.stop()
    # pywebview 关闭窗口后的退出码不稳定，统一 0
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
