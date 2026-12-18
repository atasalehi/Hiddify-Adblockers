#!/usr/bin/env python3
"""Build combined uBlock Origin uAssets TXT and domain-only sing-box SRS."""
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
TXT_OUT = ROOT / "rules/ublockorigin.txt"
SRS_OUT = ROOT / "rules/ublockorigin.srs"
UPSTREAM_COMMIT = "7092fe0531a5e6d1d1bdf0284be52ddf7923aa87"
UPSTREAM = f"https://raw.githubusercontent.com/uBlockOrigin/uAssets/{UPSTREAM_COMMIT}/filters"
TREE_API = f"https://api.github.com/repos/uBlockOrigin/uAssets/git/trees/{UPSTREAM_COMMIT}?recursive=1"
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z",
    re.IGNORECASE,
)
# Only plain domain rules and $all rules can be represented safely as DNS suffixes.
# $third-party requires request context, which DNS rule-sets cannot preserve.
DOMAIN_RULE = re.compile(r"^\|\|([a-z0-9.-]+)\^(?:\$all)?$", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")


def discover_source_files() -> list[str]:
    request = urllib.request.Request(
        TREE_API, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0",
                           "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        tree_data = json.loads(response.read().decode("utf-8"))
    if tree_data.get("truncated"):
        raise RuntimeError("GitHub returned a truncated upstream tree; refusing an incomplete build")
    files = sorted(
        item["path"][len("filters/"):]
        for item in tree_data.get("tree", [])
        if item.get("type") == "blob"
        and item.get("path", "").startswith("filters/")
        and item["path"].lower().endswith(".txt")
    )
    if len(files) < 25:
        raise RuntimeError(f"Discovered only {len(files)} filter TXT files; refusing an incomplete build")
    return files


def fetch_source(filename: str) -> str:
    url = f"{UPSTREAM}/{filename}"
    request = urllib.request.Request(
        url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"}
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} for {filename}")
        data = response.read()
    if len(data) < 100:
        raise RuntimeError(f"{filename} is empty or suspiciously small ({len(data)} bytes)")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{filename} is not UTF-8 text") from exc
    sample = content[:5000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError(f"{filename} returned HTML instead of a filter list")
    return content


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
    if len(result) < 100:
        raise RuntimeError(
            f"Parsed only {len(result)} safe domain rules; refusing to publish a suspiciously small SRS"
        )
    return result, ignored


def write_txt(contents: list[tuple[str, str]]) -> int:
    seen_rules: set[str] = set()
    output = [
        "! Hiddify-Adblockers: combined uBlock Origin uAssets filters directory",
        f"! Upstream pinned to commit {UPSTREAM_COMMIT}.",
        "! All files in upstream filters/ are included; duplicate active rules are deduplicated.",
        "! Cosmetic, procedural, scriptlet, exception and other non-DNS rules remain in TXT.",
        "",
    ]
    unique_rules = 0
    for filename, content in contents:
        output.extend([f"! ===== uAssets/filters/{filename} =====", ""])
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
        raise RuntimeError("uBlock Origin TXT output is missing or suspiciously small")
    return unique_rules


def main() -> None:
    source_files = discover_source_files()
    contents = [(filename, fetch_source(filename)) for filename in source_files]
    domains, ignored = collect_domains(contents)
    unique_rules = write_txt(contents)
    with tempfile.TemporaryDirectory(prefix="ublockorigin-") as temp_dir:
        source_file = pathlib.Path(temp_dir) / "ublockorigin.json"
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
        raise RuntimeError("uBlock Origin SRS output is missing or suspiciously small")
    print(
        f"Discovered and included all {len(contents)} recursive upstream TXT files; built {TXT_OUT.relative_to(ROOT)} "
        f"({TXT_OUT.stat().st_size} bytes) with {unique_rules} unique source rules; "
        f"built {SRS_OUT.relative_to(ROOT)} ({SRS_OUT.stat().st_size} bytes) "
        f"from {len(domains)} unique DNS domain rules; ignored {ignored} "
        "non-domain/unsupported rules for SRS."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
