#!/usr/bin/env python3
"""Preserve the upstream ABP auxiliary subscription separately from DNS blocklists."""
from __future__ import annotations

import datetime as dt
import pathlib
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/sources/mobile-abp-auxiliary.yaml"
from source_config import read_sources
from output_publish import publish_outputs

SOURCES = read_sources(CONFIG)
FINAL_TXT_OUT = ROOT / "rules/mobile-abp-auxiliary.txt"

ABP_COSMETIC_SEPARATORS = ("##", "#@#", "#?#", "#@?#", "#$#", "#@$#", "#%#", "#@%#")


def _is_recognized_abp_filter(line: str) -> bool:
    if line.startswith(("@@", "||", "|")):
        return True
    if len(line) > 2 and line.startswith("/") and line.endswith("/"):
        return True
    return any(separator in line for separator in ABP_COSMETIC_SEPARATORS)


def validate_filter_subscription(content: str) -> int:
    """Reject empty/non-filter responses without misclassifying valid ABP rule types."""
    active = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "[", ";")):
            continue
        if line.startswith("#") and not line.startswith(
            ("##", "#@#", "#?#", "#@?#", "#$#", "#@$#", "#%#", "#@%#")
        ):
            continue
        active.append(line)
    if not active:
        raise RuntimeError("ABP auxiliary source contains no active filter entries")
    if not any(_is_recognized_abp_filter(line) for line in active):
        raise RuntimeError("Upstream response does not contain recognizable ABP filter syntax")
    return len(active)


def render_txt(content: str, source_url: str) -> str:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    if normalized and not normalized.endswith("\n"):
        normalized += "\n"
    return (
        "! Hiddify-Adblockers: Mobile ABP auxiliary subscription (native ABP syntax; no SRS)\n"
        "! The upstream exceptionrules subscription can contain network, exception and cosmetic filters.\n"
        "! Keep separate from DNS blocklists; it is not a DNS rule-set.\n"
        f"! Source: {source_url}\n"
        + normalized
    )


def fetch(source_id: str, source_url: str) -> str:
    separator = "&" if "?" in source_url else "?"
    request_url = f"{source_url}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(request_url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"})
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
        raise RuntimeError("Mobile ABP Auxiliary expects exactly one configured upstream source")
    source_id, source_url = SOURCES[0]
    content = fetch(source_id, source_url)
    count = validate_filter_subscription(content)
    rendered = render_txt(content, source_url)
    rules_dir = ROOT / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mobile-abp-auxiliary-stage-", dir=rules_dir) as temp:
        staged = pathlib.Path(temp) / "mobile-abp-auxiliary.txt"
        staged.write_text(rendered, encoding="utf-8", newline="\n")
        if staged.stat().st_size == 0:
            raise RuntimeError("Mobile ABP Auxiliary TXT output is missing or empty")
        publish_outputs({staged: FINAL_TXT_OUT}, minimum_size=1)
    print(f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) with {count} active ABP filter lines; no SRS is generated.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
