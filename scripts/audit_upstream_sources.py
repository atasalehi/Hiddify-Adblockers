#!/usr/bin/env python3
"""Compare every manifest-pinned upstream source with its current live bytes.

This is an integrity/freshness audit only: it never rewrites published rules.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
MANIFEST_DIR = ROOT / "rules" / "manifests"
REPORT_DIR = ROOT / "reports" / "upstream-audit"
USER_AGENT = "Hiddify-Adblockers-Upstream-Audit/1.0"
MAX_BYTES = 150 * 1024 * 1024


def download(url: str) -> tuple[bytes, str]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    last_error = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise RuntimeError(f"response exceeds {MAX_BYTES} bytes")
                if not data:
                    raise RuntimeError("empty response")
                return data, response.geturl()
        except (OSError, urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            last_error = exc
            if attempt < 3:
                time.sleep(attempt * 3)
    raise RuntimeError(str(last_error))


def main() -> int:
    records = []
    manifest_files = sorted(MANIFEST_DIR.glob("*.json"))
    if not manifest_files:
        raise RuntimeError(f"No manifests found in {MANIFEST_DIR}")

    for path in manifest_files:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        sources = manifest.get("upstream", {}).get("sources", [])
        for source in sources:
            url = source.get("url")
            expected = source.get("sha256")
            source_id = source.get("id", "unknown")
            item = {
                "manifest": path.name,
                "source_id": source_id,
                "url": url,
                "expected_sha256": expected,
            }
            if not url or not expected:
                item.update(status="INVALID_MANIFEST", error="missing source URL or pinned SHA-256")
            else:
                try:
                    data, final_url = download(url)
                    actual = hashlib.sha256(data).hexdigest()
                    item.update(
                        status="MATCH" if actual == expected else "CHANGED",
                        actual_sha256=actual,
                        actual_bytes=len(data),
                        final_url=final_url,
                    )
                except Exception as exc:  # record every failure; do not hide unreachable sources
                    item.update(status="UNAVAILABLE", error=f"{type(exc).__name__}: {exc}")
            records.append(item)
            print(f"{item['status']:16} {path.name}:{source_id}", flush=True)

    counts = {key: sum(row["status"] == key for row in records)
              for key in ("MATCH", "CHANGED", "UNAVAILABLE", "INVALID_MANIFEST")}
    report = {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "manifest_count": len(manifest_files),
        "source_count": len(records),
        "counts": counts,
        "sources": records,
        "interpretation": (
            "MATCH means live bytes equal the manifest snapshot. CHANGED means the upstream "
            "bytes differ and the published output must not be described as current until rebuilt "
            "and revalidated. UNAVAILABLE means freshness could not be established."
        ),
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = REPORT_DIR / "latest.json"
    md_path = REPORT_DIR / "latest.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        "# Live upstream integrity audit",
        "",
        f"- Checked (UTC): {report['checked_at_utc']}",
        f"- Manifests: {len(manifest_files)}",
        f"- Upstream sources: {len(records)}",
        "",
        "| Status | Count |",
        "|---|---:|",
    ]
    lines.extend(f"| {key} | {value} |" for key, value in counts.items())
    lines += ["", "| Manifest | Source ID | Status | Live bytes | URL |", "|---|---|---|---:|---|"]
    for row in records:
        lines.append(
            f"| {row['manifest']} | {row['source_id']} | {row['status']} | "
            f"{row.get('actual_bytes', '')} | {row.get('url', '')} |"
        )
        if row.get("error"):
            lines.append(f"\nError for {row['manifest']} / {row['source_id']}: {row['error']}\n")
    lines += [
        "",
        "## Interpretation",
        "",
        "- MATCH: live bytes equal the SHA-256 snapshot recorded when the current output was built.",
        "- CHANGED: upstream bytes changed; this audit does not rebuild or silently replace outputs.",
        "- UNAVAILABLE: no freshness conclusion is possible for that source.",
        "- A successful audit does not prove semantic equivalence of TXT/SRS conversion; the build and parity tests remain separate gates.",
        "",
    ]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"report": str(json_path.relative_to(ROOT)), "counts": counts}, indent=2))
    return 0 if counts["CHANGED"] == 0 and counts["UNAVAILABLE"] == 0 and counts["INVALID_MANIFEST"] == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        raise SystemExit(2)
