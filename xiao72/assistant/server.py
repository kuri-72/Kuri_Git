"""本地 HTTP + SSE 服务（只绑 127.0.0.1）。"""
from __future__ import annotations

import json
import logging
import queue
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context


def _sse(event: dict) -> str:
    return "data: %s\n\n" % json.dumps(event, ensure_ascii=False)


def create_app(runtime) -> Flask:
    here = Path(__file__).resolve().parent
    app = Flask(__name__, static_folder=str(here / "web"), static_url_path="/static")
    app.config["JSON_AS_ASCII"] = False
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    core = runtime._core
    bus = core.bus

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/events")
    def events():
        def gen():
            q = bus.subscribe()
            try:
                yield _sse({"t": "hello"})
                yield _sse({"t": "history", "turns": core.snapshot_history()})
                yield _sse({"t": "payload", "payload": runtime.settings_payload()})
                yield _sse({"t": "state", "v": core.state})
                yield _sse({"t": "ready", "asr": core.asr_ready.is_set(),
                            "chat": bool(core.chat and core.chat.ready)})
                for e in bus.snapshot():
                    if e.get("t") != "state":
                        yield _sse(e)
                while True:
                    try:
                        e = q.get(timeout=15)
                        yield _sse(e)
                    except queue.Empty:
                        yield ": ping\n\n"
            finally:
                bus.unsubscribe(q)

        return Response(
            stream_with_context(gen()),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/settings")
    def get_settings():
        return jsonify(runtime.settings_payload())

    @app.post("/api/settings")
    def post_settings():
        patch = request.get_json(force=True, silent=True) or {}
        runtime.apply_settings(patch)
        return jsonify(runtime.settings_payload())

    @app.post("/api/clear")
    def clear():
        core.clear_history()
        return jsonify({"ok": True})

    @app.post("/api/ask")
    def ask():
        data = request.get_json(force=True, silent=True) or {}
        text = (data.get("text") or "").strip()
        if not text:
            return jsonify({"ok": False, "error": "empty"}), 400
        core.ask_text(text)
        return jsonify({"ok": True})

    return app
