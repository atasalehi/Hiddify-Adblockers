#!/usr/bin/env python3
"""Merge mobile hosts/domain lists into TXT and a sing-box SRS rule-set."""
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
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".mobile-adblock-stage-", dir=ROOT / "rules")
STAGE_DIR = pathlib.Path(STAGE_CONTEXT.name)
SRS_OUT = STAGE_DIR / "mobile-adblock.srs"
TXT_OUT = STAGE_DIR / "mobile-adblock.txt"
from output_publish import publish_outputs
CONFIG = ROOT / "config/sources/mobile-adblock.yaml"
from source_config import read_sources
SOURCES = read_sources(CONFIG)
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z",
    re.IGNORECASE,
)
ABP_RE = re.compile(r"^\|\|([a-z0-9.-]+)\^((?:\$important)?)$", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")
PUSH_SERVICE_SUFFIXES = {
    "fcm.googleapis.com", "fcmtoken.googleapis.com", "fcm-xmpp.googleapis.com",
    "fcmregistrations.googleapis.com",
    "firebaseinstallations.googleapis.com", "mtalk.google.com",
    "android.googleapis.com", "push.apple.com",
    "courier-push-apple.com.akadns.net",
    "courier-sandbox-push-apple.com.akadns.net",
    "push-apple.com.akadns.net",
    "wns.windows.com", "notify.windows.com",
    "push.hicloud.com", "push-api.cloud.huawei.com",
    "push.samsungosp.com", "api.xmpush.xiaomi.com",
    "vip-api.xmpush.xiaomi.com", "push.heytapmobi.com",
    "push.vivo.com.cn", "onesignal.com",
}


def is_push_service_domain(domain: str) -> bool:
    """True when a rule matches a push host or a parent domain of that host."""
    domain = domain.lower().rstrip(".")
    return any(
        domain == suffix
        or domain.endswith("." + suffix)
        or suffix.endswith("." + domain)
        for suffix in PUSH_SERVICE_SUFFIXES
    )


def fetch(name: str, url: str) -> str:
    separator = "&" if "?" in url else "?"
    request_url = f"{url}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"}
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


def valid_domain(candidate: str) -> str | None:
    domain = candidate.strip().lower().rstrip(".")
    if not domain or domain.endswith(LOCAL_SUFFIXES):
        return None
    try:
        ipaddress.ip_address(domain)
        return None
    except ValueError:
        pass
    if not DOMAIN_RE.fullmatch(domain):
        return None
    return domain


def parse(content: str) -> tuple[set[str], int]:
    domains: set[str] = set()
    ignored = 0
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith(("!", "#", "[", ";")):
            continue
        # Hosts-file entries: 0.0.0.0 domain, 127.0.0.1 domain, ::1 domain.
        fields = line.split()
        if len(fields) >= 2:
            try:
                ipaddress.ip_address(fields[0])
                candidates = fields[1:]
            except ValueError:
                candidates = []
            if candidates:
                for candidate in candidates:
                    domain = valid_domain(candidate)
                    if domain:
                        domains.add(domain)
                    else:
                        ignored += 1
                continue
        # Plain domain lists (one domain per line).
        if len(fields) == 1:
            # A trailing hash starts a comment in plain host lists, but ## and
            # #@# are ABP cosmetic operators and must never be mistaken for
            # a plain-domain comment delimiter.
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


def line_contains_push_domain(line: str) -> bool:
    # Match complete hostname tokens only; do not remove broad vendor roots.
    candidates = re.findall(
        r"(?<![a-z0-9.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?![a-z0-9.-])",
        line.lower(),
    )
    return any(is_push_service_domain(candidate.rstrip(".")) for candidate in candidates)


def preserve_source_without_push_endpoints(name: str, content: str) -> tuple[str, int]:
    """Retain the source's native rules in TXT, excluding only known push endpoints."""
    kept: list[str] = []
    removed = 0
    for raw in content.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith(("!", "#", "[", ";")):
            kept.append(line)
            continue

        fields = stripped.split()
        if len(fields) >= 2:
            try:
                ipaddress.ip_address(fields[0])
                comment_index = next(
                    (i for i, value in enumerate(fields[1:], 1) if value.startswith("#")),
                    len(fields),
                )
                hosts = fields[1:comment_index]
                comment = " ".join(fields[comment_index:])
                retained_hosts = [
                    host for host in hosts
                    if not is_push_service_domain(host.strip().lower().rstrip("."))
                ]
                removed += len(hosts) - len(retained_hosts)
                if retained_hosts:
                    rebuilt = " ".join([fields[0], *retained_hosts])
                    if comment:
                        rebuilt += " " + comment
                    kept.append(rebuilt)
                elif hosts:
                    removed += 0
                else:
                    kept.append(line)
                continue
            except ValueError:
                pass

        if line_contains_push_domain(stripped):
            removed += 1
            continue
        kept.append(line)

    return "\n".join(kept).rstrip() + "\n", removed


def main() -> None:
    all_domains: set[str] = set()
    ignored_total = 0
    per_source: dict[str, int] = {}
    preserved_sections: list[str] = []
    removed_push_total = 0
    for name, url in SOURCES:
        content = fetch(name, url)
        parsed, ignored = parse(content)
        preserved, removed_push = preserve_source_without_push_endpoints(name, content)
        # Do not reject or discard a source because its DNS parser recognizes
        # no domains. Its original supported/unsupported filter syntax remains
        # in the TXT output unless it targets a deliberately excluded push host.
        if not parsed:
            print(f"WARNING: {name}: no DNS-convertible domains found; retaining native source rules in TXT.")
        all_domains.update(parsed)
        ignored_total += ignored
        removed_push_total += removed_push
        per_source[name] = len(parsed)
        preserved_sections.append(
            f"! ===== Mobile Adblock upstream: {name} =====\n"
            f"! Source: {url}\n"
            f"{preserved}"
        )

    push_excluded = {domain for domain in all_domains if is_push_service_domain(domain)}
    all_domains.difference_update(push_excluded)
    domains = sorted(all_domains)

    TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text(
        "! Hiddify-Adblockers: Mobile Adblock source collection\n"
        "! Native source rules are retained in TXT; SRS contains only DNS-convertible domains.\n"
        + "\n".join(preserved_sections),
        encoding="utf-8",
        newline="\n",
    )
    outputs = {TXT_OUT: FINAL_TXT_OUT}

    if domains:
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
        outputs[SRS_OUT] = FINAL_SRS_OUT
    else:
        print(
            "WARNING: no DNS-convertible Mobile Adblock rules remain; "
            "publishing the complete TXT while preserving the previous SRS."
        )

    if TXT_OUT.stat().st_size == 0:
        raise RuntimeError("Mobile Adblock TXT output is empty")
    publish_outputs(outputs, minimum_size=1)

    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes) "
        f"from {len(SOURCES)} upstream sources; retained native rules; "
        f"ignored {ignored_total} non-DNS/invalid entries for SRS; "
        f"excluded {removed_push_total} push-related source entries."
    )
    if domains:
        print(
            f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes) "
            f"from {len(domains)} unique DNS domains."
        )
    for name, count in per_source.items():
        print(f"  {name}: {count}")




if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
