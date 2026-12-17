"""小72 助手的持久设置（%LOCALAPPDATA%\\xiao72\\assistant.json）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULTS = {
    # 全局热键：VK 码列表，全部按住才算触发。默认 方向键下 + 方向键右
    "hotkey": [0x28, 0x27],
    # TTS：edge 常驻，失败时退回 sapi
    "tts_engine": "edge",            # edge | sapi | none
    "tts_voice": "zh-CN-XiaoxiaoNeural",
    "tts_rate": 0,                   # 百分比 -50 ~ +100
    "tts_volume": 0,                 # 百分比 -50 ~ +50
    "tts_fallback": True,            # edge 失败时自动用 sapi
    # 输出设备：空 = 跟随 Windows 当前默认设备
    "output_device": "",
    # 界面
    "font_tier": 2,
    "window_alpha": 0.82,            # 窗口不透明度（0.5~1.0）
    "window": {"x": None, "y": None, "width": 640, "height": 440},
    # 录音
    "silence_end_ms": 900,
    "max_utterance_ms": 20000,
}

# 字号档位（px）
FONT_TIERS = [13, 15, 17, 20, 24, 28]

VOICES = [
    {"id": "zh-CN-XiaoxiaoNeural", "name": "晓晓 · 女声温柔"},
    {"id": "zh-CN-XiaoyiNeural", "name": "晓伊 · 女声活泼"},
    {"id": "zh-CN-YunxiNeural", "name": "云希 · 男声年轻"},
    {"id": "zh-CN-YunyangNeural", "name": "云扬 · 男声播音"},
    {"id": "zh-CN-YunjianNeural", "name": "云健 · 男声浑厚"},
]


def settings_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = Path(base) / "xiao72"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return d / "assistant.json"


def _valid_hotkey(v) -> list[int] | None:
    if not isinstance(v, (list, tuple)):
        return None
    out: list[int] = []
    for x in v:
        try:
            i = int(x)
        except Exception:
            continue
        if 1 <= i <= 255 and i not in out:
            out.append(i)
    return out[:4] or None


def _as_int(v, default: int) -> int:
    try:
        return int(v)
    except Exception:
        return default


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def load() -> dict:
    data = json.loads(json.dumps(DEFAULTS))
    p = settings_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k in DEFAULTS:
                    if k in raw:
                        data[k] = raw[k]
        except Exception:
            pass

    hk = _valid_hotkey(data.get("hotkey"))
    data["hotkey"] = hk or list(DEFAULTS["hotkey"])
    if data.get("tts_engine") not in ("edge", "sapi", "none"):
        data["tts_engine"] = "edge"
    data["tts_rate"] = _clamp(_as_int(data.get("tts_rate"), 0), -50, 100)
    data["tts_volume"] = _clamp(_as_int(data.get("tts_volume"), 0), -50, 50)
    data["font_tier"] = _clamp(_as_int(data.get("font_tier"), DEFAULTS["font_tier"]),
                               0, len(FONT_TIERS) - 1)
    try:
        data["window_alpha"] = _clamp(float(data.get("window_alpha", 0.82)), 0.5, 1.0)
    except Exception:
        data["window_alpha"] = 0.82
    data["tts_fallback"] = bool(data.get("tts_fallback"))
    data["output_device"] = str(data.get("output_device") or "")
    data["silence_end_ms"] = _clamp(_as_int(data.get("silence_end_ms"), 900), 400, 3000)
    data["max_utterance_ms"] = _clamp(_as_int(data.get("max_utterance_ms"), 20000), 3000, 60000)
    w = data.get("window")
    if not isinstance(w, dict):
        w = dict(DEFAULTS["window"])
    data["window"] = {
        "x": w.get("x") if isinstance(w.get("x"), int) else None,
        "y": w.get("y") if isinstance(w.get("y"), int) else None,
        "width": _clamp(_as_int(w.get("width"), 640), 380, 1600),
        "height": _clamp(_as_int(w.get("height"), 440), 240, 1200),
    }
    return data


def save(patch: dict) -> dict:
    data = load()
    if not isinstance(patch, dict):
        return data

    if "hotkey" in patch:
        hk = _valid_hotkey(patch.get("hotkey"))
        if hk:
            data["hotkey"] = hk
    if patch.get("tts_engine") in ("edge", "sapi", "none"):
        data["tts_engine"] = patch["tts_engine"]
    if "tts_voice" in patch and str(patch["tts_voice"]).strip():
        data["tts_voice"] = str(patch["tts_voice"]).strip()
    if "tts_rate" in patch:
        data["tts_rate"] = _clamp(_as_int(patch.get("tts_rate"), data["tts_rate"]), -50, 100)
    if "tts_volume" in patch:
        data["tts_volume"] = _clamp(_as_int(patch.get("tts_volume"), data["tts_volume"]), -50, 50)
    if "tts_fallback" in patch:
        data["tts_fallback"] = bool(patch["tts_fallback"])
    if "output_device" in patch:
        data["output_device"] = str(patch.get("output_device") or "")
    if "font_tier" in patch:
        data["font_tier"] = _clamp(_as_int(patch.get("font_tier"), data["font_tier"]),
                                   0, len(FONT_TIERS) - 1)
    if "window_alpha" in patch:
        try:
            data["window_alpha"] = _clamp(float(patch["window_alpha"]), 0.5, 1.0)
        except Exception:
            pass
    if "silence_end_ms" in patch:
        data["silence_end_ms"] = _clamp(_as_int(patch.get("silence_end_ms"), data["silence_end_ms"]),
                                        400, 3000)
    if "max_utterance_ms" in patch:
        data["max_utterance_ms"] = _clamp(_as_int(patch.get("max_utterance_ms"), data["max_utterance_ms"]),
                                          3000, 60000)
    if isinstance(patch.get("window"), dict):
        w = data["window"]
        for k in ("x", "y"):
            if k in patch["window"]:
                v = patch["window"][k]
                w[k] = v if isinstance(v, int) else None
        if "width" in patch["window"]:
            w["width"] = _clamp(_as_int(patch["window"]["width"], w["width"]), 380, 1600)
        if "height" in patch["window"]:
            w["height"] = _clamp(_as_int(patch["window"]["height"], w["height"]), 240, 1200)

    p = settings_path()
    try:
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return data
