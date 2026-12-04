"""Unit tests for CrossPointSyncClient (auth, pagination, errors, KOSync fallback)."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.parse
from typing import Any

import pytest

from crosspoint_sync.client import (
    AuthenticationError,
    CrossPointSyncClient,
    CrossPointSyncError,
    EndpointNotSupportedError,
    normalize_server_url,
)
from crosspoint_sync.hashing import password_md5


class _FakeResponse:
    def __init__(self, payload: Any, status: int = 200) -> None:
        self.status = status
        self._body = (
            payload.encode("utf-8")
            if isinstance(payload, str)
            else json.dumps(payload).encode("utf-8")
        )

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _http_error(url: str, code: int, body: str = "") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url=url,
        code=code,
        msg=f"HTTP {code}",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(body.encode("utf-8")),
    )


def test_normalize_server_url() -> None:
    assert normalize_server_url("https://sync.crosspointreader.com/") == "https://sync.crosspointreader.com"
    assert normalize_server_url("sync.example.com/") == "https://sync.example.com"
    assert normalize_server_url("http://localhost:8080/") == "http://localhost:8080"


def test_verify_auth_sends_expected_headers() -> None:
    seen: list[Any] = []
    auth_key = password_md5("hunter2")

    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        seen.append((req.full_url, dict(req.header_items()), timeout))
        return _FakeResponse({"authorized": "OK"})

    client = CrossPointSyncClient(
        "https://sync.crosspointreader.com/",
        "alice",
        auth_key,
        timeout=15,
        opener=opener,
    )
    assert client.verify_auth() is True
    assert len(seen) == 1
    url, headers, timeout = seen[0]
    assert url == "https://sync.crosspointreader.com/users/auth"
    lower_headers = {k.lower(): v for k, v in headers.items()}
    assert lower_headers["x-auth-user"] == "alice"
    assert lower_headers["x-auth-key"] == auth_key
    assert timeout == 15


def test_verify_auth_401_raises_authentication_error() -> None:
    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        raise _http_error(req.full_url, 401, '{"message":"Unauthorized"}')

    client = CrossPointSyncClient("https://sync.crosspointreader.com", "alice", "a" * 32, opener=opener)
    with pytest.raises(AuthenticationError):
        client.verify_auth()


def test_list_all_progress_paginates_cursors() -> None:
    requests_made: list[str] = []
    doc1 = "1" * 32
    doc2 = "2" * 32

    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        requests_made.append(req.full_url)
        parsed = urllib.parse.urlparse(req.full_url)
        qs = urllib.parse.parse_qs(parsed.query)
        if "cursor" not in qs:
            return _FakeResponse(
                {
                    "items": [
                        {
                            "document": doc1,
                            "title": "Dune",
                            "author": "Frank Herbert",
                            "filename": "dune.epub",
                            "percentage": 0.42,
                            "progress": "/body/p[12]",
                            "device": "CrossPoint X4",
                            "device_id": "dev-1",
                            "timestamp": 1700000100,
                            "status": "reading",
                        }
                    ],
                    "next": "cursor-page-2",
                }
            )
        assert qs["cursor"] == ["cursor-page-2"]
        return _FakeResponse(
            {
                "items": [
                    {
                        "document": doc2,
                        "title": "Foundation",
                        "author": "Isaac Asimov",
                        "percentage": 1.0,
                        "timestamp": 1700000200,
                        "status": "finished",
                    }
                ],
                "next": None,
            }
        )

    client = CrossPointSyncClient("https://sync.crosspointreader.com", "alice", "a" * 32, opener=opener)
    records = client.list_all_progress(limit=500)

    assert len(records) == 2
    assert [r.document for r in records] == [doc1, doc2]
    assert records[0].title == "Dune"
    assert records[0].percentage == pytest.approx(0.42)
    assert records[1].status == "finished"
    assert len(requests_made) == 2


def test_list_all_progress_404_raises_endpoint_not_supported() -> None:
    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        raise _http_error(req.full_url, 404, "Not Found")

    client = CrossPointSyncClient("https://kosync.local", "alice", "a" * 32, opener=opener)
    with pytest.raises(EndpointNotSupportedError):
        client.list_all_progress()


def test_get_document_progress_kosync_empty_and_populated() -> None:
    doc_found = "b" * 32
    doc_missing = "c" * 32

    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        if req.full_url.endswith(doc_found):
            return _FakeResponse(
                {
                    "progress": "/body/div[2]/p[5]",
                    "percentage": 0.65,
                    "device": "Kobo Clara",
                    "device_id": "kobo-1",
                    "timestamp": 1700000500,
                }
            )
        return _FakeResponse({})

    client = CrossPointSyncClient("https://kosync.local", "alice", "a" * 32, opener=opener)
    missing = client.get_document_progress(doc_missing)
    found = client.get_document_progress(doc_found)

    assert missing is None
    assert found is not None
    assert found.document == doc_found
    assert found.percentage == pytest.approx(0.65)
    assert found.device == "Kobo Clara"


def test_network_error_raises_crosspoint_sync_error() -> None:
    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        raise urllib.error.URLError("connection refused")

    client = CrossPointSyncClient("https://sync.crosspointreader.com", "alice", "a" * 32, opener=opener)
    with pytest.raises(CrossPointSyncError, match="Could not connect"):
        client.verify_auth()
