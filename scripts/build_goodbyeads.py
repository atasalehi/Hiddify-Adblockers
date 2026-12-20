#!/usr/bin/env python3
"""Build a sing-box SRS rule-set from the GoodbyeAds hosts list."""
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
CONFIG = ROOT / "config/sources/goodbyeads.yaml"
from source_config import read_sources
SOURCE_URL = read_sources(CONFIG)[0][1]
FINAL_SRS_OUT = ROOT / "rules/goodbyeads.srs"
STAGE_CONTEXT = tempfile.TemporaryDirectory(prefix=".goodbyeads-stage-", dir=ROOT / "rules")
SRS_OUT = pathlib.Path(STAGE_CONTEXT.name) / "goodbyeads.srs"
from output_publish import publish_outputs
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z",
    re.IGNORECASE,
)
LOCAL_NAMES = {"localhost", "localhost.localdomain", "local", "broadcasthost"}

# Avoid blocking native mobile push transports when the upstream hosts file
# includes their endpoints or a parent domain that would cover them.
PUSH_SERVICE_SUFFIXES = {
    "fcm.googleapis.com", "fcmtoken.googleapis.com", "fcm-xmpp.googleapis.com",
    "fcmregistrations.googleapis.com", "firebaseinstallations.googleapis.com",
    "mtalk.google.com", "android.googleapis.com",
    "push.apple.com", "courier-push-apple.com.akadns.net",
    "courier-sandbox-push-apple.com.akadns.net", "push-apple.com.akadns.net",
    "wns.windows.com", "notify.windows.com",
    "push.hicloud.com", "push-api.cloud.huawei.com", "push.samsungosp.com",
    "api.xmpush.xiaomi.com", "vip-api.xmpush.xiaomi.com", "xmpush.xiaomi.com",
    "push.heytapmobi.com", "push.vivo.com.cn", "onesignal.com",
}


def blocks_push_service_domain(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    return any(
        domain == suffix or domain.endswith("." + suffix) or suffix.endswith("." + domain)
        for suffix in PUSH_SERVICE_SUFFIXES
    )



def fetch() -> str:
    separator = "&" if "?" in SOURCE_URL else "?"
    request_url = f"{SOURCE_URL}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}"
    request = urllib.request.Request(
        request_url,
        headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} for {SOURCE_URL}")
        data = response.read()
    if not data:
        raise RuntimeError("GoodbyeAds response is empty")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError("GoodbyeAds response is not UTF-8 text") from exc
    if "<html" in content[:500].lower() or "<!doctype" in content[:500].lower():
        raise RuntimeError("GoodbyeAds returned HTML instead of a hosts list")
    return content


def parse_domains(content: str) -> tuple[list[str], int]:
    domains: set[str] = set()
    ignored = 0
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        fields = line.split()
        if len(fields) < 2:
            ignored += 1
            continue
        try:
            address = ipaddress.ip_address(fields[0])
        except ValueError:
            ignored += 1
            continue
        # Only blocking mappings are relevant; ignore ordinary hosts entries.
        if not (address.is_unspecified or address.is_loopback):
            ignored += 1
            continue
        for raw_domain in fields[1:]:
            domain = raw_domain.rstrip(".").lower()
            if domain in LOCAL_NAMES or domain.endswith((".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")):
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
            if blocks_push_service_domain(domain):
                ignored += 1
                continue
            domains.add(domain)
    result = sorted(domains)
    return result, ignored


def main() -> None:
    content = fetch()
    domains, ignored = parse_domains(content)
    if not domains:
        raise RuntimeError("No valid blocking domains were found in the configured GoodbyeAds hosts source")
    SRS_OUT.parent.mkdir(parents=True, exist_ok=True)

    # Hosts input is normalized to sing-box source-format JSON in a temporary
    # directory; only the compiled SRS artifact is published.
    with tempfile.TemporaryDirectory(prefix="goodbyeads-") as temp_dir:
        source_file = pathlib.Path(temp_dir) / "goodbyeads.json"
        source_file.write_text(
            json.dumps(
                {"version": 1, "rules": [{"domain": domains}]},
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        subprocess.run(
            ["sing-box", "rule-set", "compile", "--output", str(SRS_OUT), str(source_file)],
            check=True,
            cwd=ROOT,
        )

    if not SRS_OUT.is_file() or SRS_OUT.stat().st_size == 0:
        raise RuntimeError("SRS output is missing or empty")

    publish_outputs({SRS_OUT: FINAL_SRS_OUT}, minimum_size=1)
    print(
        f"Built {FINAL_SRS_OUT.relative_to(ROOT)} ({FINAL_SRS_OUT.stat().st_size} bytes) "
        f"from {len(domains)} unique blocking domains; ignored {ignored} non-domain/local/push entries."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
