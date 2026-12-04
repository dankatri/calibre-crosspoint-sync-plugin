"""Per-library dismissal helpers for unmatched books in the sync summary dialog."""

from __future__ import annotations

from typing import Any, Iterable, Mapping, MutableMapping

from .sync_engine import BookSyncOutcome

PREF_KEY = "dismissed_unmatched"


def _normalize_library_id(library_id: Any) -> str:
    return str(library_id or "").strip()


def _normalize_book_ids(book_ids: Iterable[Any]) -> set[int]:
    result: set[int] = set()
    for raw in book_ids:
        try:
            result.add(int(raw))
        except (TypeError, ValueError):
            continue
    return result


def get_dismissed_book_ids(config: Mapping[str, Any], library_id: str) -> set[int]:
    """Return the set of dismissed unmatched book IDs for the given library."""
    lib_key = _normalize_library_id(library_id)
    if not lib_key:
        return set()
    raw_map = config.get(PREF_KEY)
    if not isinstance(raw_map, Mapping):
        return set()
    raw_ids = raw_map.get(lib_key)
    if not isinstance(raw_ids, (list, tuple, set)):
        return set()
    return _normalize_book_ids(raw_ids)


def add_dismissed_book_ids(
    config: MutableMapping[str, Any],
    library_id: str,
    book_ids: Iterable[int],
) -> set[int]:
    """Persist additional dismissed unmatched book IDs for a library."""
    lib_key = _normalize_library_id(library_id)
    if not lib_key:
        return set()
    to_add = _normalize_book_ids(book_ids)
    current_map = config.get(PREF_KEY)
    updated_map: dict[str, list[int]] = (
        {
            str(k): sorted(_normalize_book_ids(v))
            for k, v in current_map.items()
            if isinstance(v, (list, tuple, set))
        }
        if isinstance(current_map, Mapping)
        else {}
    )
    merged = _normalize_book_ids(updated_map.get(lib_key, ())) | to_add
    if merged:
        updated_map[lib_key] = sorted(merged)
    else:
        updated_map.pop(lib_key, None)
    # Reassign top-level key so Calibre's JSONConfig commits changes to disk.
    config[PREF_KEY] = updated_map
    return merged


def remove_dismissed_book_ids(
    config: MutableMapping[str, Any],
    library_id: str,
    book_ids: Iterable[int],
) -> set[int]:
    """Remove book IDs from a library's dismissed set (e.g. once they match on server)."""
    lib_key = _normalize_library_id(library_id)
    if not lib_key:
        return set()
    to_remove = _normalize_book_ids(book_ids)
    if not to_remove:
        return get_dismissed_book_ids(config, lib_key)
    current = get_dismissed_book_ids(config, lib_key)
    if not (current & to_remove):
        return current

    current_map = config.get(PREF_KEY)
    updated_map: dict[str, list[int]] = (
        {
            str(k): sorted(_normalize_book_ids(v))
            for k, v in current_map.items()
            if isinstance(v, (list, tuple, set))
        }
        if isinstance(current_map, Mapping)
        else {}
    )
    remaining = current - to_remove
    if remaining:
        updated_map[lib_key] = sorted(remaining)
    else:
        updated_map.pop(lib_key, None)
    config[PREF_KEY] = updated_map
    return remaining


def clear_dismissed_book_ids(
    config: MutableMapping[str, Any],
    library_id: str,
) -> int:
    """Clear all dismissed unmatched book IDs for a library, returning how many were cleared."""
    lib_key = _normalize_library_id(library_id)
    if not lib_key:
        return 0
    current = get_dismissed_book_ids(config, lib_key)
    if not current:
        return 0
    current_map = config.get(PREF_KEY)
    updated_map: dict[str, list[int]] = (
        {
            str(k): sorted(_normalize_book_ids(v))
            for k, v in current_map.items()
            if isinstance(v, (list, tuple, set)) and str(k) != lib_key
        }
        if isinstance(current_map, Mapping)
        else {}
    )
    config[PREF_KEY] = updated_map
    return len(current)


def is_unmatched_outcome(outcome: BookSyncOutcome) -> bool:
    """Return True if an outcome represents a non-error unmatched book."""
    return not outcome.matched and not outcome.error


def filter_report_outcomes(
    outcomes: Iterable[BookSyncOutcome],
    dismissed_ids: set[int],
) -> tuple[list[BookSyncOutcome], int]:
    """Filter out dismissed unmatched books while preserving matched, error, and new unmatched books."""
    visible: list[BookSyncOutcome] = []
    hidden_count = 0
    for outcome in outcomes:
        if is_unmatched_outcome(outcome) and outcome.book_id in dismissed_ids:
            hidden_count += 1
            continue
        visible.append(outcome)
    return visible, hidden_count
