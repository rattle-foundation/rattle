import copy, json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scoreboard as sb  # noqa: E402


def c(v):
    return {"value": v, "source": "test"}


def facts(**kw):
    d = json.load(open(os.path.join(HERE, "facts", "preview-3.template.json")))
    for k, v in kw.items():
        d[k] = v
    return d


def run(old, new):
    with tempfile.TemporaryDirectory() as t:
        paths = []
        for i, d in enumerate((old, new)):
            p = os.path.join(t, f"{i}.json")
            json.dump(d, open(p, "w"))
            paths.append(p)
        r = subprocess.run([sys.executable, os.path.join(HERE, "scoreboard.py"), *paths], capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr


def row(out, label):
    return next(l for l in out.splitlines() if l.startswith("| " + label))


class Table(unittest.TestCase):
    def test_better_worse_same(self):
        old = facts(seconds_to_first_proof=c(10.0), download_mb=c(300))
        new = facts(seconds_to_first_proof=c(5.0), download_mb=c(400))
        code, out, _ = run(old, new)
        self.assertEqual(code, 0)
        self.assertIn("better (-50 %)", row(out, "Time to the first proof"))
        self.assertIn("worse (+33 %)", row(out, "Download"))
        code, out, _ = run(old, old)
        self.assertIn("| same |", row(out, "Download"))

    def test_counts_higher_is_better(self):
        old = facts(theorems={"passed": c(1088), "total": c(1090)})
        new = facts(theorems={"passed": c(1090), "total": c(1090)})
        _, out, _ = run(old, new)
        self.assertIn("1,088 of 1,090 | 1,090 of 1,090 | better", row(out, "Theorems"))
        _, out, _ = run(new, old)
        self.assertIn("worse", row(out, "Theorems"))

    def test_missing(self):
        _, out, _ = run(facts(), facts())
        self.assertIn("not measured | not measured | not measured", row(out, "Download"))
        _, out, _ = run(facts(), facts(download_mb=c(300)))
        self.assertIn("not measured | 300 MB | no comparison", row(out, "Download"))

    def test_no_label_repeats(self):
        full = facts(download_mb=c(300), seconds_to_first_proof=c(4.0), vs_rust={"matmul": c(2.4)})
        _, out, _ = run(full, full)
        for part in (out.split("<details>")[0], out.split("</summary>")[1]):
            labels = [l.split(" | ")[0] for l in part.splitlines() if l.startswith("| ")]
            self.assertEqual(len(labels), len(set(labels)), labels)

    def test_short_table(self):
        _, out, _ = run(facts(), facts())
        short = out.split("<details>")[0]
        self.assertEqual([l for l in short.splitlines() if l.startswith("| ")], ["| What | Preview 3 | Preview 3 | Change |"])
        self.assertIn("<details>", out)
        self.assertTrue(out.rstrip().endswith("</details>"))
        full = facts(theorems={"passed": c(1), "total": c(2)}, test_programs={"passed": c(1), "total": c(1)},
                     packages_of_others={"build": c(3), "prove": c(2), "total": c(4)}, download_mb=c(300),
                     seconds_to_first_proof=c(4.0), hello_build_seconds={"windows_release": c(2.0)},
                     vs_rust={"matmul": c(2.4), "sort": c(0.5)})
        _, out, _ = run(full, full)
        short = [l for l in out.split("<details>")[0].splitlines() if l.startswith("| ")]
        self.assertEqual(len(short), 8)  # the head and seven rows
        self.assertTrue(len(short) <= 8)
        self.assertIn("1 of 2, worst `matmul` 2.40", short[4])

    def test_slower_programs_get_worse(self):
        old = facts(vs_rust={"matmul": c(2.4), "sort": c(0.5)})
        new = facts(vs_rust={"matmul": c(1.0), "sort": c(0.5)})
        _, out, _ = run(old, new)
        self.assertIn("1 of 2, worst `matmul` 2.40 | 0 of 2, worst `matmul` 1.00 | better", out.split("<details>")[0])

    def slow_row(self, old, new):
        _, out, _ = run(facts(vs_rust={k: c(v) for k, v in old.items()}), facts(vs_rust={k: c(v) for k, v in new.items()}))
        return row(out.split("<details>")[0], "Programs slower").rsplit(" | ", 1)[1]

    def test_more_slow_programs_are_worse_even_if_the_worst_got_faster(self):
        old = {"matmul": 2.4, "sort": 1.0, "nbody": 1.0}
        self.assertEqual(self.slow_row(old, {"matmul": 2.0, "sort": 1.2, "nbody": 1.2}), "worse |")
        self.assertEqual(self.slow_row({"sort": 1.04}, {"sort": 1.08}), "worse |")

    def test_as_many_slow_programs_go_by_the_worst(self):
        self.assertEqual(self.slow_row({"matmul": 2.4, "sort": 1.2}, {"matmul": 1.8, "sort": 1.2}), "better (-25 %) |")

    def test_other_programs_are_no_comparison(self):
        self.assertEqual(self.slow_row({"matmul": 2.4, "sort": 1.0}, {"sort": 1.0}), "no comparison (other programs measured) |")

    def test_a_release_that_counts_less_is_never_same_or_better(self):
        for old, new, says in (((3591, 3591), (10, 10), "worse (3,581 fewer counted)"),
                               ((1088, 1090), (1088, 1088), "no comparison (2 fewer counted)"),
                               ((1088, 1090), (900, 1000), "worse (90 fewer counted)"),
                               ((10, 10), (12, 12), "better (2 more counted)"),
                               ((10, 10), (11, 12), "worse"),
                               ((10, 10), (10, 10), "same")):
            pair = lambda v: {"passed": c(v[0]), "total": c(v[1])}
            _, out, _ = run(facts(test_programs=pair(old)), facts(test_programs=pair(new)))
            self.assertTrue(row(out, "Test programs").endswith(f"| {says} |"), (row(out, "Test programs"), says))

    def test_noise_is_same(self):
        _, out, _ = run(facts(seconds_to_first_proof=c(4.0)), facts(seconds_to_first_proof=c(4.1)))
        self.assertIn("| same |", row(out, "Time to the first proof"))

    def test_ratio_words(self):
        for r, w in ((0.94, "faster"), (0.95, "level"), (1.05, "level"), (1.06, "slower")):
            self.assertEqual(sb.rust_word(r), w)
        d = facts(vs_rust={"matmul": c(2.38)})
        _, out, _ = run(facts(), d)
        self.assertIn("2.38 (slower)", row(out, "`matmul`"))

    def test_ratio_worse(self):
        _, out, _ = run(facts(vs_rust={"sort": c(1.0)}), facts(vs_rust={"sort": c(1.3)}))
        self.assertIn("worse", row(out, "`sort`"))


class Malformed(unittest.TestCase):
    def check(self, d):
        code, _, err = run(facts(), d)
        self.assertEqual(code, 2, err)

    def test_unknown_top_key(self):
        d = facts(); d["speed"] = 1; self.check(d)

    def test_unknown_inner_key(self):
        self.check(facts(vs_rust={"fibonacci": c(1.0)}))

    def test_not_a_number(self):
        self.check(facts(download_mb={"value": "big", "source": "x"}))
        self.check(facts(download_mb={"value": True, "source": "x"}))

    def test_missing_source(self):
        self.check(facts(download_mb={"value": 3}))

    def test_missing_release(self):
        d = facts(); del d["release"]; self.check(d)

    def test_not_json(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "x.json"); open(p, "w").write("{")
            r = subprocess.run([sys.executable, os.path.join(HERE, "scoreboard.py"), p, p], capture_output=True)
            self.assertEqual(r.returncode, 2)


class Golden(unittest.TestCase):
    def test_preview_1_to_2(self):
        f = lambda n: os.path.join(HERE, "facts", n)
        r = subprocess.run([sys.executable, os.path.join(HERE, "scoreboard.py"), f("preview-1.json"), f("preview-2.json")],
                           capture_output=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, open(f("golden-preview-1-to-2.md"), "rb").read())

    def test_every_number_has_a_source(self):
        for n in ("preview-1.json", "preview-2.json"):
            sb.load(os.path.join(HERE, "facts", n))  # raises when a number lacks its source


if __name__ == "__main__":
    unittest.main()
