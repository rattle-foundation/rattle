# pe

Writes a PE32+ executable (a Windows `.exe`) for x86-64: the counterpart of the ELF writer in `../link`, for step 3 of `rfcs/0000-windows-target.md`. The linker for Windows (`../windows`, in the program `link_windows`) uses only the crate `mapped_image`, which is proved, and `pe_hash` below it. The rest is `pe::write`, which lays out a file of its own and which only the example, the samples and the tests call.

| Part | What it does |
|---|---|
| `src/lib.rt` | `Layout::new` gives each section's address from its size, `write` gives the file |
| `src/headers.rt` | signature, COFF and optional headers, section table |
| `mapped_image/` | a crate of its own, which is proved: what the linker uses, and what `pe::write` shares with it |
| `mapped_image/src/mapped.rt` | the headers and import tables of an image whose sections lie at the same offsets in the file as in memory, on pages: the form in which the linker writes its one layout as a PE |
| `mapped_image/src/parts.rt` | the DOS stub, and the bytes of the debug directory |
| `mapped_image/src/build_id.rt` | the build id: `seal` finds the hash's place in the finished file and has it filled in |
| `mapped_image/src/format.rt` | the format's constants, and numbers as bytes |
| `pe_hash/` | a crate of its own, which is proved: SHA-256, and `put_own_hash`, which puts a file's hash into the file |
| `src/imports.rt` | the `.idata` section: DLL names, function names, and the import address table (IAT) that code calls through |
| `src/relocations.rt` | the `.reloc` section: one block of `IMAGE_REL_BASED_DIR64` entries for each page that holds an address |
| `src/tests.rt` | `#[test]`s that read the output back at the offsets of the specification |
| `specs/` | every byte that the writer makes, as functions in AnTT: see below |
| `check/` | `check.sh`, `planted.sh` and the reader |
| `hello/` | `write_hello PATH` writes a `hello.exe` that prints a line and exits with 7 |
| `sample/` | `write_sample FOLDER` writes fixed samples, two DLLs and the `mapped` layout among them, which `check.sh` compares with `specs/` |

Every header field names the section of Microsoft's "PE Format" specification that it follows. The output is the same on every run: time stamp 0, checksum 0, no Rich header.

## The specification

| File in `specs/` | Defines |
|---|---|
| `Lib.antt` | the headers of `pe::write`, the base relocation table |
| `Image.antt` | the whole file of `pe::write` |

| File in `mapped_image/specs/` | Defines |
|---|---|
| `Lib.antt` | numbers as bytes, the DOS stub, the debug directory |
| `Imports.antt` | the `.idata` section of `imports::write`, its size, where the address tables are, and each entry's offset |
| `Mapped.antt` | `mapped::tables` and `mapped::write_headers`, and the places in the tables (`slot`, `slots_bytes`, the relocation table, the debug directory) |
| `Seal.antt` | what `seal` changes in a finished file, and where it finds it |
| `Views.antt` | the code's `Dll` and `Section` as those of the definitions |

The inputs are lists of bytes and numbers. The build id is a parameter (in the `mapped` tables, which are written before `seal`, it is zero): what it has to be is in `pe_hash/specs`, and where it goes in `Seal.antt`.

The definitions hold for what the writer is meant for: each number fits its field, and a `mapped` image has at most 92 sections, whose headers fit in the page. The functions of `mapped_image` require that. In `pe/specs` it is only said here.

## The build id

Every image has a debug directory (data directory 6) with one entry of type 16, `IMAGE_DEBUG_TYPE_REPRO`. It is where Microsoft's linker puts the hash of the file under `/Brepro`, and where antt looks for the build id of the program it runs in (`repro_hash_of` in `antt/crates/antt-elab/src/artifact.rs`). Without it, each process of a Rattle-built antt names itself differently and they cannot read each other's files. The ELF writer does the same with its GNU build id.

- The directory, its 28-byte entry and the 36 bytes of data (a length word, 32, and the hash) are in a section, since Microsoft's `dumpbin` fails with an internal error on a directory that is in none. `write` puts them at the end of `.rdata` (so `.rdata` is always there), and `mapped::tables` after its relocation table, in the last section.
- The entry's `Characteristics`, `TimeDateStamp` and version fields are 0, as in the COFF header: the file has no date.
- The hash is the SHA-256 of the file, with the hash's own 32 bytes read as zeros. The same input gives the same bytes. antt's cache trusts it, so every byte has to count (the DLL that holds antt has an id of its own, which antt adds). `FoldHasher` is faster, but where eight bytes at a certain place are its own multiplier, it forgets all that it has read before, and that number is in every program that uses it. The ELF writer hashes with it in pieces of 32 KiB, so there it can forget no more than the piece that it is in.
- `write` seals the file itself. For an image that `mapped` lays out, the caller joins the pieces and calls `seal(&mut file)`: the hash covers the headers, the sections and the tables, so it needs the whole file. `seal` also fills in the entry's `PointerToRawData`, which only the section table can say.

## What is checked, and what is not

Checked by running, with no Bazel: `check/check.sh COMPILER [OUT]` takes any `rattle` binary and builds everything with its `--unproved` steps. It prints one line for each step and exits with 0 only if all pass. With `ANTT` set to an `antt` binary it also runs the last step.

- The crate's `#[test]`s (`src/tests.rt`), each in a process of its own, as `rattle_test` runs them. They read the output back at the offsets of the specification.
- `check/check_image.py`, a second reader of `hello.exe`, written from the specification with Python's own modules only. It reads the debug directory and recomputes the build id with Python's `hashlib`. `objdump -p -h -d` and Windows' `dumpbin /headers /imports /relocations` read the same file.
- `specs/` and `mapped_image/specs/` are accepted by `antt` (without `Seal.antt` and `Views.antt`, which only a build can check), and what they define equals, byte for byte: the headers, import section, relocation table and debug directory of `hello.exe`; all of `sample.exe`; and all of the `mapped` headers and tables of `sample/`, with the slots and places that the code reports. The build ids are read as zeros. These are samples, not every input.
- `check/planted.sh COMPILER` plants bugs (`SizeOfImage`, an import name, a missing relocation block, and for the build id: the entry's type, the length word, the bytes that are hashed, a step of the hash, the directory's size, the data's address, and a file that is never sealed), each in a copy of the crate, and requires that `check.sh` fails with the named tests and the named rule of the reader. Three more bugs (the import section, the `mapped` tables and the `mapped` headers) have to make the comparison with `specs/` fail; they need `ANTT`. `planted.sh COMPILER NAME...` plants only the named ones.
- `hello.exe` runs on Windows x86-64 at a random base address, prints its line and exits with 7: `cmd /v:on /c "hello.exe & echo exit=!errorlevel!"`.

Proved, in the crate `mapped_image`, by `bazel test //compiler/backend/pe/mapped_image:mapped_image_test`, with no axiom:

- `tables(imports, rva)` gives the bytes `Mapped.tables`, and the relocation table's place in them. It requires that the tables end below 4 GiB. `slot`, `slots_bytes`, `relocations_offset` and `debug_directory` give the places that the definitions of these names give.
- `write_headers` gives the bytes `Mapped.headers`, which are one page. It requires at most 92 sections, and that each number fits in the 32 bits of its field.
- `write_dos_stub` and `write_debug_directory` append the bytes of the definitions, and `put_u16s`, `put_u32s` and `put_u64s` those of the numbers.
- All of these end, and none panics or overflows.
- `seal` changes 4 bytes and 32: `PointerToRawData` of the debug directory's entry becomes the place of the entry's data, which the section table gives, and the 32 bytes after the data's length word the SHA-256 of the file with these as zeros. This holds if `seal` returns. It panics if the file is not such an image, and no theorem says that it doesn't for a file that `write_headers` and `tables` began.

`../windows` isn't proved, so it checks as it runs what these functions require (`write_pe` and `require_headers` in `image.rt`), and nothing proves that it joins the parts in the right order or that its numbers are the layout's.

Proved, in the crate `pe_hash`, by `bazel test //compiler/backend/pe/pe_hash:pe_hash_test`, with no axiom:

- `hash` gives the SHA-256 of its argument, as `pe_hash/specs/Lib.antt` transcribes it from FIPS 180-4. For 2^61 bytes or more, where the standard has no hash, the length counts modulo 2^64.
- `put_own_hash(file, at)` changes only the 32 bytes from `at`, and what it puts there is the SHA-256 of the file with these bytes as zeros.
- Both end, and neither panics nor overflows. A caller has to show that `at + 32` is within the file, which `seal` asserts.
- `pe_hash/proofs/Vectors.antt` runs the transcription itself on three of the messages whose hashes are known ("abc", the empty one, and one of 56 bytes).

This proof is about the hashing, and would not have caught the fault that made SHA-256 necessary. The build id was four `FoldHasher`s, whose code did what it was meant to, but which forget all that came before certain eight bytes. A proof that code computes a given hash doesn't say that the hash is a good one. The test `build_id_changes_with_a_byte_before_the_multiplier_of_fold_hasher` catches that fault. That nobody finds two files with one SHA-256 is an assumption, not a theorem.

`stack/crypto` has a proved SHA-256 too, against a specification of its own. The compiler can't use it: that crate is only for Linux, and it is in a package that depends on Rattle, which would then depend on itself.

A build of the compiler checks none of this, and a test of `pe` doesn't either: only those two tests do. They are about the source: the compiler that translates it for Windows isn't covered.

Not proved: no function of `pe` itself has a contract, and the crate does not say `#![total]`. `//compiler/backend/pe:pe_test` is there for when they do, and fails until then. Only the example, the samples and the tests use them. The ELF writer's contracts name the model's ELF parser (`WhenLoaded`); Windows has no loader model, so nothing here says what a loader makes of the file. What a proof of the rest would have to cover, in order: `Layout` (addresses are aligned, sections do not overlap, sizes fit in 32 bits); `headers::write` equals `Lib.antt`'s `headers`; `relocations::write` equals `relocation_table`; `imports::write` equals `Imports.idata`; and `write` equals `Image.image` with the hash that `seal` puts in. The definitions say which bytes there are, not that they are a good image: that each directory entry points at what it names would be a lemma about them.
