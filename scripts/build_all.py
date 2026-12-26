#!/usr/bin/env python3
"""Build the project-wide TXT collection and DNS-compatible sing-box SRS."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
RULES = ROOT / "rules"
TXT_OUT = RULES / "all.txt"
SRS_OUT = RULES / "all.srs"
MANIFEST_OUT = RULES / "manifests/all.json"
from adguard_convert import convert_adguard
from domain_utils import normalize_domain
from output_publish import publish_outputs

TEXT_ARTIFACTS = [
    ("AdGuard", RULES / "adguard.txt"),
    ("EasyList", RULES / "easylist.txt"),
    ("HaGeZi", RULES / "hagezi.txt"),
    ("Mobile Adblock", RULES / "mobile-adblock.txt"),
    ("ShadowWhisperer", RULES / "shadowwhisperer.txt"),
    ("uBlock Origin", RULES / "ublockorigin.txt"),
]
GOODBYEADS_URL = "https://cdn.jsdelivr.net/gh/jerryn70/GoodbyeAds@master/Hosts/GoodbyeAds.txt"
OISD_URL = "https://big.oisd.nl"
LOCAL_NAMES = {"localhost", "localhost.localdomain", "local", "broadcasthost"}
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")
# Keep source lines in all.txt, but exclude non-blocking / browser-only syntax
# from the DNS conversion input. The official converter handles supported
# AdGuard network rules after this conservative pre-filter.
COSMETIC_MARKERS = ("##", "#@#", "#$#", "#?#", "#%#", "#$#")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def fetch(url: str) -> bytes:
    separator = "&" if "?" in url else "?"
    request = urllib.request.Request(
        f"{url}{separator}_sync={int(dt.datetime.now(dt.timezone.utc).timestamp())}",
        headers={"User-Agent": "Hiddify-Adblockers-Upstream-Sync/1.0"},
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} for {url}")
        data = response.read()
    if not data:
        raise RuntimeError(f"Empty upstream response: {url}")
    text = data.decode("utf-8-sig")
    if "<html" in text[:5000].lower() or "<!doctype" in text[:5000].lower():
        raise RuntimeError(f"HTML/error response received instead of a filter list: {url}")
    return data


def goodbyeads_domains(content: str) -> list[str]:
    domains: set[str] = set()
    for raw in content.splitlines():
        line = raw.split("#", 1)[0].strip()
        fields = line.split()
        if len(fields) < 2:
            continue
        try:
            import ipaddress
            address = ipaddress.ip_address(fields[0])
        except ValueError:
            continue
        if not (address.is_unspecified or address.is_loopback):
            continue
        for item in fields[1:]:
            domain = normalize_domain(item)
            if (domain and domain not in LOCAL_NAMES
                    and not domain.endswith(LOCAL_SUFFIXES)):
                domains.add(domain)
    if not domains:
        raise RuntimeError("GoodbyeAds contains no valid blocking domains")
    return sorted(domains)


def dns_candidate(line: str) -> bool:
    value = line.strip()
    if not value or value.startswith(("!", "#", "[", "@@")):
        return False
    if any(marker in value for marker in COSMETIC_MARKERS):
        return False
    # Cosmetic/scriptlet/HTML injection and browser-only directives are not DNS rules.
    if value.startswith(("##", "#@#", "#$#", "#?#", "#%#", "/")):
        return False
    return True


def main() -> None:
    source_records: list[dict] = []
    sections: list[str] = [
        "! Hiddify-Adblockers: all project blocking sources",
        "! Generated automatically; source sections are attributed below.",
        "! Mobile ABP Auxiliary is intentionally excluded (browser exceptions/filters, not a DNS blocklist).",
        "",
    ]
    conversion_lines: list[str] = []

    for label, path in TEXT_ARTIFACTS:
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Required generated TXT is missing or empty: {path.relative_to(ROOT)}")
        data = path.read_bytes()
        content = data.decode("utf-8-sig")
        source_records.append({
            "id": path.stem,
            "kind": "repository_artifact",
            "path": path.relative_to(ROOT).as_posix(),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
        sections.extend([f"! ===== {label} ({path.name}) =====", content.rstrip("\r\n"), ""])
        conversion_lines.extend(line for line in content.splitlines() if dns_candidate(line))

    goodbye_data = fetch(GOODBYEADS_URL)
    goodbye_text = goodbye_data.decode("utf-8-sig")
    goodbye_domains = goodbyeads_domains(goodbye_text)
    source_records.append({
        "id": "goodbyeads",
        "kind": "upstream",
        "url": GOODBYEADS_URL,
        "bytes": len(goodbye_data),
        "sha256": hashlib.sha256(goodbye_data).hexdigest(),
    })
    sections.extend(["! ===== GoodbyeAds (raw upstream hosts list) =====",
                     goodbye_text.rstrip("\r\n"), ""])
    conversion_lines.extend(f"||{domain}^" for domain in goodbye_domains)

    oisd_data = fetch(OISD_URL)
    oisd_text = oisd_data.decode("utf-8-sig")
    source_records.append({
        "id": "oisd-big",
        "kind": "upstream",
        "url": OISD_URL,
        "bytes": len(oisd_data),
        "sha256": hashlib.sha256(oisd_data).hexdigest(),
    })
    sections.extend(["! ===== OISD Big (raw upstream AdGuard list) =====",
                     oisd_text.rstrip("\r\n"), ""])
    conversion_lines.extend(line for line in oisd_text.splitlines() if dns_candidate(line))

    txt_content = "\n".join(sections).rstrip() + "\n"
    if not conversion_lines:
        raise RuntimeError("No DNS-convertible blocking candidates were collected")

    with tempfile.TemporaryDirectory(prefix="all-rules-", dir=RULES) as tmp:
        temp = pathlib.Path(tmp)
        candidate = temp / "all-dns-candidates.txt"
        staged_txt = temp / "all.txt"
        staged_srs = temp / "all.srs"
        candidate.write_text("\n".join(conversion_lines) + "\n", encoding="utf-8", newline="")
        staged_txt.write_text(txt_content, encoding="utf-8", newline="")
        parsed_count = convert_adguard(candidate, staged_srs)
        if parsed_count <= 0 or not staged_srs.is_file() or staged_srs.stat().st_size == 0:
            raise RuntimeError("Official sing-box AdGuard converter produced no usable SRS rules")

        outputs = [
            {"path": "rules/all.txt", "bytes": staged_txt.stat().st_size,
             "sha256": hashlib.sha256(staged_txt.read_bytes()).hexdigest()},
            {"path": "rules/all.srs", "bytes": staged_srs.stat().st_size,
             "sha256": hashlib.sha256(staged_srs.read_bytes()).hexdigest()},
        ]
        manifest = {
            "schema_version": 1,
            "builder": "build_all.py",
            "converter": {"name": "sing-box official AdGuard converter", "version": "v1.14.11"},
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "upstream": {"sources": source_records},
            "scope": {
                "txt": "All six published DNS/blocking TXT collections plus raw GoodbyeAds and OISD Big upstream content.",
                "srs": "DNS-convertible blocking candidates from those collections; exception and cosmetic/browser-only rules are excluded.",
                "excluded": ["rules/mobile-abp-auxiliary.txt"],
                "goodbyeads_dns_domains_added": len(goodbye_domains),
            },
            "validation": {
                "txt_source_sections": len(source_records),
                "dns_candidate_lines": len(conversion_lines),
                "srs_parsed_rule_count": parsed_count,
                "outputs": outputs,
            },
        }
        staged_manifest = temp / "all.json"
        staged_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # TXT and SRS share a directory and are published as one recoverable transaction.
        publish_outputs({staged_txt: TXT_OUT, staged_srs: SRS_OUT}, minimum_size=1)
        # Register the new artifacts only after both output files are installed.
        index_path = RULES / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        indexed = {item.get("path") for item in index.get("artifacts", [])}
        for item in (
            {"path": "rules/all.txt", "format": "txt",
             "description": "Combined source-attributed project blocking TXT collection plus raw GoodbyeAds and OISD Big sources",
             "source_count": 8,
             "raw_url": "https://raw.githubusercontent.com/atasalehi/Hiddify-Adblockers/main/rules/all.txt"},
            {"path": "rules/all.srs", "format": "srs",
             "description": "Combined sing-box binary DNS blocking rule-set from DNS-convertible project sources",
             "source_count": 8,
             "raw_url": "https://raw.githubusercontent.com/atasalehi/Hiddify-Adblockers/main/rules/all.srs"},
        ):
            if item["path"] not in indexed:
                index.setdefault("artifacts", []).append(item)
        index_temp = index_path.with_name(".index-all.tmp")
        index_temp.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
        with index_temp.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(index_temp, index_path)
        # Publish the manifest last so it never advertises hashes for outputs not yet installed.
        MANIFEST_OUT.parent.mkdir(parents=True, exist_ok=True)
        manifest_temp = MANIFEST_OUT.with_name(".all-manifest.tmp")
        manifest_temp.write_text(staged_manifest.read_text(encoding="utf-8"), encoding="utf-8")
        with manifest_temp.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(manifest_temp, MANIFEST_OUT)

    print(f"Published all.txt ({TXT_OUT.stat().st_size} bytes), all.srs ({SRS_OUT.stat().st_size} bytes); "
          f"{len(source_records)} source inputs, {len(goodbye_domains)} GoodbyeAds domains, "
          f"{parsed_count} converter-parsed rules.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, UnicodeError, ValueError, RuntimeError, subprocess.CalledProcessError,
            urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
