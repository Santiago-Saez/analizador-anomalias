"""Análisis streaming con memoria acotada: una pasada, O(1) en nº de líneas."""
from __future__ import annotations

import json
from collections import Counter

from .parsers import detect_format, parse_line
from .drain import Drain
from .timeline import Timeline, detect_anomalies


def analyze_file(path: str, fmt: str = "auto", bucket: int = 60,
                 depth: int = 4, sim: float = 0.5, max_clusters: int = 512,
                 progress_every: int = 500_000) -> dict:
    # 1. Detección con muestra pequeña (no se carga el fichero)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        sample = [f.readline() for _ in range(200)]
    sample = [l for l in sample if l.strip()]
    if fmt == "auto":
        fmt = detect_format(sample)

    drain = Drain(depth=depth, sim_threshold=sim, max_clusters=max_clusters)
    tl = Timeline(bucket_seconds=bucket)
    levels: Counter = Counter()
    fmts: Counter = Counter()
    n = 0
    no_ts = 0
    by_cluster_ts: dict[int, list[float]] = {}  # solo min/max por cluster (acotado)
    cluster_of_line: dict[int, int] = {}  # no se guarda; el timeline ya agrega

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            n += 1
            p = parse_line(line, fmt)
            fmts[p.fmt] += 1
            levels[p.level] += 1
            cl = drain.match(p.message)
            if p.timestamp is None:
                no_ts += 1
            else:
                tl.add(cl.cluster_id, p.timestamp)
            if progress_every and n % progress_every == 0:
                print(f"  ... {n:,} líneas", flush=True)

    clusters = drain.clusters()
    templates = {c.cluster_id: c.template for c in clusters}
    anomalies = detect_anomalies(tl, templates)

    return {
        "file": path,
        "format": fmt,
        "lines": n,
        "levels": dict(levels),
        "patterns": [
            {"id": c.cluster_id, "template": c.template, "count": c.count,
             "examples": c.examples}
            for c in clusters
        ],
        "timeline": {
            "bucket_seconds": bucket,
            "buckets": len({b for (_, b) in tl.counts}),
            "series": {str(cid): tl.series(cid) for cid in templates},
        },
        "anomalies": [
            {"pattern_id": a.cluster_id, "template": a.template, "bucket": a.bucket,
             "count": a.count, "expected": a.expected, "z": a.z}
            for a in anomalies
        ],
        "no_timestamp": no_ts,
    }


def save_report(report: dict, out: str):
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
