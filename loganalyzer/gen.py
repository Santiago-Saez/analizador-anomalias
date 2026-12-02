"""Generador sintético para benchmarks (no guarda todo en RAM)."""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone, timedelta


def gen_logs(path: str, n_lines: int, fmt: str = "json", seed: int = 7,
             anomaly_at: float = 0.8):
    rnd = random.Random(seed)
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    msgs = ["user {u} not found", "connection from {ip} accepted",
            "payment {p} processed in {t}ms", "disk usage {d}% on /dev/sda1",
            "GET /api/items/{i} 200 {t}ms", "timeout after {t}ms for host {ip}"]
    with open(path, "w", encoding="utf-8") as f:
        for i in range(n_lines):
            # pico anómalo: ráfaga de errores al 80% del fichero
            if anomaly_at * n_lines < i < anomaly_at * n_lines + n_lines * 0.02:
                tpl = "user {u} not found"
                lvl = "error"
            else:
                tpl = rnd.choice(msgs)
                lvl = rnd.choices(["info", "info", "info", "warn", "error"], k=1)[0]
            ts = base + timedelta(seconds=i // 50 + rnd.randint(0, 1))
            msg = tpl.format(u=rnd.randint(1, 99999), ip=f"10.0.{rnd.randint(0,9)}.{rnd.randint(1,254)}",
                             p=rnd.randint(1000, 9999), t=rnd.randint(1, 900), d=rnd.randint(40, 99),
                             i=rnd.randint(1, 500))
            if fmt == "json":
                f.write(json.dumps({"timestamp": ts.isoformat(), "level": lvl,
                                    "message": msg, "host": f"web-{rnd.randint(1,5)}"}) + "\n")
            elif fmt == "logfmt":
                f.write(f'time="{ts.isoformat()}" level={lvl} msg="{msg}" host=web-{rnd.randint(1,5)}\n')
            elif fmt == "apache":
                code = 500 if lvl == "error" else rnd.choice([200, 200, 200, 404])
                f.write(f'10.0.0.{rnd.randint(1,254)} - - [{ts.strftime("%d/%b/%Y:%H:%M:%S +0000")}] '
                        f'"GET /api/items/{rnd.randint(1,500)} HTTP/1.1" {code} 1234 "-" "bench"\n')
    print(f"generado {path}: {n_lines:,} líneas ({fmt})")
