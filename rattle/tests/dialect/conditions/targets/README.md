# What a target's values are

`targets.sh` compares `cfg` and `std::env::consts` with Rust's, for each target that `rattle --print target-list` names. It also builds `std` without a target's file of constants, which has to be refused.

`rustc/NAME.txt` is the output of `rustc --print cfg --target TRIPLE`, unedited, from rustc 1.99.0-nightly (d453bdd8f 2026-08-14), the nightly-2026-08-15 that `antt/rust-toolchain.toml` pins:

| Target | TRIPLE |
|---|---|
| `x86_64-linux` | `x86_64-unknown-linux-gnu` |
| `x86_64-windows` | `x86_64-pc-windows-msvc` |
| `arm64-macos` | `aarch64-apple-darwin` |
| `aarch64-linux` | `aarch64-unknown-linux-gnu` |

`consts.txt` has a line for each target: its name, `ARCH`, `OS`, `FAMILY`, `DLL_PREFIX`, `DLL_SUFFIX`, `DLL_EXTENSION`, `EXE_SUFFIX` and `EXE_EXTENSION`. `ARCH` is that output's `target_arch`. The rest is what `library/std/src/sys/env_consts.rs` of rustc 1.100.0-nightly (8925ea358 2026-08-20) has for the triple, as `rustc -Zunpretty=expanded --target TRIPLE` leaves it.

`aarch64-linux` still has the values of `x86_64-linux`, whose numbers `std` takes and gives there: 0x8000 is `O_NOFOLLOW` on ARM64 Linux and another flag on x86-64, so a program that picks it by the processor's name would follow a link. Its own values are here already.

`edge_cases.rs` has the numbers that `std` takes and gives, as rustc's `std` does on the same system: Linux's on x86-64 Linux, Windows and ARM64 Linux, and macOS's on `arm64-macos`. `nofollow.rs` picks `O_NOFOLLOW` by the target's name, and `std` has to refuse the link. `device.rs` compares `dev` and `rdev` with the two numbers of `st_dev` and `st_rdev`.

The differences from rustc that are meant are in `targets.sh`, each with its reason. A new target fails the test until it has both.
