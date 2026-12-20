"""Small dependency-free reader for this repository's source YAML files."""
from __future__ import annotations
import pathlib
import re

def read_sources(path: pathlib.Path) -> list[tuple[str, str]]:
    pairs=[]; current=None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line=raw.strip()
        if line.startswith("- id:"):
            current=line.split(":",1)[1].strip().strip("'\"")
        elif line.startswith("url:"):
            if not current: raise ValueError(f"URL without source id in {path}")
            url=line.split(":",1)[1].strip().strip("'\"")
            pairs.append((current,url)); current=None
    if not pairs: raise ValueError(f"No sources configured in {path}")
    ids=[x[0] for x in pairs]
    if len(ids)!=len(set(ids)): raise ValueError(f"Duplicate source IDs in {path}")
    return pairs

def read_scalar(path: pathlib.Path, key: str, section: str | None = None) -> str:
    active = section is None
    for raw in path.read_text(encoding="utf-8").splitlines():
        if section and re.match(rf"^{re.escape(section)}:\s*$", raw):
            active=True; continue
        if section and active and raw and not raw[0].isspace() and not raw.startswith("#"):
            active=False
        if active:
            m=re.match(rf"^\s*{re.escape(key)}:\s*(.*?)\s*$",raw)
            if m: return m.group(1).strip("'\"")
    raise ValueError(f"Missing {key} in {path}")

def read_list(path: pathlib.Path, key: str, section: str | None = None) -> list[str]:
    active=section is None; in_list=False; values=[]
    for raw in path.read_text(encoding="utf-8").splitlines():
        if section and re.match(rf"^{re.escape(section)}:\s*$",raw):
            active=True; continue
        if section and active and raw and not raw[0].isspace() and not raw.startswith("#"):
            active=False
        if not active: continue
        if re.match(rf"^\s*{re.escape(key)}:\s*$",raw):
            in_list=True; continue
        if in_list:
            m=re.match(r"^\s+-\s+(.+?)\s*$",raw)
            if m: values.append(m.group(1).strip("'\"")); continue
            if raw.strip() and not raw.lstrip().startswith("#"): break
    if not values: raise ValueError(f"Missing list {key} in {path}")
    return values

# Trigger a synchronized rebuild of all source outputs.
