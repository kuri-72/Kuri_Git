"""小72 语音助手核心：热键 → 录音 → ASR → 流式 LLM → TTS → 事件。

线程：
  hotkey   轮询全局组合键
  trigger  等触发 → 录音 → ASR → 起一个 LLM 线程
  llm-*    流式收回答，按句塞进 TTS 队列
  tts      合成、播放、推送逐字时间轴
"""
from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import dataclass

from voice.audio import Recorder
from voice.audio.vad import VadSegmenter

from .chat import ChatClient, StreamingChunker, SYSTEM_PROMPT, speakable
from .hotkey import HotkeyListener
from .tts_engines import AudioPlayer, EdgeEngine, SapiEngine, TtsEngineError, align_words
from . import settings as st


@dataclass
class TtsJob:
    turn_id: int
    start: int
    end: int
    text: str
    cancel: threading.Event
    sentinel: bool = False


class AssistantCore:
    def __init__(self, bus, settings: dict | None = None):
        self.bus = bus
        self.settings = settings or st.load()
        self.state = "idle"
        self.history: list[dict] = self._load_history()
        self.turn_seq = max([0] + [int(t.get("id", 0)) for t in self.history])
        self.active_turn_id: int | None = None
        self.cancel = threading.Event()
        self.press_event = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._tts_q: queue.Queue = queue.Queue()
        self.player = AudioPlayer()

        self.recorder = None
        self.segmenter = None
        self._rec_lock = threading.Lock()
        self.asr = None
        self.chat = None
        self.asr_ready = threading.Event()
        self.chat_ready = threading.Event()

        self._last_level = 0.0
        self.hotkey = HotkeyListener(
            get_combo=lambda: self.settings.get("hotkey"),
            on_press=self._on_hotkey,
        )
        self._threads: list[threading.Thread] = []

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        self.hotkey.start()
        self._spawn(self._load_resources)
        self._spawn(self._trigger_loop)
        self._spawn(self._tts_loop)

    def _spawn(self, fn, *args) -> None:
        t = threading.Thread(target=fn, args=args, daemon=True)
        t.start()
        self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        self.hotkey.stop()
        try:
            self.player.stop()
        except Exception:
            pass

    # ------------------------------------------------------------ 资源加载
    def _load_resources(self) -> None:
        # 录音 + VAD
        try:
            self.recorder = Recorder()
            self.segmenter = VadSegmenter()
        except Exception as e:  # noqa: BLE001
            self._toast(f"麦克风初始化失败：{e}", "error")

        # 对话
        try:
            from host.config import Config

            cfg = Config.from_env()
            self.chat = ChatClient(cfg)
            self.chat_ready.set()
            if not self.chat.ready:
                self._toast("没有配置 API key（xiao72/.env）", "warn")
        except Exception as e:  # noqa: BLE001
            self._toast(f"对话接口初始化失败：{e}", "error")

        # ASR
        try:
            from voice.asr import create_provider

            self.asr = create_provider(
                "faster-whisper", model_size="small", device="cpu", compute_type="int8",
            )
            self.asr._ensure_model()  # noqa: SLF001
            self.asr_ready.set()
            self.bus.publish({"t": "ready", "asr": True,
                              "chat": bool(self.chat and self.chat.ready)})
        except Exception as e:  # noqa: BLE001
            self._toast(f"语音识别模型加载失败：{e}", "error")

    # ------------------------------------------------------------ 历史持久化
    @staticmethod
    def _history_path():
        from .settings import settings_path

        return settings_path().with_name("assistant_history.json")

    def _load_history(self) -> list[dict]:
        try:
            p = self._history_path()
            if not p.exists():
                return []
            raw = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            out = []
            for t in raw[-50:]:
                if not isinstance(t, dict) or "id" not in t:
                    continue
                out.append({
                    "id": int(t.get("id", 0)),
                    "q": str(t.get("q", "")),
                    "a": str(t.get("a", "")),
                    "done": bool(t.get("done", False)),
                })
            return out
        except Exception:
            return []

    def _save_history(self) -> None:
        try:
            with self._lock:
                data = [dict(t) for t in self.history[-50:]]
            self._history_path().write_text(
                json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    # ------------------------------------------------------------ 小工具
    def _toast(self, text: str, level: str = "info") -> None:
        self.bus.publish({"t": "toast", "text": text, "level": level})

    def _set_state(self, v: str) -> None:
        if v != self.state:
            self.state = v
            self.bus.publish({"t": "state", "v": v})

    def _on_hotkey(self) -> None:
        self.press_event.set()

    def _ensure_recorder(self):
        if self.recorder is None:
            with self._rec_lock:
                if self.recorder is None:
                    self.recorder = Recorder()
                    self.segmenter = self.segmenter or VadSegmenter()
            if self.recorder is None:
                raise RuntimeError("录音器不可用")
        return self.recorder

    # ------------------------------------------------------------ 触发主循环
    def _trigger_loop(self) -> None:
        while not self._stop.is_set():
            if not self.press_event.wait(0.2):
                continue
            self.press_event.clear()
            if self._stop.is_set():
                break
            try:
                self._cancel_active()
                self._one_turn()
            except Exception as e:  # noqa: BLE001
                self._toast(f"出错了：{e}", "error")
                self._set_state("idle")

    def _one_turn(self) -> None:
        self._set_state("listening")
        try:
            rec = self._ensure_recorder()
        except Exception as e:  # noqa: BLE001
            self._toast(f"麦克风不可用：{e}", "error")
            self._set_state("idle")
            return

        self.cancel = threading.Event()
        cancel = self.cancel

        if not self.asr_ready.wait(30.0):
            self._toast("语音识别还在加载，请稍后再试", "error")
            self._set_state("idle")
            return

        def on_level(v: float) -> None:
            now = time.time()
            if now - self._last_level > 0.05:
                self._last_level = now
                self.bus.publish({"t": "level", "v": round(min(1.0, float(v) * 6.0), 3)})

        audio = rec.record_utterance(
            segmenter=self.segmenter,
            timeout=40.0,
            stop_when=self.hotkey.held,
            silence_end_ms=int(self.settings.get("silence_end_ms", 900)),
            max_utterance_ms=int(self.settings.get("max_utterance_ms", 20000)),
            on_level=on_level,
            no_speech_ms=5000,
            tail_ms=250,
        )
        self.bus.publish({"t": "level", "v": 0.0})
        if cancel.is_set():
            return
        if audio is None or len(audio) < 1600:
            self._toast("没听到声音", "info")
            self._set_state("idle")
            return

        self._set_state("thinking")
        try:
            res = self.asr.transcribe(audio)
            text = (res.text or "").strip()
        except Exception as e:  # noqa: BLE001
            self._toast(f"识别失败：{e}", "error")
            self._set_state("idle")
            return
        if not text:
            self._toast("没听清，再说一次", "info")
            self._set_state("idle")
            return
        self._start_turn(text)

    # ------------------------------------------------------------ 对话
    def _start_turn(self, text: str) -> None:
        with self._lock:
            self.turn_seq += 1
            tid = self.turn_seq
            turn = {"id": tid, "q": text, "a": "", "done": False}
            self.history.append(turn)
            msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
            for t in self.history[-9:]:
                msgs.append({"role": "user", "content": t["q"]})
                if t.get("a"):
                    msgs.append({"role": "assistant", "content": t["a"]})
            self.active_turn_id = tid

        self.cancel = threading.Event()
        cancel = self.cancel
        self.bus.publish({"t": "user", "id": tid, "text": text})
        self._set_state("thinking")
        self._spawn(self._llm_loop, tid, turn, msgs, cancel)

    def _llm_loop(self, tid: int, turn: dict, messages: list, cancel: threading.Event) -> None:
        chunker = StreamingChunker(max_len=60)
        try:
            if self.chat is None or not self.chat.ready:
                raise RuntimeError("没有可用的对话接口（检查 API key）")
            for delta in self.chat.stream(messages, cancel_event=cancel):
                if cancel.is_set():
                    return
                if not delta:
                    continue
                turn["a"] += delta
                self.bus.publish({"t": "delta", "id": tid, "text": delta})
                for (s, e, chunk) in chunker.feed(delta):
                    if speakable(chunk):
                        self._tts_q.put(TtsJob(tid, s, e, chunk, cancel))
            if not cancel.is_set():
                for (s, e, chunk) in chunker.flush():
                    if speakable(chunk):
                        self._tts_q.put(TtsJob(tid, s, e, chunk, cancel))
        except Exception as e:  # noqa: BLE001
            if not cancel.is_set():
                self._toast(f"接口出错：{e}", "error")
        finally:
            if not cancel.is_set():
                self.bus.publish({"t": "llm_done", "id": tid})
            self._save_history()
            self._tts_q.put(TtsJob(tid, -1, -1, "", cancel, sentinel=True))

    def _tts_loop(self) -> None:
        while not self._stop.is_set():
            job = self._tts_q.get()
            if job.sentinel:
                if not job.cancel.is_set() and self.active_turn_id == job.turn_id:
                    self._mark_done(job.turn_id)
                continue
            if job.cancel.is_set():
                continue
            try:
                self._speak_job(job)
            except Exception as e:  # noqa: BLE001
                if not job.cancel.is_set():
                    self._toast(f"语音播放失败：{e}", "error")

    def _mark_done(self, tid: int) -> None:
        with self._lock:
            for t in self.history:
                if t["id"] == tid:
                    t["done"] = True
                    break
        self.bus.publish({"t": "done", "id": tid})
        self._save_history()
        self._set_state("idle")

    def _make_engine(self):
        kind = self.settings.get("tts_engine", "edge")
        if kind == "sapi":
            return SapiEngine(rate=self.settings.get("tts_rate", 0),
                              volume=self.settings.get("tts_volume", 0))
        if kind == "none":
            raise TtsEngineError("TTS 已关闭")
        return EdgeEngine(
            voice=self.settings.get("tts_voice") or "zh-CN-XiaoxiaoNeural",
            rate=self.settings.get("tts_rate", 0),
            volume=self.settings.get("tts_volume", 0),
        )

    def _synth(self, text: str, cancel: threading.Event):
        engine = self._make_engine()
        try:
            return engine.synthesize(text)
        except Exception as e:  # noqa: BLE001
            if engine.name != "edge" or not self.settings.get("tts_fallback", True):
                raise
            if cancel.is_set():
                raise
            self._toast("在线语音失败，改用系统语音兜底", "warn")
            fallback = SapiEngine(rate=self.settings.get("tts_rate", 0),
                                  volume=self.settings.get("tts_volume", 0))
            return fallback.synthesize(text)

    def _speak_job(self, job: TtsJob) -> None:
        result = self._synth(job.text, job.cancel)
        if result is None or job.cancel.is_set():
            return
        segments = align_words(job.text, result.words)
        dur_ms = int(round(len(result.samples) / float(result.sr or 24000) * 1000))

        try:
            from voice.audio.devices import resolve_output

            device = resolve_output(self.settings.get("output_device") or None)
        except Exception:
            device = None

        if self.state != "speaking":
            self._set_state("speaking")
        t0 = (time.time() + 0.03) * 1000.0
        self.bus.publish({
            "t": "tts_start",
            "id": job.turn_id,
            "s": job.start,
            "e": job.end,
            "t0": t0,
            "dur": dur_ms,
            "segments": segments,
        })
        self.player.play(result.samples, result.sr, device, stop_event=job.cancel)
        if not job.cancel.is_set():
            self.bus.publish({"t": "tts_end", "id": job.turn_id, "s": job.start, "e": job.end})

    # ------------------------------------------------------------ 打断 / 外部接口
    def _cancel_active(self) -> None:
        with self._lock:
            self.active_turn_id = None
        self.cancel.set()
        try:
            self.player.stop()
        except Exception:
            pass
        while True:
            try:
                self._tts_q.get_nowait()
            except queue.Empty:
                break

    def apply_settings(self, patch: dict) -> dict:
        self.settings = st.save(patch)
        return self.settings

    def ask_text(self, text: str) -> bool:
        text = (text or "").strip()
        if not text:
            return False
        self._cancel_active()
        self._start_turn(text)
        return True

    def clear_history(self) -> None:
        with self._lock:
            self.history.clear()
        try:
            self._history_path().unlink(missing_ok=True)
        except Exception:
            pass
        self.bus.publish({"t": "reset"})

    def snapshot_history(self) -> list[dict]:
        with self._lock:
            return [{"id": t["id"], "q": t["q"], "a": t["a"], "done": t.get("done", False)}
                    for t in self.history]
