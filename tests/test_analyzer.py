"""Tests rápidos (stdlib unittest)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from loganalyzer.parsers import detect_format, parse_line
from loganalyzer.drain import Drain
from loganalyzer.timeline import Timeline, detect_anomalies
from loganalyzer.gen import gen_logs
from loganalyzer.analyzer import analyze_file
from loganalyzer.query import query_file


class TestParsers(unittest.TestCase):
    def test_json(self):
        p = parse_line('{"timestamp": "2026-01-01T00:00:00Z", "level": "error", "message": "x"}')
        self.assertEqual(p.fmt, "json")
        self.assertEqual(p.level, "error")
        self.assertIsNotNone(p.timestamp)

    def test_logfmt(self):
        p = parse_line('time="2026-01-01T00:00:00Z" level=info msg="hello world" host=web-1')
        self.assertEqual(p.fmt, "logfmt")
        self.assertEqual(p.message, "hello world")

    def test_apache(self):
        p = parse_line('10.0.0.1 - - [02/Dec/2026:10:00:00 +0000] "GET /a HTTP/1.1" 500 123 "-" "t"')
        self.assertEqual(p.fmt, "apache")
        self.assertEqual(p.level, "error")

    def test_autodetect(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            for i in range(50):
                f.write('{"level": "info", "message": "m %d"}\n' % i)
            name = f.name
        with open(name) as fh:
            fmt = detect_format([fh.readline() for _ in range(200)])
        os.unlink(name)
        self.assertEqual(fmt, "json")


class TestDrain(unittest.TestCase):
    def test_same_template(self):
        d = Drain()
        a = d.match("user 42 not found")
        b = d.match("user 77 not found")
        self.assertEqual(a.cluster_id, b.cluster_id)
        self.assertIn("<*>", a.template)

    def test_different_template(self):
        d = Drain()
        a = d.match("user 42 not found")
        b = d.match("disk usage 99% on /dev/sda1")
        self.assertNotEqual(a.cluster_id, b.cluster_id)

    def test_bounded(self):
        d = Drain(max_clusters=10)
        for i in range(1000):
            d.match(f"totally different message number {i} with extra words {i}")
        self.assertLessEqual(d.n_clusters, 10)


class TestTimeline(unittest.TestCase):
    def test_spike(self):
        tl = Timeline(bucket_seconds=60)
        base = 1_700_000_000
        for i in range(10):
            for _ in range(5):
                tl.add(1, base + i * 60)
        for _ in range(100):
            tl.add(1, base + 10 * 60)
        an = detect_anomalies(tl, {1: "tpl"})
        spike_bucket = (base + 10 * 60) // 60 * 60
        self.assertTrue(any(a.bucket == spike_bucket for a in an))


class TestEndToEnd(unittest.TestCase):
    def test_analyze_query(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "t.jsonl")
            gen_logs(fp, 2000, "json")
            rep = analyze_file(fp, bucket=1)  # bucket fino: 2000 líneas ocupan ~40 s
            self.assertEqual(rep["lines"], 2000)
            self.assertGreaterEqual(len(rep["patterns"]), 3)
            self.assertTrue(rep["anomalies"], "el generador inyecta un pico, debe detectarse")
            rows = query_file(fp, "auto", {"host": "web-1"}, None, None, None, "error", 5)
            self.assertLessEqual(len(rows), 5)
            for r in rows:
                self.assertEqual(r["level"], "error")


if __name__ == "__main__":
    unittest.main()
