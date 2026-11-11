"""Minimal, read-only RWS 2.0 client for OmniCore / RobotWare 7.

Only GET requests are issued; the application never writes to the controller.
A new session is opened for each operation (``with RwsClient(cfg) as rws: ...``) and is
logged out afterwards, because OmniCore limits the number of concurrent RWS sessions.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from ..config import ControllerConfig

ACCEPT = "application/hal+json;v=2.0"


class RwsError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def find_key(obj: Any, key: str) -> Any:
    """Return the first value stored under ``key`` anywhere in a nested JSON structure."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = find_key(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_key(v, key)
            if found is not None:
                return found
    return None


def state_items(data: Any) -> list[dict]:
    """RWS 2.0 responses carry their payload in a 'state' (or embedded 'resources') list."""
    if isinstance(data, dict):
        for key in ("state", "resources"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
        emb = data.get("_embedded")
        if isinstance(emb, dict):
            return state_items(emb)
    return []


class RwsClient:
    def __init__(self, cfg: ControllerConfig, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self._client = httpx.Client(
            base_url=cfg.base_url,
            auth=httpx.BasicAuth(cfg.username, cfg.password),
            headers={"Accept": ACCEPT},
            verify=cfg.verify_tls,
            timeout=cfg.timeout_s,
            transport=transport,
        )

    # ----------------------------------------------------------------- lifecycle
    def __enter__(self) -> "RwsClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        try:
            if self._client.cookies:
                self._client.get("/logout")
        except httpx.HTTPError:
            pass
        finally:
            self._client.close()

    # ------------------------------------------------------------------ requests
    def get_json(self, path: str) -> Any:
        try:
            r = self._client.get(path)
            if r.status_code == 401 and self._client.cookies:
                # Session expired: drop cookies and authenticate again.
                self._client.cookies.clear()
                r = self._client.get(path)
        except httpx.ConnectError as exc:
            raise RwsError(f"Cannot connect to {self.cfg.base_url}: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise RwsError(f"Timeout connecting to {self.cfg.base_url}") from exc
        except httpx.HTTPError as exc:
            raise RwsError(f"HTTP error: {exc}") from exc

        if r.status_code == 401:
            raise RwsError("Authentication failed (check user name and password)", 401)
        if r.status_code == 403:
            raise RwsError("Access denied (user lacks the required grants)", 403)
        if r.status_code == 404:
            raise RwsError(f"Not found: {path}", 404)
        if r.status_code >= 400:
            detail = ""
            try:
                detail = str(find_key(r.json(), "msg") or find_key(r.json(), "message") or "")
            except ValueError:
                detail = r.text[:200]
            raise RwsError(f"RWS error {r.status_code} for {path}: {detail}", r.status_code)
        if not r.content:
            return {}
        try:
            return r.json()
        except ValueError as exc:
            raise RwsError(f"Unexpected non-JSON response for {path}") from exc

    # ------------------------------------------------------------------ RWS API
    def system_info(self) -> dict:
        data = self.get_json("/rw/system")
        info: dict[str, Any] = {}
        for item in state_items(data):
            for k in ("name", "rwversion", "rwversionname", "sysid", "date", "description"):
                if k in item and k not in info:
                    info[k] = item[k]
        return info

    @staticmethod
    def _symbol_path(task: str, module: str, name: str) -> str:
        return "/rw/rapid/symbol/RAPID/" + "/".join(quote(p, safe="") for p in (task, module, name))

    def symbol_properties(self, task: str, module: str, name: str) -> dict:
        data = self.get_json(self._symbol_path(task, module, name) + "/properties")
        items = state_items(data)
        return items[0] if items else (data if isinstance(data, dict) else {})

    def read_symbol(self, task: str, module: str, name: str) -> str:
        data = self.get_json(self._symbol_path(task, module, name) + "/data")
        value = find_key(data, "value")
        if value is None:
            raise RwsError(f"No value returned for {task}/{module}/{name}")
        return str(value)

    def read_array_element(self, task: str, module: str, name: str, index: int) -> str:
        """Read one element of a RAPID array (1-based index). Fallback for large arrays."""
        return self.read_symbol(task, module, f"{name}{{{index}}}")
