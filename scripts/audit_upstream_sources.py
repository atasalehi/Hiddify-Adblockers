#!/usr/bin/env python3
"""Compare manifest-pinned upstream files with their current live bytes.

The audit is read-only: it never rewrites generated TXT/SRS outputs.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

ROOT = pathlib.Path(__file__).resolve().parents[1]
MANIFEST_DIR = ROOT / "rules" / "manifests"
REPORT_DIR = ROOT / "reports" / "upstream-audit"
USER_AGENT = "Hiddify-Adblockers-Upstream-Audit/2.2"
MAX_BYTES = 150 * 1024 * 1024
MAX_WORKERS = 2
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def download(url: str) -> tuple[str, int, str]:
    # Match the builders' cache-busting behavior so a stale CDN edge response
    # is not mistaken for the current upstream revision.
    separator = "&" if "?" in url else "?"
    request_url = f"{url}{separator}_sync={time.time_ns()}"
    request = urllib.request.Request(
        request_url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
        },
    )
    last_error = None
    for attempt in range(1, 5):
        try:
            digest = hashlib.sha256()
            total = 0
            with urllib.request.urlopen(request, timeout=120) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise RuntimeError(f"response exceeds {MAX_BYTES} bytes")
                    digest.update(chunk)
                if total == 0:
                    raise RuntimeError("empty response")
                return digest.hexdigest(), total, response.geturl()
        except (OSError, urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            last_error = exc
            if attempt < 4:
                time.sleep(min(2 ** attempt, 16))
    raise RuntimeError(str(last_error))


def fetch_ublock_tree(repository: str, ref: str) -> list[dict]:
    """Fetch the recursive Git tree so additions/removals cannot go unnoticed."""
    api_url = (
        f"https://api.github.com/repos/{repository}/git/trees/"
        f"{quote(ref, safe='')}?recursive=1"
    )
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(api_url, headers=headers)
    last_error = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status != 200:
                    raise RuntimeError(f"GitHub tree API HTTP {response.status}")
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("truncated"):
                raise RuntimeError("GitHub returned a truncated uBlock Origin tree")
            tree = payload.get("tree")
            if not isinstance(tree, list):
                raise RuntimeError("GitHub tree API returned an invalid tree")
            return tree
        except (OSError, urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < 3:
                time.sleep(attempt * 3)
    raise RuntimeError(str(last_error))


def compare_ublock_inventory(expected_ids: set[str], tree: list[dict]) -> dict:
    """Compare all recursive filters/**/*.txt paths with the pinned inventory."""
    live_ids = set()
    for item in tree:
        if (
            isinstance(item, dict)
            and item.get("type") == "blob"
            and isinstance(item.get("path"), str)
        ):
            path = item["path"]
            if path.startswith("filters/") and path.endswith(".txt"):
                live_ids.add(path[len("filters/"):])
    added = sorted(live_ids - expected_ids)
    removed = sorted(expected_ids - live_ids)
    return {
        "status": "MATCH" if not added and not removed else "CHANGED",
        "live_file_count": len(live_ids),
        "added_paths": added,
        "removed_paths": removed,
    }


def load_sources() -> tuple[list[pathlib.Path], list[dict]]:
    manifest_files = sorted(MANIFEST_DIR.glob("*.json"))
    if not manifest_files:
        raise RuntimeError(f"No manifests found in {MANIFEST_DIR}")

    records = []
    for path in manifest_files:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        upstream = manifest.get("upstream", {})
        if not isinstance(upstream, dict):
            raise RuntimeError(f"Invalid upstream metadata in {path.name}")
        sources = upstream.get("sources", [])
        if not isinstance(sources, list) or not sources:
            raise RuntimeError(f"No upstream sources in {path.name}")

        # uBlock Origin is pinned as one Git commit, with per-file SHA-256
        # records. Compare every recorded file against the current configured
        # branch rather than incorrectly treating each file as a URL-less source.
        if path.name == "ublockorigin.json":
            repository = upstream.get("git_repository")
            ref = upstream.get("git_ref")
            if not repository or not ref:
                raise RuntimeError("uBlock Origin manifest lacks git_repository/git_ref")
            expected_ids = set()
            for source in sources:
                source_id = source.get("id") if isinstance(source, dict) else None
                expected = source.get("sha256") if isinstance(source, dict) else None
                if (
                    not isinstance(source_id, str)
                    or not source_id
                    or "\\" in source_id
                    or "\x00" in source_id
                    or pathlib.PurePosixPath(source_id).is_absolute()
                    or ".." in pathlib.PurePosixPath(source_id).parts
                    or not source_id.endswith(".txt")
                ):
                    records.append({
                        "manifest": path.name, "source_id": str(source_id),
                        "url": None, "expected_sha256": expected,
                        "status": "INVALID_MANIFEST",
                        "error": "invalid uBlock Origin relative TXT path",
                    })
                    continue
                expected_ids.add(source_id)
                url = (
                    f"https://raw.githubusercontent.com/{repository}/"
                    f"{quote(ref, safe='')}/filters/{quote(source_id, safe='/')}"
                )
                records.append({
                    "manifest": path.name, "source_id": source_id,
                    "url": url, "expected_sha256": expected,
                })
            try:
                inventory = compare_ublock_inventory(
                    expected_ids, fetch_ublock_tree(repository, ref)
                )
                records.append({
                    "manifest": path.name,
                    "source_id": "__recursive_txt_inventory__",
                    "record_type": "inventory",
                    "url": f"https://api.github.com/repos/{repository}/git/trees/{quote(ref, safe='')}?recursive=1",
                    "expected_sha256": None,
                    **inventory,
                })
            except Exception as exc:
                records.append({
                    "manifest": path.name,
                    "source_id": "__recursive_txt_inventory__",
                    "record_type": "inventory",
                    "url": f"https://api.github.com/repos/{repository}/git/trees/{quote(ref, safe='')}?recursive=1",
                    "expected_sha256": None,
                    "status": "UNAVAILABLE",
                    "error": f"{type(exc).__name__}: {exc}",
                })
            continue

        for source in sources:
            if not isinstance(source, dict):
                records.append({
                    "manifest": path.name, "source_id": "unknown",
                    "url": None, "expected_sha256": None,
                    "status": "INVALID_MANIFEST", "error": "source record is not an object",
                })
                continue
            records.append({
                "manifest": path.name,
                "source_id": source.get("id", "unknown"),
                "kind": source.get("kind"),
                "path": source.get("path"),
                "url": source.get("url"),
                "expected_sha256": source.get("sha256"),
            })
    return manifest_files, records


def audit_one(item: dict) -> dict:
    result = dict(item)
    if result.get("status"):
        return result
    expected = result.get("expected_sha256")
    if result.get("kind") == "repository_artifact":
        raw_path = result.get("path")
        if (
            not isinstance(raw_path, str)
            or not raw_path
            or "\\" in raw_path
            or "\\x00" in raw_path
            or pathlib.PurePosixPath(raw_path).is_absolute()
            or ".." in pathlib.PurePosixPath(raw_path).parts
        ):
            result.update(status="INVALID_MANIFEST", error="invalid repository artifact path")
            return result
        if not isinstance(expected, str) or not SHA256_RE.fullmatch(expected):
            result.update(status="INVALID_MANIFEST", error="missing or invalid pinned SHA-256")
            return result
        target = (ROOT / pathlib.PurePosixPath(raw_path)).resolve()
        try:
            target.relative_to(ROOT.resolve())
        except ValueError:
            result.update(status="INVALID_MANIFEST", error="repository artifact path escapes checkout")
            return result
        try:
            data = target.read_bytes()
            actual = hashlib.sha256(data).hexdigest()
            result.update(
                status="MATCH" if actual == expected else "CHANGED",
                actual_sha256=actual,
                actual_bytes=len(data),
            )
        except OSError as exc:
            result.update(status="UNAVAILABLE", error=f"{type(exc).__name__}: {exc}")
        return result
    url = result.get("url")
    expected = result.get("expected_sha256")
    if not isinstance(url, str) or not url.startswith("https://"):
        result.update(status="INVALID_MANIFEST", error="missing or non-HTTPS source URL")
        return result
    if not isinstance(expected, str) or not SHA256_RE.fullmatch(expected):
        result.update(status="INVALID_MANIFEST", error="missing or invalid pinned SHA-256")
        return result
    try:
        actual, size, final_url = download(url)
        result.update(
            status="MATCH" if actual == expected else "CHANGED",
            actual_sha256=actual,
            actual_bytes=size,
            final_url=final_url,
        )
    except Exception as exc:
        result.update(status="UNAVAILABLE", error=f"{type(exc).__name__}: {exc}")
    return result


def main() -> int:
    manifest_files, source_records = load_sources()
    completed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(audit_one, item) for item in source_records]
        for future in concurrent.futures.as_completed(futures):
            row = future.result()
            completed.append(row)
            print(
                f"{row['status']:16} {row['manifest']}:{row['source_id']}",
                flush=True,
            )

    # Preserve manifest order in the report even though downloads run concurrently.
    order = {
        (item["manifest"], str(item["source_id"])): i
        for i, item in enumerate(source_records)
    }
    completed.sort(key=lambda row: order[(row["manifest"], str(row["source_id"]))])
    counts = {
        key: sum(row["status"] == key for row in completed)
        for key in ("MATCH", "CHANGED", "UNAVAILABLE", "INVALID_MANIFEST")
    }
    source_file_count = sum(row.get("record_type") != "inventory" for row in completed)
    report = {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "manifest_count": len(manifest_files),
        "source_count": source_file_count,
        "audit_record_count": len(completed),
        "inventory_check_count": sum(row.get("record_type") == "inventory" for row in completed),
        "counts": counts,
        "sources": completed,
        "interpretation": (
            "MATCH means live bytes equal the manifest SHA-256 snapshot. CHANGED means "
            "the upstream bytes differ and published output must not be described as current "
            "until rebuilt and revalidated. UNAVAILABLE means freshness could not be established. "
            "uBlock Origin files are checked individually and the recursive filters/**/*.txt inventory "
            "is compared with the manifest, so additions and removals are detected."
        ),
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = REPORT_DIR / "latest.json"
    md_path = REPORT_DIR / "latest.md"
    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    lines = [
        "# Live upstream integrity audit",
        "",
        f"- Checked (UTC): {report['checked_at_utc']}",
        f"- Manifests: {len(manifest_files)}",
        f"- Upstream files checked: {source_file_count}",
        f"- Recursive inventory checks: {report['inventory_check_count']}",
        "",
        "| Status | Count |",
        "|---|---:|",
    ]
    lines.extend(f"| {key} | {value} |" for key, value in counts.items())
    lines += [
        "",
        "| Manifest | Source ID | Status | Live bytes | URL |",
        "|---|---|---|---:|---|",
    ]
    for row in completed:
        url = (row.get("url") or "").replace("|", "%7C")
        lines.append(
            f"| {row['manifest']} | {row['source_id']} | {row['status']} | "
            f"{row.get('actual_bytes', '')} | {url} |"
        )
        if row.get("error"):
            lines.append(
                f"\nError for {row['manifest']} / {row['source_id']}: "
                f"{row['error']}\n"
            )
    lines += [
        "",
        "## Interpretation",
        "",
        "- MATCH: live bytes equal the SHA-256 snapshot recorded when the current output was built.",
        "- CHANGED: upstream bytes changed; this audit does not rebuild or silently replace outputs.",
        "- UNAVAILABLE: no freshness conclusion is possible.",
        "- uBlock Origin files recorded in the manifest are checked individually against the configured Git ref.",
        "- The recursive filters/**/*.txt inventory is also compared with the manifest; added or removed files are reported as CHANGED.",
        "- A successful audit does not prove semantic equivalence of TXT/SRS conversion; build and parity tests remain separate gates.",
        "",
    ]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"report": str(json_path.relative_to(ROOT)), "counts": counts}, indent=2))
    return 0 if not any(counts[key] for key in ("CHANGED", "UNAVAILABLE", "INVALID_MANIFEST")) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        raise SystemExit(2)
