#!/usr/bin/env python3
"""Validate generated artifacts, source manifests and release tags."""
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
        expected_suffix = {"txt": ".txt", "srs": ".srs"}[fmt]
        actual_suffix = pathlib.PurePosixPath(raw_path).suffix.lower() if isinstance(raw_path, str) else ""
        if actual_suffix != expected_suffix:
            raise RuntimeError(
                f"Artifact path/format mismatch for {raw_path}: "
                f"format {fmt!r} requires the {expected_suffix} extension"
            )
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

    # The index must enumerate every generated TXT/SRS output. This prevents
    # retired or accidental artifacts (for example all.txt, all.srs or
    # easylist-upstream.txt) from silently reappearing.
    output_directory = root / "rules"
    actual_output_paths = {
        path.relative_to(root).as_posix()
        for path in output_directory.rglob("*")
        if path.is_file() and path.suffix.lower() in {".txt", ".srs"}
    }
    extra_outputs = actual_output_paths - artifact_paths
    missing_outputs = artifact_paths - actual_output_paths
    if extra_outputs or missing_outputs:
        details = []
        if extra_outputs:
            details.append("unindexed: " + ", ".join(sorted(extra_outputs)))
        if missing_outputs:
            details.append("missing: " + ", ".join(sorted(missing_outputs)))
        raise RuntimeError(
            "Generated TXT/SRS files differ from rules/index.json (" + "; ".join(details) + ")"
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


def validate_release_inputs(root: pathlib.Path) -> dict[str, int]:
    """Validate only generated outputs and their source manifests."""
    return validate_artifacts_and_manifests(root)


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
