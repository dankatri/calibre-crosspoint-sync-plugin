"""Formatting CrossPoint Sync progress values for Calibre custom columns."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from .client import ProgressRecord

FINISHED_THRESHOLD = 0.99
_PERCENT_FORMAT_SPEC_RE = re.compile(r"\{[^{}]*:[^}]*%\}")

_STATUS_MAP = {
    "unread": "Unread",
    "new": "Unread",
    "to_read": "Unread",
    "to-read": "Unread",
    "reading": "Reading",
    "in_progress": "Reading",
    "in-progress": "Reading",
    "currently_reading": "Reading",
    "finished": "Finished",
    "complete": "Finished",
    "completed": "Finished",
    "read": "Finished",
    "abandoned": "Abandoned",
    "dnf": "Abandoned",
}


@dataclass(frozen=True)
class ColumnSpec:
    """Metadata describing a configured Calibre custom column."""

    lookup_name: str
    datatype: str
    permitted_values: tuple[str, ...] = ()
    number_format: str = ""


@dataclass(frozen=True)
class ColumnMapping:
    """User-configured mapping from CrossPoint Sync fields to Calibre columns."""

    percent: Optional[ColumnSpec] = None
    status: Optional[ColumnSpec] = None
    last_read: Optional[ColumnSpec] = None
    device: Optional[ColumnSpec] = None
    progress: Optional[ColumnSpec] = None
    doc_hash: Optional[ColumnSpec] = None

    def configured_columns(self) -> list[ColumnSpec]:
        """Return all non-None ColumnSpecs."""
        return [
            col
            for col in (
                self.percent,
                self.status,
                self.last_read,
                self.device,
                self.progress,
                self.doc_hash,
            )
            if col is not None and col.lookup_name
        ]


def uses_python_percent_format(number_format: str) -> bool:
    """Return True if a Calibre number_format uses Python's '%' format type (e.g. '{0:.0%}')."""
    if not number_format:
        return False
    return bool(_PERCENT_FORMAT_SPEC_RE.search(number_format))


def format_percentage(
    percentage: float,
    datatype: str,
    number_format: str = "",
) -> int | float:
    """Format a 0.0..1.0 percentage for a Calibre int or float custom column.

    Float columns formatted with Python's '%' specifier (such as '{0:.0%}' or '{0:.1%}')
    multiply the stored value by 100 on display, so they must store a 0.0..1.0 fraction.
    """
    clamped = max(0.0, min(1.0, float(percentage)))
    if datatype == "float" and uses_python_percent_format(number_format):
        return round(clamped, 4)
    scaled = clamped * 100.0
    if datatype == "int":
        return int(round(scaled))
    return round(scaled, 2)


def format_status(
    record: ProgressRecord,
    permitted_values: tuple[str, ...] = (),
) -> str:
    """Derive a reading status label from server status or percentage."""
    canonical: Optional[str] = None
    raw_status = (record.status or "").strip().lower()
    if raw_status:
        canonical = _STATUS_MAP.get(raw_status, record.status.strip())
    else:
        pct = max(0.0, min(1.0, float(record.percentage)))
        if pct <= 0.0:
            canonical = "Unread"
        elif pct >= FINISHED_THRESHOLD:
            canonical = "Finished"
        else:
            canonical = "Reading"

    if permitted_values:
        lower_map = {v.lower(): v for v in permitted_values}
        if canonical.lower() in lower_map:
            return lower_map[canonical.lower()]
        if raw_status and raw_status in lower_map:
            return lower_map[raw_status]
    return canonical


def format_timestamp(timestamp: Optional[int]) -> Optional[datetime]:
    """Convert unix seconds timestamp to a UTC timezone-aware datetime."""
    if timestamp is None or timestamp <= 0:
        return None
    try:
        return datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def format_device(record: ProgressRecord) -> Optional[str]:
    """Extract a readable device string from a ProgressRecord."""
    device = (record.device or "").strip()
    if device:
        return device
    device_id = (record.device_id or "").strip()
    return device_id or None


def build_column_updates(
    record: ProgressRecord,
    mapping: ColumnMapping,
) -> dict[str, Any]:
    """Compute a {lookup_name: value} dict of Calibre column values for a record."""
    updates: dict[str, Any] = {}

    if mapping.percent is not None:
        updates[mapping.percent.lookup_name] = format_percentage(
            record.percentage,
            mapping.percent.datatype,
            mapping.percent.number_format,
        )

    if mapping.status is not None:
        updates[mapping.status.lookup_name] = format_status(
            record,
            mapping.status.permitted_values,
        )

    if mapping.last_read is not None:
        dt = format_timestamp(record.timestamp)
        if dt is not None:
            updates[mapping.last_read.lookup_name] = dt

    if mapping.device is not None:
        device = format_device(record)
        if device is not None:
            updates[mapping.device.lookup_name] = device

    if mapping.progress is not None and record.progress:
        updates[mapping.progress.lookup_name] = record.progress

    if mapping.doc_hash is not None and record.document:
        updates[mapping.doc_hash.lookup_name] = record.document

    return updates


def values_equal(old_value: Any, new_value: Any) -> bool:
    """Compare existing Calibre column value with a newly formatted value."""
    if old_value is None and new_value is None:
        return True
    if old_value is None or new_value is None:
        return False
    if isinstance(old_value, datetime) and isinstance(new_value, datetime):
        old_utc = (
            old_value.astimezone(timezone.utc)
            if old_value.tzinfo is not None
            else old_value.replace(tzinfo=timezone.utc)
        )
        new_utc = (
            new_value.astimezone(timezone.utc)
            if new_value.tzinfo is not None
            else new_value.replace(tzinfo=timezone.utc)
        )
        return int(old_utc.timestamp()) == int(new_utc.timestamp())
    if isinstance(old_value, (int, float)) and isinstance(new_value, (int, float)):
        return abs(float(old_value) - float(new_value)) < 1e-6
    return old_value == new_value


def diff_column_updates(
    existing_values: dict[str, Any],
    proposed_updates: dict[str, Any],
) -> dict[str, Any]:
    """Return only column updates whose values differ from existing_values."""
    changed: dict[str, Any] = {}
    for col, new_val in proposed_updates.items():
        old_val = existing_values.get(col)
        if not values_equal(old_val, new_val):
            changed[col] = new_val
    return changed
