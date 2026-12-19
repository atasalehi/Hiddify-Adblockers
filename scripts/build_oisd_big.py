#!/usr/bin/env python3
"""Build a sing-box SRS rule-set from the official OISD Big AdGuard list."""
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
CONFIG = ROOT / "config/sources/oisd-big.yaml"
from source_config import read_sources
SOURCE_URL = read_sources(CONFIG)[0][1]
FINAL_SRS_OUT = ROOT / "rules/oisd-big.srs"
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".oisd-big-stage-", dir=ROOT / "rules")
SRS_OUT = pathlib.Path(STAGE_CONTEXT.name) / "oisd-big.srs"
from output_publish import publish_outputs
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z",
    re.IGNORECASE,
)
ABP_DOMAIN_RULE = re.compile(r"^\|\|([a-z0-9.-]+)\^$", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")


def fetch() -> str:
    separator = "&" if "?" in SOURCE_URL else "?"
    request_url = f"{SOURCE_URL}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"}
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} for {SOURCE_URL}")
        data = response.read()
    if not data or len(data) < 100_000:
        raise RuntimeError("OISD Big response is empty or suspiciously small")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError("OISD Big response is not UTF-8 text") from exc
    sample = content[:2000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError("OISD returned HTML instead of an AdGuard list")
    if "adblock" not in sample and "||" not in sample:
        raise RuntimeError("OISD response does not look like an AdGuard filter list")
    return content


def parse_domains(content: str) -> tuple[list[str], int]:
    domains: set[str] = set()
    ignored = 0
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "[", "#")):
            continue
        match = ABP_DOMAIN_RULE.fullmatch(line)
        if not match:
            ignored += 1
            continue
        domain = match.group(1).rstrip(".").lower()
        if domain.startswith("*.") or domain.endswith(LOCAL_SUFFIXES):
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
    if len(result) < 50_000:
        raise RuntimeError(
            f"Parsed only {len(result)} domain rules; refusing to publish a suspiciously small list"
        )
    return result, ignored


def main() -> None:
    content = fetch()
    domains, ignored = parse_domains(content)
    SRS_OUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="oisd-big-") as temp_dir:
        source_file = pathlib.Path(temp_dir) / "oisd-big.json"
        source_file.write_text(
            json.dumps({"version": 1, "rules": [{"domain_suffix": domains}]}, separators=(",", ":")),
            encoding="utf-8",
        )
        subprocess.run(
            ["sing-box", "rule-set", "compile", "--output", str(SRS_OUT), str(source_file)],
            check=True,
            cwd=ROOT,
        )
    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size < 100_000:
        raise RuntimeError("OISD SRS output is missing or suspiciously small")
    print(
        publish_outputs({SRS_OUT: FINAL_SRS_OUT}, minimum_size=100_000)
    print(
        f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes) "
        f"from {len(domains)} unique domain rules; ignored {ignored} non-domain filters."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
