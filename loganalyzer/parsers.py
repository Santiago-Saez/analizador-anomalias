"""Parseo streaming de formatos comunes + detección automática."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

# Campos canónicos que intentamos extraer de cualquier formato
TIMESTAMP_KEYS = ("timestamp", "@timestamp", "time", "ts", "datetime", "date")
LEVEL_KEYS = ("level", "lvl", "severity", "status")  # status solo si parece nivel
MESSAGE_KEYS = ("message", "msg", "log", "event", "error", "text")

APACHE_RE = re.compile(
    r'^(?P<host>\S+) (?P<ident>\S+) (?P<user>\S+) '
    r'\[(?P<time>[^\]]+)\] '
    r'"(?P<method>\S+)(?: (?P<path>\S+)(?: (?P<proto>\S+))?)?" '
    r'(?P<code>\d{3}) (?P<size>\S+)'
    r'(?: "(?P<referer>[^"]*)" "(?P<agent>[^"]*)")?'
)
# 10/Oct/2000:13:55:36 -0700
APACHE_TIME_FMTS = ("%d/%b/%Y:%H:%M:%S %z", "%d/%b/%Y:%H:%M:%S %Z")

LOGFMT_KV = re.compile(r'(\w[\w.\-]*)=("[^"]*"|\'[^\']*\'|\S*)')

LEVELS = {"trace", "debug", "info", "warn", "warning", "error", "fatal", "critical"}


@dataclass
class ParsedLog:
    timestamp: Optional[float]  # epoch seconds, None si no hay
    level: str
    message: str
    fields: dict = field(default_factory=dict)
    fmt: str = "unknown"


def _to_epoch(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        x = float(v)
        # Heurística: milisegundos / microsegundos -> segundos
        if x > 1e15:
            x /= 1e6
        elif x > 1e12:
            x /= 1e3
        return x
    s = str(v).strip()
    if not s:
        return None
    # epoch como string
    try:
        x = float(s)
        if 1e9 <= x < 1e11 or x > 1e12:
            return _to_epoch(x)
        if 0 < x < 1e11:
            return x if x > 1e9 else None
    except ValueError:
        pass
    # ISO 8601 (con o sin Z)
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        pass
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%b/%Y:%H:%M:%S %z",
              "%Y/%m/%d %H:%M:%S", "%b %d %H:%M:%S"):
        try:
            dt = datetime.strptime(s, f)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return None


def _norm_level(v: Any) -> str:
    if v is None:
        return "info"
    s = str(v).lower()
    if s in ("warn", "warning"):
        return "warn"
    if s in ("err",):
        return "error"
    if s in LEVELS:
        return s
    # códigos HTTP como nivel aproximado
    if s.isdigit() and len(s) == 3:
        code = int(s)
        if code >= 500:
            return "error"
        if code >= 400:
            return "warn"
        return "info"
    return "info"


def parse_json(line: str) -> Optional[ParsedLog]:
    s = line.strip()
    if not s.startswith("{"):
        return None
    try:
        obj = json.loads(s)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(obj, dict):
        return None
    ts = None
    for k in TIMESTAMP_KEYS:
        if k in obj:
            ts = _to_epoch(obj[k])
            if ts is not None:
                break
    lvl = "info"
    for k in LEVEL_KEYS:
        if k in obj:
            lvl = _norm_level(obj[k])
            break
    msg = ""
    for k in MESSAGE_KEYS:
        if k in obj and obj[k] is not None:
            msg = str(obj[k])
            break
    if not msg:
        # sin campo mensaje: serializar resto como mensaje (útil para agrupar)
        msg = json.dumps(obj, sort_keys=True)[:2000]
    return ParsedLog(timestamp=ts, level=lvl, message=msg, fields={str(k): v for k, v in obj.items()}, fmt="json")


def parse_logfmt(line: str) -> Optional[ParsedLog]:
    pairs = LOGFMT_KV.findall(line.strip())
    if len(pairs) < 2:
        return None
    # Exigir al menos 2 claves conocidas o 3 pares k=v para evitar falsos positivos
    d: dict[str, str] = {}
    for k, v in pairs:
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        d[k] = v
    known = sum(1 for k in d if k in TIMESTAMP_KEYS or k in LEVEL_KEYS or k in MESSAGE_KEYS)
    if known == 0 and len(pairs) < 3:
        return None
    # Debe cubrir gran parte de la línea (evita confundir texto libre con '=')
    covered = sum(len(k) + len(v) + 1 for k, v in pairs)
    if covered < 0.5 * len(line.strip()):
        return None
    ts = None
    for k in TIMESTAMP_KEYS:
        if k in d:
            ts = _to_epoch(d[k])
            if ts is not None:
                break
    lvl = "info"
    for k in LEVEL_KEYS:
        if k in d:
            lvl = _norm_level(d[k])
            break
    msg = ""
    for k in MESSAGE_KEYS:
        if k in d:
            msg = d[k]
            break
    if not msg:
        msg = line.strip()[:2000]
    return ParsedLog(timestamp=ts, level=lvl, message=msg, fields=d, fmt="logfmt")


def parse_apache(line: str) -> Optional[ParsedLog]:
    m = APACHE_RE.match(line.strip())
    if not m:
        return None
    g = m.groupdict()
    ts = None
    for f in APACHE_TIME_FMTS:
        try:
            dt = datetime.strptime(g["time"], f)
            ts = dt.timestamp()
            break
        except ValueError:
            continue
    lvl = _norm_level(g.get("code"))
    msg = f'{g.get("method","-")} {g.get("path","-")} {g.get("code","-")} {g.get("size","-")}'
    fields = {k: v for k, v in g.items() if v is not None}
    return ParsedLog(timestamp=ts, level=lvl, message=msg, fields=fields, fmt="apache")


def parse_plain(line: str) -> ParsedLog:
    s = line.strip()
    # Intento de syslog "Dec  2 10:00:01 host app: mensaje"
    lvl = "info"
    low = s.lower()
    for cand in ("error", "warn", "critical", "fatal", "debug"):
        if cand in low[:120]:
            lvl = "error" if cand == "error" else ("warn" if cand == "warn" else cand)
            break
    return ParsedLog(timestamp=None, level=lvl, message=s[:2000] if s else "", fields={"raw": s[:2000]}, fmt="plain")


def parse_line(line: str, fmt: str = "auto") -> ParsedLog:
    if fmt == "json":
        return parse_json(line) or parse_plain(line)
    if fmt == "logfmt":
        return parse_logfmt(line) or parse_plain(line)
    if fmt == "apache":
        return parse_apache(line) or parse_plain(line)
    if fmt == "plain":
        return parse_plain(line)
    # auto: orden de más específico a menos
    for fn in (parse_json, parse_apache, parse_logfmt):
        try:
            r = fn(line)
        except Exception:
            r = None
        if r is not None:
            return r
    return parse_plain(line)


def detect_format(sample_lines: list[str], sample_n: int = 200) -> str:
    """Detecta el formato dominante. Solo inspecciona una muestra (memoria acotada)."""
    counts = {"json": 0, "apache": 0, "logfmt": 0}
    n = 0
    for line in sample_lines[:sample_n]:
        if not line.strip():
            continue
        n += 1
        if parse_json(line) is not None and line.strip().startswith("{"):
            counts["json"] += 1
        elif parse_apache(line) is not None:
            counts["apache"] += 1
        elif parse_logfmt(line) is not None:
            counts["logfmt"] += 1
    if n == 0:
        return "plain"
    best = max(counts, key=lambda k: counts[k])
    if counts[best] / max(n, 1) < 0.3:
        return "plain"
    return best
