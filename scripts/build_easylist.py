#!/usr/bin/env python3
"""Preserve EasyList ABP TXT and compile its safe host-wide subset to SRS."""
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
CONFIG = ROOT / "config/sources/easylist.yaml"
from source_config import read_sources
SOURCE_URL = read_sources(CONFIG)[0][1]
FINAL_SRS_OUT = ROOT / "rules/easylist.srs"
FINAL_TXT_OUT = ROOT / "rules/easylist.txt"
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".easylist-stage-", dir=ROOT / "rules")
STAGE_DIR = pathlib.Path(STAGE_CONTEXT.name)
SRS_OUT = STAGE_DIR / "easylist.srs"
TXT_OUT = STAGE_DIR / "easylist.txt"
from output_publish import publish_outputs
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z",
    re.IGNORECASE,
)
# Only plain, host-wide ABP network blocking rules are safe to map to
# sing-box domain_suffix rules without changing resource/party semantics.
ABP_DOMAIN_RULE = re.compile(r"^\|\|([a-z0-9.-]+)\^$", re.IGNORECASE)
ABP_NETWORK_RULE_PREFIX = re.compile(r"^\|\|([a-z0-9.-]+)\^", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")

# Preserve mobile push delivery endpoints, matching the ShadowWhisperer safeguard.
# Keep these narrowly scoped; do not exempt entire vendor domains.
PUSH_SERVICE_SUFFIXES = {
    "fcm.googleapis.com",
    "fcmtoken.googleapis.com",
    "fcm-xmpp.googleapis.com",
    "fcmregistrations.googleapis.com",
    "firebaseinstallations.googleapis.com",
    "mtalk.google.com",
    "android.googleapis.com",
    "push.apple.com",
    "courier-push-apple.com.akadns.net",
    "courier-sandbox-push-apple.com.akadns.net",
    "wns.windows.com",
    "notify.windows.com",
    "push.hicloud.com",
    "push-api.cloud.huawei.com",
    "push.samsungosp.com",
    "api.xmpush.xiaomi.com",
    "vip-api.xmpush.xiaomi.com",
    "xmpush.xiaomi.com",
    "push.heytapmobi.com",
    "push.vivo.com.cn",
    "onesignal.com",
}


def blocks_push_service_domain(domain: str) -> bool:
    """True when a domain-suffix blocking rule would match a mobile push host."""
    domain = domain.lower().rstrip(".")
    return any(
        domain == suffix or domain.endswith("." + suffix) or suffix.endswith("." + domain)
        for suffix in PUSH_SERVICE_SUFFIXES
    )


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
    return result, ignored


def preserve_source_for_txt(content: str) -> tuple[str, int]:
    """Return the published EasyList TXT and count of excluded push rules."""
    preserved_lines: list[str] = []
    removed_push_rules = 0
    for raw_line in content.splitlines():
        match = ABP_NETWORK_RULE_PREFIX.match(raw_line.strip())
        if match and blocks_push_service_domain(match.group(1)):
            removed_push_rules += 1
            continue
        # Preserve source whitespace and blank lines; only explicitly unsafe
        # mobile-push network rules are omitted from the published TXT.
        preserved_lines.append(raw_line)
    output = (
        "! Hiddify-Adblockers: combined EasyList source\n"
        "! Non-DNS ABP rules are retained in TXT; SRS contains DNS-compatible rules only.\n"
        + "\n".join(preserved_lines).rstrip() + "\n"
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
    TXT_OUT.write_text(txt_content, encoding="utf-8")
    # EasyList is a general browser ABP subscription, not an AdGuard DNS
    # Filter. Keep SRS conservative: only exact host-wide blocking rules can
    # be represented without request/resource context. The full source remains
    # preserved in TXT for a compatible browser filtering engine.
    outputs = {TXT_OUT: FINAL_TXT_OUT}
    if domains:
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
        outputs[SRS_OUT] = FINAL_SRS_OUT
    else:
        print("WARNING: no DNS-convertible EasyList rules; publishing TXT and preserving the previous SRS.")

    if not TXT_OUT.is_file() or TXT_OUT.stat().st_size == 0:
        raise RuntimeError("EasyList TXT output is missing or empty")
    publish_outputs(outputs, minimum_size=1)
    print(
        f"Built {FINAL_TXT_OUT.relative_to(ROOT)} ({FINAL_TXT_OUT.stat().st_size} bytes); "
        f"{len(domains)} unique plain domain rules are eligible for SRS; ignored {ignored} "
        f"other ABP filters; excluded {len(push_excluded)} unique mobile push service domains and {removed_push_rules} TXT rules."
    )
    if domains:
        print(f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes).")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
