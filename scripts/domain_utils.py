#!/usr/bin/env python3
"""Canonical domain validation shared by every DNS rule-set builder."""
from __future__ import annotations

import ipaddress
import re


_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
_TLD_RE = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")


def normalize_domain(candidate: str) -> str | None:
    """Return a validated lowercase ASCII/IDNA domain, or None.

    One trailing root dot is accepted. IP literals, single-label names,
    malformed labels, URL syntax, wildcards and invalid IDNA are rejected.
    """
    if not isinstance(candidate, str):
        return None
    value = candidate.strip()
    if not value:
        return None
    if value.endswith("."):
        value = value[:-1]
    if not value or value.endswith(".") or any(ch.isspace() for ch in value):
        return None
    if any(ch in value for ch in r"/\:*?@[]"):
        return None
    try:
        ascii_domain = value.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return None
    if len(ascii_domain) > 253:
        return None
    try:
        ipaddress.ip_address(ascii_domain)
        return None
    except ValueError:
        pass
    labels = ascii_domain.split(".")
    if len(labels) < 2 or any(not label or len(label) > 63 for label in labels):
        return None
    if any(not _LABEL_RE.fullmatch(label) for label in labels):
        return None
    for label in labels:
        if label.startswith("xn--"):
            try:
                unicode_label = label[4:].encode("ascii").decode("punycode")
                round_trip = unicode_label.encode("idna").decode("ascii").lower()
            except (UnicodeError, ValueError):
                return None
            if round_trip != label:
                return None
    if not _TLD_RE.fullmatch(labels[-1]):
        return None
    return ascii_domain
