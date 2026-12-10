"""Summary statistics for one probe run: latency percentiles and delivery ratio (stdlib only)."""
from __future__ import annotations

import math
from dataclasses import dataclass

NS_PER_MS = 1_000_000


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile, q in (0, 100]. Raises on empty input."""
    if not values:
        raise ValueError("percentile of empty list")
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


@dataclass(frozen=True)
class RunSummary:
    sent: int
    delivered: int
    delivery_ratio: float
    p50_ms: float | None
    p95_ms: float | None


def summarize(sent: int, seqs: list[int], latencies_ns: list[int]) -> RunSummary:
    """Delivery counts unique sequence numbers; duplicates do not count twice."""
    delivered = len(set(seqs))
    lat_ms = [v / NS_PER_MS for v in latencies_ns]
    return RunSummary(
        sent=sent,
        delivered=delivered,
        delivery_ratio=delivered / sent if sent else 0.0,
        p50_ms=percentile(lat_ms, 50) if lat_ms else None,
        p95_ms=percentile(lat_ms, 95) if lat_ms else None,
    )


WILSON_Z_95 = 1.959964  # two-sided 95 % normal quantile


def first_copy(seqs: list[int], latencies_ns: list[int]) -> tuple[list[int], list[int]]:
    """Collapse repeated copies: one entry per logical id with its smallest latency (first arrival)."""
    best: dict[int, int] = {}
    for seq, lat in zip(seqs, latencies_ns):
        if seq not in best or lat < best[seq]:
            best[seq] = lat
    ids = sorted(best)
    return ids, [best[i] for i in ids]


def wilson_lower(successes: int, trials: int, z: float = WILSON_Z_95) -> float:
    """Lower bound of the Wilson score interval for a binomial proportion."""
    if trials <= 0:
        raise ValueError("trials must be positive")
    p = successes / trials
    z2 = z * z
    centre = p + z2 / (2 * trials)
    margin = z * math.sqrt(p * (1 - p) / trials + z2 / (4 * trials * trials))
    return (centre - margin) / (1 + z2 / trials)
