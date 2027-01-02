# Layout of the packages

For tools that install a Rattle or AnTT release: what is in the download, where, and what will not change from preview 2 on. (In preview 1 the Linux
Rattle package was a `.tar.gz` with the same files.) The release page is
`https://github.com/rattle-foundation/rattle/releases/tag/v0.1.0-preview.N` (`N` is the number of the preview).

## The files of a release

| File | For | Format |
|---|---|---|
| `rattle-x86_64-linux.tar.xz` | Rattle, with the proof kit | tar in **one xz stream** (see below) |
| `rattle-x86_64-windows.zip` | Rattle, without proofs | zip |
| `antt-x86_64-linux.tar.gz` | AnTT alone | tar in gzip |
| `antt-x86_64-windows.zip` | AnTT alone | zip |
| `antt-aarch64-macos.tar.gz` | AnTT alone, for Macs with Apple silicon | tar in gzip |
| `SHA256SUMS` | every package above that the release holds | `sha256sum` format: 64 hex digits, a space, `*`, the file name |

The name of a file never changes, only the tag does. The sums on the release page (GitHub shows them) and `SHA256SUMS` agree.

The Windows-package workflow has an optional maintainer-triggered build-provenance attestation for its tested CI zip. If that option was used, verify the exact downloaded CI artifact with `gh attestation verify rattle-x86_64-windows.zip -R rattle-foundation/rattle --signer-workflow rattle-foundation/rattle/.github/workflows/windows-package.yml`. An attestation identifies a build; it is not an Authenticode signature, notarization, or evidence that an independently made release archive has the same bytes. Releases remain unsigned unless their maintainers explicitly state otherwise.

## Inside a package

Every archive has one folder at the top, named like the archive without its ending (`rattle-x86_64-linux`, ...). No other path comes first.
The archives keep which files are executable. There are no hard links, no absolute names and no `..`. The only symbolic links are in the Linux Rattle package:
`std/NAME.rts -> NAME.rto`, for each of the seven crates, a relative link to the file beside it (the Windows package has no `.rts` files).

**`rattle-x86_64-linux`**

| Path | What |
|---|---|
| `rattle` | the compiler (an x86-64 Linux executable) |
| `cargo-rattle` | the tool for projects: `new`, `build`, `run`, `prove`, ...; a Python 3.11 script |
| `antt`, `antt-core`, `lib/` | AnTT: the checker, its second kernel and the library that it checks, the same files as in `antt-x86_64-linux.tar.gz` of the release, with `NOTICE-antt.md`. Only in the Linux package |
| `std/` | the standard library as the compiler reads it: `NAME.rtb .rtc .rtg .rti .rto .rts` for each of `access alloc core global heap os std` |
| `prove/source/` | the sources that the proofs of the standard library read |
| `prove/prebuilt/` | the checked proofs of the standard library and the logic: `library/`, `checked_logic/`, `checked_linux_logic/` |
| `prove/KIT.json` | every file of `prove/` with its size and SHA-256; `cargo-rattle prove` checks them first and refuses a kit that differs |
| `prove/recipe.json`, `prove/*.hashes` | the steps that built the kit, and the hashes of the logic |
| `build.sh`, `hello.rt`, `examples/` | a first program and the way to build a single file |
| `licenses/`, `LICENSE`, `NOTICE` | the licenses of everything in the package |
| `README.md`, `BUILD-INFO.md`, `VERSION`, `SHA256SUMS` | see below |

**`rattle-x86_64-windows`** has the same `std/` (without `.rtg` and `.rts` files), `licenses/`, `LICENSE`, `NOTICE`, the four text files and `examples/`, but:
`rattle.exe` instead of `rattle`, `rattle_host.dll` beside it, `cargo-rattle.exe` (a launcher that starts `cargo-rattle` with the Python beside it or on the
path), `cargo-rattle` and `cargo-rattle.cmd`, `build.cmd`, and **no `prove/`**: `cargo-rattle prove` says so and exits with 1. With a proof kit that
[was made for its `rattle.exe`](windows.md#cargo-rattle-prove-on-windows) it proves the program for x86-64 Linux. A tool must not expect `prove/` there.

**`antt-x86_64-linux`, `antt-x86_64-windows`, `antt-aarch64-macos`:** `antt` or `antt.exe` (the checker), `antt-core` or `antt-core.exe` (the second, slow kernel), `lib/` (the
library, with its `antt-project.json`), `examples/`, `licenses/`, `LICENSE`, `NOTICE` and the four text files.

The macOS package is made on GitHub's runner, not on the machines of the other packages: its `BUILD-INFO.md` names the run. Its programs are built for macOS 11
and later and tested on macOS 15 only. They carry the signature that the linker writes, and Apple has not notarized them. After a download with a browser (not
with `curl`), `xattr -dr com.apple.quarantine antt-aarch64-macos` takes the mark away that stops the first start
(from the notes of Apple and others, not tried on a Mac yet). There is no Rattle package for macOS yet.

## Version and integrity

- `VERSION` is a text file of three lines: `version 0.1.0-preview.N`, `commit <40 hex>`, `repository https://github.com/rattle-foundation/rattle`.
  Its first line is the version of the package. `cargo-rattle --version` prints `cargo rattle 0.1.0-preview.N+<12 hex of the commit>` (`cargo-rattle` in place of `cargo rattle` where `PATH` has no Cargo),
  `antt --version` prints `antt 0.1.0-preview.N+<12 hex>` and then build data. `rattle --version` prints the version, the commit and the target.
- `SHA256SUMS` inside a package lists every file of the package but itself, in `sha256sum` format with paths below the package folder. `BUILD-INFO.md` says how the
  package was made.
- The Linux Rattle package asks for a CPU with AVX2, Bash for `build.sh`, and Python 3.11 or newer (as `python3`) for `cargo-rattle`.

## The `.tar.xz`

The Linux Rattle package is **one xz stream** (`xz -lv` says `Streams: 1`) of 13 independent blocks, with a CRC-64 check. A reader that stops at the end of the first
stream therefore takes all of it. Tested to list or unpack all 11,758 members: GNU tar 1.35 (`tar xJf`), bsdtar, 7-Zip (`7z t`), Python 3.12 `tarfile` and
`python3 -m tarfile -e`, `xz -t`, and Python's `lzma.LZMADecompressor` (a decoder for one stream: it reaches the end, with no bytes left over). Unpacking needs about
130 MB of memory (a 128 MiB window) and 20 to 70 seconds. Minimal container images often have no `xz` program, so `tar xJf` fails there;
`python3 -m tarfile -e rattle-x86_64-linux.tar.xz .` works wherever Python 3.11 is, which `cargo-rattle` needs anyway. A tool should read it with a library, not with `tar`.
Blocks are cut at file borders where a file is larger than 8 MB.

## What will not change

The file names above, the folder at the top, the paths `rattle`, `cargo-rattle`, `antt`, `antt-core`, `lib/`, `std/`, `prove/source`, `prove/prebuilt`, `prove/KIT.json`, `VERSION` and its three lines,
the `SHA256SUMS` format, and the rule that Windows has no `prove/`. New files may be added anywhere; a tool should ignore what it does not know. The
`std/` files may get a crate more. The archive format of a file may change only with a new file name.
