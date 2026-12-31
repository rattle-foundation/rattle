# args

The arguments of a command line: flags, options with values, positional arguments and subcommands, typed values, `--help`, `--version`, and errors that say what to write. Standard library only; the parser is pure, and one function (`run`) reads the process's arguments, prints and exits. The name is Rust's word (`std::env::args`, [NAMING.yaml](../../docs/project/NAMING.yaml)).

## A first command line

With `cargo rattle` installed, take the source of `args`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/args
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use args::{Arg, Command, Matches, Stop};

#[unconfined]
fn main() {
    let command = Command::new("copy")
        .about("Copies files into a folder.")
        .version("0.1.0")
        .arg(Arg::flag("verbose").short('v').repeated().help("say more, twice for more still"))
        .arg(Arg::option("jobs", "N").short('j').default("4").help("files at once"))
        .arg(Arg::option("exclude", "NAME").short('x').repeated().os().help("leave this name out"))
        .arg(Arg::option("existing", "WHAT").default("keep").one_of(&["keep", "replace"]).help("a file that is there"))
        .arg(Arg::option("to", "DIR").short('t').required().os().help("the folder to copy into"))
        .arg(Arg::positional("FILE").required().repeated().os());

    let matches = command.parse_env(); // --help, --version and mistakes in the line end the process here
    if let Err(stop) = copy(&matches) {
        stop.exit();
    }
}

#[unconfined]
fn copy(matches: &Matches) -> Result<(), Stop> {
    let jobs: usize = matches.need("jobs")?;
    if jobs == 0 {
        return Err(matches.invalid("jobs", "0", "write 1 or more"));
    }
    let folder = std::path::Path::new(matches.os_value("to").ok_or_else(|| matches.missing("to"))?);
    let replace = matches.value("existing") == Some("replace");
    let left_out = matches.os_values("exclude");
    for file in matches.os_values("FILE").into_iter().filter(|file| !left_out.contains(file)) {
        if matches.count("verbose") > 0 {
            println!("{file:?} into {folder:?}, {jobs} at once, replace: {replace}");
        }
    }
    Ok(())
}
```

```sh
cargo rattle run -- -v --to=backup -x b.txt a.txt b.txt -- "-notes.txt"
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
"a.txt" into "backup", 4 at once, replace: false
"-notes.txt" into "backup", 4 at once, replace: false
```

As a program of its own, named `copy`, it also says what is wrong with a line:

```console
$ copy -v --to=backup -x b.txt a.txt b.txt -- -notes.txt
"a.txt" into "backup", 4 at once, replace: false
"-notes.txt" into "backup", 4 at once, replace: false
$ copy --existing=replce -t backup a.txt
copy: invalid value "replce" for --existing <WHAT>: did you mean `replace`?
usage: copy [options] --to <DIR> <FILE>...
see `copy --help`
```

`command.parse(words)` does the same without the process: it returns `Matches`, or a `Stop` that holds the text of the help, the version or the error.

| To say | Write | To read it |
|---|---|---|
| A default | `.default("4")`, shown in `--help` | `value`, `need` |
| It must be on the line | `.required()` | the same |
| It may be given often | `.repeated()` | `values`, `get_all`, `os_values` |
| A flag that is counted | `Arg::flag(..).repeated()` | `count` |
| Only these values | `.one_of(&["keep", "replace"])`, listed in `--help` | `value` |
| Any bytes, such as a path | `.os()` | `os_value`, `os_values` |

## What a line may look like

| Written | Read as |
|---|---|
| `--jobs 8`, `--jobs=8`, `-j 8`, `-j8`, `-j=8` | The option `jobs` with the value `8` |
| `-fv`, `-fj8` | The flags `-f -v`; a flag, then an option that takes the rest of the word |
| `--` | No word after it is an option |
| `run -- prog -- -x` | Only the first `--` is ours: `prog`, the second `--` and `-x` are arguments, unchanged, also where they are not UTF-8 (`os()`) |
| `-` | An argument, the usual name for standard input |
| `--jobs -5` | The value `-5` |
| `--jobs --force`, `--jobs --` | An error: the value was forgotten. Write `--jobs=--force` to mean it |
| `-5` where no such option is declared | An error: write `-- -5` |
| `-1` where `-1` is a declared option | The flag, also right after an option that takes a value: for the number write `--jobs=-1` |
| `copy add x` | The subcommand `add` with the argument `x` |

- A long name must be written in full. A slip is answered with the name it is near (`unknown option --forse: did you mean --force?`). The same holds for an allowed value.
- The options of a command stand before the name of its subcommand, as with `git -C dir status`. One written after it is an error that says so. A command that also takes arguments by their place reads a subcommand's name only as the first word, so nothing of it goes before the name; its option written after is an unknown one.
- A command does not ask for a subcommand by itself: where it needs one, the program looks at `command()` and answers with `matches.error(..)`.
- An option or a flag given twice is an error, unless it is declared `repeated`.
- An error is printed to standard error and the exit status is 2; what it repeats of the line has its control characters escaped. Help and the version go to standard output with status 0.
- Help is not wrapped to the terminal's width; a `\n` in a text continues it in its column. A name longer than 30 characters has its text on the next line. An argument that may be left out stands in brackets, as in `dump <DB> [WAL]`.
- `--help` and `-h` are added to every command, `--version` and `-V` where a version is declared. A command that declares these names or letters keeps its own.
- A command with positional arguments reads a subcommand's name only as the first word, so that options before it are never dropped. A command without them takes its options before the name too. Where a subcommand is named, what the command above it requires is not asked for.
- A repeated positional takes all the arguments that the required ones after it leave, as `SOURCE... TARGET`.

## Words that are not UTF-8

A file name need not be UTF-8. An argument declared with `os()` keeps its value as an `OsString` (`os_value`, `os_values`), also where it is attached, as in `--log=FILE`. Any other value that is not UTF-8 is an error with a message, never a panic. Attached values are cut without `unsafe` on Unix and Windows; on another system an attached value that is not UTF-8 is refused.

## Not here

Environment variables, configuration files, shell completion, options that exclude or require each other, options of a command that may also follow its subcommand, a value that may be left out (`--color` alone), abbreviations of long names, colors, derive macros.

## What is proved

**With Bazel only.** `cargo rattle prove` of a program that uses `args` does not check any contract below: the program builds `src/scan.rs`, which has none, and the specs here are about the crate `scan`, which only Bazel builds. It proves of this package's code only that it has no undefined behavior, and says so beside `Proved`. In this folder itself `cargo rattle prove` refuses, since it checks all of your own package or says no: the specs here are about `scan`, which `Rattle.json` does not list.

The pure core, `scan` (which part each word of a line plays, for one command), is proved on x86-64 Linux: `cd stack/args && bazel build //:scan`, or prove `src/scan.rt` in a package of its own with `cargo rattle prove`. It never panics, it ends, and for every line, table of options and list of subcommand names:

| Claim ([specs](specs/Lib.antt)) | What it says |
|---|---|
| `accounted` | The pieces, read in order from the first word, go through every word up to `next`, and through every letter of a cluster such as `-abc`, one after the other. None is left out or read twice, and each piece says what is there: `--long` or the letter of a rule that has that name, a rule with or without a value as the piece claims, the value right after `--name=`, or after the letter and the `=` that may follow it (never with that `=` in it, and never an empty one from a letter that ends its word: its value is the next word), an option's value in the next word after its name, and an argument that starts with `-` only after `--`. So an argument is neither lost nor made up |
| `whole` | With no fault, `next` is the end of the line, or the last piece is the name of a subcommand |
| `refused` | A fault is at the word where the reading stopped, and that word starts with `-`: a plain word is never refused |

The parts that `scan` is made of have claims of their own: the name of a long option ends at its first `=`; a long name, a letter or a subcommand's name that a rule or the list has is found; and a word after an option that takes a value is taken as that value if it does not start with `-`, and not if it is `--` or names a declared option (`--name` alone, or a cluster that starts with the option's letter). These are claims on `command` and on private functions, not on `scan`: that `scan` asks them where it should is not claimed.

**Not proved.** The claims of `scan` do not say when a fault is reported (a core that refused a good option would meet them), which fault it is or which letter of a cluster it names, that a value in the next word was asked about, or where a subcommand's name is read. All of `parse`, `matches`, `help`, `spec` and `run` is tested only: defaults, required and repeated arguments, types, messages and how `OsString`s are cut. Whether a value is one of the allowed ones is asked of the core's `command`, whose contract says that it finds a name exactly if one is the word. The proof is about `src/scan.rt`; rustc builds `src/scan.rs`, and a test keeps their code equal.

## Checked how

`tests.rs` also runs every line of up to four words from 21 forms (about 400,000 reads) through `scan`.

```sh
stack/test.sh args load
python3 -B stack/controls.py args
```
