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
SRS_OUT = ROOT / "rules/mobile-adblock.srs"
TXT_OUT = ROOT / "rules/mobile-adblock.txt"
SOURCES = [
    ("AdAway", "https://raw.githubusercontent.com/AdAway/adaway.github.io/master/hosts.txt"),
    ("SanderGit", "https://raw.githubusercontent.com/SanderGit/adblock/331e821d05ff2d119ae9f69fcc2c2ede8fc1c7fc/adblock.txt"),
    ("iOS Regular Hosts", "https://raw.githubusercontent.com/BlackJack8/iOSAdblockList/master/Regular%20Hosts.txt"),
    ("iOS Hosts", "https://raw.githubusercontent.com/BlackJack8/iOSAdblockList/master/Hosts.txt"),
    ("AdGuard Mobile Ads", "https://filters.adtidy.org/extension/ublock/filters/11.txt"),
    ("YouTube Ads Pi-hole", "https://raw.githubusercontent.com/kboghdady/youTube_ads_4_pi-hole/refs/heads/master/youtubelist.txt"),
    ("Spotify w13d", "https://raw.githubusercontent.com/w13d/adblockListABP-PiHole/master/Spotify.txt"),
    ("Spotify Sophos", "https://raw.githubusercontent.com/austinheap/sophos-xg-block-lists/master/spotifyads.txt"),
    ("Spotify opus-x", "https://gist.githubusercontent.com/opus-x/3e673a9d5db2a214df05929a4eee6a57/raw"),
    ("Android Tracking", "https://raw.githubusercontent.com/Perflyst/PiHoleBlocklist/master/android-tracking.txt"),
    ("Spotify x0uid", "https://raw.githubusercontent.com/x0uid/SpotifyAdBlock/master/SpotifyBlocklist.txt"),
    ("Spotify captainhook", "https://gist.githubusercontent.com/captainhook/9eb4132d6e58888e37c6bc6c73dd4e60/raw"),
]
DOMAIN_RE = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}\\Z",
    re.IGNORECASE,
)
ABP_RE = re.compile(r"^\\|\\|([a-z0-9.-]+)\\^((?:\\$important)?)$", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")
PUSH_SERVICE_SUFFIXES = {
    "fcm.googleapis.com", "fcmregistrations.googleapis.com",
    "firebaseinstallations.googleapis.com", "mtalk.google.com",
    "android.googleapis.com", "push.apple.com", "wns.windows.com",
    "notify.windows.com", "push.hicloud.com", "push-api.cloud.huawei.com",
    "push.samsungosp.com", "api.xmpush.xiaomi.com",
    "push.heytapmobi.com", "push.vivo.com.cn", "onesignal.com",
}


def is_push_service_domain(domain: str) -> bool:
    return any(domain == suffix or domain.endswith("." + suffix)
               for suffix in PUSH_SERVICE_SUFFIXES)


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
    if not data or len(data) < 10:
        raise RuntimeError(f"{name}: upstream response is empty or suspiciously small")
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
            candidate = fields[0].split("#", 1)[0].strip()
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


def main() -> None:
    all_domains: set[str] = set()
    ignored_total = 0
    per_source: dict[str, int] = {}
    for name, url in SOURCES:
        parsed, ignored = parse(fetch(name, url))
        if not parsed:
            raise RuntimeError(f"{name}: parsed zero valid domains; refusing to publish")
        all_domains.update(parsed)
        ignored_total += ignored
        per_source[name] = len(parsed)

    push_excluded = {d for d in all_domains if is_push_service_domain(d)}
    all_domains.difference_update(push_excluded)
    domains = sorted(all_domains)
    if len(domains) < 500:
        raise RuntimeError(f"Only {len(domains)} unique domains parsed; refusing to publish")

    SRS_OUT.parent.mkdir(parents=True, exist_ok=True)
    TXT_OUT.write_text("\\n".join(domains) + "\\n", encoding="utf-8")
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

    txt_lines = TXT_OUT.read_text(encoding="utf-8").splitlines()
    if txt_lines != sorted(set(txt_lines)) or len(txt_lines) != len(domains):
        raise RuntimeError("TXT output failed sorted/unique validation")
    if TXT_OUT.stat().st_size < 100 or SRS_OUT.stat().st_size < 100:
        raise RuntimeError("TXT or SRS output is missing or suspiciously small")
    print(
        f"Built {TXT_OUT.relative_to(ROOT)} ({TXT_OUT.stat().st_size} bytes) and "
        f"{SRS_OUT.relative_to(ROOT)} ({SRS_OUT.stat().st_size} bytes) from "
        f"{len(domains)} unique domains; ignored {ignored_total} unsupported/invalid entries; "
        f"excluded {len(push_excluded)} mobile push service domains."
    )
    for name, count in per_source.items():
        print(f"  {name}: {count}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
