"""对话层：DeepSeek 流式回答 + 按句切分（边收边播）。"""
from __future__ import annotations

import threading

SYSTEM_PROMPT = (
    "你是“小72”，一个通过语音和用户交流的助手。"
    "回答要自然、简洁、口语化，适合直接朗读：一般 1~3 句话，最多不超过 5 句。"
    "不要使用 Markdown 语法（不要标题、列表、加粗、代码块、表情符号、表格）。"
    "如果必须分点，用完整的短句依次说清楚。"
    "你听到的是语音转写文字，可能有错别字，请结合上下文理解，但不要编造没听清的内容。"
    "如果用户只是打招呼或闲聊，正常接话即可。"
)


class ChatClient:
    def __init__(self, cfg):
        from openai import OpenAI

        self.cfg = cfg
        self.client = OpenAI(
            api_key=cfg.api_key or "no-key",
            base_url=cfg.base_url,
            timeout=cfg.timeout,
        )
        self.model = cfg.model
        self.ready = bool(cfg.api_key)

    def stream(self, messages: list, cancel_event: threading.Event | None = None):
        if not self.ready:
            raise RuntimeError("没有配置 API key（xiao72/.env 里的 X72_API_KEY）")
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            stream=True,
            temperature=0.6,
        )
        try:
            for chunk in resp:
                if cancel_event is not None and cancel_event.is_set():
                    break
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                text = getattr(delta, "content", None)
                if text:
                    yield text
        finally:
            try:
                resp.close()
            except Exception:
                pass


_SENT_END = set("。！？!?；;\n")


class StreamingChunker:
    """把 LLM 流式文本切成句子，并给出每句在整段回答中的字符区间。

    emit 出来的 (start, end, text) 中 start/end 是相对「整段回答」的字符下标，
    这样界面才能把 TTS 的词边界对到正确的字上。
    """

    def __init__(self, max_len: int = 60):
        self.buffer = ""
        self.offset = 0
        self.max_len = max_len

    def _cut(self, s: str) -> int | None:
        for i, ch in enumerate(s):
            if ch in _SENT_END:
                return i + 1
        if len(s) >= self.max_len:
            for i in range(min(len(s), self.max_len) - 1, 0, -1):
                if s[i] in "，,、 ":
                    return i + 1
            return self.max_len
        return None

    def feed(self, delta: str) -> list[tuple[int, int, str]]:
        if not delta:
            return []
        self.buffer += delta
        out: list[tuple[int, int, str]] = []
        while True:
            cut = self._cut(self.buffer)
            if cut is None:
                break
            chunk = self.buffer[:cut]
            out.append((self.offset, self.offset + len(chunk), chunk))
            self.offset += len(chunk)
            self.buffer = self.buffer[cut:]
        return out

    def flush(self) -> list[tuple[int, int, str]]:
        if not self.buffer:
            return []
        chunk = self.buffer
        out = [(self.offset, self.offset + len(chunk), chunk)]
        self.offset += len(chunk)
        self.buffer = ""
        return out


def speakable(text: str) -> bool:
    """纯标点/空白不值得送去合成。"""
    for ch in text:
        if ch.isalnum():
            return True
        if "\u4e00" <= ch <= "\u9fff":
            return True
    return False
