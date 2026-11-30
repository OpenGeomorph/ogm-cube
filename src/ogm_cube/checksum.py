"""Checksums of cube files."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

__all__ = ["file_sha256"]


def file_sha256(path: str | os.PathLike[str]) -> str:
    """SHA-256 of a file's bytes, as 64 hexadecimal digits.

    The file is read in pieces, so a cube of any size needs little memory. The hash ties a
    result, such as a validation report, to exactly these bytes: if the file changes, the hash
    no longer matches. It is not stored in the file; whoever needs it keeps it.

    Raises:
        FileNotFoundError: If the file does not exist.
    """
    with Path(path).open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
