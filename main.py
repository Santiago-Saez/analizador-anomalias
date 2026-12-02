#!/usr/bin/env python3
"""CLI: analyze | query | interactive | gen | bench."""
import argparse
import json
import sys

from loganalyzer.analyzer import analyze_file, save_report
from loganalyzer.bench import bench
from loganalyzer.gen import gen_logs
from loganalyzer.query import query_file, run_repl


def main():
    ap = argparse.ArgumentParser(description="Analizador de logs para ficheros grandes (streaming)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="analiza un fichero y guarda report.json")
    a.add_argument("file")
    a.add_argument("--format", default="auto", choices=["auto", "json", "logfmt", "apache", "plain"])
    a.add_argument("--out", default="report.json")
    a.add_argument("--bucket", type=int, default=60)
    a.add_argument("--max-clusters", type=int, default=512)
    a.add_argument("--sim", type=float, default=0.5, help="umbral Drain (0.5 fusiona más, 0.8 distingue códigos)")
    a.add_argument("--depth", type=int, default=4)

    q = sub.add_parser("query", help="consulta streaming con filtros")
    q.add_argument("file")
    q.add_argument("--format", default="auto")
    q.add_argument("--field", action="append", default=[], help="clave=valor (repetible)")
    q.add_argument("--level", default=None)
    q.add_argument("--since", default=None, help="epoch o ISO")
    q.add_argument("--until", default=None, help="epoch o ISO")
    q.add_argument("--pattern", default=None, help="regex sobre el mensaje")
    q.add_argument("--limit", type=int, default=20)

    it = sub.add_parser("interactive", help="REPL de consulta")
    it.add_argument("file")
    it.add_argument("--format", default="auto")

    g = sub.add_parser("gen", help="genera logs sintéticos")
    g.add_argument("file")
    g.add_argument("--lines", type=int, default=100_000)
    g.add_argument("--format", default="json", choices=["json", "logfmt", "apache"])

    b = sub.add_parser("bench", help="mide tiempo y memoria pico (RSS)")
    b.add_argument("file")
    b.add_argument("--format", default="auto")

    args = ap.parse_args()
    if args.cmd == "analyze":
        rep = analyze_file(args.file, fmt=args.format, bucket=args.bucket,
                           max_clusters=args.max_clusters, sim=args.sim, depth=args.depth)
        save_report(rep, args.out)
        print(f"líneas: {rep['lines']:,} | patrones: {len(rep['patterns'])} | "
              f"anomalías: {len(rep['anomalies'])} | formato: {rep['format']}")
        print(f"report -> {args.out}")
        print("\nTop patrones:")
        for p in rep["patterns"][:10]:
            print(f"  #{p['id']} x{p['count']:>7,}  {p['template'][:110]}")
        # Mini línea temporal (sparkline) de los top-3 patrones
        series = rep["timeline"]["series"]
        if series:
            print("\nLínea temporal (top-3, cada ▁▃▅█ = un bucket):")
            blocks = "▁▂▃▄▅▆▇█"
            for p in rep["patterns"][:3]:
                pts = series.get(str(p["id"]), [])
                if not pts:
                    continue
                mx = max(c for _, c in pts) or 1
                spark = "".join(blocks[min(7, int(c / mx * 7))] for _, c in pts)
                print(f"  #{p['id']} {spark}  max={mx}/bucket")
        if rep["anomalies"]:
            print("\nAnomalías (picos):")
            for an in rep["anomalies"][:10]:
                print(f"  patrón #{an['pattern_id']} bucket={an['bucket']} "
                      f"count={an['count']} esper={an['expected']:.1f} z={an['z']} :: {an['template'][:90]}")
    elif args.cmd == "query":
        from loganalyzer.parsers import _to_epoch
        ff = {}
        for item in args.field:
            if "=" in item:
                k, v = item.split("=", 1)
                ff[k.strip()] = v.strip()
        rows = query_file(args.file, args.format, ff or None,
                          _to_epoch(args.since) if args.since else None,
                          _to_epoch(args.until) if args.until else None,
                          args.pattern, args.level, args.limit)
        for r in rows:
            print(f"[{r['ts']}] {r['level']}: {r['message'][:250]}")
        print(f"-- {len(rows)} resultados --", file=sys.stderr)
    elif args.cmd == "interactive":
        run_repl(args.file, args.format)
    elif args.cmd == "gen":
        gen_logs(args.file, args.lines, args.format)
    elif args.cmd == "bench":
        print(json.dumps(bench(args.file, fmt=args.format), indent=1))


if __name__ == "__main__":
    main()
