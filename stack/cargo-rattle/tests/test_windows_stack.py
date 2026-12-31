"""The stack's crates build with Rattle on Windows. Needs a Windows compiler package: set RATTLE_COMPILER."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "cargo-rattle"
STACK = HERE.parents[1]
# What the compiler refuses on Windows, with a word of what it says. A crate that builds again leaves this list.
REFUSED = {"gpu": "`GetProcAddress`", "vulkan": "`FreeLibrary`", "bindgen": "`job`", "lsp": "`Stdio`"}
# One call into each crate whose own tests Rattle cannot build (they include files from outside the crate, or use what
# its library lacks). The other crates are built one by one above, and their tests run with rustc.
CALLS = {
    "crypto": "println!(\"{}\", crypto::sha2::sha256(b\"abc\")[0]);",
    "files": "println!(\"{}\", files::mime::content_type(\"a.html\"));",
    "http": "println!(\"{}\", http::response::Response::text(200, \"ok\").status);",
    "tls": "println!(\"{}\", tls::pem::certificates(\"\").is_ok());",
    "ui-web": "println!(\"{}\", ui_web::emit::is_event_name(\"saved\"));",
    "ui-state": "let _query = ui_state::testing::by_text(\"x\");",
    "db": "println!(\"{}\", db::store::Database::open(std::path::Path::new(\"p.db\")).is_ok());",
}


def crates():
    """The crates of `test.sh`, without those that need a folder which this checkout does not have."""
    listed = re.findall(r'^\s*"([^":]+):([^":]+):([^"]*)"\s*$', (STACK / "test.sh").read_text(encoding="utf-8"), re.MULTILINE)
    missing, have = set(), []
    for folder, name, deps in listed:  # each comes after what it uses
        if not (STACK / folder / "src").is_dir() or missing & set(deps.split(",")):
            missing.add(name)
        else:
            have.append(folder)
    return have


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("RATTLE_COMPILER"),
                     "set RATTLE_COMPILER to a Windows compiler package")
class WindowsStack(unittest.TestCase):
    def cargo(self, tmp, *args, cwd):
        env = {**os.environ, "CARGO_RATTLE_HOME": str(Path(tmp) / "home")}
        return subprocess.run([sys.executable, "-B", str(TOOL), *args], cwd=cwd, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=600)

    def test_every_crate_builds_or_is_refused_with_its_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            for crate in crates():
                with self.subTest(crate=crate):
                    done = self.cargo(tmp, "build", "--target-dir", str(Path(tmp) / crate), cwd=STACK / crate)
                    said = done.stdout + done.stderr
                    if crate in REFUSED:
                        self.assertNotEqual(done.returncode, 0, crate + " builds now: take it off REFUSED")
                        self.assertIn(REFUSED[crate], said)
                    else:
                        self.assertEqual(done.returncode, 0, said[-4000:])

    def test_one_program_calls_the_crates_whose_tests_rattle_cannot_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = self.cargo(tmp, "new", "app", "--no-agents", cwd=tmp)
            self.assertEqual(done.returncode, 0, done.stderr)
            app = Path(tmp) / "app"
            for crate in CALLS:
                done = self.cargo(tmp, "add", "--path", str(STACK / crate), cwd=app)
                self.assertEqual(done.returncode, 0, done.stderr)
            (app / "src" / "main.rt").unlink()
            (app / "src" / "main.rs").write_text("fn main() {\n    %s\n}\n" % "\n    ".join(CALLS.values()), encoding="utf-8")
            done = self.cargo(tmp, "run", cwd=app)
            self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-4000:])

    def test_a_program_with_random_bytes_and_the_ui_crate_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            def cargo(*args, cwd):
                env = {**os.environ, "CARGO_RATTLE_HOME": str(Path(tmp) / "home")}
                done = subprocess.run([sys.executable, "-B", str(TOOL), *args], cwd=cwd, env=env, capture_output=True,
                                      text=True, encoding="utf-8", errors="replace", timeout=600)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            cargo("new", "app", "--no-agents", cwd=tmp)
            app = Path(tmp) / "app"
            for crate in ("crypto", "ui"):
                cargo("add", "--path", str(STACK / crate), cwd=app)
            (app / "src" / "main.rt").unlink()
            (app / "src" / "main.rs").write_text(
                "use ui::element::Element;\n\nfn main() {\n    let mut key = [0u8; 8];\n"
                "    crypto::random::fill(&mut key).expect(\"random\");\n"
                "    println!(\"{}\", ui::render::render_to_string(&Element::text(\"ok\")));\n}\n", encoding="utf-8")
            cargo("build", cwd=app)


if __name__ == "__main__":
    unittest.main()
