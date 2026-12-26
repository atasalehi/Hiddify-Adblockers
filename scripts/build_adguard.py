#!/usr/bin/env python3
"""Build combined AdGuard TXT and a native sing-box AdGuard binary Rule Set."""
from __future__ import annotations

import datetime as dt
import json
import re
import pathlib
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
FINAL_TXT_OUT = ROOT / "rules/adguard.txt"
FINAL_SRS_OUT = ROOT / "rules/adguard.srs"
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".adguard-stage-", dir=ROOT / "rules")
STAGE_DIR = pathlib.Path(STAGE_CONTEXT.name)
TXT_OUT = STAGE_DIR / "adguard.txt"
SRS_OUT = STAGE_DIR / "adguard.srs"
from output_publish import publish_outputs
from adguard_convert import convert_adguard
CONFIG = ROOT / "config/sources/adguard.yaml"
from source_config import read_sources
from domain_utils import normalize_domain
SOURCES = read_sources(CONFIG)
# Only plain domain rules and $all rules are safe to represent as DNS
# domain_suffix rules. $third-party is excluded because DNS cannot preserve
# its first-party/third-party context.
DOMAIN_RULE = re.compile(
    r"^\|\|([^\s^$*]+)\^(?:\$all)?$",
    re.IGNORECASE,
)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")


def fetch_source(name: str, url: str) -> str:
    separator = "&" if "?" in url else "?"
    request_url = f"{url}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"}
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} for {name}: {url}")
        data = response.read()
    if not data:
        raise RuntimeError(f"{name} response is empty ({len(data)} bytes)")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{name} response is not UTF-8 text") from exc
    sample = content[:5000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError(f"{name} returned HTML instead of a filter list")
    return content


def render_txt(contents: list[tuple[str, str]]) -> tuple[str, int]:
    """Add source attribution while preserving every upstream line verbatim."""
    output = [
        "! Hiddify-Adblockers: combined AdGuard source collection\n",
        "! Generated automatically; upstream filter content is retained.\n",
        "\n",
    ]
    source_rule_lines = 0
    for index, (name, content) in enumerate(contents):
        output.append(f"! ===== {name} =====\n\n")
        source_rule_lines += sum(
            1 for line in content.splitlines()
            if line.strip() and not line.lstrip().startswith(("!", "#", "["))
        )
        output.append(content)
        if content and not content.endswith(("\n", "\r")):
            output.append("\n")
        if index < len(contents) - 1:
            output.append("\n")
    return "".join(output), source_rule_lines


def collect_domains(contents: list[tuple[str, str]]) -> tuple[list[str], int]:
    domains: set[str] = set()
    ignored = 0
    for _, content in contents:
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("!", "#", "[", "@@")):
                continue
            match = DOMAIN_RULE.fullmatch(line)
            if not match:
                ignored += 1
                continue
            domain = normalize_domain(match.group(1))
            if not domain or domain.endswith(LOCAL_SUFFIXES):
                ignored += 1
                continue
            domains.add(domain)
    result = sorted(domains)
    return result, ignored


def write_txt(contents: list[tuple[str, str]]) -> int:
    rendered, source_rule_lines = render_txt(contents)
    TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text(rendered, encoding="utf-8", newline="")
    if TXT_OUT.stat().st_size == 0:
        raise RuntimeError("AdGuard TXT output is missing or empty")
    return source_rule_lines


def main() -> None:
    contents = [(name, fetch_source(name, url)) for name, url in SOURCES]
    domains, ignored = collect_domains(contents)
    unique_rules = write_txt(contents)
    # Use sing-box's official AdGuard converter instead of extracting only
    # exact ||domain^ rules. This preserves additional AdGuard rule types that
    # the converter can represent in its native binary Rule Set format.
    parsed_count = convert_adguard(TXT_OUT, SRS_OUT)
    if parsed_count == 0:
        raise RuntimeError(
            "The AdGuard converter found zero supported rules; refusing to publish TXT "
            "while retaining a stale SRS."
        )
    publish_outputs(
        {TXT_OUT: FINAL_TXT_OUT, SRS_OUT: FINAL_SRS_OUT},
        minimum_size=1,
    )
    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) with "
        f"{unique_rules} source rule lines (duplicates retained); converter parsed-rule count: {parsed_count}; "
        f"{len(domains)} exact domain rules were identified by the diagnostic parser; "
        f"ignored {ignored} non-domain or unsupported entries for the diagnostic parser."
    )
    if parsed_count != 0:
        print(f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes).")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
