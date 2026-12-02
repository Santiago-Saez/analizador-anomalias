"""Línea temporal por patrón + detección de picos anómalos (streaming)."""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass


@dataclass
class Anomaly:
    cluster_id: int
    template: str
    bucket: int        # epoch del inicio del bucket
    count: int
    expected: float
    z: float


class Timeline:
    """Contadores por (patrón, bucket). Memoria O(P*B), independiente de nº líneas."""

    def __init__(self, bucket_seconds: int = 60):
        self.bucket = bucket_seconds
        self.counts: dict[tuple[int, int], int] = {}
        self.min_ts: float | None = None
        self.max_ts: float | None = None

    def add(self, cluster_id: int, ts: float | None):
        if ts is None:
            return
        b = int(ts // self.bucket) * self.bucket
        self.counts[(cluster_id, b)] = self.counts.get((cluster_id, b), 0) + 1
        if self.min_ts is None or ts < self.min_ts:
            self.min_ts = ts
        if self.max_ts is None or ts > self.max_ts:
            self.max_ts = ts

    def series(self, cluster_id: int) -> list[tuple[int, int]]:
        pts = [(b, c) for (cid, b), c in self.counts.items() if cid == cluster_id]
        return sorted(pts)


def detect_anomalies(timeline: Timeline, templates: dict[int, str],
                     window: int = 10, k: float = 3.0,
                     min_count: int = 5) -> list[Anomaly]:
    """Z-score con ventana deslizante robusta (mediana + MAD).

    Para cada bucket t del patrón p: expected = mediana de los `window`
    buckets previos; z = (x - mediana) / (1.4826*MAD). Si MAD==0 se usa
    sqrt(expected) (ruido Poisson). Se marca anomalía si x >= min_count
    y (z >= k o x >= 3*expected cuando expected es pequeño).
    """
    out: list[Anomaly] = []
    by_pattern: dict[int, list[tuple[int, int]]] = {}
    for (cid, b), c in timeline.counts.items():
        by_pattern.setdefault(cid, []).append((b, c))
    for cid, pts in by_pattern.items():
        pts.sort()
        hist: list[int] = []
        for b, x in pts:
            if len(hist) >= 3:
                w = hist[-window:]
                med = statistics.median(w)
                mad = statistics.median([abs(v - med) for v in w])
                sigma = 1.4826 * mad if mad > 0 else (math.sqrt(med) if med > 0 else 1.0)
                expected = med
                z = (x - expected) / sigma if sigma > 0 else 0.0
                if x >= min_count and (z >= k or (expected < 2 and x >= max(min_count, 3 * max(expected, 1)))):
                    out.append(Anomaly(cid, templates.get(cid, "?"), b, x, float(expected), round(z, 2)))
            hist.append(x)
    return sorted(out, key=lambda a: -a.z)
