#!/usr/bin/env python3
"""Crash-recoverable publication of one or more staged rule files.

A normal filesystem cannot atomically replace several independent filenames as
one operation. This module therefore uses a durable transaction journal and
same-filesystem backups: after interruption, the next publisher invocation
restores the previous complete generation before starting another publish.
"""
from __future__ import annotations

import fcntl
import json
import os
import pathlib
import shutil
import tempfile
from collections.abc import Mapping

JOURNAL_NAME = ".publish-transaction.json"
LOCK_NAME = ".publish.lock"


def _fsync_directory(path: pathlib.Path) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_journal(path: pathlib.Path, payload: dict) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=".publish-journal-", dir=path.parent)
    temp_path = pathlib.Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
        _fsync_directory(path.parent)
    finally:
        temp_path.unlink(missing_ok=True)


def _recover(journal: pathlib.Path) -> bool:
    if not journal.exists():
        return False

    try:
        transaction = json.loads(journal.read_text(encoding="utf-8"))
        entries = transaction["entries"]
        for entry in reversed(entries):
            destination = pathlib.Path(entry["destination"])
            backup_value = entry["backup"]
            if backup_value is None:
                destination.unlink(missing_ok=True)
                _fsync_directory(destination.parent)
                continue

            backup = pathlib.Path(backup_value)
            if not backup.is_file():
                raise RuntimeError(
                    f"Cannot recover interrupted publish: backup is missing for {destination}"
                )
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{destination.name}.restore-", dir=destination.parent
            )
            os.close(fd)
            temp_path = pathlib.Path(temp_name)
            try:
                shutil.copy2(backup, temp_path)
                with temp_path.open("rb") as stream:
                    os.fsync(stream.fileno())
                os.replace(temp_path, destination)
                _fsync_directory(destination.parent)
            finally:
                temp_path.unlink(missing_ok=True)

        backup_dir = pathlib.Path(transaction["backup_dir"])
        journal.unlink()
        _fsync_directory(journal.parent)
        shutil.rmtree(backup_dir, ignore_errors=True)
        return True
    except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unable to recover interrupted output publication: {exc}") from exc


def recover_pending_outputs(directory: pathlib.Path) -> bool:
    """Recover an interrupted publication, if one exists."""
    directory = pathlib.Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / LOCK_NAME
    with lock_path.open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        return _recover(directory / JOURNAL_NAME)


def publish_outputs(
    staged_to_final: Mapping[pathlib.Path, pathlib.Path], *, minimum_size: int = 1
) -> None:
    """Publish staged files with durable rollback/recovery after interruption.

    All destinations must share one directory so the journal and backups live
    on the same filesystem. The journal is removed only after every replacement
    is durable. A crash mid-transaction is repaired on the next invocation.
    """
    if not staged_to_final:
        raise ValueError("No staged outputs were provided")

    pairs = [(pathlib.Path(src), pathlib.Path(dst)) for src, dst in staged_to_final.items()]
    destinations = [dst.resolve() for _, dst in pairs]
    if len(set(destinations)) != len(destinations):
        raise ValueError("Duplicate destination paths are not allowed")
    parent = destinations[0].parent
    if any(dst.parent != parent for dst in destinations):
        raise ValueError("All output destinations must share the same parent directory")

    parent.mkdir(parents=True, exist_ok=True)
    lock_path = parent / LOCK_NAME
    journal = parent / JOURNAL_NAME

    with lock_path.open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        _recover(journal)

        for src, dst in pairs:
            if not src.is_file() or src.stat().st_size < minimum_size:
                raise RuntimeError(f"Staged output is missing or too small: {src}")
            if src.resolve() == dst.resolve():
                raise ValueError(f"Staged and destination paths must differ: {dst}")
            with src.open("rb") as stream:
                os.fsync(stream.fileno())

        backup_dir = pathlib.Path(
            tempfile.mkdtemp(prefix=".publish-backup-", dir=parent)
        )
        entries = []
        try:
            for index, (_, dst) in enumerate(pairs):
                backup = None
                if dst.exists():
                    backup_path = backup_dir / str(index)
                    shutil.copy2(dst, backup_path)
                    with backup_path.open("rb") as stream:
                        os.fsync(stream.fileno())
                    backup = str(backup_path)
                entries.append({"destination": str(dst), "backup": backup})

            _fsync_directory(backup_dir)
            _write_journal(
                journal,
                {"backup_dir": str(backup_dir), "entries": entries},
            )

            for src, dst in pairs:
                os.replace(src, dst)
            _fsync_directory(parent)

            # Once the journal is durably removed, the new generation is the
            # committed state. A leftover backup directory is harmless.
            journal.unlink()
            _fsync_directory(parent)
            shutil.rmtree(backup_dir, ignore_errors=True)
        except Exception:
            if journal.exists():
                _recover(journal)
            else:
                shutil.rmtree(backup_dir, ignore_errors=True)
            raise
