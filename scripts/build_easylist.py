#!/usr/bin/env python3
"""Preserve EasyList ABP TXT and compile its safe host-wide subset to SRS."""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/sources/easylist.yaml"
from source_config import read_sources
SOURCE_URL = read_sources(CONFIG)[0][1]
FINAL_SRS_OUT = ROOT / "rules/easylist.srs"
FINAL_TXT_OUT = ROOT / "rules/easylist.txt"
FINAL_RAW_OUT = ROOT / "rules/easylist-upstream.txt"
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".easylist-stage-", dir=ROOT / "rules")
STAGE_DIR = pathlib.Path(STAGE_CONTEXT.name)
RAW_OUT = STAGE_DIR / "easylist-upstream.txt"
SRS_OUT = STAGE_DIR / "easylist.srs"
TXT_OUT = STAGE_DIR / "easylist.txt"
from output_publish import publish_outputs
from domain_utils import normalize_domain
from push_services import blocks_push_service_domain
# Only plain, host-wide ABP network blocking rules are safe to map to
# sing-box domain_suffix rules without changing resource/party semantics.
ABP_DOMAIN_RULE = re.compile(r"^\|\|([^\s^$*]+)\^$", re.IGNORECASE)
ABP_NETWORK_RULE_PREFIX = re.compile(r"^\|\|([^\s^$*]+)\^", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")


def fetch() -> str:
    separator = "&" if "?" in SOURCE_URL else "?"
    request_url = f"{SOURCE_URL}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.1"}
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} for {SOURCE_URL}")
        data = response.read()
    if not data:
        raise RuntimeError("EasyList response is empty")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError("EasyList response is not UTF-8 text") from exc
    sample = content[:4000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError("EasyList returned HTML instead of an ABP filter list")
    return content


def parse_domains(content: str) -> tuple[list[str], int]:
    domains: set[str] = set()
    ignored = 0
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "[", "#", "@@")):
            continue
        match = ABP_DOMAIN_RULE.fullmatch(line)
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


def preserve_source_for_txt(content: str) -> tuple[str, int]:
    """Preserve original source lines; remove only notification-breaking rules."""
    preserved_lines: list[str] = []
    removed_push_rules = 0
    for raw_line in content.splitlines(keepends=True):
        rule_line = raw_line.rstrip("\r\n").strip()
        match = ABP_NETWORK_RULE_PREFIX.match(rule_line)
        if match and blocks_push_service_domain(match.group(1)):
            removed_push_rules += 1
            continue
        preserved_lines.append(raw_line)
    source_content = "".join(preserved_lines)
    if source_content and not source_content.endswith(("\n", "\r")):
        source_content += "\n"
    output = (
        "! Hiddify-Adblockers: combined EasyList source\n"
        "! Non-DNS ABP rules are retained in TXT; SRS contains DNS-compatible rules only.\n"
        + source_content
    )
    return output, removed_push_rules


def main() -> None:
    content = fetch()
    domains, ignored = parse_domains(content)
    push_excluded = {domain for domain in domains if blocks_push_service_domain(domain)}
    domains = [domain for domain in domains if domain not in push_excluded]
    if not domains:
        raise RuntimeError(
            "No DNS-convertible EasyList rules remain after the configured push exclusions; "
            "refusing to publish TXT while retaining a stale SRS."
        )
    SRS_OUT.parent.mkdir(parents=True, exist_ok=True)
    txt_content, removed_push_rules = preserve_source_for_txt(content)
    TXT_OUT.write_text(txt_content, encoding="utf-8", newline="")
    # Keep the exact decoded upstream snapshot for Mobile Adblock to reuse.
    RAW_OUT.write_text(content, encoding="utf-8", newline="")
    # EasyList is a general browser ABP subscription, not an AdGuard DNS
    # Filter. Keep SRS conservative: only exact host-wide blocking rules can
    # be represented without request/resource context. The full source remains
    # preserved in TXT for a compatible browser filtering engine.
    with tempfile.TemporaryDirectory(prefix="easylist-") as temp_dir:
        source_file = pathlib.Path(temp_dir) / "easylist.json"
        source_file.write_text(
            json.dumps({"version": 1, "rules": [{"domain_suffix": domains}]}, separators=(",", ":")),
            encoding="utf-8",
        )
        subprocess.run(
            ["sing-box", "rule-set", "compile", "--output", str(SRS_OUT), str(source_file)],
            check=True,
            cwd=ROOT,
        )
    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size == 0:
        raise RuntimeError("EasyList SRS output is missing or empty")
    outputs = {TXT_OUT: FINAL_TXT_OUT, SRS_OUT: FINAL_SRS_OUT, RAW_OUT: FINAL_RAW_OUT}

    if not TXT_OUT.is_file() or TXT_OUT.stat().st_size == 0:
        raise RuntimeError("EasyList TXT output is missing or empty")
    publish_outputs(outputs, minimum_size=1)
    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes); "
        f"{len(domains)} unique plain domain rules are eligible for SRS; ignored {ignored} "
        f"other ABP filters; excluded {len(push_excluded)} unique mobile push service domains and {removed_push_rules} TXT rules."
    )
    print(f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes).")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
