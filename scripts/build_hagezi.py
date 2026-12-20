#!/usr/bin/env python3
"""Fetch the configured HaGeZi upstream lists and build merged TXT + sing-box SRS."""
from __future__ import annotations

import datetime as dt
import pathlib
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/sources/hagezi.yaml"
FINAL_TXT_OUT = ROOT / "rules/hagezi.txt"
FINAL_SRS_OUT = ROOT / "rules/hagezi.srs"
import tempfile
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".hagezi-stage-", dir=ROOT / "rules")
STAGE_DIR = pathlib.Path(STAGE_CONTEXT.name)
TXT_OUT = STAGE_DIR / "hagezi.txt"
SRS_OUT = STAGE_DIR / "hagezi.srs"
from output_publish import publish_outputs

# Keep the source configuration deliberately simple and dependency-free.
def read_sources() -> list[tuple[str, str]]:
    lines = CONFIG.read_text(encoding="utf-8").splitlines()
    sources: list[tuple[str, str]] = []
    current_id: str | None = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("- id:"):
            current_id = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("url:"):
            if not current_id:
                raise ValueError("Source URL found without an id")
            sources.append((current_id, stripped.split(":", 1)[1].strip()))
            current_id = None
    if not sources:
        raise ValueError("No HaGeZi sources are configured")
    source_ids = [source_id for source_id, _ in sources]
    if len(source_ids) != len(set(source_ids)):
        raise ValueError("Duplicate HaGeZi source IDs are configured")
    return sources


def fetch(url: str) -> str:
    # Cache-busting query prevents stale CDN edge responses while retaining the
    # exact upstream URL in the checked-in source configuration.
    separator = "&" if "?" in url else "?"
    request_url = f"{url}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url,
        headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"},
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} for {url}")
        data = response.read()
    if not data:
        raise RuntimeError(f"Upstream response is empty or suspiciously small: {url}")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"Upstream is not UTF-8 text: {url}") from exc
    if "<html" in text[:500].lower() or "<!doctype" in text[:500].lower():
        raise RuntimeError(f"Upstream returned HTML instead of a filter: {url}")
    return text.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n"


def main() -> None:
    sections: list[str] = []
    total_lines = 0
    for source_id, url in read_sources():
        content = fetch(url)
        entries = [
            line for line in content.splitlines()
            if line.strip() and not line.lstrip().startswith(("!", "#"))
        ]
        # Keep each fetched source in the merged TXT even when it currently
        # contains only comments/metadata. A zero count for one source is not a
        # size/count threshold; validate the aggregate after fetching all sources.
        if not entries:
            print(f"WARNING: {source_id}: no non-comment filter entries found.")
        total_lines += len(entries)
        sections.append(
            f"! ===== HaGeZi upstream: {source_id} =====\n"
            f"! Source: {url}\n"
            f"{content}"
        )
        print(f"Fetched {source_id}: {len(entries)} filter entries")

    if total_lines == 0:
        raise RuntimeError("No non-comment filter entries were found across the configured HaGeZi sources")

    merged = "\n".join(sections)

    TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text(
        f"! Generated automatically. Do not edit manually.\n"
        f"! Upstream sources: {len(read_sources())}\n"
        f"! Non-comment source entries before conversion: {total_lines}\n"
        f"! Generated at: {dt.datetime.now(dt.timezone.utc).isoformat()}\n"
        f"{merged}",
        encoding="utf-8",
        newline="\n",
    )

    # Use the official sing-box AdGuard converter; do not fake SRS by renaming TXT.
    subprocess.run(
        ["sing-box", "rule-set", "convert", "--type", "adguard",
         "--output", str(SRS_OUT), str(TXT_OUT)],
        check=True,
        cwd=ROOT,
    )
    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size == 0:
        raise RuntimeError("SRS output is missing or suspiciously small")

    # sing-box intentionally cannot decompile AdGuard-backed SRS files:
    # its decompiler rejects rule sets containing AdGuardDomain entries.
    # A successful official conversion plus non-empty output is the valid
    # structural check for this source format. Do not use decompile here.
    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size == 0:
        raise RuntimeError("SRS output is missing or suspiciously small")

    publish_outputs({TXT_OUT: FINAL_TXT_OUT, SRS_OUT: FINAL_SRS_OUT}, minimum_size=1)
    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) and "
        f"{FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes); "
        f"{total_lines} source entries fetched."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
