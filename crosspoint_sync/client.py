"""HTTP client for CrossPoint Sync with stock KOSync fallback."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .hashing import normalize_md5_hex

DEFAULT_SERVER_URL = "https://sync.crosspointreader.com"
DEFAULT_TIMEOUT = 30
DEFAULT_PAGE_LIMIT = 500
USER_AGENT = "calibre-crosspoint-sync/1.0.0"


class CrossPointSyncError(Exception):
    """Base exception for CrossPoint Sync API errors."""


class AuthenticationError(CrossPointSyncError):
    """Raised when credentials are rejected (HTTP 401/403)."""


class EndpointNotSupportedError(CrossPointSyncError):
    """Raised when the CrossPoint v1 bulk endpoint is not supported (stock KOSync)."""


@dataclass(frozen=True)
class ProgressRecord:
    """Normalized reading progress record returned by CrossPoint Sync or KOSync."""

    document: str
    percentage: float = 0.0
    progress: str = ""
    device: str = ""
    device_id: str = ""
    timestamp: Optional[int] = None
    title: str = ""
    author: str = ""
    filename: str = ""
    status: str = ""
    status_at: Optional[int] = None
    page_count: Optional[int] = None

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> Optional["ProgressRecord"]:
        """Parse a server JSON object into a ProgressRecord, or None if empty/invalid."""
        if not isinstance(data, dict) or not data:
            return None
        doc = normalize_md5_hex(data.get("document"))
        if not doc:
            return None

        raw_pct = data.get("percentage")
        try:
            pct = float(raw_pct) if raw_pct is not None else 0.0
        except (TypeError, ValueError):
            pct = 0.0

        def _opt_int(val: Any) -> Optional[int]:
            if val is None or val == "":
                return None
            try:
                return int(float(val))
            except (TypeError, ValueError):
                return None

        def _str(val: Any) -> str:
            return str(val).strip() if val is not None else ""

        return cls(
            document=doc,
            percentage=pct,
            progress=_str(data.get("progress")),
            device=_str(data.get("device")),
            device_id=_str(data.get("device_id")),
            timestamp=_opt_int(data.get("timestamp")),
            title=_str(data.get("title")),
            author=_str(data.get("author")),
            filename=_str(data.get("filename")),
            status=_str(data.get("status")),
            status_at=_opt_int(data.get("status_at")),
            page_count=_opt_int(data.get("page_count")),
        )


def normalize_server_url(server_url: str) -> str:
    """Normalize a configured server URL, removing trailing slashes."""
    url = (server_url or DEFAULT_SERVER_URL).strip().rstrip("/")
    if not url:
        url = DEFAULT_SERVER_URL
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


class CrossPointSyncClient:
    """Standard-library HTTP client for CrossPoint Sync and KOSync servers."""

    def __init__(
        self,
        server_url: str,
        username: str,
        auth_key: str,
        timeout: int = DEFAULT_TIMEOUT,
        opener: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.server_url = normalize_server_url(server_url)
        self.username = (username or "").strip()
        self.auth_key = normalize_md5_hex(auth_key) or ""
        self.timeout = max(1, int(timeout))
        self._opener = opener or urllib.request.urlopen

    def _auth_headers(self) -> dict[str, str]:
        if not self.username or not self.auth_key:
            raise AuthenticationError("Username and password/auth key are required.")
        return {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "x-auth-user": self.username,
            "x-auth-key": self.auth_key,
        }

    def _get_json(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        url = f"{self.server_url}{path}"
        if params:
            query = urllib.parse.urlencode(
                {k: v for k, v in params.items() if v is not None}
            )
            if query:
                url = f"{url}?{query}"

        req = urllib.request.Request(url, headers=self._auth_headers(), method="GET")
        try:
            with self._opener(req, timeout=self.timeout) as resp:
                status = getattr(resp, "status", 200)
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace").strip()
            except Exception:
                pass
            if exc.code in (401, 403):
                raise AuthenticationError(
                    f"Authentication failed (HTTP {exc.code}). Check username and password."
                ) from exc
            if exc.code in (404, 405, 501):
                raise EndpointNotSupportedError(
                    f"Endpoint {path} not supported (HTTP {exc.code})."
                ) from exc
            detail = f": {body}" if body else ""
            raise CrossPointSyncError(f"Server returned HTTP {exc.code}{detail}") from exc
        except urllib.error.URLError as exc:
            raise CrossPointSyncError(
                f"Could not connect to {self.server_url}: {exc.reason}"
            ) from exc
        except TimeoutError as exc:
            raise CrossPointSyncError(
                f"Connection to {self.server_url} timed out after {self.timeout}s."
            ) from exc
        except OSError as exc:
            raise CrossPointSyncError(f"Network error: {exc}") from exc

        if status in (401, 403):
            raise AuthenticationError(f"Authentication failed (HTTP {status}).")

        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CrossPointSyncError(f"Invalid JSON response from {path}: {exc}") from exc

    def verify_auth(self) -> bool:
        """Verify credentials via GET /users/auth."""
        data = self._get_json("/users/auth")
        if isinstance(data, dict) and data.get("authorized") == "OK":
            return True
        raise AuthenticationError("Unexpected response from /users/auth.")

    def list_all_progress(
        self,
        limit: int = DEFAULT_PAGE_LIMIT,
        max_pages: int = 200,
    ) -> list[ProgressRecord]:
        """Fetch all reading progress via paginated GET /api/v1/progress."""
        records: list[ProgressRecord] = []
        cursor: Optional[str] = None
        seen_cursors: set[str] = set()

        for _ in range(max_pages):
            params: dict[str, Any] = {"limit": limit}
            if cursor is not None:
                params["cursor"] = cursor

            payload = self._get_json("/api/v1/progress", params=params)
            if not isinstance(payload, dict) or "items" not in payload:
                raise EndpointNotSupportedError(
                    "Server response from /api/v1/progress is missing 'items'."
                )

            items = payload.get("items") or []
            if not isinstance(items, list):
                raise CrossPointSyncError("Invalid 'items' field in /api/v1/progress.")

            for raw_item in items:
                record = ProgressRecord.from_api_dict(raw_item)
                if record is not None:
                    records.append(record)

            next_cursor = payload.get("next")
            if not next_cursor:
                break
            next_cursor_str = str(next_cursor)
            if next_cursor_str in seen_cursors:
                break
            seen_cursors.add(next_cursor_str)
            cursor = next_cursor_str

        return records

    def get_document_progress(self, document_hash: str) -> Optional[ProgressRecord]:
        """Fetch a single document's progress via stock KOSync GET /syncs/progress/{doc}."""
        doc = normalize_md5_hex(document_hash)
        if not doc:
            return None
        try:
            data = self._get_json(f"/syncs/progress/{urllib.parse.quote(doc, safe='')}")
        except EndpointNotSupportedError:
            return None
        if not isinstance(data, dict) or not data:
            return None
        # Some KOSync servers omit 'document' in the response body when querying by hash.
        if "document" not in data:
            data = dict(data, document=doc)
        return ProgressRecord.from_api_dict(data)
