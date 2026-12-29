#!/usr/bin/env python3
"""Merge mobile hosts/domain lists verbatim into TXT and DNS rules into SRS."""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
FINAL_SRS_OUT = ROOT / "rules/mobile-adblock.srs"
FINAL_TXT_OUT = ROOT / "rules/mobile-adblock.txt"
GEAUX_TXT_OUTS = (ROOT / "rules/mobile-geaux-1.txt", ROOT / "rules/mobile-geaux-2.txt")
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".mobile-adblock-stage-", dir=ROOT / "rules")
STAGE_DIR = pathlib.Path(STAGE_CONTEXT.name)
SRS_OUT = STAGE_DIR / "mobile-adblock.srs"
TXT_OUT = STAGE_DIR / "mobile-adblock.txt"
from output_publish import publish_outputs
CONFIG = ROOT / "config/sources/mobile-adblock.yaml"
from source_config import read_sources
SOURCES = read_sources(CONFIG)
from domain_utils import normalize_domain
from push_services import blocks_push_service_domain

ABP_RE = re.compile(r"^\|\|([^\s^$*]+)\^((?:\$important)?)$", re.IGNORECASE)
ABP_COSMETIC_SEPARATORS = ("##", "#@#", "#?#", "#@?#", "#$#", "#@$#", "#%#", "#@%#")
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")

def fetch(name: str, url: str) -> str:
    # Re-capture mutable upstream feeds on every atomic generation; never reuse CDN cache entries.
    separator = "&" if "?" in url else "?"
    request_url = f"{url}{separator}_sync={time.time_ns()}"
    request = urllib.request.Request(
        request_url,
        headers={
            "User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.2",
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
        },
    )
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                if response.status != 200:
                    raise RuntimeError(f"{name}: HTTP {response.status}")
                data = response.read()
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == 4:
                raise RuntimeError(f"{name}: download failed after {attempt} attempts: {exc}") from exc
            delay = 5 * attempt
            print(f"{name}: attempt {attempt} failed; retrying in {delay}s", flush=True)
            time.sleep(delay)
    if not data:
        raise RuntimeError(f"{name}: upstream response is empty")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{name}: response is not UTF-8 text") from exc
    sample = content[:2000].lower()
    if "<html" in sample or "<!doctype" in sample or "404: not found" in sample:
        raise RuntimeError(f"{name}: upstream returned HTML/error content")
    return content


def validate_abp_filter_subscription(content: str) -> int:
    """Fail closed if the configured ABP source stops being a filter subscription."""
    active = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "[", ";")):
            continue
        if line.startswith("#") and not line.startswith(ABP_COSMETIC_SEPARATORS):
            continue
        active.append(line)
    if not active:
        raise RuntimeError("ABP exceptionrules source contains no active filter entries")
    recognized = any(
        line.startswith(("@@", "||", "|", "*", "$"))
        or (len(line) > 2 and line.startswith("/") and line.endswith("/"))
        or any(separator in line for separator in ABP_COSMETIC_SEPARATORS)
        for line in active
    )
    if not recognized:
        raise RuntimeError("ABP exceptionrules response has no recognizable ABP filter syntax")
    return len(active)


def valid_domain(candidate: str) -> str | None:
    domain = normalize_domain(candidate)
    if not domain or domain.endswith(LOCAL_SUFFIXES):
        return None
    if blocks_push_service_domain(domain):
        return None
    return domain


def preserve_source_for_txt(content: str) -> tuple[str, int]:
    """Keep native rules except explicit blocks that can disrupt mobile push."""
    preserved: list[str] = []
    removed = 0
    for raw_line in content.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        ending = raw_line[len(line):]
        stripped = line.strip()
        if not stripped or stripped.startswith(("!", "#", "[", ";", "@@")):
            preserved.append(raw_line)
            continue

        fields = stripped.split()
        if len(fields) >= 2:
            try:
                address = ipaddress.ip_address(fields[0])
            except ValueError:
                address = None
            if address is not None and (address.is_unspecified or address.is_loopback):
                comment_at = next(
                    (index for index, field in enumerate(fields[1:], start=1)
                     if field.startswith("#")),
                    len(fields),
                )
                host_fields = fields[1:comment_at]
                kept_hosts = [
                    host for host in host_fields
                    if not blocks_push_service_domain(host)
                ]
                removed += len(host_fields) - len(kept_hosts)
                if len(kept_hosts) != len(host_fields):
                    if not kept_hosts:
                        continue
                    fields = [fields[0], *kept_hosts, *fields[comment_at:]]
                    preserved.append(" ".join(fields) + ending)
                    continue
                preserved.append(raw_line)
                continue

        abp_match = re.match(r"^\|\|([^\s^$*]+)\^", stripped, re.IGNORECASE)
        if abp_match and blocks_push_service_domain(abp_match.group(1)):
            removed += 1
            continue

        # Plain host/domain entries may have an inline comment or extra spacing.
        candidate = fields[0].split("#", 1)[0].strip() if fields else ""
        if candidate and len(fields) >= 1 and blocks_push_service_domain(candidate):
            removed += 1
            continue

        preserved.append(raw_line)

    return "".join(preserved), removed



def parse(content: str) -> tuple[set[str], int]:
    domains: set[str] = set()
    ignored = 0
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith(("!", "#", "[", ";")):
            continue
        # Only sinkhole/loopback hosts mappings represent blocking entries.
        # Ordinary public/private/documentation IP mappings must not become blocks.
        fields = line.split()
        if len(fields) >= 2:
            try:
                hosts_ip = ipaddress.ip_address(fields[0])
            except ValueError:
                hosts_ip = None
            if hosts_ip is not None:
                candidates = fields[1:]
                if not (hosts_ip.is_unspecified or hosts_ip.is_loopback):
                    ignored += max(1, len(candidates))
                    continue
                if not candidates:
                    ignored += 1
                    continue
                for candidate in candidates:
                    domain = valid_domain(candidate)
                    if domain:
                        domains.add(domain)
                    else:
                        ignored += 1
                continue
        # Cosmetic ABP selectors are page-element rules, not DNS blocks.
        # Reject every supported cosmetic separator before the plain-host parser
        # so e.g. example.com#?#.ad cannot become a domain-wide SRS block.
        if any(separator in line for separator in ABP_COSMETIC_SEPARATORS):
            ignored += 1
            continue
        # Plain domain lists (one domain per line).
        if len(fields) == 1:
            # A trailing hash starts a comment in plain host lists. All ABP
            # cosmetic operators have already been rejected above.
            candidate = fields[0]
            if "##" not in candidate and "#@#" not in candidate:
                candidate = candidate.split("#", 1)[0].strip()
                domain = valid_domain(candidate)
                if domain:
                    domains.add(domain)
                    continue
        # Only exact host-wide ABP rules are DNS-convertible. Options such as
        # $third-party, $domain=, URL/path, regex and wildcard rules are skipped.
        match = ABP_RE.fullmatch(line)
        if match:
            domain = valid_domain(match.group(1))
            if domain:
                domains.add(domain)
                continue
        ignored += 1
    return domains, ignored


def split_domains_for_geaux(domains: set[str] | list[str]) -> tuple[list[str], list[str]]:
    """Return two deterministic, disjoint, near-equal domain-only lists for Geaux."""
    ordered = sorted(set(domains))
    midpoint = (len(ordered) + 1) // 2
    return ordered[:midpoint], ordered[midpoint:]


def main() -> None:
    all_domains: set[str] = set()
    ignored_total = 0
    per_source: dict[str, int] = {}
    preserved_sections: list[str] = []
    removed_push_rules_total = 0
    for name, url in SOURCES:
        content = fetch(name, url)
        if name == "abp-exceptionrules":
            validate_abp_filter_subscription(content)
        parsed, ignored = parse(content)
        preserved, removed_push_rules = preserve_source_for_txt(content)
        removed_push_rules_total += removed_push_rules
        # Do not reject or discard a source because its DNS parser recognizes
        # no domains. Preserve native syntax in TXT, except explicit push blocks.
        if not parsed:
            print(f"WARNING: {name}: no DNS-convertible domains found; retaining native source rules in TXT.")
        all_domains.update(parsed)
        ignored_total += ignored
        per_source[name] = len(parsed)
        preserved_sections.append(
            f"! ===== Mobile Adblock upstream: {name} =====\n"
            f"! Source: {url}\n"
            f"{preserved}"
        )

    domains = sorted(all_domains)
    if not domains:
        raise RuntimeError(
            "No DNS-convertible Mobile Adblock rules remain; "
            "refusing to publish TXT while retaining a stale SRS."
        )

    TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text(
        "! Hiddify-Adblockers: Mobile Adblock source collection\n"
        "! Native source rules are retained except explicit mobile push-service blocks; SRS contains only DNS-convertible non-push domains.\n"
        + "\n".join(preserved_sections),
        encoding="utf-8",
        newline="",
    )
    # A new TXT generation must never be published beside a stale SRS.
    # The non-empty-domain guard above makes the SRS build mandatory.
    with tempfile.TemporaryDirectory(prefix="mobile-adblock-") as temp_dir:
        source_file = pathlib.Path(temp_dir) / "mobile-adblock.json"
        source_file.write_text(
            json.dumps({"version": 1, "rules": [{"domain_suffix": domains}]}, separators=(",", ":")),
            encoding="utf-8",
        )
        subprocess.run(
            ["sing-box", "rule-set", "compile", "--output", str(SRS_OUT), str(source_file)],
            check=True, cwd=ROOT,
        )
    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size == 0:
        raise RuntimeError("Mobile Adblock SRS output is missing or empty")
    geaux_parts = split_domains_for_geaux(domains)
    geaux_staged = (STAGE_DIR / "mobile-geaux-1.txt", STAGE_DIR / "mobile-geaux-2.txt")
    for staged_path, part in zip(geaux_staged, geaux_parts):
        staged_path.write_text("".join(domain + "\n" for domain in part), encoding="utf-8", newline="")
    outputs = {
        TXT_OUT: FINAL_TXT_OUT,
        SRS_OUT: FINAL_SRS_OUT,
        geaux_staged[0]: GEAUX_TXT_OUTS[0],
        geaux_staged[1]: GEAUX_TXT_OUTS[1],
    }

    if TXT_OUT.stat().st_size == 0:
        raise RuntimeError("Mobile Adblock TXT output is empty")
    if any(not path.is_file() or path.stat().st_size == 0 for path in geaux_staged):
        raise RuntimeError("One or both Geaux TXT outputs are missing or empty")
    publish_outputs(outputs, minimum_size=1)

    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) "
        f"from {len(SOURCES)} upstream sources; retained native rules; "
        f"ignored {ignored_total} non-DNS/invalid entries for SRS; "
        f"excluded {removed_push_rules_total} explicit mobile push-service rules from TXT."
    )
    if domains:
        print(
            f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes) "
            f"from {len(domains)} unique DNS domains."
        )
    print(
        f"Built Geaux TXT halves: {GEAUX_TXT_OUTS[0].relative_to(ROOT)} "
        f"({GEAUX_TXT_OUTS[0].stat().st_size} bytes, {len(geaux_parts[0])} domains), "
        f"{GEAUX_TXT_OUTS[1].relative_to(ROOT)} "
        f"({GEAUX_TXT_OUTS[1].stat().st_size} bytes, {len(geaux_parts[1])} domains)."
    )
    for name, count in per_source.items():
        print(f"  {name}: {count}")




if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
