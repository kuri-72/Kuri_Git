"""TTS 引擎层：合成与播放分离，引擎可替换。

当前实现：
  edge  —— 微软在线神经音色，带 WordBoundary（逐字同步用）
  sapi  —— Windows 离线语音，兜底；无词边界，按字数估算

后续要换成本地离线模型：实现一个带 ``synthesize(text) -> TtsAudio`` 的类，
在 ``make_engine`` 里加分支即可，上层不用改。
"""
from __future__ import annotations

import asyncio
import io
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np


class TtsEngineError(Exception):
    pass


@dataclass
class TtsAudio:
    samples: np.ndarray                 # float32, mono
    sr: int
    words: Optional[list] = None        # [{"text","start_ms","dur_ms"}] 或 None


def _decode_mp3(mp3: bytes) -> tuple[np.ndarray, int]:
    import soundfile as sf

    data, sr = sf.read(io.BytesIO(mp3), dtype="float32", always_2d=False)
    if getattr(data, "ndim", 1) > 1:
        data = data.mean(axis=1)
    return np.asarray(data, dtype=np.float32), int(sr)


def _pct(n: int) -> str:
    n = int(n)
    return ("+" if n >= 0 else "") + f"{n}%"


class EdgeEngine:
    """微软在线 TTS。需要网络与 edge-tts。"""

    name = "edge"

    def __init__(self, voice: str, rate: int = 0, volume: int = 0):
        self.voice = voice
        self.rate = int(rate)
        self.volume = int(volume)

    async def _stream(self, text: str):
        import edge_tts

        comm = edge_tts.Communicate(
            text, self.voice, rate=_pct(self.rate), volume=_pct(self.volume),
            boundary="WordBoundary",
        )
        audio = bytearray()
        words: list = []
        async for chunk in comm.stream():
            t = chunk.get("type")
            if t == "audio":
                audio.extend(chunk["data"])
            elif t == "WordBoundary":
                txt = chunk.get("text") or ""
                if not txt:
                    continue
                # edge-tts 返回的 offset / duration 单位是 100ns
                words.append({
                    "text": txt,
                    "start_ms": float(chunk.get("offset", 0)) / 10000.0,
                    "dur_ms": max(1.0, float(chunk.get("duration", 0)) / 10000.0),
                })
        return bytes(audio), words

    def synthesize(self, text: str) -> TtsAudio:
        try:
            mp3, words = asyncio.run(self._stream(text))
        except Exception as e:  # noqa: BLE001
            raise TtsEngineError(f"edge 合成失败：{e}") from e
        if not mp3:
            raise TtsEngineError("edge 没有返回音频")
        samples, sr = _decode_mp3(mp3)
        if samples.size == 0:
            raise TtsEngineError("edge 音频为空")
        return TtsAudio(samples, sr, words or None)


class SapiEngine:
    """Windows 自带离线语音（System.Speech）。合成到临时 wav 再读回来，
    这样也能走我们自己的输出设备选择。
    """

    name = "sapi"

    def __init__(self, rate: int = 0, volume: int = 0):
        self.rate = int(rate)
        self.volume = int(volume)

    def synthesize(self, text: str) -> TtsAudio:
        try:
            import soundfile as sf
        except ImportError as e:
            raise TtsEngineError("缺 soundfile") from e

        stamp = f"{os.getpid()}_{int(time.time() * 1000)}"
        wav = os.path.join(tempfile.gettempdir(), f"xiao72_sapi_{stamp}.wav")
        txt = os.path.join(tempfile.gettempdir(), f"xiao72_sapi_{stamp}.txt")
        try:
            with open(txt, "w", encoding="utf-8") as f:
                f.write(text)
            wav_ps = wav.replace("'", "''")
            txt_ps = txt.replace("'", "''")
            sapi_rate = max(-10, min(10, int(round(self.rate / 10.0))))
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Rate = {sapi_rate}; "
                f"$s.SetOutputToWaveFile('{wav_ps}'); "
                f"$t = [System.IO.File]::ReadAllText('{txt_ps}', [System.Text.Encoding]::UTF8); "
                "$s.Speak($t); $s.Dispose();"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                timeout=90, check=False,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if not os.path.exists(wav) or os.path.getsize(wav) < 100:
                raise TtsEngineError("SAPI 没有生成音频（系统可能没装中文语音）")
            data, sr = sf.read(wav, dtype="float32", always_2d=False)
            if getattr(data, "ndim", 1) > 1:
                data = data.mean(axis=1)
            samples = np.asarray(data, dtype=np.float32)
            if self.volume:
                samples = np.clip(samples * max(0.0, 1.0 + self.volume / 100.0), -1.0, 1.0)
            if samples.size == 0:
                raise TtsEngineError("SAPI 音频为空")
            return TtsAudio(samples, int(sr), None)
        finally:
            for p in (wav, txt):
                try:
                    os.remove(p)
                except OSError:
                    pass


class NullEngine:
    name = "none"

    def synthesize(self, text: str) -> TtsAudio:
        raise TtsEngineError("TTS 已关闭")


def make_engine(settings: dict):
    kind = settings.get("tts_engine", "edge")
    if kind == "sapi":
        return SapiEngine(rate=settings.get("tts_rate", 0), volume=settings.get("tts_volume", 0))
    if kind == "none":
        return NullEngine()
    return EdgeEngine(
        voice=settings.get("tts_voice") or "zh-CN-XiaoxiaoNeural",
        rate=settings.get("tts_rate", 0),
        volume=settings.get("tts_volume", 0),
    )


def align_words(sentence: str, words: Optional[list]) -> Optional[list]:
    """把词边界的字符下标对齐到句子（字符下标相对句子）。"""
    if not words or not sentence:
        return None
    cursor = 0
    out: list[dict] = []
    for w in words:
        wt = str(w.get("text") or "").strip()
        if not wt:
            continue
        idx = sentence.find(wt, cursor)
        if idx < 0:
            idx = sentence.find(wt)
        if idx < 0:
            idx = cursor
        if idx >= len(sentence):
            continue
        end = min(len(sentence), idx + len(wt))
        out.append({
            "s": idx,
            "e": end,
            "t": int(round(w.get("start_ms", 0))),
            "d": max(1, int(round(w.get("dur_ms", 1)))),
        })
        cursor = end
    return out or None


class AudioPlayer:
    """sounddevice 播放，支持指定设备与打断。"""

    def __init__(self):
        self._sd = None

    def stop(self) -> None:
        sd = self._sd
        if sd is None:
            return
        try:
            sd.stop()
        except Exception:
            pass

    def play(self, samples: np.ndarray, sr: int, device, stop_event=None) -> bool:
        import sounddevice as sd

        self._sd = sd
        data = np.asarray(samples, dtype=np.float32)
        try:
            sd.play(data, samplerate=sr, device=device, blocking=False)
        except Exception as e:  # noqa: BLE001
            raise TtsEngineError(f"播放失败：{e}") from e

        dur = float(data.shape[0]) / float(sr or 24000)
        t0 = time.time()
        while time.time() - t0 < dur + 1.0:
            if stop_event is not None and stop_event.is_set():
                try:
                    sd.stop()
                except Exception:
                    pass
                return False
            try:
                stream = sd.get_stream()
                if stream is None or not stream.active:
                    return True
            except Exception:
                pass
            time.sleep(0.02)
        return True
