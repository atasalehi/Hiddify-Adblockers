#!/usr/bin/env python3
"""Archive and validate the exact HTTP and Git source snapshots consumed by a builder."""
# This wrapper also verifies source-to-TXT and decompiled-SRS parity.
from __future__ import annotations
import datetime as dt
import hashlib
import importlib.util
import tempfile
import subprocess
import io
import json
import os
import pathlib
import re
import runpy
import sys
import urllib.request
class BufferedResponse(io.BytesIO):
    def __init__(self, body: bytes, *, status: int, url: str, headers):
        super().__init__(body); self.status=status; self.url=url; self.headers=headers
    def getcode(self): return self.status
    def geturl(self): return self.url
    def info(self): return self.headers
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, traceback): self.close(); return False
def make_capture_urlopen(original_urlopen, snapshot_dir: pathlib.Path, records: list[dict],
                         local_overrides: dict[str, bytes] | None = None):
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    local_overrides = local_overrides or {}
    def capture(request, *args, **kwargs):
        request_url=getattr(request,"full_url",str(request))
        canonical_url=request_url.split("?", 1)[0]
        if canonical_url in local_overrides:
            # Serve shared, already-captured source bytes locally. This avoids
            # CDN cache lag when a dependent builder consumes the same snapshot.
            body=local_overrides[canonical_url]
            final_url=canonical_url
            status=200
            headers=None
        else:
            response=original_urlopen(request,*args,**kwargs)
            final_url=response.geturl() if hasattr(response,"geturl") else request_url
            status=response.getcode() if hasattr(response,"getcode") else getattr(response,"status",200)
            headers=getattr(response,"headers",None); body=response.read()
            if hasattr(response,"close"): response.close()
        if status==200:
            digest=hashlib.sha256(body).hexdigest()
            filename=f"{len(records)+1:03d}-{digest[:16]}.bin"
            (snapshot_dir/filename).write_bytes(body)
            records.append({"request_url":request_url,"final_url":final_url,"http_status":status,
                "file":filename,"bytes":len(body),"sha256":digest})
        return BufferedResponse(body,status=status,url=final_url,headers=headers)
    return capture

def verify_snapshot_records(snapshot_dir: pathlib.Path, records: list[dict], expected_count: int) -> None:
    if len(records) != expected_count:
        raise RuntimeError(
            f"Captured {len(records)} HTTP source responses; expected exactly {expected_count}"
        )
    for record in records:
        if record.get("http_status") != 200:
            raise RuntimeError("A captured upstream response was not HTTP 200")
        filename = record.get("file")
        if not isinstance(filename, str) or pathlib.Path(filename).name != filename:
            raise RuntimeError("Invalid upstream snapshot filename")
        path = snapshot_dir / filename
        if not path.is_file():
            raise RuntimeError(f"Missing upstream snapshot file: {filename}")
        data = path.read_bytes()
        if len(data) != record.get("bytes") or hashlib.sha256(data).hexdigest() != record.get("sha256"):
            raise RuntimeError(f"Upstream snapshot integrity check failed: {filename}")


SHARED_UPSTREAM_URLS = frozenset({
    "https://easylist.to/easylist/easylist.txt",
    "https://easylist-downloads.adblockplus.org/exceptionrules.txt",
})


def load_shared_snapshot_overrides(snapshot_root: pathlib.Path) -> dict[str, bytes]:
    """Load only verified EasyList/ABP bytes shared by the dependent mobile builders."""
    snapshot_root = pathlib.Path(snapshot_root)
    if not snapshot_root.is_dir():
        return {}

    overrides: dict[str, bytes] = {}
    for manifest_path in sorted(snapshot_root.rglob("manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Cannot read shared snapshot manifest: {manifest_path}") from exc

        if manifest.get("build_and_validation_passed") is not True:
            raise RuntimeError(f"Shared source snapshot was not validated: {manifest_path}")
        responses = manifest.get("responses")
        if not isinstance(responses, list) or manifest.get("response_count") != len(responses):
            raise RuntimeError(f"Shared snapshot response count is invalid: {manifest_path}")

        for record in responses:
            if not isinstance(record, dict) or record.get("http_status") != 200:
                raise RuntimeError(f"Invalid response in shared snapshot manifest: {manifest_path}")
            request_url = record.get("request_url")
            filename = record.get("file")
            if not isinstance(request_url, str) or not request_url.startswith(("https://", "http://")):
                raise RuntimeError(f"Invalid source URL in shared snapshot manifest: {manifest_path}")
            if not isinstance(filename, str) or pathlib.Path(filename).name != filename:
                raise RuntimeError(f"Unsafe shared snapshot filename in: {manifest_path}")

            source_path = manifest_path.parent / filename
            if not source_path.is_file():
                raise RuntimeError(f"Shared source snapshot file is missing: {source_path}")
            data = source_path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if len(data) != record.get("bytes") or digest != record.get("sha256"):
                raise RuntimeError(f"Shared source snapshot integrity check failed: {source_path}")

            canonical_url = request_url.split("?", 1)[0]
            if canonical_url not in SHARED_UPSTREAM_URLS:
                continue
            existing = overrides.get(canonical_url)
            if existing is not None and existing != data:
                raise RuntimeError(
                    f"Conflicting shared snapshots were supplied for {canonical_url}"
                )
            overrides[canonical_url] = data

    return overrides


def require_shared_snapshot_sources(
    builder_name: str, overrides: dict[str, bytes]
) -> None:
    """Fail closed when a dependent workflow lacks its required parent snapshots."""
    easylist_url = "https://easylist.to/easylist/easylist.txt"
    abp_exceptionrules_url = "https://easylist-downloads.adblockplus.org/exceptionrules.txt"
    required_urls = {
        "build_mobile_abp_auxiliary.py": {easylist_url},
        "build_mobile_adblock.py": {easylist_url, abp_exceptionrules_url},
    }.get(builder_name, set())
    missing_urls = sorted(required_urls - overrides.keys())
    if missing_urls:
        raise RuntimeError(
            f"{builder_name}: required shared upstream snapshots are missing: "
            + ", ".join(missing_urls)
        )


def verify_ublock_snapshot(snapshot_dir: pathlib.Path) -> int:
    manifest_path = snapshot_dir / "git-source-manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("uBlock Origin immutable Git snapshot manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files")
    if not manifest.get("resolved_commit") or not isinstance(files, list) or not files:
        raise RuntimeError("uBlock Origin snapshot has no immutable commit or source files")
    if manifest.get("file_count") != len(files):
        raise RuntimeError("uBlock Origin snapshot file count does not match its manifest")
    base = snapshot_dir / "uassets-filters"
    seen = set()
    for record in files:
        relative = pathlib.PurePosixPath(record.get("path", ""))
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise RuntimeError("Unsafe path in uBlock Origin snapshot manifest")
        if relative.as_posix() in seen:
            raise RuntimeError("Duplicate path in uBlock Origin snapshot manifest")
        seen.add(relative.as_posix())
        path = base.joinpath(*relative.parts)
        if not path.is_file():
            raise RuntimeError(f"Missing uBlock Origin snapshot file: {relative}")
        data = path.read_bytes()
        if len(data) != record.get("bytes") or hashlib.sha256(data).hexdigest() != record.get("sha256"):
            raise RuntimeError(f"uBlock Origin snapshot integrity check failed: {relative}")
    return len(files)



def _require_exact_text(actual: str, expected: str, label: str) -> None:
    if actual != expected:
        raise RuntimeError(f"{label}: TXT output differs from the deterministic source reconstruction")


def _load_builder_module(builder_name: str):
    scripts_dir = pathlib.Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    spec = importlib.util.spec_from_file_location("_audit_" + builder_name[:-3], scripts_dir / builder_name)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load builder for source audit: {builder_name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def audit_txt_parity(
    builder_name: str, snapshot_dir: pathlib.Path, records: list[dict],
    root: pathlib.Path | None = None,
) -> dict:
    root = pathlib.Path(root) if root is not None else pathlib.Path(__file__).resolve().parents[1]
    txt_paths = {
        "build_adguard.py": "rules/adguard.txt",
        "build_easylist.py": "rules/easylist.txt",
        "build_hagezi.py": "rules/hagezi.txt",
        "build_mobile_adblock.py": "rules/mobile-adblock.txt",
        "build_mobile_abp_auxiliary.py": "rules/mobile-abp-auxiliary.txt",
        "build_shadowwhisperer.py": "rules/shadowwhisperer.txt",
        "build_ublockorigin.py": "rules/ublockorigin.txt",
    }
    if builder_name not in txt_paths:
        return {"status": "not_applicable", "reason": "source is published as SRS only"}

    module = _load_builder_module(builder_name)
    actual = (root / txt_paths[builder_name]).read_bytes().decode("utf-8")
    contents = [
        (snapshot_dir / record["file"]).read_bytes().decode("utf-8-sig")
        for record in records
    ]

    if builder_name == "build_adguard.py":
        source_pairs = module.SOURCES
        if len(source_pairs) != len(contents):
            raise RuntimeError("AdGuard snapshot count differs from configured source count")
        sections = [
            (name, content)
            for (name, _url), content in zip(source_pairs, contents)
        ]
        expected, source_rule_lines = module.render_txt(sections)
        _require_exact_text(actual, expected, "AdGuard")
        return {
            "status": "exact_source_content",
            "source_count": len(contents),
            "source_rule_lines": source_rule_lines,
        }

    if builder_name == "build_easylist.py":
        expected, removed = module.preserve_source_for_txt(contents[0])
        _require_exact_text(actual, expected, "EasyList")
        return {"status": "exact", "source_count": 1, "excluded_push_lines": removed}

    if builder_name == "build_mobile_abp_auxiliary.py":
        if len(contents) != 1 or len(module.SOURCES) != 1:
            raise RuntimeError("Mobile ABP Auxiliary snapshot count differs from configured source count")
        count = module.validate_filter_subscription(contents[0])
        _require_exact_text(actual, module.render_txt(contents[0], module.SOURCES[0][1]), "Mobile ABP Auxiliary")
        return {"status": "exact", "source_count": 1, "active_filter_line_count": count}

    if builder_name == "build_hagezi.py":
        pairs = module.read_sources()
        if len(pairs) != len(contents):
            raise RuntimeError("HaGeZi snapshot count differs from configured source count")
        sections = []
        total_lines = 0
        for (source_id, url), content in zip(pairs, contents):
            content = module.normalize_source_text(content)
            total_lines += sum(
                1 for line in content.splitlines()
                if line.strip() and not line.lstrip().startswith(("!", "#"))
            )
            sections.append(f"! ===== HaGeZi upstream: {source_id} =====\n! Source: {url}\n{content}")
        header = actual.splitlines(keepends=True)[:4]
        expected_header = [
            "! Generated automatically. Do not edit manually.\n",
            f"! Upstream sources: {len(pairs)}\n",
            f"! Non-comment source entries before conversion: {total_lines}\n",
        ]
        if len(header) != 4 or header[:3] != expected_header:
            raise RuntimeError("HaGeZi: generated TXT metadata header does not match the source snapshot")
        timestamp = header[3].strip()
        if not timestamp.startswith("! Generated at: "):
            raise RuntimeError("HaGeZi: generated timestamp header is missing")
        try:
            dt.datetime.fromisoformat(timestamp.removeprefix("! Generated at: "))
        except ValueError as exc:
            raise RuntimeError("HaGeZi: generated timestamp is invalid") from exc
        _require_exact_text(actual, "".join(header) + "\n".join(sections), "HaGeZi")
        return {"status": "exact_except_validated_generation_timestamp", "source_count": len(contents),
                "non_comment_source_entries": total_lines, "excluded_push_lines": 0}

    if builder_name == "build_mobile_adblock.py":
        pairs = module.SOURCES
        if len(pairs) != len(contents):
            raise RuntimeError("Mobile Adblock snapshot count differs from configured source count")
        sections = []
        removed_push_lines = 0
        for (source_id, url), content in zip(pairs, contents):
            preserved, removed = module.preserve_source_for_txt(content)
            removed_push_lines += removed
            sections.append(
                f"! ===== Mobile Adblock upstream: {source_id} =====\n"
                f"! Source: {url}\n{preserved}"
            )
        expected = (
            "! Hiddify-Adblockers: Mobile Adblock source collection\n"
            "! Native source rules are retained except explicit mobile push-service blocks; SRS contains only DNS-convertible non-push domains.\n"
            + "\n".join(sections)
        )
        _require_exact_text(actual, expected, "Mobile Adblock")
        return {
            "status": "exact_except_push_service_exclusions",
            "source_count": len(contents),
            "excluded_push_lines": removed_push_lines,
        }

    if builder_name == "build_shadowwhisperer.py":
        categories = module.CATEGORIES
        if len(categories) != len(contents):
            raise RuntimeError("ShadowWhisperer snapshot count differs from configured category count")
        sections = []
        removed_total = 0
        for category, content in zip(categories, contents):
            section, removed = module.preserve_category_for_txt(category, content)
            sections.append(section)
            removed_total += removed
        expected = (
            "! Hiddify-Adblockers: ShadowWhisperer Ads + Tracking source collection\n"
            "! Original upstream entries are retained; mobile push endpoints and parent-domain rules that could block them are excluded.\n"
            + "\n".join(sections)
        )
        _require_exact_text(actual, expected, "ShadowWhisperer")
        return {"status": "exact", "source_count": len(contents),
                "excluded_push_lines": removed_total}

    if builder_name == "build_ublockorigin.py":
        manifest = json.loads((snapshot_dir / "git-source-manifest.json").read_text(encoding="utf-8"))
        base = snapshot_dir / "uassets-filters"
        file_contents = []
        for record in manifest["files"]:
            data = (base / pathlib.PurePosixPath(record["path"])).read_bytes()
            file_contents.append((record["path"], data.decode("utf-8-sig")))
        with tempfile.TemporaryDirectory(prefix="ublock-audit-", dir=snapshot_dir) as temp:
            expected_path = pathlib.Path(temp) / "expected.txt"
            module.write_txt(file_contents, expected_path)
            _require_exact_text(actual, expected_path.read_bytes().decode("utf-8"), "uBlock Origin")
        return {"status": "exact", "source_file_count": len(file_contents)}

    raise RuntimeError(f"No TXT parity auditor for {builder_name}")



def _flatten_strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for child in value for item in _flatten_strings(child)]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _flatten_strings(child)]
    return []


def _decompiled_domain_values(value) -> set[str]:
    found = set()
    if isinstance(value, dict):
        for key in ("domain", "domain_suffix"):
            if key in value:
                found.update(_flatten_strings(value[key]))
        for child in value.values():
            found.update(_decompiled_domain_values(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_decompiled_domain_values(child))
    return found


def audit_converter_srs_parity(
    builder_name: str,
    snapshot_dir: pathlib.Path,
    records: list[dict],
    *,
    root: pathlib.Path | None = None,
    converter=None,
) -> dict:
    """Rebuild AdGuard-format SRS from the exact validated source input.

    These three outputs use sing-box's AdGuardDomain binary format, which the
    JSON decompiler cannot export. Recompiling the exact input and comparing
    the complete binary SHA-256 gives an end-to-end content parity check.
    """
    root = pathlib.Path(root) if root is not None else pathlib.Path(__file__).resolve().parents[1]
    source_txt_paths = {
        "build_adguard.py": "rules/adguard.txt",
        "build_hagezi.py": "rules/hagezi.txt",
    }
    srs_paths = {
        "build_adguard.py": "rules/adguard.srs",
        "build_hagezi.py": "rules/hagezi.srs",
        "build_oisd_big.py": "rules/oisd-big.srs",
    }
    if builder_name not in srs_paths:
        raise ValueError(f"No AdGuard converter SRS audit configured for {builder_name}")

    if converter is None:
        scripts_dir = pathlib.Path(__file__).resolve().parents[1] / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        from adguard_convert import convert_adguard
        converter = convert_adguard

    current_srs = root / srs_paths[builder_name]
    if not current_srs.is_file() or current_srs.stat().st_size == 0:
        raise RuntimeError(f"{builder_name}: generated SRS is missing or empty")

    with tempfile.TemporaryDirectory(prefix="converter-srs-audit-", dir=snapshot_dir) as temp:
        temp_dir = pathlib.Path(temp)
        rebuilt_srs = temp_dir / "recompiled.srs"
        if builder_name in source_txt_paths:
            source_file = root / source_txt_paths[builder_name]
            if not source_file.is_file() or source_file.stat().st_size == 0:
                raise RuntimeError(f"{builder_name}: validated TXT input is missing or empty")
        else:
            if len(records) != 1:
                raise RuntimeError(
                    f"{builder_name}: expected exactly one captured upstream response, got {len(records)}"
                )
            source_file = temp_dir / "oisd-big.txt"
            try:
                source_text = (snapshot_dir / records[0]["file"]).read_bytes().decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise RuntimeError("OISD snapshot is not valid UTF-8 text") from exc
            source_file.write_text(source_text, encoding="utf-8")

        parsed_count = converter(source_file, rebuilt_srs)
        if parsed_count == 0:
            raise RuntimeError(f"{builder_name}: converter found zero supported rules during SRS audit")
        if not rebuilt_srs.is_file() or rebuilt_srs.stat().st_size == 0:
            raise RuntimeError(f"{builder_name}: converter audit did not produce a non-empty SRS")

        expected_bytes = rebuilt_srs.read_bytes()
        actual_bytes = current_srs.read_bytes()
        expected_hash = hashlib.sha256(expected_bytes).hexdigest()
        actual_hash = hashlib.sha256(actual_bytes).hexdigest()
        if expected_hash != actual_hash:
            raise RuntimeError(
                f"{builder_name}: SRS binary differs from a fresh conversion of the exact input; "
                f"expected_sha256={expected_hash}, actual_sha256={actual_hash}"
            )

    return {
        "status": "exact_reproducible_binary",
        "parsed_rule_count": parsed_count,
        "bytes": len(actual_bytes),
        "sha256": actual_hash,
    }


def audit_srs_domain_parity(builder_name: str, snapshot_dir: pathlib.Path,
                            records: list[dict], git_file_count: int) -> dict:
    root = pathlib.Path(__file__).resolve().parents[1]
    converter_builders = {
        "build_adguard.py", "build_hagezi.py", "build_oisd_big.py"
    }
    if builder_name in converter_builders:
        return audit_converter_srs_parity(builder_name, snapshot_dir, records, root=root)

    srs_paths = {
        "build_goodbyeads.py": "rules/goodbyeads.srs",
        "build_easylist.py": "rules/easylist.srs",
        "build_mobile_adblock.py": "rules/mobile-adblock.srs",
        "build_shadowwhisperer.py": "rules/shadowwhisperer.srs",
        "build_ublockorigin.py": "rules/ublockorigin.srs",
    }
    if builder_name == "build_mobile_abp_auxiliary.py":
        return {"status": "not_applicable", "reason": "allowlist is intentionally TXT-only; no SRS is generated"}
    if builder_name not in srs_paths:
        return {"status": "not_decompilable", "reason": "AdGuard-converted SRS format"}

    module = _load_builder_module(builder_name)
    contents = [
        (snapshot_dir / record["file"]).read_bytes().decode("utf-8-sig")
        for record in records
    ]
    expected = set()

    if builder_name == "build_goodbyeads.py":
        expected = set(module.parse_domains(contents[0])[0])
    elif builder_name == "build_easylist.py":
        domains, _ignored = module.parse_domains(contents[0])
        # Match the builder's intentional mobile-push exclusions in both TXT
        # and SRS parity checks; otherwise a future upstream push rule would
        # make a correct SRS fail validation.
        expected = {
            domain for domain in domains
            if not module.blocks_push_service_domain(domain)
        }
    elif builder_name == "build_mobile_adblock.py":
        for content in contents:
            domains, _ignored = module.parse(content)
            expected.update(domains)
    elif builder_name == "build_shadowwhisperer.py":
        for category, content in zip(module.CATEGORIES, contents):
            domains, _ignored = module.parse_category(category, content)
            expected.update(domains)
        expected = {domain for domain in expected if not module.blocks_push_service_domain(domain)}
    elif builder_name == "build_ublockorigin.py":
        manifest = json.loads((snapshot_dir / "git-source-manifest.json").read_text(encoding="utf-8"))
        base = snapshot_dir / "uassets-filters"
        file_contents = [
            (record["path"], (base / pathlib.PurePosixPath(record["path"])).read_bytes().decode("utf-8-sig"))
            for record in manifest["files"]
        ]
        expected = set(module.collect_domains(file_contents)[0])

    if not expected:
        return {"status": "not_applicable", "reason": "builder had no DNS-compatible domains"}

    srs_path = root / srs_paths[builder_name]
    with tempfile.TemporaryDirectory(prefix="srs-audit-", dir=snapshot_dir) as temp:
        decoded_path = pathlib.Path(temp) / "decoded.json"
        subprocess.run(
            ["sing-box", "rule-set", "decompile", "--output", str(decoded_path), str(srs_path)],
            check=True, cwd=root, stdout=subprocess.DEVNULL,
        )
        decoded = json.loads(decoded_path.read_text(encoding="utf-8"))
    actual = _decompiled_domain_values(decoded)
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    if missing or extra:
        raise RuntimeError(
            f"{builder_name}: SRS domain parity mismatch; "
            f"missing={len(missing)} {missing[:5]}, extra={len(extra)} {extra[:5]}"
        )
    return {"status": "exact", "expected_domains": len(expected), "actual_domains": len(actual)}


def validate_build(builder_name: str, snapshot_dir: pathlib.Path, records: list[dict]) -> None:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
    from source_config import read_list, read_sources
    source_configs = {
        "build_adguard.py": "adguard.yaml",
        "build_easylist.py": "easylist.yaml",
        "build_goodbyeads.py": "goodbyeads.yaml",
        "build_hagezi.py": "hagezi.yaml",
        "build_mobile_adblock.py": "mobile-adblock.yaml",
        "build_mobile_abp_auxiliary.py": "mobile-abp-auxiliary.yaml",
        "build_oisd_big.py": "oisd-big.yaml",
    }
    if builder_name == "build_ublockorigin.py":
        git_files = verify_ublock_snapshot(snapshot_dir)
        verify_snapshot_records(snapshot_dir, records, 0)
    elif builder_name == "build_shadowwhisperer.py":
        expected = len(read_list(pathlib.Path("config/sources/shadowwhisperer.yaml"), "categories", "upstream"))
        verify_snapshot_records(snapshot_dir, records, expected)
        git_files = 0
    elif builder_name in source_configs:
        config = pathlib.Path("config/sources") / source_configs[builder_name]
        expected = len(read_sources(config))
        verify_snapshot_records(snapshot_dir, records, expected)
        git_files = 0
    else:
        raise RuntimeError(f"Unsupported source builder: {builder_name}")

    txt_audit = audit_txt_parity(builder_name, snapshot_dir, records)
    srs_audit = audit_srs_domain_parity(builder_name, snapshot_dir, records, git_files)

    outputs = {
        "build_adguard.py": ["rules/adguard.txt", "rules/adguard.srs"],
        "build_easylist.py": ["rules/easylist.txt", "rules/easylist.srs"],
        "build_goodbyeads.py": ["rules/goodbyeads.srs"],
        "build_hagezi.py": ["rules/hagezi.txt", "rules/hagezi.srs"],
        "build_mobile_adblock.py": ["rules/mobile-adblock.txt", "rules/mobile-adblock.srs"],
        "build_mobile_abp_auxiliary.py": ["rules/mobile-abp-auxiliary.txt"],
        "build_oisd_big.py": ["rules/oisd-big.srs"],
        "build_shadowwhisperer.py": ["rules/shadowwhisperer.txt", "rules/shadowwhisperer.srs"],
        "build_ublockorigin.py": ["rules/ublockorigin.txt", "rules/ublockorigin.srs"],
    }[builder_name]
    output_records = []
    root = pathlib.Path(__file__).resolve().parents[1]
    for relative in outputs:
        path = root / relative
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Generated output is missing or empty: {relative}")
        data = path.read_bytes()
        output_records.append({"path": relative, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    report = {"builder": builder_name, "verified_http_responses": len(records),
              "verified_git_files": git_files, "txt_parity": txt_audit, "srs_domain_parity": srs_audit, "outputs": output_records}
    (snapshot_dir / "validation-report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print("Snapshot validation passed: " + json.dumps(report, ensure_ascii=False))


def source_pairs_for_builder(builder_name: str, module) -> list[tuple[str, str]]:
    """Resolve source IDs/URLs without accidentally calling an imported YAML reader."""
    if hasattr(module, "SOURCES"):
        return list(module.SOURCES)
    if hasattr(module, "SOURCE_URL"):
        source_id = builder_name.removeprefix("build_").removesuffix(".py").replace("_", "-")
        return [(source_id, module.SOURCE_URL)]
    if hasattr(module, "read_sources"):
        return list(module.read_sources())
    if hasattr(module, "CATEGORIES"):
        base_url = getattr(module, "BASE_URL", "").rstrip("/")
        return [(category, f"{base_url}/{category}") for category in module.CATEGORIES]
    return []


def manifest_filename(builder_name: str) -> str:
    """Use stable, public kebab-case names for durable source manifests."""
    names = {
        "build_mobile_adblock.py": "mobile-adblock.json",
        "build_mobile_abp_auxiliary.py": "mobile-abp-auxiliary.json",
        "build_oisd_big.py": "oisd-big.json",
    }
    return names.get(
        builder_name,
        builder_name.removeprefix("build_").removesuffix(".py").replace("_", "-") + ".json",
    )


def source_quality_metrics(builder_name: str, snapshot_dir: pathlib.Path,
                           records: list[dict]) -> dict:
    """Build durable source hashes, line metrics, DNS contribution and overlap data."""
    root = pathlib.Path(__file__).resolve().parents[1]
    module = _load_builder_module(builder_name)
    source_pairs = []
    git_manifest = None

    if builder_name == "build_ublockorigin.py":
        git_manifest = json.loads((snapshot_dir / "git-source-manifest.json").read_text(encoding="utf-8"))
        source_pairs = [(item["path"], item["path"]) for item in git_manifest["files"]]
        contents = [
            (name, (snapshot_dir / "uassets-filters" / pathlib.PurePosixPath(name)).read_bytes().decode("utf-8-sig"))
            for name, _ in source_pairs
        ]
        source_records = []
        for item, (name, content) in zip(git_manifest["files"], contents):
            source_records.append({
                "id": name, "upstream_commit": git_manifest["resolved_commit"],
                "bytes": item["bytes"], "sha256": item["sha256"],
                "line_count": len(content.splitlines()),
                "nonempty_lines": sum(bool(line.strip()) for line in content.splitlines()),
            })
    else:
        source_pairs = source_pairs_for_builder(builder_name, module)
        if len(source_pairs) != len(records):
            raise RuntimeError(f"{builder_name}: source metrics count does not match captured upstream responses")
        contents = [
            (source_id, (snapshot_dir / record["file"]).read_bytes().decode("utf-8-sig"))
            for (source_id, _url), record in zip(source_pairs, records)
        ]
        source_records = []
        for (source_id, url), record, (_name, content) in zip(source_pairs, records, contents):
            lines = [line.strip() for line in content.splitlines() if line.strip()]
            source_records.append({
                "id": source_id, "url": url,
                "bytes": record["bytes"], "sha256": record["sha256"],
                "line_count": len(content.splitlines()), "nonempty_lines": len(lines),
                "unique_nonempty_lines": len(set(lines)),
                "duplicate_nonempty_lines": len(lines) - len(set(lines)),
            })

    domain_sets = []
    if builder_name == "build_mobile_adblock.py":
        for source_id, content in contents:
            domains, _ignored = module.parse(content)
            domain_sets.append((source_id, set(domains)))
    elif builder_name == "build_adguard.py":
        for source_id, content in contents:
            domains, _ignored = module.collect_domains([(source_id, content)])
            domain_sets.append((source_id, set(domains)))
    elif builder_name == "build_shadowwhisperer.py":
        for category, (_name, content) in zip(module.CATEGORIES, contents):
            domains, _ignored = module.parse_category(category, content)
            domains = {d for d in domains if not module.blocks_push_service_domain(d)}
            domain_sets.append((category, set(domains)))
    elif builder_name == "build_easylist.py":
        domains, _ignored = module.parse_domains(contents[0][1])
        domains = {d for d in domains if not module.blocks_push_service_domain(d)}
        domain_sets = [("easylist", set(domains))]
    elif builder_name == "build_goodbyeads.py":
        domains, _ignored = module.parse_domains(contents[0][1])
        domain_sets = [("goodbyeads", set(domains))]
    elif builder_name == "build_ublockorigin.py":
        for filename, content in contents:
            domains, _ignored = module.collect_domains([(filename, content)])
            domain_sets.append((filename, set(domains)))

    overlap = {
        "status": "not_applicable",
        "reason": (
            "ABP auxiliary rules stay in native ABP syntax and are not converted to DNS rules."
            if builder_name == "build_mobile_abp_auxiliary.py"
            else "The AdGuard converter output does not expose source-level domain decomposition."
            if builder_name in {"build_hagezi.py", "build_oisd_big.py"}
            else "No source-level DNS parser is configured for this builder."
        ),
    }
    if domain_sets:
        union = set().union(*(domains for _, domains in domain_sets))
        total = sum(len(domains) for _, domains in domain_sets)
        unique_contribution = {}
        pairs = []
        for index, (source_id, domains) in enumerate(domain_sets):
            others = set().union(*(other for other_id, other in domain_sets if other_id != source_id))
            unique_contribution[source_id] = len(domains - others)
            for other_id, other in domain_sets[index + 1:]:
                shared = len(domains & other)
                if shared:
                    pairs.append({"left": source_id, "right": other_id, "shared_domains": shared})
        pairs.sort(key=lambda item: (-item["shared_domains"], item["left"], item["right"]))
        overlap = {
            "sum_of_source_domain_counts": total,
            "aggregate_unique_domains": len(union),
            "overlap_occurrences": total - len(union),
            "unique_domains_by_source": {source_id: len(domains) for source_id, domains in domain_sets},
            "domains_unique_to_one_source": unique_contribution,
            "top_overlapping_source_pairs": pairs[:15],
        }
        by_source = {source_id: len(domains) for source_id, domains in domain_sets}
        for record in source_records:
            if record["id"] in by_source:
                record["dns_domain_count"] = by_source[record["id"]]

    source_count = len(source_records)
    quality = {
        "source_count": source_count,
        "total_nonempty_source_lines": sum(item.get("nonempty_lines", 0) for item in source_records),
        "total_duplicate_source_lines": sum(item.get("duplicate_nonempty_lines", 0) for item in source_records),
        "dns_overlap": overlap,
    }
    return {
        "sources": source_records,
        "quality_metrics": quality,
        "git_repository": git_manifest.get("repository") if git_manifest else None,
        "git_ref": git_manifest.get("configured_ref") if git_manifest else None,
        "git_commit": git_manifest.get("resolved_commit") if git_manifest else None,
        "git_file_count": git_manifest.get("file_count") if git_manifest else 0,
    }


def write_durable_manifest(builder_name: str, snapshot_dir: pathlib.Path,
                           records: list[dict], validation_report: dict) -> pathlib.Path:
    root = pathlib.Path(__file__).resolve().parents[1]
    upstream = source_quality_metrics(builder_name, snapshot_dir, records)
    payload = {
        "schema_version": 1,
        "builder": builder_name,
        "converter": {"name": "sing-box", "version": os.environ.get("SING_BOX_VERSION", "not-recorded")},
        "upstream": upstream,
        "quality_metrics": upstream["quality_metrics"],
        "validation": {
            "txt_parity": validation_report["txt_parity"],
            "srs_domain_parity": validation_report["srs_domain_parity"],
            "outputs": validation_report["outputs"],
        },
    }
    directory = root / "rules" / "manifests"
    directory.mkdir(parents=True, exist_ok=True)
    name = manifest_filename(builder_name)
    path = directory / name
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path

def snapshot_directory(workflow: str, builder_name: str, run_id: str) -> pathlib.Path:
    """Keep each builder's verified source archive separate within a batch run."""
    safe_workflow = re.sub(r"[^A-Za-z0-9_.-]+", "-", workflow).strip("-") or "manual"
    safe_builder = re.sub(r"[^A-Za-z0-9_.-]+", "-", pathlib.Path(builder_name).stem).strip("-")
    safe_run_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", run_id).strip("-") or "local"
    return pathlib.Path(".upstream-snapshots") / f"{safe_workflow}-{safe_builder}-{safe_run_id}"


def main():
    if len(sys.argv)<2: raise SystemExit("Usage: capture_upstream.py <builder.py> [arguments]")
    builder=pathlib.Path(sys.argv[1]).resolve()
    if not builder.is_file(): raise SystemExit(f"Builder does not exist: {builder}")
    workflow=os.environ.get("GITHUB_WORKFLOW","manual")
    run_id=os.environ.get("GITHUB_RUN_ID","local")
    snapshot_dir=snapshot_directory(workflow, builder.name, run_id)
    records=[]; original=urllib.request.urlopen; original_argv=sys.argv[:]
    shared_overrides = load_shared_snapshot_overrides(pathlib.Path(".upstream-snapshots"))
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_run":
        require_shared_snapshot_sources(builder.name, shared_overrides)
    if shared_overrides:
        print(
            "Reusing verified upstream snapshots for: "
            + ", ".join(sorted(shared_overrides)),
            flush=True,
        )
    urllib.request.urlopen=make_capture_urlopen(
        original, snapshot_dir, records, local_overrides=shared_overrides
    )
    validated = False
    try:
        sys.argv=[str(builder),*sys.argv[2:]]
        runpy.run_path(str(builder),run_name="__main__")
        validate_build(builder.name, snapshot_dir, records)
        report = json.loads((snapshot_dir / "validation-report.json").read_text(encoding="utf-8"))
        durable = write_durable_manifest(builder.name, snapshot_dir, records, report)
        validated = True
        print(f"Durable source manifest written: {durable.relative_to(pathlib.Path.cwd())}")
    finally:
        urllib.request.urlopen=original; sys.argv=original_argv
        manifest={"schema_version":1,"workflow":workflow,"run_id":run_id,
            "git_sha":os.environ.get("GITHUB_SHA"),
            "captured_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
            "build_and_validation_passed":validated,
            "response_count":len(records),"responses":records}
        snapshot_dir.mkdir(parents=True,exist_ok=True)
        (snapshot_dir/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
if __name__=="__main__": main()
