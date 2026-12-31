# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

import itertools
import unittest

if __package__:
    from . import benchmark
else:
    import benchmark


class GeneratorTests(unittest.TestCase):
    def test_gate_truth_table(self):
        for x, y, z in itertools.product((False, True), repeat=3):
            values = {1: x, 2: y, 3: z}
            sat = all(any(values[abs(lit)] == (lit > 0) for lit in c)
                      for c in benchmark.gate(1, 2, 3))
            self.assertEqual(sat, z == (x ^ y))

    def check_trace(self, clauses, steps):
        # Replay on signed integers, independently of the AnTT serialization.
        db = dict(enumerate(clauses, 1))
        for clause, hints in steps:
            self.assertTrue(hints)
            denied = set(clause)
            for pos, hint in enumerate(hints):
                residual = set(db[hint]) - denied
                if pos == len(hints) - 1:
                    self.assertFalse(residual)
                else:
                    self.assertEqual(len(residual), 1)
                    unit = residual.pop()
                    self.assertNotIn(-unit, denied)
                    denied.add(-unit)
            db[len(db) + 1] = clause
        self.assertEqual(steps[-1][0], [])

    def test_chain(self):
        clauses, steps = benchmark.chain()
        self.assertEqual(len(clauses), 10)
        self.check_trace(clauses, steps)

    def test_widths(self):
        for width in (1, *benchmark.WIDTHS):
            with self.subTest(width=width):
                clauses, steps = benchmark.mismatch(width)
                self.assertEqual(len(clauses), 12 * width + 1)
                self.assertEqual(len(steps), 7 * width + 1)
                self.assertEqual(clauses[-1], list(range(5, 5 * width + 1, 5)))
                self.check_trace(clauses, steps)
                text = benchmark.source(clauses, steps)
                self.assertEqual(text.count("    add n"), 7 * width)
                self.assertIn("refutation = sound db0 (p0) refl", text)

    def test_padding_moves_only_unused_entries(self):
        problem = benchmark.mismatch(2)
        front = benchmark.source(*problem, padding=12)
        back = benchmark.source(*problem, padding=-12)
        self.assertNotEqual(front, back)
        self.assertEqual(front.split("abbrev p0")[1], back.split("abbrev p0")[1])
        self.assertCountEqual(front.splitlines(), back.splitlines())

    def test_equation(self):
        text = benchmark.equation(3)
        self.assertIn("equation : (x0 x1 x2 : ℕ) → (bit_xor (bit_xor x0 x1) x2)"
                      " ≡ (bit_xor (bit_xor x2 x1) x0)", text)
        self.assertTrue(text.endswith("equation x0 x1 x2 = by_bits (reify atom) refl\n"))

    def test_invalid_input(self):
        with self.assertRaises(ValueError):
            benchmark.equation(0)
        with self.assertRaises(ValueError):
            benchmark.mismatch(0)
        with self.assertRaises(ValueError):
            benchmark.source([[1]], [([1], [1])])


if __name__ == "__main__":
    unittest.main()
