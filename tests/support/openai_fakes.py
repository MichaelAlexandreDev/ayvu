"""A fake OpenAI server for the ``remote`` policy (#382): only ``HTTPAdapter.send`` is replaced.

The production adapter, composition, consent store and LLM core all run. ``OpenAiWire`` answers
``/v1/responses``, ``/v1/responses/input_tokens`` and ``/v1/models/{id}`` like the API, records every request it
was handed, and lets a test script a failure for the next calls. No real key, no network, no SDK.
"""
from __future__ import annotations

import json

import pytest
import requests
from requests.adapters import HTTPAdapter

KEY = "sk-test-not-a-key"
MODEL = "gpt-6.2-sol"
HOST = "api.openai.com"
USAGE = {"input_tokens": 105, "input_tokens_details": {"cached_tokens": 7, "cache_write_tokens": 5},
         "output_tokens": 40, "output_tokens_details": {"reasoning_tokens": 10}}
FORBIDDEN = {"temperature", "top_p", "tools", "previous_response_id", "background", "stream", "prompt_cache_key",
             "service_tier", "truncation"}


def translated(text):
    return f"PT[{text}]"


def message_output(text):
    return [{"type": "reasoning", "id": "rs_test", "summary": []},
            {"type": "message", "id": "msg_test", "role": "assistant", "status": "completed",
             "content": [{"type": "output_text", "text": text, "annotations": []}]}]


def response(body, *, model=None, status="completed", usage=None, text=None, output=None, incomplete=None):
    if output is None:
        segments = json.loads(body["input"])["segments"]
        text = text if text is not None else json.dumps({"translations": [
            {"id": item["id"], "text": translated(item["text"])} for item in segments]})
        output = message_output(text)
    return {"id": "resp_test", "object": "response", "status": status, "model": model or body["model"],
            "output": output, "incomplete_details": incomplete, "usage": dict(usage or USAGE)}


class OpenAiWire:
    """``script`` holds one step per next ``/v1/responses`` call: ``(status, payload, headers)`` or a callable of the body."""

    def __init__(self):
        self.requests: list[dict] = []
        self.script: list = []
        self.model_status = 200
        self.model_extra = {}  # e.g. {"shutdown_date": "2026-01-01"}
        self.count_status = 200
        self.snapshots = {}  # requested name -> the id the API answers with

    def paths(self, path):
        return [item for item in self.requests if item["path"] == path]

    @property
    def calls(self):
        return self.paths("/v1/responses")

    def __call__(self, adapter, request, **kwargs):
        body = json.loads(request.body) if request.body else None
        path = request.url.split(HOST, 1)[-1] if HOST in request.url else request.url
        self.requests.append({"url": request.url, "path": path, "method": request.method,
                              "headers": dict(request.headers), "body": body, "proxies": kwargs.get("proxies"),
                              "verify": kwargs.get("verify")})
        status, payload, headers = self.answer(path, body)
        reply = requests.Response()
        reply.status_code, reply.url, reply.request = status, request.url, request
        reply.headers.update(headers)
        reply._content = json.dumps(payload).encode()
        return reply

    def answer(self, path, body):
        if path.startswith("/v1/models/"):
            if self.model_status != 200:
                return self.model_status, {"error": {"message": "m", "code": "x"}}, {}
            return 200, {"id": path.rsplit("/", 1)[-1], "object": "model", "created": 1, "owned_by": "openai",
                         **self.model_extra}, {}
        if path == "/v1/responses/input_tokens":
            return self.count_status, {"object": "response.input_tokens", "input_tokens": 321}, {}
        if self.script:
            step = self.script.pop(0)
            return step(body) if callable(step) else step
        return 200, response(body, model=self.snapshots.get(body["model"])), {}


@pytest.fixture
def openai_wire(monkeypatch):
    fake = OpenAiWire()
    monkeypatch.setattr(HTTPAdapter, "send", lambda adapter, request, **kwargs: fake(adapter, request, **kwargs))
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    for name in ("OPENAI_BASE_URL", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID", "HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    return fake
