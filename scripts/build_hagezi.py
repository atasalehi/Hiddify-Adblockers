#!/usr/bin/env python3
"""Fetch the configured HaGeZi upstream lists and build merged TXT + sing-box SRS."""
from __future__ import annotations

import datetime as dt
import pathlib
import re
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
from adguard_convert import convert_adguard

# Preserve native mobile push transports across Android vendors and Apple.
# Parent-domain rules are excluded only when they would cover a known push host.
PUSH_SERVICE_SUFFIXES = {
    "fcm.googleapis.com",
    "fcmtoken.googleapis.com",
    "fcm-xmpp.googleapis.com",
    "fcmregistrations.googleapis.com",
    "firebaseinstallations.googleapis.com",
    "mtalk.google.com",
    "android.googleapis.com",
    "push.apple.com",
    "courier-push-apple.com.akadns.net",
    "courier-sandbox-push-apple.com.akadns.net",
    "wns.windows.com",
    "notify.windows.com",
    "push.hicloud.com",
    "push-api.cloud.huawei.com",
    "push.samsungosp.com",
    "api.xmpush.xiaomi.com",
    "vip-api.xmpush.xiaomi.com",
    "xmpush.xiaomi.com",
    "push.heytapmobi.com",
    "push.vivo.com.cn",
    "onesignal.com",
}
DOMAIN_RULE_PREFIX = re.compile(r"^\|\|([a-z0-9.-]+)\^", re.IGNORECASE)


def blocks_push_service_domain(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    return any(
        domain == suffix or domain.endswith("." + suffix) or suffix.endswith("." + domain)
        for suffix in PUSH_SERVICE_SUFFIXES
    )


def preserve_source_without_push_endpoints(content: str) -> tuple[str, int]:
    kept = []
    removed = 0
    for raw_line in content.splitlines():
        match = DOMAIN_RULE_PREFIX.match(raw_line.strip())
        if match and blocks_push_service_domain(match.group(1)):
            removed += 1
            continue
        kept.append(raw_line)
    return "\n".join(kept).strip() + "\n", removed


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
        raise RuntimeError(f"Upstream response is empty: {url}")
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
    removed_push_total = 0
    for source_id, url in read_sources():
        content = fetch(url)
        content, removed_push = preserve_source_without_push_endpoints(content)
        removed_push_total += removed_push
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
        f"! Mobile push endpoint rules excluded: {removed_push_total}\n"
        f"! Generated at: {dt.datetime.now(dt.timezone.utc).isoformat()}\n"
        f"{merged}",
        encoding="utf-8",
        newline="\n",
    )

    # Use the official converter; preserve the previous SRS if it recognizes
    # no rules in a future upstream revision, while still publishing source TXT.
    parsed_count = convert_adguard(TXT_OUT, SRS_OUT)
    outputs = {TXT_OUT: FINAL_TXT_OUT}
    if parsed_count == 0:
        print("WARNING: the HaGeZi converter found no supported rules; preserving the previous SRS.")
    else:
        outputs[SRS_OUT] = FINAL_SRS_OUT

    publish_outputs(outputs, minimum_size=1)
    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes); "
        f"converter parsed-rule count: {parsed_count}; {total_lines} source entries fetched; "
        f"excluded {removed_push_total} mobile push endpoint rules."
    )
    if parsed_count != 0:
        print(f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes).")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
