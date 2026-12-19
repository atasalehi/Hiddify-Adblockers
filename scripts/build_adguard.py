#!/usr/bin/env python3
"""Build combined AdGuard TXT and a domain-only sing-box SRS."""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import pathlib
import re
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
CONFIG = ROOT / "config/sources/adguard.yaml"
from source_config import read_sources
SOURCES = read_sources(CONFIG)
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z",
    re.IGNORECASE,
)
# Only plain domain rules and $all rules are safe to represent as DNS
# domain_suffix rules. $third-party is excluded because DNS cannot preserve
# its first-party/third-party context.
DOMAIN_RULE = re.compile(
    r"^\|\|([a-z0-9.-]+)\^(?:\$all)?$",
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
    if len(data) < 500:
        raise RuntimeError(f"{name} response is empty or suspiciously small ({len(data)} bytes)")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{name} response is not UTF-8 text") from exc
    sample = content[:5000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError(f"{name} returned HTML instead of a filter list")
    if not any(marker in sample for marker in ("||", "[adblock", "! title", "!")):
        raise RuntimeError(f"{name} response does not look like a filter list")
    return content


def strip_embedded_excluded_sources(content: str) -> tuple[str, int]:
    """Remove excluded third-party sections embedded inside an upstream list."""
    lines = content.splitlines()
    marker = ("! source name: " + "adblock" + "id adservers").casefold()
    kept: list[str] = []
    removed_sections = 0
    index = 0
    while index < len(lines):
        if lines[index].strip().casefold() == marker:
            end = index + 1
            while end < len(lines) and not lines[end].strip().casefold().startswith("! source name:"):
                end += 1
            if end == len(lines):
                raise RuntimeError("An embedded excluded source section has no closing source boundary")
            removed_sections += 1
            index = end
            continue
        kept.append(lines[index])
        index += 1
    return "\n".join(kept) + "\n", removed_sections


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
            domain = match.group(1).rstrip(".").lower()
            if domain.endswith(LOCAL_SUFFIXES):
                ignored += 1
                continue
            try:
                ipaddress.ip_address(domain)
                ignored += 1
                continue
            except ValueError:
                pass
            if not DOMAIN_RE.fullmatch(domain):
                ignored += 1
                continue
            domains.add(domain)
    result = sorted(domains)
    if len(result) < 1000:
        raise RuntimeError(
            f"Parsed only {len(result)} safe domain rules; refusing to publish a suspiciously small SRS"
        )
    return result, ignored


def write_txt(contents: list[tuple[str, str]]) -> int:
    seen_rules: set[str] = set()
    output: list[str] = [
        "! Hiddify-Adblockers: combined AdGuard source collection",
        "! Generated automatically; source rules are preserved where possible.",
        "",
    ]
    unique_rules = 0
    for name, content in contents:
        output.extend([f"! ===== {name} =====", ""])
        for raw_line in content.splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()
            if stripped and not stripped.startswith(("!", "#", "[")):
                if stripped in seen_rules:
                    continue
                seen_rules.add(stripped)
                unique_rules += 1
            output.append(line)
        output.append("")
    TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")
    if TXT_OUT.stat().st_size < 1000:
        raise RuntimeError("AdGuard TXT output is missing or suspiciously small")
    return unique_rules


def main() -> None:
    contents = [(name, fetch_source(name, url)) for name, url in SOURCES]
    cleaned_contents: list[tuple[str, str]] = []
    removed_embedded_sections = 0
    for name, content in contents:
        if name == "adguard-dns-filter":
            content, removed = strip_embedded_excluded_sources(content)
            removed_embedded_sections += removed
        cleaned_contents.append((name, content))
    contents = cleaned_contents
    domains, ignored = collect_domains(contents)
    unique_rules = write_txt(contents)
    with tempfile.TemporaryDirectory(prefix="adguard-") as temp_dir:
        source_file = pathlib.Path(temp_dir) / "adguard.json"
        source_file.write_text(
            json.dumps({"version": 1, "rules": [{"domain_suffix": domains}]}, separators=(",", ":")),
            encoding="utf-8",
        )
        subprocess.run(
            ["sing-box", "rule-set", "compile", "--output", str(SRS_OUT), str(source_file)],
            check=True,
            cwd=ROOT,
        )
    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size < 1000:
        raise RuntimeError("AdGuard SRS output is missing or suspiciously small")
    print(
        publish_outputs({TXT_OUT: FINAL_TXT_OUT, SRS_OUT: FINAL_SRS_OUT}, minimum_size=1000)
    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) with "
        f"{unique_rules} unique source rules; built {FINAL_SRS_OUT.relative_to(ROOT)} "
        f"({FINAL_SRS_OUT.stat().st_size} bytes) from {len(domains)} unique domain rules; "
        f"ignored {ignored} non-domain or unsupported rules for SRS; removed {removed_embedded_sections} embedded excluded source sections."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
