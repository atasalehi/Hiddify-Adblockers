#!/usr/bin/env python3
"""Preserve ABP exception/allowlist rules separately from DNS blocklists."""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/sources/mobile-allowlist.yaml"
from source_config import read_sources
from output_publish import publish_outputs

SOURCES = read_sources(CONFIG)
FINAL_TXT_OUT = ROOT / "rules/mobile-allowlist.txt"


COSMETIC_DOMAIN_RE = re.compile(
    r"~?(?:\*|(?:[a-z0-9_-]+\.)*[a-z0-9_-]+)\Z",
    re.IGNORECASE,
)


def _is_abp_cosmetic_exception(line: str) -> bool:
    """Accept ABP element-hiding exceptions, including domain-scoped exceptions."""
    if "#@#" not in line:
        return False
    domains, selector = line.split("#@#", 1)
    if not selector.strip():
        return False
    if not domains:
        return True
    return all(
        domain and COSMETIC_DOMAIN_RE.fullmatch(domain)
        for domain in domains.split(",")
    )


def validate_allowlist(content: str) -> int:
    active = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "[", ";")):
            continue
        # "#@#" is an ABP cosmetic exception, not a comment.
        if line.startswith("#") and not line.startswith("#@#"):
            continue
        active.append(line)
    if not active:
        raise RuntimeError("Acceptable Ads source contains no active exception rules")
    invalid = [
        line for line in active
        if not (line.startswith("@@") or _is_abp_cosmetic_exception(line))
    ]
    if invalid:
        raise RuntimeError(
            "Allowlist source contains active non-exception rules; refusing to mix "
            f"blocking rules into the allowlist (examples: {invalid[:3]})"
        )
    return len(active)


def render_txt(content: str, source_url: str) -> str:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    if normalized and not normalized.endswith("\n"):
        normalized += "\n"
    return (
        "! Hiddify-Adblockers: Mobile Allowlist (ABP exceptions only; not a DNS blocklist)\n"
        "! This file contains allow/exception rules and must not be merged into a blocking list.\n"
        f"! Source: {source_url}\n"
        + normalized
    )


def fetch(source_id: str, source_url: str) -> str:
    separator = "&" if "?" in source_url else "?"
    request_url = f"{source_url}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"}
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        if response.status != 200:
            raise RuntimeError(f"{source_id}: HTTP {response.status}")
        data = response.read()
    if not data:
        raise RuntimeError(f"{source_id}: upstream response is empty")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{source_id}: upstream response is not UTF-8 text") from exc
    sample = content[:3000].lower()
    if "<html" in sample or "<!doctype" in sample or "404: not found" in sample:
        raise RuntimeError(f"{source_id}: upstream returned HTML/error content")
    return content


def main() -> None:
    if len(SOURCES) != 1:
        raise RuntimeError("Mobile Allowlist currently expects exactly one configured upstream source")
    source_id, source_url = SOURCES[0]
    content = fetch(source_id, source_url)
    count = validate_allowlist(content)
    rendered = render_txt(content, source_url)
    rules_dir = ROOT / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mobile-allowlist-stage-", dir=rules_dir) as temp:
        staged = pathlib.Path(temp) / "mobile-allowlist.txt"
        staged.write_text(rendered, encoding="utf-8", newline="\n")
        if staged.stat().st_size == 0:
            raise RuntimeError("Mobile Allowlist TXT output is missing or empty")
        publish_outputs({staged: FINAL_TXT_OUT}, minimum_size=1)
    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) "
        f"with {count} ABP exception rules from {source_id}; no SRS is generated."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
