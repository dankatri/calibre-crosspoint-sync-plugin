"""Unit tests for per-library dismissal of unmatched books."""

from __future__ import annotations

from typing import Any

from crosspoint_sync.dismissals import (
    PREF_KEY,
    add_dismissed_book_ids,
    clear_dismissed_book_ids,
    filter_report_outcomes,
    get_dismissed_book_ids,
    remove_dismissed_book_ids,
)
from crosspoint_sync.sync_engine import BookSyncOutcome


def _unmatched(book_id: int, title: str) -> BookSyncOutcome:
    return BookSyncOutcome(book_id=book_id, title=title, matched=False, updated=False)


def _matched(book_id: int, title: str, updated: bool = True) -> BookSyncOutcome:
    return BookSyncOutcome(
        book_id=book_id,
        title=title,
        matched=True,
        updated=updated,
        method="partial_md5",
        percentage=0.5,
    )


def _errored(book_id: int, title: str) -> BookSyncOutcome:
    return BookSyncOutcome(
        book_id=book_id,
        title=title,
        matched=False,
        updated=False,
        error="timeout",
    )


def test_filter_hides_dismissed_unmatched_but_keeps_new_unmatched_matched_and_errors() -> None:
    outcomes = [
        _matched(1, "Matched Book"),
        _unmatched(2, "Dismissed Unmatched"),
        _unmatched(3, "New Unmatched"),
        _errored(4, "Errored Book"),
        _matched(5, "Previously Dismissed Now Matched"),
    ]
    dismissed = {2, 4, 5}

    visible, hidden_count = filter_report_outcomes(outcomes, dismissed)

    assert hidden_count == 1
    assert [o.book_id for o in visible] == [1, 3, 4, 5]


def test_add_and_get_dismissed_ids_are_isolated_per_library() -> None:
    store: dict[str, Any] = {}

    add_dismissed_book_ids(store, "lib-A", [10, 20])
    add_dismissed_book_ids(store, "lib-A", [20, 30])
    add_dismissed_book_ids(store, "lib-B", [99])

    assert get_dismissed_book_ids(store, "lib-A") == {10, 20, 30}
    assert get_dismissed_book_ids(store, "lib-B") == {99}
    assert get_dismissed_book_ids(store, "lib-C") == set()
    # Verify JSON-serializable sorted list structure
    assert store[PREF_KEY] == {"lib-A": [10, 20, 30], "lib-B": [99]}


def test_remove_dismissed_ids_when_book_later_matches() -> None:
    store: dict[str, Any] = {PREF_KEY: {"lib-A": [1, 2, 3], "lib-B": [2]}}

    remaining = remove_dismissed_book_ids(store, "lib-A", [2, 99])

    assert remaining == {1, 3}
    assert get_dismissed_book_ids(store, "lib-A") == {1, 3}
    assert get_dismissed_book_ids(store, "lib-B") == {2}


def test_clear_dismissed_ids_only_clears_target_library() -> None:
    store: dict[str, Any] = {PREF_KEY: {"lib-A": [1, 2], "lib-B": [3]}}

    cleared = clear_dismissed_book_ids(store, "lib-A")

    assert cleared == 2
    assert get_dismissed_book_ids(store, "lib-A") == set()
    assert get_dismissed_book_ids(store, "lib-B") == {3}
    assert clear_dismissed_book_ids(store, "lib-A") == 0
