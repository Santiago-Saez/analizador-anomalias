"""Consulta con memoria acotada: re-escanea el fichero línea a línea con filtros."""
from __future__ import annotations

import re
from typing import Any

from .parsers import parse_line
from .drain import Drain


def query_file(path: str, fmt: str = "auto", field_filters: dict[str, str] | None = None,
               since: float | None = None, until: float | None = None,
               pattern: str | None = None, level: str | None = None,
               limit: int = 20, drain: Drain | None = None) -> list[dict[str, Any]]:
    """Devuelve hasta `limit` líneas que cumplan todos los filtros. Streaming."""
    from .parsers import detect_format
    if fmt == "auto":
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            sample = [l for l in (f.readline() for _ in range(200)) if l.strip()]
        fmt = detect_format(sample)
    pat_re = re.compile(pattern, re.IGNORECASE) if pattern else None
    out: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            p = parse_line(line, fmt)
            if level and p.level != level.lower():
                continue
            if since is not None and (p.timestamp is None or p.timestamp < since):
                continue
            if until is not None and (p.timestamp is None or p.timestamp > until):
                continue
            if field_filters:
                ok = True
                for k, v in field_filters.items():
                    fv = p.fields.get(k)
                    if fv is None or str(v).lower() not in str(fv).lower():
                        ok = False
                        break
                if not ok:
                    continue
            hay = p.message + " " + line
            if pat_re and not pat_re.search(hay):
                continue
            row: dict[str, Any] = {"ts": p.timestamp, "level": p.level,
                                   "message": p.message, "fields": p.fields}
            if drain is not None:
                row["pattern_id"] = drain.match(p.message).cluster_id
            out.append(row)
            if len(out) >= limit:
                break
    return out


def run_repl(path: str, fmt: str = "auto"):
    print(f"Consulta interactiva sobre {path} (streaming, memoria acotada).")
    print("Comandos: field k=v | level error | since <epoch/iso> | until ... | pattern <regex>")
    print("          run [N] | reset | quit. Ej: `field code=500`, `run 10`.")
    from .parsers import _to_epoch
    fields: dict[str, str] = {}
    level = None
    since = until = None
    pattern = None
    while True:
        try:
            cmd = input("logq> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not cmd:
            continue
        if cmd in ("quit", "exit", "q"):
            break
        if cmd == "reset":
            fields, level, since, until, pattern = {}, None, None, None, None
            print("filtros borrados")
            continue
        parts = cmd.split(None, 1)
        op = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""
        if op == "field":
            if "=" in arg:
                k, v = arg.split("=", 1)
                fields[k.strip()] = v.strip()
                print(f"filtro: {k.strip()}~={v.strip()}")
            else:
                print("uso: field clave=valor")
        elif op == "level":
            level = arg.lower()
            print(f"level={level}")
        elif op in ("since", "until"):
            v = _to_epoch(arg)
            if v is None:
                print("fecha no reconocida (epoch o ISO)")
                continue
            if op == "since":
                since = v
            else:
                until = v
            print(f"{op}={v}")
        elif op == "pattern":
            pattern = arg
            print(f"pattern={pattern}")
        elif op == "run":
            n = int(arg) if arg.strip().isdigit() else 20
            rows = query_file(path, fmt, fields or None, since, until, pattern, level, n)
            print(f"-- {len(rows)} resultados (primeras {n}) --")
            for r in rows:
                print(f"[{r['ts']}] {r['level']}: {r['message'][:220]}")
        else:
            print("comando no reconocido")
