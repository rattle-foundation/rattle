# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""nightly.yml, the job `changed`: the real steps run with bash and a fake `gh`."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class Chain(unittest.TestCase):
    """The real steps of the job `changed` in nightly.yml, run with bash and a fake `gh`: what colour is the run, does `report`
    start, and what does the next night see. docs/ci.md holds the same table."""
    ROOT = Path(__file__).resolve().parents[2]
    HEAD = "a" * 40
    PREVIOUS = "b" * 40

    @classmethod
    def steps(cls):
        text = (cls.ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8")
        job = text[text.index("\n  changed:\n"):text.index("\n  compiler:\n")]
        found = {}
        for block in job.split("\n      - ")[1:]:
            head = block.split("\n", 1)[0]
            ident = head.removeprefix("id: ") if head.startswith("id: ") else ""
            run = block[block.index("        run: |\n") + len("        run: |\n"):] if "        run: |\n" in block else ""
            found[ident] = {"if": "workflow_dispatch" if "if: ${{ github.event_name == 'workflow_dispatch' }}" in block else "",
                            "script": "\n".join(l[10:] for l in run.splitlines()), "pos": job.index(block)}
        return text, found

    def play(self, event, running, green):
        """-> (colour of the job, value of its output `changed`, does report start, newest green commit afterwards)."""
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        text, steps = self.steps()
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            (tmp / "gh").write_text("""#!/usr/bin/env bash
url="$2"
case "$url" in
  */workflows/ci.yml/runs*status=$FAKE_STATUS*) echo "$FAKE_RUNS";;
  */workflows/ci.yml/runs*) echo "[]";;
  */pulls/*/files*) echo "rattle/compiler/a.rt";;
  */workflows/nightly.yml/runs*) echo "$FAKE_GREEN";;
esac
""", encoding="utf-8", newline="\n")
            # python3 runs the real script, but the program `gh` is the fake one (Windows finds only gh.exe, so subprocess is told)
            (tmp / "shim.py").write_text("""import os, runpy, subprocess, sys
real = subprocess.run


def run(cmd, *a, **k):
    if cmd and cmd[0] == "gh":
        cmd = [os.environ["FAKE_BASH"], os.environ["FAKE_GH"]] + list(cmd[1:])
    return real(cmd, *a, **k)


subprocess.run = run
sys.argv = [x for x in sys.argv[1:] if x != "-B"]
runpy.run_path(sys.argv[0], run_name="__main__")
""", encoding="utf-8")
            (tmp / "python3").write_text(f'#!/usr/bin/env bash\nexec "{Path(sys.executable).as_posix()}" "{(tmp / "shim.py").as_posix()}" "$@"\n',
                                         encoding="utf-8", newline="\n")
            out = tmp / "output"
            out.write_text("", encoding="utf-8")
            env = dict(os.environ, FAKE_DIR=str(tmp), FAKE_BASH=bash, FAKE_GH=str(tmp / "gh"), GH_TOKEN="x", REPO="o/r", SHA=self.HEAD,
                       EVENT=event, GITHUB_OUTPUT=str(out), GITHUB_STEP_SUMMARY=str(tmp / "summary"), FAKE_STATUS="in_progress",
                       FAKE_RUNS="[[191]]" if running else "[]", FAKE_GREEN=green)
            for name in ("gh", "python3"):
                os.chmod(tmp / name, 0o755)
            colour = "green"
            ordered = sorted((s["pos"], n) for n, s in steps.items() if n in ("ask", "busy"))
            for _, name in ordered:
                step = steps[name]
                if step["if"] == "workflow_dispatch" and event != "workflow_dispatch":
                    continue
                prelude = 'if command -v cygpath >/dev/null; then FAKE_DIR=$(cygpath -u "$FAKE_DIR"); fi; PATH="$FAKE_DIR:$PATH"\n'
                done = subprocess.run([bash, "-e", "-c", prelude + step["script"]], cwd=self.ROOT, env=env, capture_output=True, text=True)
                if done.returncode != 0:
                    colour = "red"
                    break
            wrote = {}
            for line in out.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                wrote[key] = value
        self.assertIn("changed: ${{ steps.ask.outputs.changed }}", text)
        changed = wrote.get("changed", "")
        report = changed == "true"
        newest = self.HEAD if colour == "green" else green
        return colour, changed, report, newest

    def test_busy_by_hand_the_run_is_red_the_report_does_not_start_and_the_next_night_runs(self):
        colour, changed, report, newest = self.play("workflow_dispatch", True, self.PREVIOUS)
        self.assertEqual((colour, changed, report), ("red", "", False))
        self.assertNotEqual(newest, self.HEAD)

    def test_free_by_hand_the_night_runs(self):
        colour, changed, report, _ = self.play("workflow_dispatch", False, self.PREVIOUS)
        self.assertEqual((colour, changed, report), ("green", "true", True))

    def test_scheduled_with_a_pull_request_running_it_still_runs(self):
        colour, changed, report, _ = self.play("schedule", True, self.PREVIOUS)
        self.assertEqual((colour, changed, report), ("green", "true", True))

    def test_scheduled_without_a_change_it_does_not_run_and_the_run_is_green(self):
        colour, changed, report, newest = self.play("schedule", False, self.HEAD)
        self.assertEqual((colour, changed, report, newest), ("green", "false", False, self.HEAD))


if __name__ == "__main__":
    unittest.main()
