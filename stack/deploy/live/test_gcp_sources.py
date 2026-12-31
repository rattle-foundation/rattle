#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What gcp.sh sends to the machine that builds: python3 -B stack/deploy/live/test_gcp_sources.py"""

import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

LIVE = Path(__file__).resolve().parent
# Stands for docker and gcloud: keeps what comes on the input of `build` and `run`.
FAKE = r"""
case " $* " in
  *" build "*) cat > "$SENT/build.tar" ;;
  *" run "*) cat > "$SENT/run.tar" ;;
  *print-access-token*) echo token ;;
  *) cat > /dev/null 2>&1 < /dev/null ;;
esac
"""


class Sources(unittest.TestCase):
    def test_only_the_files_that_git_tracks_leave_this_machine(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            live, sent, conf = t / "repo/stack/deploy/live", t / "sent", t / "conf"
            for d in (live, sent, t / "repo/stack/a b"):
                d.mkdir(parents=True)
            shutil.copy(LIVE / "gcp.sh", live / "gcp.sh")
            (t / "fake.sh").write_text(FAKE, encoding="utf-8", newline="\n")
            (t / "repo/stack/a b/lib.rs").write_bytes(b"old\n")
            git = ["git", "-C", str(t / "repo"), "-c", "core.autocrlf=false"]
            subprocess.run([*git, "init", "-q"], check=True)
            subprocess.run([*git, "add", "stack"], check=True)
            (t / "repo/stack/a b/lib.rs").write_bytes(b"as it is now\n")
            for extra in ("stack/.env", "stack/key.json", "stack/a b/target.bin"):
                (t / "repo" / extra).write_bytes(b"not to be sent\n")
            script = 'source "%s"\nbuild_push image account\ndeploy words' % (live / "gcp.sh").as_posix()
            fake = (t / "fake.sh").as_posix()
            env = dict(os.environ, PROJECT="p", CALLER="user:a@b.example", DOCKER=fake, GCLOUD=fake,
                       DOCKER_CONFIG_DIR=conf.as_posix(), SENT=sent.as_posix())
            done = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            for name in ("build.tar", "run.tar"):
                with tarfile.open(fileobj=io.BytesIO((sent / name).read_bytes())) as tar:
                    files = {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}
                self.assertEqual(sorted(files), ["stack/a b/lib.rs", "stack/deploy/live/gcp.sh"], name)
                self.assertEqual(files["stack/a b/lib.rs"], b"as it is now\n", name)

    def test_the_image_that_builds_the_generator_is_named_by_its_digest(self):
        text = (LIVE / "gcp.sh").read_text(encoding="utf-8")
        self.assertRegex(text, r"rust:1\.98\.0-bookworm@sha256:[0-9a-f]{64} ")


if __name__ == "__main__":
    unittest.main()
