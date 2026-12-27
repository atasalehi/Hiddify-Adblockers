#!/usr/bin/env python3
"""Build recursive uBlock Origin uAssets TXT and domain-only sing-box SRS."""
from __future__ import annotations

import hashlib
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
from domain_utils import normalize_domain
UPSTREAM_REPOSITORY = read_scalar(CONFIG, "repository", "upstream")
UPSTREAM_REF = read_scalar(CONFIG, "ref", "upstream")
UPSTREAM_DIRECTORY = read_scalar(CONFIG, "directory", "upstream").strip("/")
# Only plain domain rules and $all rules can be represented safely as DNS suffixes.
# $third-party requires request context, which DNS rule-sets cannot preserve.
DOMAIN_RULE = re.compile(r"^\|\|([^\s^$*]+)\^(?:\$all)?$", re.IGNORECASE)
LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".test", ".invalid", ".example")


def git_snapshot_directory(workflow: str, run_id: str) -> pathlib.Path:
    """Return the builder-specific archive directory used by capture_upstream."""
    safe_workflow = re.sub(r"[^A-Za-z0-9_.-]+", "-", workflow).strip("-") or "manual"
    safe_builder = re.sub(r"[^A-Za-z0-9_.-]+", "-", pathlib.Path(__file__).stem).strip("-")
    safe_run_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", run_id).strip("-") or "local"
    return ROOT / ".upstream-snapshots" / f"{safe_workflow}-{safe_builder}-{safe_run_id}"


def discover_source_files(upstream_dir: pathlib.Path) -> list[str]:
    filters_dir = upstream_dir / UPSTREAM_DIRECTORY
    if not filters_dir.is_dir():
        raise RuntimeError("Pinned uBlock Origin checkout does not contain filters/")
    files = sorted(
        path.relative_to(filters_dir).as_posix()
        for path in filters_dir.rglob("*.txt")
        if path.is_file()
    )
    if not files:
        raise RuntimeError("No filter TXT files were discovered")
    return files


def fetch_source(upstream_dir: pathlib.Path, filename: str) -> str:
    path = upstream_dir / UPSTREAM_DIRECTORY / pathlib.PurePosixPath(filename)
    data = path.read_bytes()
    if not data:
        raise RuntimeError(f"{filename} is empty ({len(data)} bytes)")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{filename} is not UTF-8 text") from exc
    sample = content[:5000].lower()
    if "<html" in sample or "<!doctype" in sample:
        raise RuntimeError(f"{filename} contains HTML instead of a filter list")
    return content


def require_dns_domains(domains: list[str]) -> list[str]:
    if not domains:
        raise RuntimeError(
            "No DNS-convertible uBlock Origin rules remain; refusing to publish a new TXT "
            "while retaining a stale SRS."
        )
    return domains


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
            domain = normalize_domain(match.group(1))
            if not domain or domain.endswith(LOCAL_SUFFIXES):
                ignored += 1
                continue
            domains.add(domain)
    result = sorted(domains)
    return result, ignored


def write_txt(contents: list[tuple[str, str]], output_path: pathlib.Path) -> int:
    output = [
        "! Hiddify-Adblockers: combined uBlock Origin uAssets filters directory\n",
        f"! Upstream ref: {UPSTREAM_REF}.\n",
        "! All files in upstream filters/ are included; source lines and duplicates are retained.\n",
        "! Cosmetic, procedural, scriptlet, exception and other non-DNS rules remain in TXT.\n",
        "\n",
    ]
    unique_rules = 0
    for index, (filename, content) in enumerate(contents):
        output.append(f"! ===== uAssets/filters/{filename} =====\n\n")
        for raw_line in content.splitlines():
            stripped = raw_line.strip()
            if stripped and not stripped.startswith(("!", "#", "[")):
                unique_rules += 1
        output.append(content)
        if content and not content.endswith(("\n", "\r")):
            output.append("\n")
        if index < len(contents) - 1:
            output.append("\n")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("".join(output), encoding="utf-8", newline="")
    if output_path.stat().st_size == 0:
        raise RuntimeError("uBlock Origin TXT output is missing or empty")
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

        # Git transports bypass urllib, so archive the exact checked-out filter
        # files and immutable upstream commit alongside the normal HTTP snapshots.
        workflow = os.environ.get("GITHUB_WORKFLOW", "manual")
        run_id = os.environ.get("GITHUB_RUN_ID", "local")
        # Keep Git snapshots in the exact builder-specific directory used by
        # capture_upstream.snapshot_directory(), so validation and TXT parity
        # checks inspect the same immutable archive.
        snapshot_root = git_snapshot_directory(workflow, run_id)
        git_snapshot_dir = snapshot_root / "uassets-filters"
        git_snapshot_dir.mkdir(parents=True, exist_ok=True)
        upstream_commit = subprocess.run(
            ["git", "-C", str(upstream_dir), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        git_files = []
        for filename in source_files:
            source_path = upstream_dir / UPSTREAM_DIRECTORY / pathlib.PurePosixPath(filename)
            data = source_path.read_bytes()
            target_path = git_snapshot_dir / pathlib.PurePosixPath(filename)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(data)
            git_files.append({
                "path": filename,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
        (snapshot_root / "git-source-manifest.json").write_text(
            json.dumps({
                "repository": UPSTREAM_REPOSITORY,
                "configured_ref": UPSTREAM_REF,
                "resolved_commit": upstream_commit,
                "directory": UPSTREAM_DIRECTORY,
                "file_count": len(git_files),
                "files": git_files,
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        contents = [(filename, fetch_source(upstream_dir, filename)) for filename in source_files]
        domains, ignored = collect_domains(contents)
        domains = require_dns_domains(domains)
        temp_txt = temp_path / "ublockorigin.txt"
        temp_srs = temp_path / "ublockorigin.srs"
        unique_rules = write_txt(contents, temp_txt)
        outputs = {temp_txt: TXT_OUT}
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
        if not temp_srs.is_file() or temp_srs.stat().st_size == 0:
            raise RuntimeError("Temporary uBlock Origin SRS output is missing or empty")
        outputs[temp_srs] = SRS_OUT
        if temp_txt.stat().st_size == 0:
            raise RuntimeError("Temporary uBlock Origin TXT output is missing or empty")
        TXT_OUT.parent.mkdir(parents=True, exist_ok=True)
        publish_outputs(outputs, minimum_size=1)
    print(
        f"Discovered and included all {len(contents)} recursive upstream TXT files; built {TXT_OUT.relative_to(ROOT)} "
        f"({TXT_OUT.stat().st_size} bytes) with {unique_rules} source rule lines (duplicates retained); "
        f"{len(domains)} unique DNS domain rules are eligible for SRS; ignored {ignored} "
        "non-domain/unsupported rules for SRS."
    )
    print(f"Built {SRS_OUT.relative_to(ROOT)} ({SRS_OUT.stat().st_size} bytes).")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
