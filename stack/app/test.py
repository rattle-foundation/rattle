# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Hot reload in a real browser: `app serve` a new app in headless Chrome.

0. edit the page before it has asked the server for changes: the edit shows;
1. click the starter's counter three times;
2. edit a text node of index.html: the new text shows and the counter still
   reads three, in the same page (nothing reloaded);
3. edit the style sheet: it swaps in place and the counter stays;
4. edit a sheet that the style sheet imports, on a page with a blank in its
   name, and then that page's text: both show, though each file is a day old;
5. add an element to the page: that needs a reload, which starts the counter
   over and shows the new element.

Run: python3 -B stack/app/test.py (CHROME picks the browser).
"""

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
STACK = HERE.parent
sys.path.insert(0, str(STACK))
from chrome import Chrome  # noqa: E402


def build(out):
    """The `app` command, from the same rlibs `test.sh` builds."""
    env = {**os.environ, "STACK_OUT": str(out), "STACK_BUILD_ONLY": "1"}
    subprocess.run([STACK / "test.sh", "app"], check=True, env=env, cwd=STACK)
    program = out / "app"
    externs = []
    for name in ["http", "json", "crypto", "assets", "server", "datetime", "files", "compress", "app"]:
        externs += ["--extern", f"{name}={out / f'lib{name}.rlib'}"]
    subprocess.run(["rustc", "--edition", "2024", "-D", "warnings", "-L", out, *externs,
                    HERE / "src/main.rs", "-o", program], check=True)
    return program


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{old!r} in {path}"
    path.write_text(text.replace(old, new), encoding="utf-8")


# The page's connection for changes is made only when the test calls connect().
HELD = """window.EventSource = class {
  constructor(url) {
    this.asked = [];
    window.connect = () => { const real = new Real(url); for (const each of this.asked) real.addEventListener(...each); };
  }
  addEventListener(...each) { this.asked.push(each); }
};"""


def early_edit(chrome, url, site):
    """An edit from before the page asks for changes is not lost."""
    script = chrome.page("Page.addScriptToEvaluateOnNewDocument", {"source": "{ const Real = EventSource; " + HELD + " }"})
    chrome.page("Page.navigate", {"url": url})
    chrome.wait("typeof window.connect", "function", "the page is about to ask for changes")
    edit(site / "index.html", "<h1>shop</h1>", "<h1>Edited early</h1>")
    chrome.page("Page.removeScriptToEvaluateOnNewDocument", script)
    chrome.evaluate("window.connect()")
    chrome.wait("document.querySelector('h1')?.textContent", "Edited early", "an edit before the page asks for changes")
    edit(site / "index.html", "<h1>Edited early</h1>", "<h1>shop</h1>")
    print("ok an edit before the page asks for changes shows")


def main():
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        program = build(work / "out")
        subprocess.run([program, "new", "shop"], check=True, cwd=work, stdout=subprocess.DEVNULL)
        site = work / "shop"
        port = free_port()
        server = subprocess.Popen([program, "serve", "shop", "--port", str(port)], cwd=work,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        chrome = None
        try:
            chrome = Chrome(work / "profile")
            chrome.page("Runtime.enable")
            chrome.page("Page.enable")
            early_edit(chrome, f"http://127.0.0.1:{port}/", site)
            chrome.page("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
            button = "document.getElementById('count')?.textContent"
            chrome.wait(button, "Clicked 0 times", "first load")
            # The reload script fetches the markup it compares against.
            chrome.wait("performance.getEntriesByType('resource').some(e => e.name.endsWith('/index.html'))",
                        True, "the reload script started")
            chrome.evaluate("window.same = true; for (let i = 0; i < 3; i++) document.getElementById('count').click()")
            chrome.wait(button, "Clicked 3 times", "three clicks")

            edit(site / "index.html", "<h1>shop</h1>", "<h1>Shop for tea</h1>")
            chrome.wait("document.querySelector('h1').textContent", "Shop for tea", "edited text shows")
            chrome.wait(button, "Clicked 3 times", "counter state kept across the text edit")
            chrome.wait("window.same", True, "the page did not reload for a text edit")
            print("ok text edit shows with the counter unchanged")

            edit(site / "assets/style.css", "padding: 1rem;", "padding: 1rem;\n  color: rgb(1, 2, 3);")
            chrome.wait("getComputedStyle(document.body).color", "rgb(1, 2, 3)", "edited style applies")
            chrome.wait(button + " + ' ' + window.same", "Clicked 3 times true", "style swapped in place")
            print("ok style edit swaps in place")

            page = f"http://127.0.0.1:{port}/our%20team.html"
            text = (site / "index.html").read_text(encoding="utf-8")
            (site / "assets/base.css").write_text("h1 { color: rgb(4, 5, 6); }\n", encoding="utf-8")
            style = (site / "assets/style.css").read_text(encoding="utf-8")
            (site / "assets/style.css").write_text('@import "base.css";\n' + style, encoding="utf-8")
            (site / "our team.html").write_text(text, encoding="utf-8")
            title = "document.querySelector('h1')"
            color = f"getComputedStyle({title}).color"
            script = "performance.getEntriesByType('resource').some(e => e.name.endsWith('/our%20team.html'))"
            # A browser keeps a file for longer the older it is: here each is a day old.
            for file in site.rglob("*.*"):
                os.utime(file, (time.time() - 86400,) * 2)
            chrome.page("Page.navigate", {"url": page})
            chrome.wait(script, True, "the reload script of the other page started")
            chrome.wait(color, "rgb(4, 5, 6)", "the imported style applies")
            edit(site / "assets/base.css", "rgb(4, 5, 6)", "rgb(6, 5, 4)")
            chrome.wait(color, "rgb(6, 5, 4)", "an edited sheet that another imports shows")
            chrome.wait(script, True, "the reload script started again")
            edit(site / "our team.html", "<h1>Shop for tea</h1>", "<h1>Our team</h1>")
            chrome.wait(title + ".textContent", "Our team", "an edited page with a blank in its name shows")
            print("ok an imported sheet and a page with a blank in its name show their edits")
            chrome.page("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
            chrome.wait("performance.getEntriesByType('resource').some(e => e.name.endsWith('/index.html'))",
                        True, "the reload script of the first page started")
            chrome.evaluate("window.same = true; for (let i = 0; i < 3; i++) document.getElementById('count').click()")
            chrome.wait(button + " + ' ' + window.same", "Clicked 3 times true", "three more clicks")

            edit(site / "index.html", "</main>", "<p id=\"new\">new</p>\n</main>")
            chrome.wait("document.getElementById('new')?.textContent", "new", "added element shows")
            chrome.wait(button + " + ' ' + window.same", "Clicked 0 times undefined", "a new element reloads")
            print("ok a new element reloads the page")
        finally:
            if chrome:
                chrome.close()
            server.kill()
            server.wait()


if __name__ == "__main__":
    main()
