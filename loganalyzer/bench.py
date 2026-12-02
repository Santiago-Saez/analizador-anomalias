"""Medición de memoria acotada: RSS pico + throughput, streaming puro."""
from __future__ import annotations

import os
import resource
import time

from .analyzer import analyze_file


def peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def bench(path: str, **kw) -> dict:
    size = os.path.getsize(path)
    t0 = time.time()
    report = analyze_file(path, **kw)
    dt = max(time.time() - t0, 1e-6)
    return {
        "file": path,
        "bytes": size,
        "mb": size / 1e6,
        "lines": report["lines"],
        "seconds": round(dt, 2),
        "mb_per_s": round(size / 1e6 / dt, 2),
        "peak_rss_mb": round(peak_rss_mb(), 1),
        "patterns": len(report["patterns"]),
        "anomalies": len(report["anomalies"]),
    }
