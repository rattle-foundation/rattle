# app

The `app` command creates, serves and bundles a web app, and
packages a desktop program as a macOS app or a Linux `.deb`. It
uses `files` to serve, `server` for the socket and `assets` for the hashed
names, and `compress` for a `.deb`. Standard library only.

## A first web app

Make a new app and bundle it for a host. With [`cargo rattle` installed](../../README.md#get-started) (without Cargo, write `cargo-rattle`), build the command in the source:

```sh
git clone https://github.com/rattle-foundation/rattle
cd rattle/stack/app
cargo rattle build --release
```

```sh
./target/release/app new shop
./target/release/app bundle shop
```

It prints:

```text
created ./shop; next: app serve shop
index.html
assets/app.js assets/app.3cd47c8964a4b7ba.js
assets/label.js assets/label.4c92c471f382e2d7.js
assets/style.css assets/style.a286249c3e9abaff.css
wrote /home/you/rattle/stack/app/shop/dist
```

`./target/release/app serve shop` shows it at http://127.0.0.1:8000/.

To write `app` alone, as below, install it from this folder: `cargo rattle install --path .` puts it in
`~/.cargo/bin` (or in `bin/` of the folder that `--root DIR` names), which has to be on your `PATH`.

## More

```
app new shop                # writes shop/: index.html, assets/, README.md
app serve shop              # http://127.0.0.1:8000/ while you change it
app serve shop --port 9000
app bundle shop             # writes shop/dist/ to put on a host
app bundle shop --out site
app package target/shop --dmg   # writes dist/Shop.app and dist/Shop-1.0.dmg
app package target/shop --deb   # writes dist/com.example.shop_1.0_amd64.deb
app completions zsh         # the script that completes all this in a shell
app doctor                  # looks for the tools a build with ui needs
```

An app's folder has its pages at the top (`index.html` and any other
`.html`) and everything they load under `assets/`.

- `new` refuses a name that is not lowercase letters, digits and inner
  hyphens starting with a letter, and a folder that is already there.
- `serve` listens on 127.0.0.1 only. A path that ends in `/` gets that
  folder's `index.html`; everything else is `files`, which never leaves the
  folder and hides dot files. A request for another host than `localhost`,
  `*.localhost`, `127.0.0.1` or `[::1]` gets a 403, so that a web page can't
  read the folder through a name that its owner points at 127.0.0.1.
- `serve` reloads hot. Each page gets a small script that
  listens on `/__app/changes`; the server looks at the folder four times a
  second. A changed style sheet is swapped in place, a changed page patches
  only the text and attributes that changed (so what your scripts did stays),
  and any other change, or a file that comes or goes, reloads the page. So does
  a style sheet that the page doesn't link itself, such as one that another
  sheet imports. Dot files and `dist/` are not watched.
- `bundle` writes `assets/` under hashed names, its style sheets and scripts
  minified (`assets --minify-css --minify-js`), then each page with its
  `src`, `href`, `srcset`, `imagesrcset`, `poster` and `url(...)` in a `style`
  to `assets/...` pointed at the hashed files, and an import map before its
  first script so a module's own imports find them too. `.`, `..` and `%XX`
  in such a name are followed, as a browser does. A page that names a missing
  asset stops the bundle before any page is written. The bundle expects the
  site at the root of its host, as the import map names `/assets/`.
- `completions bash|zsh|fish` prints a script that completes the
  commands, their options, folders and the shells' names. For bash, add
  `eval "$(app completions bash)"` to `~/.bashrc`. For zsh, add
  `eval "$(app completions zsh)"` to `~/.zshrc` after `compinit`. For fish,
  write it to `~/.config/fish/completions/app.fish`.

## A macOS app

`app new` writes pages and no program, so a package needs a program of yours, such as a
[server](../server/README.md) that serves them: bundle the pages into a folder beside `app.json`, name
it in `resources`, and let the program serve `../Resources` as seen from its own folder. The
`package` commands, for macOS and for Linux, take the program that you built.

`app package PROGRAM` makes a program you have built into an app that opens from
Finder. It reads `app.json` (or `--config FILE`), whose paths are from the folder
it is in:

```json
{
  "name": "Shop",
  "id": "com.example.shop",
  "version": "1.0",
  "icon": "icon.png",
  "resources": "files",
  "macos": "13.0",
  "copyright": "Copyright 2026 Example"
}
```

The first three are required. The icon is a square PNG of 128, 256, 512 or 1024
pixels; the files of `resources` go into `Contents/Resources`, which the program
finds beside its own folder (`../Resources`); `macos` is the oldest version it
runs on, 11.0 if not given. A key it does not know is an error.

Two more keys declare a permission, each with the reason that macOS shows when it asks
the user:

| Key | What it adds to the app |
|---|---|
| `camera` | `NSCameraUsageDescription`, and the camera entitlement in the signature |
| `microphone` | `NSMicrophoneUsageDescription`, and the audio input entitlement |

Without the key macOS does not ask: it ends a program that tries. A component asks and
looks at the answer with [`ui_desktop::native`](../ui-desktop/README.md). A `.deb` has
no such permissions, so there the two keys do nothing.

| Option | What |
|---|---|
| `--out OUT` | The folder to write into, `dist` if not given |
| `--dmg` | Also a compressed disk image, the app beside a link to Applications |
| `--sign IDENTITY` | Signs with this identity of your keychain, with the hardened runtime and a timestamp. Without it the app is signed for no one (ad hoc): it runs on your Mac, and others are warned |

The app is made beside its place and moved there once it is whole and its
signature checks, so a failure leaves the earlier app. Only an app with the same
`id` is ever replaced. A link among the resources is refused, and so is a link anywhere on the way to
them or to the icon. `icon` and `resources` are places inside the folder of `app.json`: a path that starts with a slash or
a drive, or has `..` in it, is an error (a cloned project's `app.json` is not to pull your files into an app).

A link on the way to the output folder, inside the app's folder or the one you are in (if that is `/`, any link
on the way), is refused too, here, in `--deb` and in `app bundle`: the files would go where it leads. If you
mean that folder, name it itself. `app bundle` also refuses a link in the place of `assets` in the output
folder, wherever that folder is. On Linux this look at the way needs `/proc`: without it nothing is written.

Two output folders are refused with nothing wrong. A new one with an accent in its name, on a Mac's older disks
(HFS+), which spell it in their own way: the error shows both spellings, and once the folder is there a second
run works. And one on a drive of Windows that does not say where a folder really is, as some RAM disks and
network drives: the error says so.

On Linux `app bundle` and `--deb` do not follow a link either that takes the place of a folder on that way while
they write. On any other system they find such a link too, but not one that is put there at the very moment when
a finished file gets its name, and an empty folder or a file that ends in `.partial` can stay where it leads.
An `.app` is made and moved by its path, so there such a link is followed.

It does not send the app to Apple to be notarised, which others' Macs ask for
before they open it without a warning, and it does not build the program or join two
into one for both kinds of Mac (`lipo` does). On Linux and Windows it writes the
app unsigned and refuses `--sign` and `--dmg`.

## A Linux package

`app package PROGRAM --deb` makes a package that Debian, Ubuntu and the systems made
from them install. It works on any system, runs no other tool and downloads
nothing. It reads the same `app.json`, with two more keys that a `.deb` needs and
one it may have:

```json
{
  "maintainer": "Example <shop@example.com>",
  "description": "Sells tea",
  "depends": "libc6 (>= 2.34), libssl3"
}
```

`depends` names the Debian packages your program needs; `app` does not look for them,
so without the key the package asks for none. The processor (amd64, arm64, riscv64,
i386 or armhf) is read from the program, which has to be built for Linux.

| Where | What |
|---|---|
| `/usr/lib/ID/bin/PROGRAM` | The program, with a link to it in `/usr/bin` |
| `/usr/lib/ID/Resources/` | The files of `resources`: `../Resources` from the program's own folder, as on macOS |
| `/usr/share/applications/` | Its entry in the desktop's menu |
| `/usr/share/icons/`, `/usr/share/pixmaps/` | Its icon, as it is |

A program started through the link finds its own folder with
`std::env::current_exe`, which gives the real path on Linux.

The package's name is the `id` in lowercase. No script runs when it is installed or
removed. The same input gives the same bytes: every file has the date 1 January 2000
and belongs to root. The package is not signed; a package archive signs its list of
packages, not each one.

Windows, Android and iOS packages are still to come.

- `doctor` looks for what an app written with `ui` needs to be compiled to
  WebAssembly: rustc, a linker, rustc's WebAssembly library and Python. It
  compiles two empty programs to be sure, in a temporary folder it deletes.
  A program that has not answered in 30 seconds is stopped and
  reported as hanging. Under each missing tool is the way to get it; it installs nothing itself.
  Chrome, which only the browser tests use, may be missing. The exit status
  is 1 when a needed tool is missing. An app of plain pages needs none of
  them. `doctor` itself has to be built with rustc: a program built with
  Rattle can't start others yet, and says so.

## Library API

The public modules declared in [`src/lib.rs`](src/lib.rs) are
[`args`](src/args.rs), [`complete`](src/complete.rs), [`deb`](src/deb.rs), [`doctor`](src/doctor.rs), [`package`](src/package.rs),
[`page`](src/page.rs), [`run`](src/run.rs),
[`template`](src/template.rs), and [`watch`](src/watch.rs). The CLI is one
caller; these modules can also be used directly. A small pure starting point
is `args::parse`/`Command` and `template::valid_name`:

```rust
use app::args::{self, Command};
use app::template;

fn main() {
    let command = args::parse(&["new", "shop"]).unwrap();
    assert!(matches!(command, Command::New { name } if name == "shop"));

    assert!(template::valid_name("shop"));
    assert!(!template::valid_name("Shop"));
}
```

See [`args::parse` and `Command`](src/args.rs) for command parsing and
[`template::valid_name`](src/template.rs) for name validation.
[`run::create`](src/run.rs) is the filesystem entry point for `new`.

Build and test: `stack/test.sh app`. Negative controls: `stack/controls.py app`.
In a real browser: `python3 -B stack/app/test.py` serves a new app to
headless Chrome, clicks its counter, then edits the page's text (the counter
keeps its clicks, nothing reloads), its style sheet (swapped in place) and
its shape (the page reloads).
On a Mac: `python3 -B stack/app/package.py` packages a program, asks `codesign`,
`plutil` and `sips` about the app, and runs it from its mounted disk image.
With `ar` and each `tar` of this machine: `python3 -B stack/app/deb.py` makes a `.deb`
and reads it back. On Debian and Ubuntu a test also has `dpkg-deb` unpack one and runs it.
