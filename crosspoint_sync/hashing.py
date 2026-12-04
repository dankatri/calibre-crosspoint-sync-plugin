"""Hashing utilities for CrossPoint Sync and KOReader document identification."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import BinaryIO, Union

CHUNK_SIZE = 1024
# KOReader util.partialMD5 samples 1024-byte chunks at offsets:
# i = -1 -> 0, and i = 0..10 -> 1024 << (2 * i) (i.e. 1024 * 4^i).
PARTIAL_MD5_OFFSETS = (0,) + tuple(CHUNK_SIZE << (2 * i) for i in range(11))

_MD5_HEX_RE = re.compile(r"^[0-9a-f]{32}$")


def is_valid_md5_hex(value: object) -> bool:
    """Return True if value is a 32-character hexadecimal MD5 string."""
    if not isinstance(value, str):
        return False
    return bool(_MD5_HEX_RE.match(value.strip().lower()))


def normalize_md5_hex(value: object) -> str | None:
    """Normalize a 32-hex MD5 string to lowercase, or return None if invalid."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    return cleaned if _MD5_HEX_RE.match(cleaned) else None


def password_md5(password: str) -> str:
    """Compute the lowercase 32-hex MD5 auth key for CrossPoint Sync / KOSync."""
    return hashlib.md5(password.encode("utf-8")).hexdigest()


def filename_md5(filename_or_path: Union[str, os.PathLike[str]]) -> str:
    """Compute the lowercase 32-hex MD5 of a file's basename (UTF-8 encoded)."""
    basename = os.path.basename(os.fspath(filename_or_path))
    return hashlib.md5(basename.encode("utf-8")).hexdigest()


def partial_md5_stream(stream: BinaryIO) -> str:
    """Compute the KOReader partialMD5 digest from a seekable binary stream."""
    hasher = hashlib.md5()
    for offset in PARTIAL_MD5_OFFSETS:
        stream.seek(offset)
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        hasher.update(chunk)
    return hasher.hexdigest()


def partial_md5(filepath: Union[str, os.PathLike[str]]) -> str:
    """Compute the KOReader partialMD5 digest for a file on disk."""
    path = Path(filepath)
    with path.open("rb") as f:
        return partial_md5_stream(f)
