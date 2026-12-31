# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Checks of the Rust comparison that need neither compiler."""
import struct
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import bench, report, test_report
else:
    import bench, report, test_report

HERE = Path(__file__).resolve().parent


class Inputs(unittest.TestCase):
    def test_generated_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-B", str(HERE / "gen.py"), tmp, "0.00001"], check=True)
            logs = (Path(tmp) / "lz77.in").read_bytes().splitlines()
            self.assertEqual(len(logs), 4)
            for i, line in enumerate(logs):
                self.assertRegex(line, rb"^%d GET /\S+ HTTP/1\.1 (200|304|404) \d+$" % i)
            paths = (Path(tmp) / "glob_match.in").read_text(encoding="ascii").splitlines()
            self.assertEqual(len(paths), 6)
            for i, path in enumerate(paths):
                self.assertRegex(path, r"^[a-z]+/%d[/.]" % i)
            data = (Path(tmp) / "par_sort.in").read_bytes()
            stamps = struct.unpack("<40Q", data)
            self.assertTrue(all(0 <= t - 1_700_000_000_000 < 86_400_000 for t in stamps))
            import json
            reply = json.loads((Path(tmp) / "json_query.in").read_bytes())
            self.assertEqual(reply["label"], 'batch "0"')
            downloads = reply["data"]["downloads"]
            self.assertEqual(len(downloads), 4)
            self.assertEqual(list(downloads[0]), ["state", "bytes"])
            self.assertEqual(list(downloads[1]), ["bytes", "state"])
            self.assertTrue(all(0 <= d["bytes"] < 2**32 for d in downloads))
            requests = (Path(tmp) / "http_headers.in").read_bytes().split(b"\r\n\r\n")
            self.assertEqual(requests.pop(), b"")
            self.assertEqual(len(requests), 4)
            for i, request in enumerate(requests):
                self.assertRegex(request, rb"^(GET|HEAD|OPTIONS) /items/%d HTTP/1\.1\r\n" % i)
                self.assertEqual(request.lower().count(b"\r\nhost:"), 1)
            config = (Path(tmp) / "ini_merge.in").read_text(encoding="ascii")
            self.assertEqual(config.count("[service0]"), 2)
            self.assertEqual(config.count("limit0 = "), 2)
            self.assertEqual(config.count("limit1 = "), 1)
            self.assertEqual(config.count("limit32 = "), 1)
            formulas = (Path(tmp) / "formula.in").read_bytes().splitlines()
            self.assertEqual(len(formulas), 2)
            for expr in formulas:
                self.assertEqual(sorted(c for c in expr if c >= 65), list(b"ABC"))
                self.assertEqual(len(expr), 7)
            samples = (Path(tmp) / "huffman.in").read_bytes()
            self.assertEqual(len(samples), 20)
            self.assertLess(max(samples), 16)
            self.assertGreater(len(set(samples)), 1)
            meters = struct.unpack("<30I", (Path(tmp) / "delta_rle.in").read_bytes())
            self.assertTrue(all(0 <= b - a < 8 for a, b in zip(meters, meters[1:])))
            invoices = list(struct.iter_unpack("<III", (Path(tmp) / "invoice_sort.in").read_bytes()))
            self.assertEqual(len(invoices), 5)
            self.assertTrue(all(c < 2000 and d < 90 and 1 <= v <= 500_000 for c, d, v in invoices))
            trace = (Path(tmp) / "radix_sort.in").read_bytes()
            self.assertEqual(len(trace), 80)
            for a, b, c, _ in struct.iter_unpack("BBBB", trace):
                self.assertEqual((b, c), (a ^ 85, a ^ 170))
            events = (Path(tmp) / "merge_logs.in").read_text(encoding="ascii").splitlines()
            self.assertEqual([int(e.split()[0]) for e in events], list(range(8)))
            self.assertTrue(all(len(e.split()) == 3 for e in events))
            pages = struct.unpack("<30H", (Path(tmp) / "lru_cache.in").read_bytes())
            self.assertTrue(any(p < 2048 for p in pages))
            self.assertTrue(any(p >= 2048 for p in pages))
            roads = (Path(tmp) / "routes.in").read_text(encoding="ascii").splitlines()
            self.assertEqual((roads[0], len(roads)), ("2", 9))
            for road in roads[1:]:
                a, b, cost = map(int, road.split())
                self.assertTrue(a != b and 1 <= cost <= 60)
            docs, queries = (Path(tmp) / "inverted_index.in").read_bytes().split(b"\n\n")
            self.assertEqual(len(docs.split()), 24)
            self.assertEqual(docs.split()[0], docs.split()[-1])
            self.assertEqual(len(queries.split()), 2)
            old, new = (Path(tmp) / "line_diff.in").read_bytes().split(b"\n\n")
            self.assertEqual((old, new), (b"check_0();", b"test_0();\n"))
            text = (Path(tmp) / "utf8_words.in").read_text(encoding="utf-8")
            self.assertEqual(len(text.split()), 10)
            self.assertTrue(any(c.isspace() and not c.isascii() for c in text))
            self.assertGreater(len(text.encode("utf-8")), len(text))
            circuit = (Path(tmp) / "lu_solve.in").read_bytes()
            n, = struct.unpack_from("<Q", circuit)
            self.assertEqual(len(circuit), 8 * (1 + n * n + n))
            for i in range(n):
                row = struct.unpack_from(f"<{n}d", circuit, 8 + i * n * 8)
                self.assertEqual(sum(row), 100)
                self.assertTrue(all(x < 0 for j, x in enumerate(row) if i != j))
            scan = (Path(tmp) / "sobel.in").read_bytes()
            width, height = struct.unpack_from("<II", scan)
            self.assertEqual(len(scan), 8 + width * height)
            self.assertLess(scan[8], 36)
            self.assertGreaterEqual(scan[8 + width * (height // 2) + width // 8], 220)
            audio = (Path(tmp) / "fft.in").read_bytes()
            self.assertEqual(len(audio), 512 * 16 + 2048)
            self.assertEqual(struct.unpack_from("<dd", audio), (1.0, 0.0))
            self.assertGreater(max(struct.unpack_from("<1024h", audio, 8192)), 10000)
            words, queries = (Path(tmp) / "prefix_trie.in").read_bytes().split(b"\n\n")
            self.assertEqual(queries.splitlines()[-1], words[:-1] + b"z")
            self.assertEqual([len(q) for q in queries.splitlines()], list(range(1, len(words) + 1)))


class Pinning(unittest.TestCase):
    def check_stage(self, affinity, pin, expected):
        env = {"affinity": affinity, "perf_counters_usable": {}}
        args = Namespace(pkg=".", work=".", only="sort,par_sort", pin=pin, warmup=1, runs=1, perf=False, sha_rounds=1)
        with patch.object(bench, "environment", return_value=env):
            driver = bench.Bench(args)
        with (patch.object(driver, "build_cmd", side_effect=lambda v, p: (None, None, driver.src(p))),
              patch.object(driver, "compare_outputs", return_value={"sort": b"", "par_sort": b""}), patch.object(driver, "log"),
              patch.object(bench, "timed", return_value={"status": 0, "wall": 1}) as timed):
            driver.run_stage("run", ["rattle-O3"], "big")
        self.assertEqual(driver.res["environment"]["program_cpus"], expected)
        calls = [(Path(c.args[0][0]).stem, c.kwargs["pin"]) for c in timed.call_args_list]
        masks = [(p, ",".join(map(str, cpus)) if cpus else None) for p, cpus in expected.items()]
        self.assertEqual(calls[:2], masks)       # warm-up
        self.assertCountEqual(calls[2:], masks)  # shuffled round

    def test_first_allowed_cpu_or_four(self):
        self.check_stage([0, 2, 4, 5, 7], True, {"sort": [0], "par_sort": [0, 2, 4, 5]})

    def test_fewer_than_four_allowed(self):
        self.check_stage([3, 6], True, {"sort": [3], "par_sort": [3, 6]})

    def test_no_pin(self):
        self.check_stage([2, 4], False, {"sort": None, "par_sort": None})

    def test_both_tables_use_the_recorded_count(self):
        r = test_report.make(["sort", "par_sort"])
        for cpus, count in [([2, 3, 6, 9], "four CPUs"), ([3, 6], "two CPUs"), ([2], "one CPU")]:
            r["environment"]["program_cpus"] = {"sort": cpus[:1], "par_sort": cpus}
            for text in (report.text_tables(r), test_report.page(r)):
                self.assertIn(f"par_sort was pinned to {count}. Each other program was pinned to one CPU.", text)
        r["args"]["pin"] = False
        r["environment"]["program_cpus"] = {"sort": None, "par_sort": None}
        for text in (report.text_tables(r), test_report.page(r)):
            self.assertIn("CPU affinity was left unchanged", text)
            self.assertNotIn("was pinned", text)

    def test_table_note_only_for_measured_programs(self):
        r = test_report.make(["sort"])
        r["environment"]["program_cpus"] = {"sort": [0], "par_sort": [0, 1, 2, 3]}
        for text in (report.text_tables(r), test_report.page(r)):
            self.assertNotIn("par_sort", text)
        r = test_report.make(["par_sort"])
        r["environment"]["program_cpus"] = {"par_sort": [0, 1, 2, 3]}
        for text in (report.text_tables(r), test_report.page(r)):
            self.assertIn("par_sort was pinned to four CPUs.", text)
            self.assertNotIn("Each other program", text)
