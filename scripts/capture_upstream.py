#!/usr/bin/env python3
"""Run a source builder while archiving the exact HTTP response bodies it consumed."""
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
def make_capture_urlopen(original_urlopen, snapshot_dir: pathlib.Path, records: list[dict]):
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    def capture(request, *args, **kwargs):
        response=original_urlopen(request,*args,**kwargs)
        request_url=getattr(request,"full_url",str(request))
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


def _require_suffix(actual: str, expected_suffix: str, label: str) -> None:
    if not actual.endswith(expected_suffix):
        raise RuntimeError(f"{label}: one or more source sections are missing or altered in TXT output")


def _load_builder_module(builder_name: str):
    scripts_dir = pathlib.Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    spec = importlib.util.spec_from_file_location("_audit_" + builder_name[:-3], scripts_dir / builder_name)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load builder for source audit: {builder_name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def audit_txt_parity(builder_name: str, snapshot_dir: pathlib.Path, records: list[dict]) -> dict:
    root = pathlib.Path(__file__).resolve().parents[1]
    txt_paths = {
        "build_adguard.py": "rules/adguard.txt",
        "build_easylist.py": "rules/easylist.txt",
        "build_hagezi.py": "rules/hagezi.txt",
        "build_mobile_adblock.py": "rules/mobile-adblock.txt",
        "build_shadowwhisperer.py": "rules/shadowwhisperer.txt",
        "build_ublockorigin.py": "rules/ublockorigin.txt",
    }
    if builder_name not in txt_paths:
        return {"status": "not_applicable", "reason": "source is published as SRS only"}

    module = _load_builder_module(builder_name)
    actual = (root / txt_paths[builder_name]).read_text(encoding="utf-8")
    contents = [
        (snapshot_dir / record["file"]).read_bytes().decode("utf-8-sig")
        for record in records
    ]

    if builder_name == "build_adguard.py":
        source_pairs = module.SOURCES
        if len(source_pairs) != len(contents):
            raise RuntimeError("AdGuard snapshot count differs from configured source count")
        sections = []
        for (name, _url), content in zip(source_pairs, contents):
            if name == "adguard-dns-filter":
                content, _removed = module.strip_embedded_excluded_sources(content)
            sections.append((name, content))
        output = [
            "! Hiddify-Adblockers: combined AdGuard source collection",
            "! Generated automatically; source rules are preserved where possible.",
            "",
        ]
        for name, content in sections:
            output.extend([f"! ===== {name} =====", ""])
            output.extend(content.splitlines())
            output.append("")
        expected = "\n".join(output).rstrip() + "\n"
        _require_exact_text(actual, expected, "AdGuard")
        return {"status": "exact", "source_count": len(contents),
                "nonempty_source_lines": sum(len(x.splitlines()) for _, x in sections)}

    if builder_name == "build_easylist.py":
        expected, removed = module.preserve_source_for_txt(contents[0])
        _require_exact_text(actual, expected, "EasyList")
        return {"status": "exact", "source_count": 1, "excluded_push_lines": removed}

    if builder_name == "build_hagezi.py":
        pairs = module.read_sources()
        if len(pairs) != len(contents):
            raise RuntimeError("HaGeZi snapshot count differs from configured source count")
        sections = []
        for (source_id, url), content in zip(pairs, contents):
            normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n"
            sections.append(
                f"! ===== HaGeZi upstream: {source_id} =====\n"
                f"! Source: {url}\n{normalized}"
            )
        _require_suffix(actual, "\n".join(sections), "HaGeZi")
        return {"status": "all_source_sections_exact", "source_count": len(contents),
                "excluded_push_lines": 0}

    if builder_name == "build_mobile_adblock.py":
        pairs = module.SOURCES
        if len(pairs) != len(contents):
            raise RuntimeError("Mobile Adblock snapshot count differs from configured source count")
        sections = []
        removed_total = 0
        for (source_id, url), content in zip(pairs, contents):
            preserved, excluded_push = module.preserve_source_for_txt(content, source_id)
            removed_total += excluded_push
            sections.append(
                f"! ===== Mobile Adblock upstream: {source_id} =====\n"
                f"! Source: {url}\n{preserved}"
            )
        _require_suffix(actual, "\n".join(sections), "Mobile Adblock")
        return {"status": "all_source_sections_exact", "source_count": len(contents),
                "excluded_push_entries": removed_total}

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
        _require_suffix(actual, "\n".join(sections), "ShadowWhisperer")
        return {"status": "all_source_sections_exact", "source_count": len(contents),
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
            _require_exact_text(actual, expected_path.read_text(encoding="utf-8"), "uBlock Origin")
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
        for (source_id, _url), content in zip(module.SOURCES, contents):
            domains, _ignored = module.parse_source(content, source_id)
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

def main():
    if len(sys.argv)<2: raise SystemExit("Usage: capture_upstream.py <builder.py> [arguments]")
    builder=pathlib.Path(sys.argv[1]).resolve()
    if not builder.is_file(): raise SystemExit(f"Builder does not exist: {builder}")
    workflow=os.environ.get("GITHUB_WORKFLOW","manual")
    safe=re.sub(r"[^A-Za-z0-9_.-]+","-",workflow).strip("-") or "manual"
    run_id=os.environ.get("GITHUB_RUN_ID","local")
    snapshot_dir=pathlib.Path(".upstream-snapshots")/f"{safe}-{run_id}"
    records=[]; original=urllib.request.urlopen; original_argv=sys.argv[:]
    urllib.request.urlopen=make_capture_urlopen(original,snapshot_dir,records)
    try:
        sys.argv=[str(builder),*sys.argv[2:]]
        runpy.run_path(str(builder),run_name="__main__")
        validate_build(builder.name, snapshot_dir, records)
    finally:
        urllib.request.urlopen=original; sys.argv=original_argv
        manifest={"schema_version":1,"workflow":workflow,"run_id":run_id,
            "git_sha":os.environ.get("GITHUB_SHA"),
            "captured_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
            "response_count":len(records),"responses":records}
        snapshot_dir.mkdir(parents=True,exist_ok=True)
        (snapshot_dir/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
if __name__=="__main__": main()
