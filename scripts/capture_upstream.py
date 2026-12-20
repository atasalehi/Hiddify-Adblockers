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
    finally:
        urllib.request.urlopen=original; sys.argv=original_argv
        manifest={"schema_version":1,"workflow":workflow,"run_id":run_id,
            "git_sha":os.environ.get("GITHUB_SHA"),
            "captured_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
            "response_count":len(records),"responses":records}
        snapshot_dir.mkdir(parents=True,exist_ok=True)
        (snapshot_dir/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
if __name__=="__main__": main()
