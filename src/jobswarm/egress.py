"""Per-host egress rate governor (inspired by ARTEX egress/pace.go)."""

from __future__ import annotations

import time
from urllib.parse import urlparse

from jobswarm.db import JobSwarmDB
from jobswarm.models import TargetingPolicy


class RateLimitError(RuntimeError):
    """Raised when an ATS host exceeds its hourly request budget."""


def extract_host(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError(f"Cannot extract hostname from URL: {url!r}")
    return host


def pace_host(db: JobSwarmDB, url: str, policy: TargetingPolicy, *, wait: bool = True) -> dict[str, object]:
    """Enforce per-host hourly cap and minimum spacing before hitting an external host."""
    host = extract_host(url)
    now = time.time()
    hour_ago = now - 3600.0
    recent_count, last_hit = db.host_hit_stats(host, since_epoch=hour_ago)

    if recent_count >= policy.thresholds.max_per_host_per_hour:
        raise RateLimitError(
            f"Host {host} reached hourly cap ({recent_count}/{policy.thresholds.max_per_host_per_hour})"
        )

    slept = 0.0
    if last_hit is not None:
        elapsed = now - last_hit
        needed = policy.thresholds.min_host_delay_seconds - elapsed
        if needed > 0:
            if not wait:
                raise RateLimitError(f"Host {host} requires {needed:.2f}s cooldown before next hit")
            time.sleep(needed)
            slept = needed

    db.record_host_hit(host, time.time())
    return {
        "host": host,
        "recent_hits_last_hour": recent_count + 1,
        "max_per_hour": policy.thresholds.max_per_host_per_hour,
        "slept_seconds": round(slept, 3),
    }
