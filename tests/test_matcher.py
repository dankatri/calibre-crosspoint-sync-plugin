"""Unit tests for book matching strategies (cached hash, partial MD5, filename MD5, title+author)."""

from __future__ import annotations

from pathlib import Path

from crosspoint_sync.client import ProgressRecord
from crosspoint_sync.hashing import filename_md5, partial_md5
from crosspoint_sync.matcher import (
    CalibreBook,
    MatchOptions,
    ProgressIndex,
    candidate_hashes_for_book,
)


def test_match_by_cached_hash_takes_priority(tmp_path: Path) -> None:
    book_file = tmp_path / "dune.epub"
    book_file.write_bytes(b"some epub bytes")

    cached_doc = "1" * 32
    partial_doc = partial_md5(book_file)

    index = ProgressIndex(
        [
            ProgressRecord(document=cached_doc, percentage=0.8, timestamp=200),
            ProgressRecord(document=partial_doc, percentage=0.2, timestamp=100),
        ]
    )
    book = CalibreBook(
        book_id=1,
        title="Dune",
        authors=("Frank Herbert",),
        format_paths=(("EPUB", str(book_file)),),
        cached_doc_hash=cached_doc,
    )

    match = index.match_book(book)
    assert match is not None
    assert match.method == "cached_hash"
    assert match.record.document == cached_doc


def test_match_by_partial_md5(tmp_path: Path) -> None:
    book_file = tmp_path / "project_hail_mary.epub"
    book_file.write_bytes(b"EPUB content payload " * 200)
    digest = partial_md5(book_file)

    index = ProgressIndex([ProgressRecord(document=digest, percentage=0.55, timestamp=1000)])
    book = CalibreBook(
        book_id=2,
        title="Project Hail Mary",
        authors=("Andy Weir",),
        format_paths=(("EPUB", str(book_file)),),
    )

    match = index.match_book(book)
    assert match is not None
    assert match.method == "partial_md5"
    assert match.record.document == digest


def test_match_by_filename_md5_when_content_differs(tmp_path: Path) -> None:
    book_file = tmp_path / "Hyperion.epub"
    book_file.write_bytes(b"modified calibre copy")
    fname_digest = filename_md5(book_file)

    index = ProgressIndex([ProgressRecord(document=fname_digest, percentage=0.33, timestamp=500)])
    book = CalibreBook(
        book_id=3,
        title="Hyperion",
        authors=("Dan Simmons",),
        format_paths=(("EPUB", str(book_file)),),
    )

    match = index.match_book(book)
    assert match is not None
    assert match.method == "filename_md5"
    assert match.record.document == fname_digest


def test_match_by_title_author_fallback_with_normalization_and_tiebreak() -> None:
    older = ProgressRecord(
        document="a" * 32,
        title="Le Petit Prince",
        author="Saint-Exupery, Antoine de",
        percentage=0.25,
        timestamp=1000,
    )
    newer = ProgressRecord(
        document="b" * 32,
        title="Le Petit Prince!",
        author="Antoine de Saint-Exupéry",
        percentage=0.75,
        timestamp=2000,
    )
    other_author = ProgressRecord(
        document="c" * 32,
        title="Le Petit Prince",
        author="Someone Else",
        percentage=0.99,
        timestamp=3000,
    )
    index = ProgressIndex([older, newer, other_author])

    book = CalibreBook(
        book_id=4,
        title="Le Petit Prince",
        authors=("Antoine de Saint-Exupery",),
    )

    match = index.match_book(book)
    assert match is not None
    assert match.method == "title_author"
    assert match.record.document == newer.document


def test_title_author_fallback_respects_disabled_option() -> None:
    index = ProgressIndex(
        [
            ProgressRecord(
                document="d" * 32,
                title="Dune",
                author="Frank Herbert",
                percentage=0.5,
            )
        ]
    )
    book = CalibreBook(book_id=5, title="Dune", authors=("Frank Herbert",))

    assert index.match_book(book, options=MatchOptions(match_title_author=False)) is None


def test_candidate_hashes_for_book_orders_and_deduplicates(tmp_path: Path) -> None:
    epub = tmp_path / "book.epub"
    pdf = tmp_path / "book.pdf"
    epub.write_bytes(b"epub bytes")
    pdf.write_bytes(b"pdf bytes")

    book = CalibreBook(
        book_id=6,
        title="Book",
        format_paths=(("PDF", str(pdf)), ("EPUB", str(epub))),
        cached_doc_hash="e" * 32,
    )
    candidates = candidate_hashes_for_book(book)
    methods = [m for m, _ in candidates]
    hashes = [h for _, h in candidates]

    assert methods[0] == "cached_hash"
    # EPUB should be prioritized ahead of PDF
    assert hashes[1] == partial_md5(epub)
    assert hashes[2] == partial_md5(pdf)
    assert len(hashes) == len(set(hashes))
