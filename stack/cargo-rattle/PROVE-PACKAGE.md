# Proving with this package

This package can prove a Rattle crate, on Linux x86-64, with no checkout of the repository and no Bazel. It needs
Python 3.11 or newer (for `cargo-rattle`) and nothing else.

On Windows the proof kit is not in the package. It is the separate download `rattle-x86_64-windows-prove.zip` of the
same release (604 MB, 3.3 GB unpacked): unpack it in the compiler's folder, so that `prove\KIT.json` is there,
or give the installer `-Prove`. What it proves there is the program for x86-64 Linux, not the `.exe`.

    tar xf rattle-x86_64-linux.tar.xz
    cd rattle-x86_64-linux
    sha256sum --check --quiet SHA256SUMS
    cd /path/to/your/crate          # Rattle.json, src/lib.rt, specs/, proofs/
    /path/to/rattle-x86_64-linux/cargo-rattle prove

A crate is a folder with `src/lib.rt` (or `src/main.rt` for a program), `specs/` and `proofs/`, as in the repository's
`skills/rattle/SKILL.md`, and a `Rattle.json`:

    {"name": "sift", "version": "0.1.0", "crates": {"sift": {"path": ".", "deps": ["std"]}}}

`prove` copies your crate's files before the first step and reads only the copies, so saving a file while it runs changes
nothing. Where there are two processors and 7 GB of memory free, the theorem of a crate's tests is proved beside
the step after it. It says `Proved` only after every step has run and passed. A wrong body, a loop invariant that is
too weak and a hole each give the compiler's message, no `Proved`, and exit status 101.

## What a yes rests on

- This compiler (`rattle`), which links AnTT. Neither is itself verified.
- The logic (the AnTT libraries in `prove/source`: 41, and one more for a program on Linux) and the standard
  library's contracts and proofs. The compiler knows the hashes of the first 37 libraries, which say what MIR, a
  contract and a verdict mean. It does not have the hashes of the others built in. `prove/logic.hashes` and
  `prove/linux_logic.hashes` list them. `prove/prebuilt` holds the results that Bazel's steps made when this package was made, and
  `prove/KIT.json` lists each file of `prove/` with its size and sha256. `prove` checks them all before it starts: the first
  time it reads and hashes every file, and it then keeps a seal in your own folder (`kit-seal`, beside the records of
  `status`) of what the file system says of each file (size, modification time, change time, inode). The next runs
  take the hashes as still holding only if that list is the same, and look at the list again when the proof ends. A
  kit that was written a moment ago is not sealed. `--no-cache`, `--recheck`, `--keep-proved` and `--check-kit` always read and hash
  everything, and `CARGO_RATTLE_KIT_SEAL=0` turns the seal off. The seal sees what the file system reports, so a program that already has a kit file mapped for writing can change it without a new time, and a file system with stale attributes (NFS, FUSE) can show a changed file as it was; where that matters, use `--check-kit` or turn the seal off. A missing, changed or extra file is an error. That shows the files are whole, and not who made them: the archive's
  `SHA256SUMS` is only as good as where you got it.
- A yes says that the contracts hold for the code; it does not say that the contracts are the ones you want. Read `specs/`.
- To trust none of the prebuilt results: `cargo-rattle prove --recheck` checks the logic and the standard library
  again from the texts in `prove/source` (the same steps, from `prove/recipe.json`) and then your crate. It takes
  minutes and about 10 GB of disk in `target/`. One of its steps needs much memory (up to 12.8 GB committed on
  Windows): with less than 13 GB free there, or 10 GB on Linux, `--recheck` says so before its first step and goes
  on, and the computer may become slow or a step may end for lack of memory. It starts nothing only where the page
  file has a fixed size (or memory and swap, or the container's limit) that can't give that much.

## What `prove` keeps between runs

`prove` starts every run by deleting `target/prove`, but it keeps what AnTT (the checker inside `rattle`) wrote
into its cache folders for the `theorem`, `contracts`, `typing` and `verdict` steps, and puts it back at the next
run. AnTT keys each module by the hash of what the module holds and what it reads, so after a one-line edit only
the modules that the edit reaches are checked again; the line `Reused what antt kept of N steps` says that it
happened. A verdict is the same bytes as from nothing: the tests compare them.

AnTT believes whatever is in its cache folder, so `prove` keeps the folders where a clone of a project cannot bring
them, in your own folder (`$CARGO_RATTLE_HOME/proof-cache`, else `~/.cache/cargo-rattle/proof-cache`, owned by you
and closed to others), and uses one only if every file in it is the one that was sealed (SHA-256 of each), and the
seal is for this very compiler, this proof kit, this step and its arguments. Anything else, a changed byte, a missing
or added file, a link, another compiler, and the step runs from nothing. A proof that fails keeps its cache too, so
the next run after a fix is fast. `cargo rattle prove --no-cache` (or `CARGO_RATTLE_PROVE_CACHE=0`) uses and keeps
none, `--recheck` uses none, and `cargo rattle clean` removes it. A cache can be as large as the proofs of the
crate: about 130 KB for each function.

The folder is trusted, as AnTT's own cache is: do not use one that comes from somebody else or from a CI cache that
is shared, and make a verdict that others rely on with `cargo rattle prove --no-cache`. When a run took results
from an earlier one, its last lines and `cargo rattle status` say how many steps did. The entries live in
`proof-cache` beside the records of `status`; delete that folder by hand to forget all of them.

## Taking whole libraries from an earlier run

The cache saves the checking inside a step, and every step still starts. Where the same libraries are proved again
and again below other programs, `prove` can leave their steps out:

```sh
cargo rattle prove --keep-proved DIR   # once all is proved, keep the result of each library that this run proved
cargo rattle prove --proved DIR        # take from DIR what fits exactly, and prove the rest
```

Each library has a folder in `DIR`, named by the SHA-256 of all that its steps read: the compiler, the proof kit,
`cargo-rattle` itself, the crate's name, features and `--step-limit`, whether its `#[test]` functions are proved too,
the texts that the steps get, and the interfaces and contracts of the crates below. So folders of several runs can be
put together in one, and a library with another text, or over a crate with another contract, is proved as usual. A
library that was itself taken with `--proved` is not copied into the folder of `--keep-proved`. An
entry that is there is never written over, unless the same run was to take it (`--proved` with the same folder) and
found it damaged. A run with `--keep-proved` takes nothing from the proof cache above and reads the whole proof kit,
so what it keeps rests on neither the cache nor the kit's seal. A library that was proved with its `#[test]` functions is also taken where they are left out, and not the
other way round. One whose foreign functions the compiler does not list whole is not kept, and a note says so. A run that is refused keeps nothing, and a program is never kept: its own
steps and its verdict over the whole always run. The bodies of a library are kept only by a run that made a program
above it; where they are missing, only that step runs.

**`--proved` trusts whoever can write to DIR.** The SHA-256 of each file is checked as it is taken, which finds a
damaged file (the crate is then proved, and a note says so), and not a forged one. So take only from a folder that
your own runs filled, and never let a run write to it whose packages you do not trust with the others'. The last lines
of a run, proved or refused, and the JSON line `prove-finished` name each crate that was taken. After a proof,
`record.json` (`taken`) and `cargo rattle status` name them too. The compiler's warnings about such a crate are not printed again. `--proved` does not go with `--no-cache`, and
neither flag goes with `--recheck`.

Two runs of `prove` can't work in one target folder at the same time: the second one stops at once. A run locks
`target/prove.lock`, and an empty file in `proof-locks`, beside `proof-cache`, that is still there if you delete
`target` meanwhile. If its own lock file disappears, a run ends with status 4 and proves nothing: run it again.

`std/`, `build.sh` and `hello.rt` are as in the plain compiler package: `build.sh` builds a program with no proofs.
