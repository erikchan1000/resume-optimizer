"""Per-host egress rate governor (inspired by ARTEX egress/pace.go)."""

from __future__ import annotations

import time
from urllib.parse import urlparse

from jobswarm.db import JobSwarmDB
from jobswarm.models import TargetingPolicy


class PaceError(RuntimeError):
    """Raised when `wait=False` and a host is still inside its minimum spacing window."""


def extract_host(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError(f"Cannot extract hostname from URL: {url!r}")
    return host


def pace_host(db: JobSwarmDB, url: str, policy: TargetingPolicy, *, wait: bool = True) -> dict[str, object]:
    """Enforce minimum per-host request spacing before hitting an external host."""
    host = extract_host(url)
    now = time.time()
    hour_ago = now - 3600.0
    recent_count, last_hit = db.host_hit_stats(host, since_epoch=hour_ago)

    slept = 0.0
    if last_hit is not None:
        elapsed = now - last_hit
        needed = policy.thresholds.min_host_delay_seconds - elapsed
        if needed > 0:
            if not wait:
                raise PaceError(f"Host {host} requires {needed:.2f}s cooldown before next hit")
            time.sleep(needed)
            slept = needed

    db.record_host_hit(host, time.time())
    return {
        "host": host,
        "recent_hits_last_hour": recent_count + 1,
        "slept_seconds": round(slept, 3),
    }
