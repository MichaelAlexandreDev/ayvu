"""The LibreTranslate wire: the HTTP session a client needs and the body of one translate request."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import requests


class HttpSession(Protocol):
    def close(self) -> None:
        pass

    def get(self, url: str, *, timeout: float, allow_redirects: bool) -> requests.Response:
        pass

    def post(self, url: str, *, json: dict[str, str], timeout: float, allow_redirects: bool) -> requests.Response:
        pass


@dataclass(frozen=True, repr=False)
class LibreTranslatePayload:
    text: str
    source: str
    target: str

    def as_json(self) -> dict[str, str]:
        return {
            "q": self.text,
            "source": self.source,
            "target": self.target,
            "format": "text",
        }
