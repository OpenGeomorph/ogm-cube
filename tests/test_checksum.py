from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from ogm_cube import file_sha256


def test_equals_sha256_of_the_whole_content(tmp_path: Path) -> None:
    content = b"ogm-cube" * 1000
    path = tmp_path / "data.bin"
    path.write_bytes(content)
    assert file_sha256(path) == hashlib.sha256(content).hexdigest()


def test_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    assert file_sha256(path) == hashlib.sha256(b"").hexdigest()


def test_file_larger_than_one_read(tmp_path: Path) -> None:
    content = bytes(range(256)) * (3 * 2**20 // 256 + 7)
    path = tmp_path / "large.bin"
    path.write_bytes(content)
    assert file_sha256(str(path)) == hashlib.sha256(content).hexdigest()


def test_one_changed_byte_changes_the_hash(tmp_path: Path) -> None:
    path = tmp_path / "data.bin"
    path.write_bytes(b"abc")
    before = file_sha256(path)
    path.write_bytes(b"abd")
    assert file_sha256(path) != before


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        file_sha256(tmp_path / "missing.nc")
