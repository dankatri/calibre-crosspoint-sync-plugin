"""Core sync orchestration between CrossPoint Sync and Calibre book snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .client import (
    CrossPointSyncClient,
    CrossPointSyncError,
    EndpointNotSupportedError,
    ProgressRecord,
)
from .formatter import ColumnMapping, build_column_updates, diff_column_updates
from .hashing import partial_md5
from .matcher import (
    CalibreBook,
    MatchOptions,
    MatchResult,
    ProgressIndex,
    candidate_hashes_for_book,
)

ProgressCallback = Callable[[float, str], None]
AbortCheck = Callable[[], bool]


@dataclass
class BookSyncOutcome:
    """Sync result for a single Calibre book."""

    book_id: int
    title: str
    matched: bool
    updated: bool
    method: str = ""
    percentage: Optional[float] = None
    updates: dict[str, Any] = field(default_factory=dict)
    error: str = ""


@dataclass
class SyncReport:
    """Aggregated result of a sync run."""

    total_books: int = 0
    server_records_fetched: int = 0
    used_kosync_fallback: bool = False
    matched_count: int = 0
    updated_count: int = 0
    unchanged_count: int = 0
    unmatched_count: int = 0
    error_count: int = 0
    aborted: bool = False
    outcomes: list[BookSyncOutcome] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # Mapping of {column_lookup_name: {book_id: new_value}} ready for db.new_api.set_field
    field_updates: dict[str, dict[int, Any]] = field(default_factory=dict)

    @property
    def updated_book_ids(self) -> set[int]:
        ids: set[int] = set()
        for book_map in self.field_updates.values():
            ids.update(book_map.keys())
        return ids


def run_sync(
    client: CrossPointSyncClient,
    books: list[CalibreBook],
    mapping: ColumnMapping,
    options: MatchOptions = MatchOptions(),
    progress_callback: Optional[ProgressCallback] = None,
    abort_check: Optional[AbortCheck] = None,
    partial_hash_fn: Callable[[str], str] = partial_md5,
) -> SyncReport:
    """Fetch progress from CrossPoint Sync and compute Calibre column updates."""
    report = SyncReport(total_books=len(books))
    if not books:
        return report

    def _notify(fraction: float, message: str) -> None:
        if progress_callback is not None:
            progress_callback(max(0.0, min(1.0, fraction)), message)

    def _aborted() -> bool:
        return bool(abort_check is not None and abort_check())

    _notify(0.05, "Fetching reading progress from CrossPoint Sync...")

    index: Optional[ProgressIndex] = None
    try:
        records = client.list_all_progress()
        report.server_records_fetched = len(records)
        index = ProgressIndex(records)
    except EndpointNotSupportedError:
        report.used_kosync_fallback = True

    total = len(books)
    for idx, book in enumerate(books):
        if _aborted():
            report.aborted = True
            break

        frac = 0.1 + 0.85 * ((idx + 1) / total)
        _notify(frac, f"Matching ({idx + 1}/{total}): {book.title}")

        try:
            match = _match_single_book(
                book=book,
                index=index,
                client=client,
                options=options,
                partial_hash_fn=partial_hash_fn,
            )
        except CrossPointSyncError as exc:
            err_msg = f"{book.title}: {exc}"
            report.error_count += 1
            report.errors.append(err_msg)
            report.outcomes.append(
                BookSyncOutcome(
                    book_id=book.book_id,
                    title=book.title,
                    matched=False,
                    updated=False,
                    error=str(exc),
                )
            )
            continue

        if match is None:
            report.unmatched_count += 1
            report.outcomes.append(
                BookSyncOutcome(
                    book_id=book.book_id,
                    title=book.title,
                    matched=False,
                    updated=False,
                )
            )
            continue

        report.matched_count += 1
        proposed = build_column_updates(match.record, mapping)
        changed = diff_column_updates(book.existing_values, proposed)

        if changed:
            report.updated_count += 1
            for col_name, value in changed.items():
                report.field_updates.setdefault(col_name, {})[book.book_id] = value
        else:
            report.unchanged_count += 1

        report.outcomes.append(
            BookSyncOutcome(
                book_id=book.book_id,
                title=book.title,
                matched=True,
                updated=bool(changed),
                method=match.method,
                percentage=match.record.percentage,
                updates=changed,
            )
        )

    _notify(1.0, "Sync complete.")
    return report


def _match_single_book(
    book: CalibreBook,
    index: Optional[ProgressIndex],
    client: CrossPointSyncClient,
    options: MatchOptions,
    partial_hash_fn: Callable[[str], str],
) -> Optional[MatchResult]:
    if index is not None:
        return index.match_book(book, options=options, partial_hash_fn=partial_hash_fn)

    # Stock KOSync fallback: query /syncs/progress/{document} for each candidate hash
    candidates = candidate_hashes_for_book(
        book,
        options=options,
        partial_hash_fn=partial_hash_fn,
    )
    for method, doc_hash in candidates:
        record: Optional[ProgressRecord] = client.get_document_progress(doc_hash)
        if record is not None:
            return MatchResult(book=book, record=record, method=method)
    return None
