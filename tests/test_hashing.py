"""Unit tests for KOReader partial MD5 and auth/filename hashing."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

from crosspoint_sync.hashing import (
    CHUNK_SIZE,
    PARTIAL_MD5_OFFSETS,
    filename_md5,
    is_valid_md5_hex,
    normalize_md5_hex,
    partial_md5,
    partial_md5_stream,
    password_md5,
)


def test_partial_md5_offsets_match_koreader_spec() -> None:
    # KOReader: i = -1..10 => 0, then 1024 << (2 * i) for i = 0..10
    expected = (
        0,
        1024,
        4096,
        16384,
        65536,
        262144,
        1048576,
        4194304,
        16777216,
        67108864,
        268435456,
        1073741824,
    )
    assert PARTIAL_MD5_OFFSETS == expected


def test_partial_md5_small_file_equals_full_md5(tmp_path: Path) -> None:
    content = b"hello koreader world"
    book = tmp_path / "small.epub"
    book.write_bytes(content)

    assert partial_md5(book) == hashlib.md5(content).hexdigest()


def test_partial_md5_empty_file(tmp_path: Path) -> None:
    book = tmp_path / "empty.epub"
    book.write_bytes(b"")

    assert partial_md5(book) == hashlib.md5(b"").hexdigest()


def test_partial_md5_samples_exact_offsets_and_ignores_gaps(tmp_path: Path) -> None:
    # Create a 20 KiB buffer covering offsets 0, 1024, 4096, 16384.
    buf1 = bytearray(b"A" * 20480)
    buf2 = bytearray(buf1)

    # Modify bytes strictly inside an unsampled gap (2048..4095)
    buf2[2048:4096] = b"Z" * 2048

    f1 = tmp_path / "book1.epub"
    f2 = tmp_path / "book2.epub"
    f1.write_bytes(buf1)
    f2.write_bytes(buf2)

    expected = hashlib.md5()
    for off in (0, 1024, 4096, 16384):
        expected.update(buf1[off : off + CHUNK_SIZE])

    assert partial_md5(f1) == expected.hexdigest()
    assert partial_md5(f2) == expected.hexdigest()

    # Modifying a sampled offset changes the digest
    buf2[4096] = ord("Q")
    f2.write_bytes(buf2)
    assert partial_md5(f2) != expected.hexdigest()


def test_partial_md5_stream_partial_final_chunk() -> None:
    # 5000 bytes: offset 0 (1024), offset 1024 (1024), offset 4096 (904 bytes)
    data = bytes(range(256)) * 20
    data = data[:5000]
    expected = hashlib.md5(data[0:1024] + data[1024:2048] + data[4096:5000]).hexdigest()

    assert partial_md5_stream(io.BytesIO(data)) == expected


def test_filename_md5_uses_basename() -> None:
    expected = hashlib.md5(b"Dune - Frank Herbert.epub").hexdigest()
    assert filename_md5("/Users/test/Books/Dune - Frank Herbert.epub") == expected
    assert filename_md5("Dune - Frank Herbert.epub") == expected


def test_password_md5() -> None:
    assert password_md5("s3cr3t") == hashlib.md5(b"s3cr3t").hexdigest()


def test_md5_hex_validation_and_normalization() -> None:
    upper = "A" * 32
    assert is_valid_md5_hex(upper) is True
    assert normalize_md5_hex(f"  {upper}\n") == "a" * 32
    assert is_valid_md5_hex("not-an-md5") is False
    assert normalize_md5_hex("g" * 32) is None
    assert normalize_md5_hex(None) is None
