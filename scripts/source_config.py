#!/usr/bin/env python3
"""Validated YAML readers for upstream source and repository configuration."""
from __future__ import annotations

import pathlib
from urllib.parse import urlparse

import yaml


def load_config(path: pathlib.Path) -> dict:
    path = pathlib.Path(path)
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"Cannot load YAML configuration {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Configuration root must be a YAML mapping: {path}")
    return value


def read_sources(path: pathlib.Path) -> list[tuple[str, str]]:
    config = load_config(path)
    entries = config.get("sources")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"No sources configured in {path}")
    pairs: list[tuple[str, str]] = []
    for index, item in enumerate(entries, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Source #{index} must be a mapping in {path}")
        source_id, url = item.get("id"), item.get("url")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError(f"Source #{index} has no valid id in {path}")
        if not isinstance(url, str) or not url.strip():
            raise ValueError(f"Source {source_id!r} has no valid URL in {path}")
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"Source {source_id!r} has an invalid HTTP(S) URL in {path}")
        pairs.append((source_id.strip(), url.strip()))
    ids = [source_id for source_id, _ in pairs]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate source IDs in {path}")
    return pairs


def _section(path: pathlib.Path, section: str | None) -> dict:
    config = load_config(path)
    value = config if section is None else config.get(section)
    if not isinstance(value, dict):
        raise ValueError(f"Missing or invalid YAML section {section!r} in {path}")
    return value


def read_scalar(path: pathlib.Path, key: str, section: str | None = None) -> str:
    value = _section(path, section).get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid scalar {key!r} in {path}")
    return value.strip()


def read_list(path: pathlib.Path, key: str, section: str | None = None) -> list[str]:
    value = _section(path, section).get(key)
    if not isinstance(value, list) or not value:
        raise ValueError(f"Missing or invalid list {key!r} in {path}")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"List {key!r} must contain only non-empty strings in {path}")
    normalized = [item.strip() for item in value]
    if len(normalized) != len(set(normalized)):
        raise ValueError(f"List {key!r} contains duplicates after whitespace normalization in {path}")
    return normalized
