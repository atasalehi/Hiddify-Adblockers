#!/usr/bin/env python3
"""Validate generated artifacts, source manifests and licensing before release."""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from typing import Any


EXPECTED_ARTIFACTS = {"txt": 7, "srs": 8}
EXPECTED_MANIFESTS = 9
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_TAG_RE = re.compile(
    r"^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def validate_release_tag(tag: str) -> str:
    """Require a valid v-prefixed SemVer 2.0.0 tag."""
    if not isinstance(tag, str) or not SEMVER_TAG_RE.fullmatch(tag):
        raise RuntimeError(f"Invalid release tag: {tag!r}; expected vMAJOR.MINOR.PATCH")
    return tag


def _read_json(path: pathlib.Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unable to read JSON file {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"JSON root must be an object: {path}")
    return value


def _safe_file(root: pathlib.Path, raw_path: str) -> pathlib.Path:
    if not isinstance(raw_path, str) or not raw_path or "\\" in raw_path or "\x00" in raw_path:
        raise RuntimeError(f"Invalid relative path: {raw_path!r}")
    relative = pathlib.PurePosixPath(raw_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise RuntimeError(f"Unsafe relative path: {raw_path}")
    resolved_root = root.resolve()
    target = root.joinpath(*relative.parts).resolve()
    try:
        target.relative_to(resolved_root)
    except ValueError as exc:
        raise RuntimeError(f"Path escapes repository root: {raw_path}") from exc
    return target


def validate_artifacts_and_manifests(root: pathlib.Path) -> dict[str, int]:
    root = pathlib.Path(root).resolve()
    index = _read_json(root / "rules/index.json")
    artifacts = index.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise RuntimeError("rules/index.json has no artifacts")

    artifact_paths: set[str] = set()
    format_counts = {"txt": 0, "srs": 0}
    for item in artifacts:
        if not isinstance(item, dict):
            raise RuntimeError("Index contains a non-object artifact record")
        raw_path = item.get("path")
        fmt = item.get("format")
        if fmt not in format_counts:
            raise RuntimeError(f"Unsupported artifact format for {raw_path}: {fmt}")
        if raw_path in artifact_paths:
            raise RuntimeError(f"Duplicate indexed artifact path: {raw_path}")
        artifact_paths.add(raw_path)
        path = _safe_file(root, raw_path)
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Indexed artifact is missing or empty: {raw_path}")
        format_counts[fmt] += 1

    if format_counts != EXPECTED_ARTIFACTS:
        raise RuntimeError(
            f"Unexpected indexed artifact counts: {format_counts}; "
            f"expected {EXPECTED_ARTIFACTS}"
        )

    manifest_dir = root / "rules/manifests"
    manifest_paths = sorted(manifest_dir.glob("*.json"))
    if len(manifest_paths) != EXPECTED_MANIFESTS:
        raise RuntimeError(
            f"Expected {EXPECTED_MANIFESTS} source manifests, found {len(manifest_paths)}"
        )

    manifest_output_paths: set[str] = set()
    checked_hashes = 0
    for manifest_path in manifest_paths:
        manifest = _read_json(manifest_path)
        validation = manifest.get("validation")
        if not isinstance(validation, dict):
            raise RuntimeError(f"Manifest lacks validation metadata: {manifest_path.name}")
        outputs = validation.get("outputs")
        if not isinstance(outputs, list) or not outputs:
            raise RuntimeError(f"Manifest has no output records: {manifest_path.name}")
        for output in outputs:
            if not isinstance(output, dict):
                raise RuntimeError(f"Invalid output record in {manifest_path.name}")
            raw_path = output.get("path")
            expected = output.get("sha256")
            if not isinstance(raw_path, str) or raw_path not in artifact_paths:
                raise RuntimeError(
                    f"Manifest output is absent from rules/index.json: {raw_path!r}"
                )
            if not isinstance(expected, str) or not SHA256_RE.fullmatch(expected):
                raise RuntimeError(f"Invalid SHA-256 for {raw_path}")
            path = _safe_file(root, raw_path)
            if not path.is_file():
                raise RuntimeError(f"Manifest output is missing: {raw_path}")
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != expected:
                raise RuntimeError(f"Manifest SHA-256 mismatch: {raw_path}")
            if raw_path in manifest_output_paths:
                raise RuntimeError(f"Output appears in multiple manifests: {raw_path}")
            manifest_output_paths.add(raw_path)
            checked_hashes += 1

    untracked = artifact_paths - manifest_output_paths
    if untracked:
        raise RuntimeError(
            "Indexed artifacts are not covered by a source manifest: "
            + ", ".join(sorted(untracked))
        )
    return {
        "indexed_artifacts": len(artifacts),
        "txt_artifacts": format_counts["txt"],
        "srs_artifacts": format_counts["srs"],
        "manifests": len(manifest_paths),
        "checked_hashes": checked_hashes,
    }


def validate_source_licenses(root: pathlib.Path) -> dict[str, int]:
    inventory = _read_json(pathlib.Path(root) / "docs/license-review.json")
    sources = inventory.get("sources")
    if not isinstance(sources, list) or not sources:
        raise RuntimeError("docs/license-review.json has no sources")

    seen: set[tuple[str, str]] = set()
    license_items: dict[tuple[str, str], dict[str, Any]] = {}
    pending: list[dict[str, Any]] = []
    verified = 0
    for item in sources:
        if not isinstance(item, dict):
            raise RuntimeError("License inventory contains a non-object record")
        source_id = item.get("id")
        collection = item.get("collection")
        if not isinstance(source_id, str) or not source_id or not isinstance(collection, str) or not collection:
            raise RuntimeError("License inventory contains a source without id/collection")
        key = (collection, source_id)
        if key in seen:
            raise RuntimeError(f"Duplicate license record: {collection}/{source_id}")
        seen.add(key)
        license_items[key] = item
        if not isinstance(item.get("url"), str) or not item["url"].startswith(("https://", "http://")):
            raise RuntimeError(f"Missing upstream URL for {collection}/{source_id}")
        if item.get("review_status") == "verified":
            if not item.get("spdx") or not item.get("license_url"):
                raise RuntimeError(
                    f"Verified source lacks SPDX/license evidence: {collection}/{source_id}"
                )
            verified += 1
        else:
            pending.append(item)

    if inventory.get("verified_count") != verified:
        raise RuntimeError("License inventory verified_count is inconsistent")
    if inventory.get("review_required_count") != len(pending):
        raise RuntimeError("License inventory review_required_count is inconsistent")

    # Keep the license inventory synchronized with the exact upstream IDs in
    # every checked-in source manifest. uBlock Origin is handled at repository
    # level because its builder recursively discovers 25 TXT files in uAssets.
    manifest_collection_by_name = {
        "adguard.json": "adguard",
        "easylist.json": "easylist",
        "goodbyeads.json": "goodbyeads",
        "hagezi.json": "hagezi",
        "mobile-adblock.json": "mobile-adblock",
        "mobile-abp-auxiliary.json": "mobile-abp-auxiliary",
        "oisd-big.json": "oisd-big",
        "shadowwhisperer.json": "shadowwhisperer",
        "ublockorigin.json": "ublockorigin",
    }
    expected_keys: set[tuple[str, str]] = set()
    expected_urls: dict[tuple[str, str], str] = {}
    expected_repositories: dict[tuple[str, str], str] = {}
    manifest_dir = pathlib.Path(root) / "rules/manifests"
    manifest_paths = sorted(manifest_dir.glob("*.json"))
    if {path.name for path in manifest_paths} != set(manifest_collection_by_name):
        raise RuntimeError("Source manifest set does not match the license inventory schema")
    for manifest_path in manifest_paths:
        collection = manifest_collection_by_name[manifest_path.name]
        manifest = _read_json(manifest_path)
        upstream = manifest.get("upstream")
        upstream_sources = upstream.get("sources") if isinstance(upstream, dict) else None
        if not isinstance(upstream_sources, list) or not upstream_sources:
            raise RuntimeError(f"Manifest has no upstream source IDs: {manifest_path.name}")
        if collection == "ublockorigin":
            key = (collection, "uassets-filters-recursive")
            repository = upstream.get("git_repository")
            if not isinstance(repository, str) or "/" not in repository:
                raise RuntimeError("uBlock Origin manifest lacks a valid git_repository")
            expected_keys.add(key)
            expected_repositories[key] = repository
            continue
        for source in upstream_sources:
            source_id = source.get("id") if isinstance(source, dict) else None
            source_url = source.get("url") if isinstance(source, dict) else None
            if not isinstance(source_id, str) or not source_id:
                raise RuntimeError(f"Invalid upstream source ID in {manifest_path.name}")
            if not isinstance(source_url, str) or not source_url.startswith(("https://", "http://")):
                raise RuntimeError(f"Invalid upstream URL for {collection}/{source_id}")
            key = (collection, source_id)
            expected_keys.add(key)
            expected_urls[key] = source_url
    if seen != expected_keys:
        missing = sorted(expected_keys - seen)
        extra = sorted(seen - expected_keys)
        raise RuntimeError(
            f"License inventory/source manifest mismatch; missing={missing}, extra={extra}"
        )

    for key, expected_url in expected_urls.items():
        actual_url = license_items[key]["url"]
        if actual_url != expected_url:
            raise RuntimeError(
                f"License inventory URL differs from source manifest for {key[0]}/{key[1]}: "
                f"inventory={actual_url}, manifest={expected_url}"
            )
    for key, expected_repository in expected_repositories.items():
        item = license_items[key]
        if item.get("upstream") != expected_repository:
            raise RuntimeError(
                f"License inventory repository differs from uBlock manifest: "
                f"inventory={item.get('upstream')}, manifest={expected_repository}"
            )

    if pending:
        examples = ", ".join(
            f"{item['collection']}/{item['id']}" for item in pending[:12]
        )
        raise RuntimeError(
            f"Release blocked: {len(pending)} of {len(sources)} sources still require "
            f"license review. Examples: {examples}"
        )
    return {"license_sources": len(sources), "verified_licenses": verified}


def validate_release_inputs(root: pathlib.Path) -> dict[str, int]:
    artifact_summary = validate_artifacts_and_manifests(root)
    license_summary = validate_source_licenses(root)
    return {**artifact_summary, **license_summary}


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    summary = validate_release_inputs(root)
    print(
        "Release inputs valid: "
        + ", ".join(f"{key}={value}" for key, value in summary.items())
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(1)
