"""Unit tests for Calibre column value formatting and sync engine orchestration."""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from crosspoint_sync.client import CrossPointSyncClient, ProgressRecord
from crosspoint_sync.formatter import (
    ColumnMapping,
    ColumnSpec,
    build_column_updates,
    diff_column_updates,
    format_percentage,
    format_status,
    format_timestamp,
)
from crosspoint_sync.hashing import partial_md5
from crosspoint_sync.matcher import CalibreBook
from crosspoint_sync.sync_engine import run_sync


class _FakeResponse:
    def __init__(self, payload: Any, status: int = 200) -> None:
        self.status = status
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_format_percentage_int_and_float_and_clamping() -> None:
    assert format_percentage(0.4567, "float") == 45.67
    assert format_percentage(0.4567, "int") == 46
    assert format_percentage(-0.2, "float") == 0.0
    assert format_percentage(1.5, "int") == 100


@pytest.mark.parametrize(
    "number_format",
    ["{0:.0%}", "{0:.1%}", "{0:%}", "{:.0%}", "Progress: {0:5.1%}"],
)
def test_format_percentage_float_with_python_percent_specifier_stores_fraction(
    number_format: str,
) -> None:
    assert format_percentage(0.48674, "float", number_format) == 0.4867
    assert format_percentage(1.0, "float", number_format) == 1.0
    assert format_percentage(1.5, "float", number_format) == 1.0
    assert format_percentage(-0.1, "float", number_format) == 0.0


@pytest.mark.parametrize(
    "number_format",
    ["", "{0:.0f}%", "{0}%", "{0:.1f} %"],
)
def test_format_percentage_float_with_literal_percent_or_empty_stores_0_to_100(
    number_format: str,
) -> None:
    assert format_percentage(0.48674, "float", number_format) == 48.67
    assert format_percentage(1.0, "float", number_format) == 100.0


@pytest.mark.parametrize(
    "number_format",
    ["", "{0:.0%}", "{0}%", "{0:d}%"],
)
def test_format_percentage_int_always_stores_0_to_100(number_format: str) -> None:
    assert format_percentage(0.48674, "int", number_format) == 49
    assert format_percentage(1.0, "int", number_format) == 100


def test_build_column_updates_respects_percent_number_format() -> None:
    mapping = ColumnMapping(
        percent=ColumnSpec("#percentread", "float", number_format="{0:.0%}")
    )
    record = ProgressRecord(document="a" * 32, percentage=0.4867)
    assert build_column_updates(record, mapping) == {"#percentread": 0.4867}


def test_format_status_from_server_and_percentage_and_enum() -> None:
    rec_finished = ProgressRecord(document="1" * 32, percentage=0.5, status="completed")
    assert format_status(rec_finished) == "Finished"
    assert format_status(rec_finished, permitted_values=("unread", "reading", "finished")) == "finished"

    rec_pct_unread = ProgressRecord(document="2" * 32, percentage=0.0, status="")
    rec_pct_reading = ProgressRecord(document="3" * 32, percentage=0.35, status="")
    rec_pct_done = ProgressRecord(document="4" * 32, percentage=0.995, status="")

    assert format_status(rec_pct_unread) == "Unread"
    assert format_status(rec_pct_reading) == "Reading"
    assert format_status(rec_pct_done) == "Finished"


def test_format_timestamp() -> None:
    assert format_timestamp(None) is None
    assert format_timestamp(0) is None
    dt = format_timestamp(1700000000)
    assert dt == datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)


def test_build_and_diff_column_updates() -> None:
    mapping = ColumnMapping(
        percent=ColumnSpec("#cp_pct", "float"),
        status=ColumnSpec("#cp_status", "text"),
        last_read=ColumnSpec("#cp_last_read", "datetime"),
        device=ColumnSpec("#cp_device", "text"),
        progress=ColumnSpec("#cp_progress", "text"),
        doc_hash=ColumnSpec("#cp_hash", "text"),
    )
    record = ProgressRecord(
        document="f" * 32,
        percentage=0.5,
        status="reading",
        timestamp=1700000000,
        device="CrossPoint X4",
        progress="/body/p[10]",
    )

    proposed = build_column_updates(record, mapping)
    assert proposed == {
        "#cp_pct": 50.0,
        "#cp_status": "Reading",
        "#cp_last_read": datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc),
        "#cp_device": "CrossPoint X4",
        "#cp_progress": "/body/p[10]",
        "#cp_hash": "f" * 32,
    }

    # Identical existing values produce empty diff (even with naive UTC datetime)
    existing = dict(proposed)
    existing["#cp_last_read"] = datetime(2023, 11, 14, 22, 13, 20)
    assert diff_column_updates(existing, proposed) == {}

    # Changed percentage produces only the changed key
    existing["#cp_pct"] = 25.0
    assert diff_column_updates(existing, proposed) == {"#cp_pct": 50.0}


def test_run_sync_bulk_api_end_to_end(tmp_path: Path) -> None:
    epub1 = tmp_path / "book1.epub"
    epub1.write_bytes(b"book one bytes")
    hash1 = partial_md5(epub1)

    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        return _FakeResponse(
            {
                "items": [
                    {
                        "document": hash1,
                        "title": "Book One",
                        "author": "Author A",
                        "percentage": 0.72,
                        "device": "X4",
                        "timestamp": 1700000000,
                        "status": "reading",
                    },
                    {
                        "document": "9" * 32,
                        "title": "Book Two",
                        "author": "Author B",
                        "percentage": 1.0,
                        "device": "X4",
                        "timestamp": 1700000500,
                        "status": "finished",
                    },
                ],
                "next": None,
            }
        )

    client = CrossPointSyncClient("https://sync.crosspointreader.com", "user", "a" * 32, opener=opener)
    mapping = ColumnMapping(
        percent=ColumnSpec("#pct", "int"),
        status=ColumnSpec("#status", "text"),
        doc_hash=ColumnSpec("#hash", "text"),
    )
    books = [
        CalibreBook(
            book_id=10,
            title="Book One",
            authors=("Author A",),
            format_paths=(("EPUB", str(epub1)),),
        ),
        CalibreBook(
            book_id=11,
            title="Book Two",
            authors=("Author B",),
            existing_values={"#pct": 100, "#status": "Finished", "#hash": "9" * 32},
        ),
        CalibreBook(book_id=12, title="Unmatched Book", authors=("Author C",)),
    ]

    progress_events: list[tuple[float, str]] = []
    report = run_sync(
        client=client,
        books=books,
        mapping=mapping,
        progress_callback=lambda frac, msg: progress_events.append((frac, msg)),
    )

    assert report.used_kosync_fallback is False
    assert report.server_records_fetched == 2
    assert report.matched_count == 2
    assert report.updated_count == 1
    assert report.unchanged_count == 1
    assert report.unmatched_count == 1
    assert report.error_count == 0
    assert report.field_updates == {
        "#pct": {10: 72},
        "#status": {10: "Reading"},
        "#hash": {10: hash1},
    }
    assert report.updated_book_ids == {10}
    assert progress_events[-1][0] == 1.0


def test_run_sync_falls_back_to_kosync_on_404(tmp_path: Path) -> None:
    epub = tmp_path / "fallback.epub"
    epub.write_bytes(b"fallback epub content")
    doc_hash = partial_md5(epub)

    def opener(req: Any, timeout: int = 30) -> _FakeResponse:
        if "/api/v1/progress" in req.full_url:
            raise urllib.error.HTTPError(
                url=req.full_url,
                code=404,
                msg="Not Found",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b"Not Found"),
            )
        if req.full_url.endswith(f"/syncs/progress/{doc_hash}"):
            return _FakeResponse(
                {
                    "document": doc_hash,
                    "percentage": 0.88,
                    "device": "KOReader",
                    "timestamp": 1700001000,
                }
            )
        return _FakeResponse({})

    client = CrossPointSyncClient("https://kosync.local", "user", "a" * 32, opener=opener)
    mapping = ColumnMapping(percent=ColumnSpec("#pct", "float"))
    books = [
        CalibreBook(
            book_id=20,
            title="Fallback Book",
            format_paths=(("EPUB", str(epub)),),
        )
    ]

    report = run_sync(client=client, books=books, mapping=mapping)
    assert report.used_kosync_fallback is True
    assert report.matched_count == 1
    assert report.updated_count == 1
    assert report.field_updates == {"#pct": {20: 88.0}}
