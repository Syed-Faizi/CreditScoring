"""OpenAI-compatible chat client with retry, backoff and a circuit breaker."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)


class LLMUnavailable(RuntimeError):
    """The LLM cannot answer now. Callers must degrade, not fail."""


class LLMClient:
    def __init__(self, cfg: dict[str, Any], transport: httpx.BaseTransport | None = None) -> None:
        self.cfg = cfg
        self._model: str | None = cfg["model"]
        self._failures = 0
        self._open_until = 0.0
        self._lock = threading.Lock()
        # Secrets are resolved here, so the config that is audited and shown
        # by the API holds only their names.
        self._missing = [n for n in re.findall(r"\$\{(\w+)\}", cfg["base_url"]) if not os.getenv(n)]
        url = re.sub(r"\$\{(\w+)\}", lambda m: os.getenv(m.group(1)) or "missing", cfg["base_url"])
        headers = {}
        if cfg["api_key_env"]:
            key = os.getenv(cfg["api_key_env"])
            if key:
                headers["Authorization"] = f"Bearer {key}"
            else:
                self._missing.append(cfg["api_key_env"])
        self._http = httpx.Client(
            base_url=url.rstrip("/") + "/", transport=transport, headers=headers,
            timeout=httpx.Timeout(cfg["timeout"], connect=cfg["connect_timeout"]))

    def _check_circuit(self) -> None:
        if time.monotonic() < self._open_until:
            raise LLMUnavailable("circuit open after repeated failures")

    def _record(self, ok: bool) -> None:
        with self._lock:
            self._failures = 0 if ok else self._failures + 1
            if self._failures >= self.cfg["circuit_failures"]:
                self._open_until = time.monotonic() + self.cfg["circuit_reset_seconds"]
                self._failures = 0
                log.warning("LLM circuit opened")

    def _request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        if self._missing:
            raise LLMUnavailable(f"set {' and '.join(self._missing)} in .env")
        self._check_circuit()
        last: Exception | None = None
        for attempt in range(self.cfg["max_retries"] + 1):
            if attempt:
                time.sleep(self.cfg["backoff_seconds"] * 2 ** (attempt - 1))
            try:
                resp = self._http.request(method, path, **kw)
                if resp.status_code < 500 and resp.status_code != 429:
                    resp.raise_for_status()  # other 4xx: retrying will not help
                    self._record(True)
                    return resp.json()
                last = LLMUnavailable(f"HTTP {resp.status_code}")
            except httpx.HTTPStatusError:
                raise
            except (httpx.HTTPError, ValueError) as exc:
                last = exc
                if isinstance(exc, httpx.ReadTimeout):
                    break  # already waited the full timeout once
        self._record(False)
        raise LLMUnavailable(f"{type(last).__name__}: {last}") from last

    @staticmethod
    def _explain(exc: httpx.HTTPStatusError) -> str:
        code = exc.response.status_code  # never the URL: it can hold an account id
        return f"HTTP {code}" + (": check the API key and its permissions" if code in (401, 403) else "")

    def model(self) -> str:
        if self._model is None:
            try:
                data = self._request("GET", "models").get("data") or []
            except httpx.HTTPStatusError as exc:
                raise LLMUnavailable(self._explain(exc)) from exc
            if not data:
                raise LLMUnavailable("no model is loaded on the LLM server")
            self._model = data[0]["id"]
        return self._model

    def chat(self, messages: list[dict[str, str]],
             json_schema: dict[str, Any] | None = None) -> str:
        body: dict[str, Any] = {"model": self.model(), "messages": messages, "stream": False,
                                "temperature": self.cfg["temperature"],
                                "max_tokens": self.cfg["max_tokens"]}
        try:
            if json_schema is not None and self.cfg["json_schema"]:
                fmt = {"type": "json_schema",
                       "json_schema": {"name": "output", "schema": json_schema}}
                try:
                    data = self._request("POST", "chat/completions", json={**body, "response_format": fmt})
                except httpx.HTTPStatusError as exc:
                    log.info("server rejected json_schema (%s), using prompt only", exc.response.status_code)
                    data = self._request("POST", "chat/completions", json=body)
            else:
                data = self._request("POST", "chat/completions", json=body)
            text = data["choices"][0]["message"]["content"] or ""
            if not isinstance(text, str):  # some servers return parsed JSON
                text = json.dumps(text)
        except httpx.HTTPStatusError as exc:
            if self.cfg["model"] is None:
                self._model = None  # the loaded model may have changed
            raise LLMUnavailable(self._explain(exc)) from exc
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailable(f"unexpected response shape: {exc!r}") from exc
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()

    def health(self) -> dict[str, Any]:
        """One quick probe that bypasses retries and the circuit."""
        info: dict[str, Any] = {"provider": self.cfg["provider"], "model": self._model,
                                "circuit_open": time.monotonic() < self._open_until}
        if self._missing:
            return {**info, "reachable": False, "error": f"set {' and '.join(self._missing)} in .env"}
        if self.cfg["health_path"] is None:
            return {**info, "reachable": None}  # configured, but not checked
        try:
            resp = self._http.get(self.cfg["health_path"], timeout=self.cfg["connect_timeout"])
            resp.raise_for_status()
            return {**info, "reachable": True, "models": [m["id"] for m in resp.json().get("data", [])]}
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            return {**info, "reachable": False, "error": type(exc).__name__}
