#!/usr/bin/env python3
"""Build a merged sing-box SRS from ShadowWhisperer RAW domain lists."""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/sources/shadowwhisperer.yaml"
from source_config import read_scalar, read_list
REPOSITORY = read_scalar(CONFIG, "repository", "upstream").rstrip("/")
BRANCH = read_scalar(CONFIG, "branch", "upstream")
DIRECTORY = read_scalar(CONFIG, "directory", "upstream").strip("/")
BASE_URL = f"{REPOSITORY.replace('https://github.com/', 'https://raw.githubusercontent.com/')}/{BRANCH}/{DIRECTORY}"
FINAL_SRS_OUT = ROOT / "rules/shadowwhisperer.srs"
FINAL_TXT_OUT = ROOT / "rules/shadowwhisperer.txt"
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".shadowwhisperer-stage-", dir=ROOT / "rules")
STAGE_DIR = pathlib.Path(STAGE_CONTEXT.name)
SRS_OUT = STAGE_DIR / "shadowwhisperer.srs"
TXT_OUT = STAGE_DIR / "shadowwhisperer.txt"
from output_publish import publish_outputs
from domain_utils import normalize_domain
from push_services import blocks_push_service_domain
CATEGORIES = read_list(CONFIG, "categories", "upstream")

def fetch_category(category: str) -> str:
    url = f"{BASE_URL}/{category}"
    request_url = f"{url}?_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"}
    )
    last_error = None
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status} for {url}")
                data = response.read()
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
            if attempt == 4:
                raise RuntimeError(f"{category}: failed to download after {attempt} attempts: {exc}") from exc
            delay = 5 * attempt
            print(f"{category}: download attempt {attempt} failed ({exc}); retrying in {delay}s", flush=True)
            time.sleep(delay)
    if not data:
        raise RuntimeError(f"{category}: upstream response is empty")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{category}: response is not UTF-8 text") from exc
    sample = content[:1000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError(f"{category}: upstream returned HTML instead of a domain list")
    return content


def parse_category(category: str, content: str) -> tuple[set[str], int]:
    domains: set[str] = set()
    ignored = 0
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        # RAW files are domain-per-line; reject hosts-file/IP and URL syntax.
        if any(ch.isspace() for ch in line) or "://" in line or "/" in line:
            ignored += 1
            continue
        domain = normalize_domain(line)
        if not domain:
            ignored += 1
            continue
        domains.add(domain)
    # Validate the merged output, not each category independently: a category
    # can be temporarily empty or use entries outside this DNS-only format.
    return domains, ignored


def preserve_category_for_txt(category: str, content: str) -> tuple[str, int]:
    """Preserve original upstream lines except notification-breaking domains."""
    kept_lines: list[str] = []
    removed = 0
    for raw_line in content.splitlines(keepends=True):
        body = raw_line.rstrip("\r\n")
        candidate = body.split("#", 1)[0].strip()
        if candidate and blocks_push_service_domain(candidate):
            removed += 1
            continue
        kept_lines.append(raw_line)
    source_content = "".join(kept_lines)
    if source_content and not source_content.endswith(("\n", "\r")):
        source_content += "\n"
    section = (
        f"! ===== ShadowWhisperer upstream: {category} =====\n"
        f"! Source: {BASE_URL}/{category}\n"
        + source_content
    )
    return section, removed


def main() -> None:
    all_domains: set[str] = set()
    ignored = 0
    per_category = {}
    preserved_sections: list[str] = []
    removed_push_lines = 0
    for category in CATEGORIES:
        content = fetch_category(category)
        parsed, skipped = parse_category(category, content)
        all_domains.update(parsed)
        ignored += skipped
        per_category[category] = len(parsed)
        # TXT preserves upstream entries even when the DNS parser rejects them.
        preserved, removed = preserve_category_for_txt(category, content)
        preserved_sections.append(preserved)
        removed_push_lines += removed

    if not all_domains:
        raise RuntimeError("No DNS-convertible domains were found across the configured ShadowWhisperer categories")

    # Exclude known push-delivery hostnames, their subdomains, and any parent
    # suffix that would also match a protected endpoint in DNS domain_suffix rules.
    # This deliberately trades some broad vendor-root coverage for notification safety.
    push_excluded = {domain for domain in all_domains if blocks_push_service_domain(domain)}
    all_domains.difference_update(push_excluded)

    domains = sorted(all_domains)
    if not domains:
        raise RuntimeError(
            "No DNS-convertible ShadowWhisperer domains remain after push-service exclusions; "
            "refusing to publish TXT while retaining a stale SRS."
        )

    SRS_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text(
        "! Hiddify-Adblockers: ShadowWhisperer Ads + Tracking source collection\n"
        "! Original upstream entries are retained; mobile push endpoints and parent-domain rules that could block them are excluded.\n"
        + "\n".join(preserved_sections),
        encoding="utf-8",
        newline="",
    )
    with tempfile.TemporaryDirectory(prefix="shadowwhisperer-") as temp_dir:
        source_file = pathlib.Path(temp_dir) / "shadowwhisperer.json"
        source_file.write_text(
            json.dumps(
                {"version": 1, "rules": [{"domain_suffix": domains}]},
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        subprocess.run(
            ["sing-box", "rule-set", "compile", "--output", str(SRS_OUT), str(source_file)],
            check=True,
            cwd=ROOT,
        )

    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size == 0:
        raise RuntimeError("ShadowWhisperer SRS output is missing or empty")
    if not TXT_OUT.is_file() or TXT_OUT.stat().st_size == 0:
        raise RuntimeError("ShadowWhisperer TXT output is missing or empty")

    publish_outputs({SRS_OUT: FINAL_SRS_OUT, TXT_OUT: FINAL_TXT_OUT}, minimum_size=1)
    print(
        f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes) and "
        f"{FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) "
        f"from {len(domains)} unique domains in {len(CATEGORIES)} categories; "
        f"ignored {ignored} non-DNS/invalid entries for SRS; excluded {removed_push_lines} push-related source lines from TXT and {len(push_excluded)} unique push domains from SRS."
    )
    for category, count in per_category.items():
        print(f"  {category}: {count}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
