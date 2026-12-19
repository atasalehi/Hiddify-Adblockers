#!/usr/bin/env python3
"""Build combined uBlock Origin uAssets TXT and domain-only sing-box SRS."""
from __future__ import annotations

import ipaddress
import os
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parents[1]
TXT_OUT = ROOT / "rules/ublockorigin.txt"
SRS_OUT = ROOT / "rules/ublockorigin.srs"
CONFIG = ROOT / "config/sources/ublockorigin.yaml"
from source_config import read_scalar
from output_publish import publish_outputs
UPSTREAM_REPOSITORY = read_scalar(CONFIG, "repository", "upstream")
UPSTREAM_REF = read_scalar(CONFIG, "ref", "upstream")
UPSTREAM_DIRECTORY = read_scalar(CONFIG, "directory", "upstream").strip("/")
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z",
    re.IGNORECASE,
)
# Only plain domain rules and $all rules can be represented safely as DNS suffixes.
# $third-party requires request context, which DNS rule-sets cannot preserve.
DOMAIN_RULE = re.compile(r"^\|\|([a-z0-9.-]+)\^(?:\$all)?$", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")


def discover_source_files(upstream_dir: pathlib.Path) -> list[str]:
    filters_dir = upstream_dir / UPSTREAM_DIRECTORY
    if not filters_dir.is_dir():
        raise RuntimeError("Pinned uBlock Origin checkout does not contain filters/")
    files = sorted(
        path.relative_to(filters_dir).as_posix()
        for path in filters_dir.rglob("*.txt")
        if path.is_file()
    )
    if len(files) < 25:
        raise RuntimeError(f"Discovered only {len(files)} filter TXT files; refusing an incomplete build")
    return files


def fetch_source(upstream_dir: pathlib.Path, filename: str) -> str:
    path = upstream_dir / UPSTREAM_DIRECTORY / pathlib.PurePosixPath(filename)
    data = path.read_bytes()
    if len(data) < 100:
        raise RuntimeError(f"{filename} is empty or suspiciously small ({len(data)} bytes)")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{filename} is not UTF-8 text") from exc
    sample = content[:5000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError(f"{filename} contains HTML instead of a filter list")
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


def write_txt(contents: list[tuple[str, str]], output_path: pathlib.Path) -> int:
    seen_rules: set[str] = set()
    output = [
        "! Hiddify-Adblockers: combined uBlock Origin uAssets filters directory",
        f"! Upstream ref: {UPSTREAM_REF}.",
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
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")
    if output_path.stat().st_size < 1000:
        raise RuntimeError("uBlock Origin TXT output is missing or suspiciously small")
    return unique_rules


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ublockorigin-", dir=ROOT / "rules") as temp_dir:
        temp_path = pathlib.Path(temp_dir)
        upstream_dir = temp_path / "uAssets"
        subprocess.run(
            ["git", "-c", "init.defaultObjectFormat=sha1", "init", str(upstream_dir)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            ["git", "-C", str(upstream_dir), "remote", "add", "origin", f"https://github.com/{UPSTREAM_REPOSITORY}.git"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(upstream_dir), "fetch", "--depth=100", "origin", UPSTREAM_REF],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(upstream_dir), "checkout", "--detach", "FETCH_HEAD"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        source_files = discover_source_files(upstream_dir)
        contents = [(filename, fetch_source(upstream_dir, filename)) for filename in source_files]
        domains, ignored = collect_domains(contents)
        temp_txt = temp_path / "ublockorigin.txt"
        temp_srs = temp_path / "ublockorigin.srs"
        unique_rules = write_txt(contents, temp_txt)
        source_file = temp_path / "ublockorigin.json"
        source_file.write_text(
            json.dumps({"version": 1, "rules": [{"domain_suffix": domains}]}, separators=(",", ":")),
            encoding="utf-8",
        )
        subprocess.run(
            ["sing-box", "rule-set", "compile", "--output", str(temp_srs), str(source_file)],
            check=True,
            cwd=ROOT,
        )
        if not temp_srs.is_file() or temp_srs.stat().st_size < 1000:
            raise RuntimeError("Temporary uBlock Origin SRS output is missing or suspiciously small")
        if temp_txt.stat().st_size < 1000:
            raise RuntimeError("Temporary uBlock Origin TXT output is missing or suspiciously small")
        TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
        publish_outputs({temp_txt: TXT_OUT, temp_srs: SRS_OUT}, minimum_size=1000)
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
