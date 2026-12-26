#!/usr/bin/env python3
"""Shared, deliberately narrow mobile push-service domain protections."""
from __future__ import annotations


PUSH_SERVICE_SUFFIXES = frozenset({
    # Google Firebase Cloud Messaging (Android)
    "fcm.googleapis.com",
    "fcmtoken.googleapis.com",
    "fcm-xmpp.googleapis.com",
    "fcmregistrations.googleapis.com",
    "firebaseinstallations.googleapis.com",
    "firebaseperusertopics.googleapis.com",
    "mtalk.google.com",
    "android.googleapis.com",
    # Apple Push Notification service (iOS/iPadOS)
    "push.apple.com",
    "courier-push-apple.com.akadns.net",
    "courier-sandbox-push-apple.com.akadns.net",
    # Windows Push Notification Services
    "wns.windows.com",
    "notify.windows.com",
    # Huawei, Xiaomi, Samsung, OPPO/realme, and vivo
    "push.hicloud.com",
    "push-api.cloud.huawei.com",
    "push.samsungosp.com",
    "api.xmpush.xiaomi.com",
    "vip-api.xmpush.xiaomi.com",
    "xmpush.xiaomi.com",
    "notify.sec.miui.com",
    "push.heytapmobi.com",
    "push.vivo.com.cn",
    # Common third-party mobile push providers
    "onesignal.com",
    "pushwoosh.com",
    "jpush.cn",
    "jpush.io",
    "umeng.com",
    "tpns.tencent.com",
})


def blocks_push_service_domain(domain: str) -> bool:
    """Return True if a suffix rule for domain could block a protected endpoint.

    Parent domains are included because a domain_suffix rule for googleapis.com
    would also match fcm.googleapis.com.
    """
    candidate = domain.strip().lower().rstrip(".")
    if not candidate:
        return False
    return any(
        candidate == suffix
        or candidate.endswith("." + suffix)
        or suffix.endswith("." + candidate)
        for suffix in PUSH_SERVICE_SUFFIXES
    )
