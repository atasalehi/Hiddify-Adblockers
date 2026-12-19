#!/usr/bin/env python3
"""Validate staged artifacts and publish them with rollback on replacement errors."""
from __future__ import annotations

import os
import pathlib
import tempfile
from collections.abc import Mapping


def publish_outputs(staged_to_final: Mapping[pathlib.Path, pathlib.Path], *, minimum_size: int = 1) -> None:
    """Publish one or more staged files; restore previous files if a replacement fails.

    All staging and backup files are created beside their destination, so os.replace
    remains on the same filesystem. Multiple filenames cannot be crash-atomic as a
    group, but ordinary replacement errors are rolled back before returning.
    """
    if not staged_to_final:
        raise ValueError("No staged outputs were provided")
    pairs = [(pathlib.Path(src), pathlib.Path(dst)) for src, dst in staged_to_final.items()]
    for src, dst in pairs:
        if not src.is_file() or src.stat().st_size < minimum_size:
            raise RuntimeError(f"Staged output is missing or too small: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)

    backups: dict[pathlib.Path, pathlib.Path] = {}
    published: list[pathlib.Path] = []
    with tempfile.TemporaryDirectory(prefix=".publish-backup-") as backup_dir:
        backup_root = pathlib.Path(backup_dir)
        try:
            for index, (_, dst) in enumerate(pairs):
                if dst.exists():
                    backup = backup_root / str(index)
                    os.replace(dst, backup)
                    backups[dst] = backup
            for src, dst in pairs:
                os.replace(src, dst)
                published.append(dst)
        except Exception:
            for dst in reversed(published):
                try:
                    dst.unlink(missing_ok=True)
                except OSError:
                    pass
            for dst, backup in backups.items():
                if backup.exists():
                    os.replace(backup, dst)
            raise
