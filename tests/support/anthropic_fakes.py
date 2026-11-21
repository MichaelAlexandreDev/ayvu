"""A fake Anthropic server for the ``remote`` policy (#381): only ``HTTPAdapter.send`` is replaced.

The production adapter, composition, consent store and LLM core all run. ``AnthropicWire`` answers
``/v1/messages``, ``/v1/messages/count_tokens`` and ``/v1/models/{id}`` like the API, records every request it
was handed, and lets a test script a failure for the next calls. No real key, no network.
"""
from __future__ import annotations

import json

import pytest
import requests
from requests.adapters import HTTPAdapter

KEY = "sk-ant-test-not-a-key"
MODEL = "claude-sonnet-5-5"
HOST = "api.anthropic.com"
USAGE = {"input_tokens": 100, "output_tokens": 40, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 7}


def translated(text):
    return f"PT[{text}]"


def message(body, *, model=None, stop="end_turn", usage=None, text=None, content=None):
    if content is None:
        segments = json.loads(body["messages"][0]["content"])["segments"]
        text = text if text is not None else json.dumps({"translations": [
            {"id": item["id"], "text": translated(item["text"])} for item in segments]})
        content = [{"type": "text", "text": text}]
    return {"id": "msg_test", "type": "message", "role": "assistant", "model": model or body["model"],
            "content": content, "stop_reason": stop, "usage": dict(usage or USAGE)}


class AnthropicWire:
    """``script`` holds one step per next ``/v1/messages`` call: ``(status, payload, headers)`` or a callable of the body."""

    def __init__(self):
        self.requests: list[dict] = []
        self.script: list = []
        self.model_status = 200
        self.model_limits = {"max_input_tokens": 1_000_000, "max_tokens": 64_000}
        self.count_status = 200
        self.canonical = {}  # alias -> the canonical id the API resolves it to

    def paths(self, path):
        return [item for item in self.requests if item["path"] == path]

    @property
    def messages(self):
        return self.paths("/v1/messages")

    def __call__(self, adapter, request, **kwargs):
        body = json.loads(request.body) if request.body else None
        path = request.url.split(HOST, 1)[-1] if HOST in request.url else request.url
        self.requests.append({"url": request.url, "path": path, "method": request.method,
                              "headers": dict(request.headers), "body": body, "proxies": kwargs.get("proxies"),
                              "verify": kwargs.get("verify")})
        status, payload, headers = self.answer(path, request.method, body)
        response = requests.Response()
        response.status_code, response.url, response.request = status, request.url, request
        response.headers.update(headers)
        response._content = json.dumps(payload).encode()
        return response

    def answer(self, path, method, body):
        if path.startswith("/v1/models/"):
            if self.model_status != 200:
                return self.model_status, {"type": "error", "error": {"type": "x", "message": "m"}}, {}
            asked = path.rsplit("/", 1)[-1]
            return 200, {"id": self.canonical.get(asked, asked), **self.model_limits}, {}
        if path == "/v1/messages/count_tokens":
            return self.count_status, {"input_tokens": 321}, {}
        if self.script:
            step = self.script.pop(0)
            step = step(body) if callable(step) else step
            return step
        return 200, message(body, model=self.canonical.get(body["model"])), {}


@pytest.fixture
def anthropic_wire(monkeypatch):
    fake = AnthropicWire()
    monkeypatch.setattr(HTTPAdapter, "send", lambda adapter, request, **kwargs: fake(adapter, request, **kwargs))
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    for name in ("ANTHROPIC_BASE_URL", "HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    return fake
