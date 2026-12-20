#!/usr/bin/env python3
"""Run a source builder while archiving the exact HTTP response bodies it consumed."""
from __future__ import annotations
import datetime as dt
import hashlib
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
    if len(records) < expected_count:
        raise RuntimeError(f"Captured {len(records)} HTTP source responses; expected at least {expected_count}")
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
              "verified_git_files": git_files, "outputs": output_records}
    (snapshot_dir / "validation-report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8"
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
