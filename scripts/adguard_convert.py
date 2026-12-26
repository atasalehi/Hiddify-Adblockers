#!/usr/bin/env python3
"""Run sing-box's official AdGuard converter and report its parsed-rule count."""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys


PARSED_RULES_RE = re.compile(r"parsed rules:\s*(\d+)\s*/\s*(\d+)", re.IGNORECASE)


def convert_adguard(source: pathlib.Path, output: pathlib.Path) -> int:
    """Convert AdGuard input to SRS and require an explicit parsed-rule count.

    Missing converter telemetry is a validation failure, not evidence that a
    non-empty binary contains valid rules. The staged output is removed so no
    caller can accidentally publish an unverified SRS.
    """
    output = pathlib.Path(output)
    output.unlink(missing_ok=True)
    result = subprocess.run(
        [
            "sing-box", "rule-set", "convert", "--type", "adguard",
            "--output", str(output), str(source),
        ],
        check=True,
        cwd=pathlib.Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)

    match = PARSED_RULES_RE.search(result.stdout + "\n" + result.stderr)
    if match is None:
        output.unlink(missing_ok=True)
        raise RuntimeError(
            "sing-box AdGuard converter did not report its parsed-rule count; "
            "refusing to publish an unverified SRS."
        )
    parsed_count = int(match.group(1))
    if parsed_count == 0:
        output.unlink(missing_ok=True)
        return 0
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError("sing-box AdGuard converter did not produce a non-empty SRS")
    return parsed_count
