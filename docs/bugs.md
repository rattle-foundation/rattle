# Report a bug

| What you found | Where it goes |
|---|---|
| A false proof passes, or a security problem | Privately: see [SECURITY](../SECURITY.md) |
| Anything else that goes wrong | [A bug report](https://github.com/rattle-foundation/rattle/issues/new?template=bug.yml) |
| You aren't sure that it is a bug | [Discord](https://discord.gg/AAUDYuWYb2), or a report all the same |

Look first whether it is known: the [open issues](https://github.com/rattle-foundation/rattle/issues), and for the compiler the [known bugs in the front end](../rattle/docs/THREAT_MODEL_DETAILS.md#known-bugs-in-the-front-end).

A report needs three things: the program or the input, the command that you ran with its output, and the version (`rattle --version`, or the commit). Say what you expected. If `rustc` does something else with the same program, that says it best.

## Make the program small

A fault in ten lines gets found much sooner than one in two hundred. If a program makes the compiler misbehave, `reduce CHECK FILE.rt` makes it small for you. It deletes parts of the program, and puts simpler ones in the place of others, for as long as the script `CHECK` still sees the fault.

**1. Build it.** This takes a few seconds with the [release for Linux x86-64](../README.md). In a checkout, from `rattle/`, with `RELEASE` as the folder that you unpacked:

```sh
(
  export PATH=$RELEASE:$PATH
  . bootstrap/steps.sh
  mkdir -p build/reduce
  compile "$RELEASE/rattle" build/reduce compiler/syntax/reduce
  link "$RELEASE/rattle" build/reduce reduce
)
```

With Bazel it is `bazel build //compiler/syntax/reduce`, and the program is then `bazel-bin/compiler/syntax/reduce/reduce`.

**2. Write `CHECK`.** It is given the path of a `.rt` file, and exits with 0 if that file shows the fault. This one is for a program that prints something else than it does with `rustc`:

```sh
#!/usr/bin/env bash
folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
name=$(basename "$1" .rt)
# rustc doesn't know this line. It stays as an empty one, so that `line!()` gives the same.
sed 's/^#!\[dialect(Rust)\]//' "$1" > "$folder/$name.rs"
timeout 20 "$RELEASE/build.sh" "$1" "$folder/ours" || exit 1
timeout 20 rustc --edition 2024 "$folder/$name.rs" -o "$folder/theirs" || exit 1
timeout -k 1 1 "$folder/ours" > "$folder/ours.txt" || exit 1
timeout -k 1 1 "$folder/theirs" > "$folder/theirs.txt" || exit 1
cmp -s "$folder/ours.txt" "$folder/theirs.txt"
# 1 says that they differ, and more that `cmp` failed.
[ $? = 1 ]
```

- Let it fail on a program that doesn't build. Most of the shorter programs don't.
- Give every step a limit with `timeout`. Without one, a shorter program that never ends stops everything.
- For a crash or a hang of the compiler, look at how `build.sh` ends: with 124 if `timeout` stopped it, and with 128 or more if a signal did.
- For an error that shouldn't be there, look for its text in what the compiler prints, and let `rustc` accept the program.

**3. Run it.** Export `RELEASE`, so that the script has it too:

```sh
export RELEASE
chmod +x check.sh
build/reduce/reduce ./check.sh program.rt
```

Once `CHECK` has seen the fault in `program.rt`, the result so far is in `program.reduced.rt`, so you can stop it early. It took three programs of 133 to 182 lines, each with another known fault, to 24, 25 and 26 lines, in under half a minute each. A program whose parts all hang together stays longer: one of 150 lines ended at 49.

Read the result before you send it. It may show another fault than the one you began with, if `CHECK` lets that pass too.
