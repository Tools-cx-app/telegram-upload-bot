# Copyright (C) 2026 meta-magic_mount-rs developers
# SPDX-License-Identifier: GPL-v3

import glob
from dataclasses import dataclass
from pathlib import Path

from .config import MAX_UPLOAD_SIZE
from .parsing import split_values


@dataclass(frozen=True)
class UploadFile:
    path: Path
    size: int

    @classmethod
    def from_path(cls, path: Path) -> "UploadFile":
        path = path.resolve(strict=True)
        if not path.is_file():
            raise ValueError(f"Upload path is not a regular file: {path}")
        size = path.stat().st_size
        if size == 0:
            raise ValueError(f"Cannot upload an empty file: {path.name}")
        if size > MAX_UPLOAD_SIZE:
            raise ValueError(
                f"File exceeds the local Bot API limit of {MAX_UPLOAD_SIZE:,} bytes: "
                f"{path.name} ({size:,} bytes)"
            )
        return cls(path, size)


def resolve_files(value: str, workspace: Path) -> list[UploadFile]:
    """Expand action paths against the mounted caller workspace, before sending."""
    found: dict[Path, UploadFile] = {}
    for pattern in split_values(value):
        candidate = Path(pattern)
        if not candidate.is_absolute():
            candidate = workspace / candidate
        # Try the literal path first so filenames containing [] remain usable.
        matches = [candidate] if candidate.exists() else [
            Path(match) for match in sorted(glob.glob(str(candidate), recursive=True))
        ]
        files: list[Path] = []
        for match in matches:
            if match.is_file():
                files.append(match)
            elif match.is_dir():
                files.extend(sorted(path for path in match.rglob("*") if path.is_file()))
        if not files:
            raise FileNotFoundError(f"Upload path matched no files: {pattern}")
        for path in files:
            resolved = path.resolve(strict=True)
            if resolved not in found:
                found[resolved] = UploadFile.from_path(resolved)
    return list(found.values())
