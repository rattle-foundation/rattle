# toml

A TOML 1.0 reader for configuration files: a `Document` of `Value`s, `parse` and typed getters by dotted path, with no I/O.

## A first TOML file

With `cargo rattle` installed, take the source of `toml`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/toml
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
#[unconfined]
fn main() -> Result<(), toml::Refused> {
    let doc = toml::parse("[server]\nhost = \"localhost\"\nport = 8080\n")?;
    println!("{:?}", doc.get_str("server.host"));
    println!("{:?}", doc.get_integer("server.port"));
    Ok(())
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
Some("localhost")
Some(8080)
```

## What it takes

| Rule | Why |
|---|---|
| Reads tables, arrays of tables, inline tables, arrays, all four string forms, integers in the four bases with underscores, floats with `inf` and `nan`, booleans, and offset and local date-times kept as their text after validation | What a configuration file needs |
| Refuses with a 1-based line and column: a key or table defined twice, extending an inline table or a static array, a dotted key crossing a `[table]`-form table or an array, a bad escape, a leading zero, an integer out of range, text after a value | What the specification forbids, so readers cannot disagree |
| A date must exist, hours below 24, minutes below 60 and seconds up to 60 (a leap second); as in RFC 3339, `T` and `Z` may be lower case and one space may stand for `T` | The date-time text is validated, then kept exactly as written, space delimiter included |
| Input beyond `MAX_SIZE` (1 MiB) bytes or `MAX_DEPTH` (128) levels of nesting — arrays, inline tables or table path segments — is refused | A hostile file cannot overflow the stack; the reader never panics |
| `Document::get` walks a dotted path such as `server.port`; `get_str`, `get_integer`, `get_float`, `get_bool` and `get_datetime` read it typed | Typed getters by dotted path. `get_strings` reads a list of strings; what is there but is not one is an error that names the key, not `None` |
| A key that contains a dot is written in double quotes in a path: `servers."a.example.com".port`. Inside the quotes `\"` is a quote and `\\` a backslash; a quoted segment that doesn't read gives `None` | As TOML writes such a key |

A CRLF inside a multi-line string is kept as it is. TOML lets a reader turn it into a line feed, and some do, Python's `tomllib` among them.

```sh
stack/test.sh toml
```
