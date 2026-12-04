"""Book matching logic between Calibre library books and CrossPoint Sync records."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from .client import ProgressRecord
from .hashing import filename_md5, normalize_md5_hex, partial_md5

# Format priority order when a Calibre book has multiple ebook files.
PREFERRED_FORMATS = (
    "EPUB",
    "KEPUB",
    "PDF",
    "FB2",
    "AZW3",
    "MOBI",
    "CBZ",
    "CBR",
    "DJVU",
    "TXT",
    "HTML",
    "RTF",
    "DOCX",
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class CalibreBook:
    """Lightweight snapshot of a Calibre book safe to pass across threads."""

    book_id: int
    title: str
    authors: tuple[str, ...] = ()
    format_paths: tuple[tuple[str, str], ...] = ()
    cached_doc_hash: Optional[str] = None
    existing_values: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class MatchOptions:
    """Controls which matching strategies are enabled."""

    match_partial_md5: bool = True
    match_filename_md5: bool = True
    match_title_author: bool = True


@dataclass(frozen=True)
class MatchResult:
    """Result of matching a CalibreBook to a ProgressRecord."""

    book: CalibreBook
    record: ProgressRecord
    method: str


def normalize_text(value: str) -> str:
    """Normalize text for fuzzy title/author matching (ASCII-folded, alphanumeric)."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = ascii_only.lower()
    return _NON_ALNUM_RE.sub(" ", lowered).strip()


def normalize_author_variants(author: str) -> set[str]:
    """Generate normalized author variants handling 'Last, First' and 'First Last'."""
    variants: set[str] = set()
    if not author:
        return variants
    base = normalize_text(author)
    if base:
        variants.add(base)
    if "," in author:
        parts = [p.strip() for p in author.split(",") if p.strip()]
        if len(parts) == 2:
            reordered = normalize_text(f"{parts[1]} {parts[0]}")
            if reordered:
                variants.add(reordered)
    return variants


def _record_rank(record: ProgressRecord) -> tuple[int, float]:
    """Sort key preferring the most recent timestamp, then highest percentage."""
    return (record.timestamp or 0, record.percentage or 0.0)


def _select_best_record(records: Iterable[ProgressRecord]) -> Optional[ProgressRecord]:
    best: Optional[ProgressRecord] = None
    for rec in records:
        if best is None or _record_rank(rec) > _record_rank(best):
            best = rec
    return best


def sort_format_paths(format_paths: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Order book format paths by e-reader format preference."""
    priority = {fmt: idx for idx, fmt in enumerate(PREFERRED_FORMATS)}
    return sorted(
        ((fmt.upper(), path) for fmt, path in format_paths if path),
        key=lambda item: (priority.get(item[0], len(PREFERRED_FORMATS)), item[0]),
    )


class ProgressIndex:
    """Lookup index over a list of CrossPoint Sync ProgressRecord objects."""

    def __init__(self, records: Iterable[ProgressRecord]) -> None:
        self.by_document: dict[str, ProgressRecord] = {}
        self.by_filename: dict[str, list[ProgressRecord]] = {}
        self.by_title: dict[str, list[ProgressRecord]] = {}

        for record in records:
            existing = self.by_document.get(record.document)
            if existing is None or _record_rank(record) > _record_rank(existing):
                self.by_document[record.document] = record

            if record.filename:
                fname_key = os.path.basename(record.filename).strip().lower()
                if fname_key:
                    self.by_filename.setdefault(fname_key, []).append(record)

            norm_title = normalize_text(record.title)
            if norm_title:
                self.by_title.setdefault(norm_title, []).append(record)

    def match_book(
        self,
        book: CalibreBook,
        options: MatchOptions = MatchOptions(),
        partial_hash_fn: Callable[[str], str] = partial_md5,
    ) -> Optional[MatchResult]:
        """Match a single CalibreBook against indexed server records."""
        # 1. Cached document hash from custom column
        cached = normalize_md5_hex(book.cached_doc_hash)
        if cached and cached in self.by_document:
            return MatchResult(book=book, record=self.by_document[cached], method="cached_hash")

        ordered_formats = sort_format_paths(book.format_paths)

        # 2. KOReader partial MD5 hash of book format files
        if options.match_partial_md5:
            for _fmt, path in ordered_formats:
                if not os.path.isfile(path):
                    continue
                try:
                    digest = partial_hash_fn(path)
                except OSError:
                    continue
                if digest in self.by_document:
                    return MatchResult(
                        book=book,
                        record=self.by_document[digest],
                        method="partial_md5",
                    )

        # 3. Filename MD5 (and direct filename basename match)
        if options.match_filename_md5:
            for _fmt, path in ordered_formats:
                digest = filename_md5(path)
                if digest in self.by_document:
                    return MatchResult(
                        book=book,
                        record=self.by_document[digest],
                        method="filename_md5",
                    )
                base_lower = os.path.basename(path).strip().lower()
                if base_lower and base_lower in self.by_filename:
                    best = _select_best_record(self.by_filename[base_lower])
                    if best is not None:
                        return MatchResult(book=book, record=best, method="filename_exact")

        # 4. Title + author fallback
        if options.match_title_author:
            norm_title = normalize_text(book.title)
            candidates = self.by_title.get(norm_title) if norm_title else None
            if candidates:
                matched = _filter_by_author(candidates, book.authors)
                best = _select_best_record(matched)
                if best is not None:
                    return MatchResult(book=book, record=best, method="title_author")

        return None


def _filter_by_author(
    candidates: list[ProgressRecord],
    book_authors: tuple[str, ...],
) -> list[ProgressRecord]:
    """Filter title-matched records by author overlap."""
    book_variants: set[str] = set()
    for author in book_authors:
        book_variants.update(normalize_author_variants(author))

    if not book_variants:
        # If the Calibre book has no author metadata, only match if unambiguous
        return candidates if len(candidates) == 1 else []

    matched: list[ProgressRecord] = []
    for rec in candidates:
        if not rec.author:
            continue
        # Server author field may list multiple authors separated by comma/semicolon/&
        raw_parts = re.split(r"[;&]", rec.author)
        rec_variants: set[str] = set()
        rec_variants.update(normalize_author_variants(rec.author))
        for part in raw_parts:
            rec_variants.update(normalize_author_variants(part))

        if book_variants & rec_variants:
            matched.append(rec)
            continue

        # Also allow substring match when one side has middle initial or multiple authors
        if any(
            (bv in rv or rv in bv)
            for bv in book_variants
            for rv in rec_variants
            if len(bv) >= 4 and len(rv) >= 4
        ):
            matched.append(rec)

    return matched


def candidate_hashes_for_book(
    book: CalibreBook,
    options: MatchOptions = MatchOptions(),
    partial_hash_fn: Callable[[str], str] = partial_md5,
) -> list[tuple[str, str]]:
    """Return ordered (method, md5_hash) pairs for per-document KOSync fallback queries."""
    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(method: str, digest: Optional[str]) -> None:
        norm = normalize_md5_hex(digest)
        if norm and norm not in seen:
            seen.add(norm)
            results.append((method, norm))

    _add("cached_hash", book.cached_doc_hash)

    ordered_formats = sort_format_paths(book.format_paths)
    if options.match_partial_md5:
        for _fmt, path in ordered_formats:
            if not os.path.isfile(path):
                continue
            try:
                _add("kosync_partial_md5", partial_hash_fn(path))
            except OSError:
                continue

    if options.match_filename_md5:
        for _fmt, path in ordered_formats:
            _add("kosync_filename_md5", filename_md5(path))

    return results
