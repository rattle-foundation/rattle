# json

JSON for the Rattle back end: a `Value`, `decode` and `encode`, with no I/O. Tracking: [#35](https://github.com/rattle-foundation/rattle/issues/35).

## A first JSON program

With `cargo rattle` installed, take the source of `json`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/json
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
#[unconfined]
fn main() -> Result<(), json::Refused> {
    let value = json::decode(r#"{"name": "rattle", "stars": 5}"#)?;
    if let Some(name) = value.get("name").and_then(|v| v.as_str()) {
        println!("name: {name}");
    }
    println!("{}", json::encode(&value));
    Ok(())
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
name: rattle
{"name":"rattle","stars":5}
```

A `Value` is `Null`, `Bool(bool)`, `Number(f64)`, `String(String)`, `Array(Vec<Value>)` or `Object(Vec<(String, Value)>)`. Its methods for reading are `get(key)`, `as_str()` and `as_f64()`. Take the other kinds apart with `match`.

## What it takes and gives

| Rule | Why |
|---|---|
| Accepts exactly RFC 8259: no trailing commas, leading zeros, lone surrogates or text after the value | What we accept, every other JSON reader accepts too |
| Nesting deeper than 128 is refused | A hostile body cannot overflow the stack |
| Repeated keys are looked for in an ordered set, never in a hashed one | No choice of keys makes an object take the square of its size |
| A key written twice is refused | Readers that keep the first and readers that keep the last can't be made to disagree |
| Object keys keep their written order | `encode(decode(t))` does not reorder them. It can change more than whitespace: a number is read as an `f64` (`1e2` is written as `100`, `9007199254740993` as `9007199254740992`), and a string's escapes may change (`\/` is written as `/`) |
| A number that is not finite is written as `null` | JSON has no `Infinity` or `NaN`; this matches `JSON.stringify` |

`json::valid(text)` says whether a text is JSON without building the value. A repeated key or a number too large for an `f64` is JSON, and `decode` refuses it all the same.

`json::quote(text, &mut out)` writes one string. A program that puts its JSON together from strings alone, as `ui-web` does its frames, then carries no number formatting.

## Your own types

`json::record!` declares a struct or an enum and its JSON form in one place, so the two cannot drift apart. `to_string` and `from_str` then write and read it.

**Put such types in a `.rs` file.** A program from `cargo rattle new` starts with `src/main.rt`, where `record!` stops the build with `needs an impl of Drop`. Rename it to `src/main.rs` and take out each `#[unconfined]`, which a `.rs` file can't have. Such a file is read as Rust is, so there `lock()` gives a `Result`, as in Rust. In a `.rt` file each of these types would need an `impl Drop`, and `cargo rattle prove` refuses the code that the macros write there; under a `.rt` root it also refuses the types' functions, which may do any IO.

`http` has no response for JSON: [the guide](../GUIDE.md) writes a short function, `with_type`, that sets the body and `Content-Type: application/json`.

```rust
json::record! {
    #[derive(Debug, PartialEq)]
    pub struct Pin { pub label: String, pub at: (f64, f64), pub tags: Vec<String>, note: Option<String>, pub kind as "type": Kind }
}
json::record! {
    #[derive(Debug, PartialEq)]
    pub enum Kind { Park as "park", Cafe { seats: u32 } }
}

let text = json::to_string(&pin); // {"label":"Elm","at":[1.5,-2],"tags":[],"note":null,"type":{"Cafe":{"seats":8}}}
let back: Pin = json::from_str(&text)?;
```

| Rule | Why |
|---|---|
| `field as "name"` and `Variant as "name"` give the JSON name; two that are the same do not compile | An API's names need not be Rust's, and one name never means two things |
| A key the type does not have is refused | A typo in a field name fails loudly instead of being dropped; `serde` ignores such a key unless told otherwise |
| A missing key is refused unless the field is an `Option<T>`; an explicit `null` is read normally | Optional fields stay optional, required ones stay required |
| An integer is read only if it is whole, fits its type and is within ±(2^53 - 1) | A JSON number is an `f64` here, and 2^53 + 1 would be read as 2^53; a larger integer is written rounded, so send it as a `String` |
| A variant without data is its name: `"park"`. One with data is an object with that one key: `{"Cafe":{"seats":8}}`, or `{"Circle":2}` for `Circle(f64)` | The form that Rust's `serde` writes by default; names are spelled exactly |
| `Variant(A, B)` is not taken | Name the values: `Variant { a: A, b: B }` |
| A raw identifier is written and read without `r#` | `r#` is how Rust spells a keyword as a name; the name of `r#type` is `type` |
| A `Mismatch` names the innermost field it is about, and never anything from the text | You can tell which field to fix, and may show the error to whoever sent the text |
| `Mismatch` and `Unreadable` show themselves as text and are `std::error::Error`; both are `#[non_exhaustive]` | `?` takes them, and a later field or case does not break your program |

### A tag beside the fields

Many APIs name the variant in a key of the same object, `{"type": "circle", "radius": 2}`. `enum Shape as tag "type"` reads and writes that form:

```rust
json::record! {
    #[derive(Debug, PartialEq)]
    pub enum Shape as tag "type" { Circle as "circle" { radius: u32 }, Rect as "rect" { width: u32, height: u32 } }
}

let shape: Shape = json::from_str(r#"{"radius": 2, "type": "circle"}"#)?; // Shape::Circle { radius: 2 }
let text = json::to_string(&shape); // {"type":"circle","radius":2}
```

| Rule | Why |
|---|---|
| The tag is written first and read at any place | An object has no order to rely on |
| No tag, a tag that is not a string and an unknown name are refused, and the `Mismatch` names the tag; `path_to_error` gives `shape.type`, and `shape.radius` for a field | The path is that of a struct: the fields are in the same object |
| A key that the variant does not have is refused, also beside a variant without fields | As for a struct; `serde` with `tag = "type"` ignores it unless told otherwise |
| `Variant(T)` does not compile, nor does a field with the tag's name | `serde` takes `Variant(T)`, and fails when it runs if `T` is not a struct or a map; here the fields are named in the variant |
| An array is not read as a variant | `serde` also reads `["circle", 2]` |
| The tag is a string | `serde` also takes a number there, as the place of the variant in the enum: `{"type":0}` |

`json::path_to_error` says where a value that was refused is wrong:

```rust
use json::Wire; // for `from_value`

let value = json::decode(text)?;
if let Err(why) = Pin::from_value(&value) {
    let at = json::path_to_error::<Pin>(&value); // Some("type.Cafe.seats")
}
```

The path holds the type's own names and places in arrays (`panels[1].azimuth`; `.` for the whole value), never text from the input: for a key the type does not have, it names the object that has it. It reads the parts again at each level of nesting, so ask only after a refusal. A `Wire` that is written by hand ends the path unless it has its own `locate`.

A field or a variant can hold `bool`, `u8` to `u64`, `usize`, `i8` to `i64`, `f64`, `String`, `json::Value`, `()`, `Option`, `Vec`, `Box`, tuples of two to four, and your own types declared this way, so a type can hold itself: `Add { left: Box<Expr>, right: Box<Expr> }`. There is no `f32`, no map and no array of a fixed length. `record!` takes no generics, no tuple struct and no `#[cfg]` on a field or a variant. Text nested deeper than 128 is refused, also text that `to_string` wrote from a deeper value of your own.

For a type declared elsewhere in your crate, `json::wire_struct!(Ty { field, other as "name" })` and `json::wire_enum!(Ty { Unit, Newtype(u8), Named { a: u8 } })` (or `Ty as tag "type" { .. }`) add the same JSON form to it.

These are `macro_rules!` macros and not a `#[derive]`: the Rattle compiler has no procedural macros, and a `macro_rules!` derive is not yet stable in `rustc`.

## Finding and changing a value

`json::pointer` implements JSON Pointer (RFC 6901): a string like `/foo/0/bar` names one value inside a `Value`. `json::patch` implements JSON Patch (RFC 6902): a list of `add`, `remove`, `replace`, `move`, `copy` and `test` operations that change a `Value`. A patch document is read with `json::patch::operations`, and a patch is applied to a copy, so if one operation fails, the document is unchanged.

```rust
let doc = json::decode(r#"{"foo": ["bar", "baz"]}"#)?;
let at = json::pointer::resolve(&doc, "/foo/1")?; // "baz"
let patch_doc = json::decode(r#"[{"op": "remove", "path": "/foo/0"}, {"op": "add", "path": "/foo/-", "value": "qux"}]"#)?;
let patch = json::patch::operations(&patch_doc)?;
let patched = json::patch::apply(&doc, &patch)?;
// {"foo":["baz","qux"]}
```

| Rule | Why |
|---|---|
| `~0` is `~` and `~1` is `/` in a pointer token | Keys can contain these characters |
| The empty pointer names the whole document | You can replace the root |
| An array index has no leading zeros; `-` means one past the end | What every JSON Patch reader accepts |
| A patch document is read with `json::patch::operations` | An unknown `op`, a missing or duplicated `op`/`path`/`from`/`value`, a wrong type or a pointer that does not parse is refused; members an operation does not use are ignored; a `value` member over `json::patch::MAX_SIZE` nodes or `MAX_BYTES` bytes of strings and keys, or deeper than `MAX_DEPTH`, is refused as well |
| A patch is atomic: one failure changes nothing | The document is only replaced when every operation succeeds |
| An error names the operation that failed (`PatchError::at`, counting from zero) | You can tell which operation to fix |
| `apply` refuses a document over `json::patch::MAX_SIZE` nodes or deeper than `MAX_DEPTH`, before and after every operation | A hostile patch cannot fill memory or drive a recursive walk, encode or drop past the stack |
| `MAX_SIZE` (1,000,000) counts values; `MAX_BYTES` (16 MiB) counts the UTF-8 bytes of all strings and all object keys; a document, a patch value and the result of every operation must be within both | One value can hold a megabyte: a 1 MB string copied 10,000 times is 10,000 values and 10 GB, so the values alone do not bound memory |
| `apply` refuses a patch at the operation that passes `json::patch::MAX_WORK` (16,000,000 units: a value measured or copied, 64 bytes of strings, or 16 entries searched or shifted) | The limits on size do not bound time: a copy onto a member that is there leaves the document as large as it was, and a megabyte holds thousands of them |
| `add`, `replace`, `move` and `copy` check the limits on the value where it lies, and copy it only if the result fits | A value that would not fit is refused without ever being cloned; what an operation removes or replaces is given back, so a patch may move large values around as long as the document stays within the limits |
| `test` compares objects without regard to key order | RFC 6902 equality |

## Merge patch

`json::merge` implements JSON Merge Patch (RFC 7396), the body of a `PATCH` request of the type `application/merge-patch+json`. The patch looks like the part of the document that changes.

```rust
let doc = json::decode(r#"{"title": "Hello", "author": {"name": "Ann", "email": "ann@example.com"}}"#)?;
let patch = json::decode(r#"{"author": {"email": null}, "tags": ["news"]}"#)?;
let changed = json::merge::apply(&doc, &patch)?;
// {"title":"Hello","author":{"name":"Ann"},"tags":["news"]}
```

| Rule | Why |
|---|---|
| `null` removes a member; so a merge patch can't set a member to `null` | RFC 7396. Use `json::patch` for that |
| Objects are merged; any other value, an array too, replaces what is there | RFC 7396 |
| Members that stay keep their order, and new ones follow in the order of the patch | The same as `encode(decode(t))`, which does not reorder keys |
| The document, the patch and the result must be within `json::patch::MAX_SIZE`, `MAX_BYTES` and `MAX_DEPTH` | The same bounds as `json::patch::apply` |

## JSON Schema

`json::schema` validates a `Value` against a subset of JSON Schema draft 2020-12. `Schema::read` reads the schema and refuses anything it does not support; `validate` reports every failure as an `Issue` naming the instance path (a JSON Pointer) and the keyword.

```rust
let doc = json::decode(r#"{"type":"object","required":["name"]}"#).expect("schema text is JSON");
let schema = json::schema::Schema::read(&doc).expect("schema uses supported keywords");
let errors = schema.validate(&json::decode(r#"{"age":3}"#).expect("instance text is JSON"));
// errors[0]: path "", keyword "required", why "missing required property \"name\""
```

`decode` and `Schema::read` refuse with different error types (`json::Refused` and `json::schema::Refused`), so each step needs its own handling.

| Keyword | Checks |
|---|---|
| `type`, `enum`, `const` | the instance's type, membership, exact value |
| `properties`, `required`, `additionalProperties` | object keys |
| `items`, `prefixItems`, `minItems`, `maxItems` | array elements and length |
| `minLength`, `maxLength` | string length, counted in characters |
| `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum` | number bounds |
| `allOf`, `anyOf`, `oneOf`, `not` | combinations |
| `$ref` | only the local `#` and `#/$defs/name`; the fragment is percent-decoded as UTF-8 first (RFC 6901 section 6), then the name is one pointer segment (`~0`/`~1` escapes) |

| Rule | Why |
|---|---|
| A keyword the module does not know is refused when the schema is read | A constraint like `pattern` or `format` is never silently dropped |
| A broken percent escape or non-UTF-8 `$ref` fragment is refused, and a decoded `/` separates pointer segments | A reference never silently reads a different definition |
| Annotation keywords (`title`, `description`, `$schema`, ...) are read and ignored | They constrain nothing |
| `minLength` counts characters, not bytes | `"é"` is one character |
| Object keywords apply only to objects, array keywords only to arrays, and so on | As the specification has it |
| Schema and value nesting, `$ref` hops on one value, validation work (long keys, paths and strings count by their length) and reported errors are capped | A hostile schema or instance cannot hang or overflow the stack; hitting a cap is reported as an error, and a combinator that hit a cap reports it instead of guessing |

## What is proved

**With Bazel only.** `cargo rattle prove` of a program that uses `json` does not check any contract below: the program builds `src/scan.rs`, which has none, and the specs here are about the crate `scan`, which only Bazel builds. It proves of this package's code only that it has no undefined behavior, and says so beside `Proved`. In this folder itself `cargo rattle prove` refuses, since it checks all of your own package or says no: the specs here are about `scan`, which `Rattle.json` does not list.

The part that reads a stranger's bytes first, `scan` (which reads one token at a time and says where the text stops being JSON), is proved: `cd stack/json && bazel build //:scan`, or prove `src/scan.rt` in a package of its own with `cargo rattle prove`. It never panics and it ends, for every input.

| Claim | What it says |
|---|---|
| `valid`, `sound` | If it returns `true`, the bytes are white space, one value of RFC 8259 and white space, with arrays and objects nested at most 128 deep |
| `valid`, `complete` | If the bytes are that, it returns `true`. So a reader that refuses a good text does not meet the contract either |
| `next` | Said with the byte automaton of [specs/Machine.antt](specs/Machine.antt), which the proofs show to accept the grammar: a token is read only forward, and reading it does not change whether the automaton accepts the text. `End` comes only where it does, `Refused` only where it does not |

The grammar in [specs/Lib.antt](specs/Lib.antt) has one definition for each rule of the RFC's ABNF, so the two can be compared line by line. It is stricter in one place: a `\u` escape of a surrogate must be half of a pair.

**Not proved.**

- `decode`, which builds the `Value` from the tokens of `next`, is tested only: which value comes out, strings and numbers, repeated keys and numbers too large. It calls `next` as `valid` does and returns a value only at `End`, but no proof says so.
- A `next` that answered `End` or `Refused` at once, rightly, would meet the claims of `next`: it is `valid` that pins the reader down.
- The claims say nothing about which token `next` returns, where a string or number starts and ends, whether a string has escapes (`escaped`), or where and why a text is refused.
- The bytes of a string from 0x80 on are not read as UTF-8. `decode` and `valid` take a `&str`, so theirs are UTF-8.
- The proof is about `src/scan.rt`; rustc builds `src/scan.rs`, and a test keeps their code equal.
- The proof rests on Rattle's own checker and standard library, as every Rattle proof does.

## Checked how

```sh
stack/test.sh json
python3 -B stack/controls.py json
```

## Fuzzing

```sh
sh fuzz/run.sh value 1200   # from this folder
```

One libFuzzer target, built with rustc and linked with the libFuzzer of clang (no crate).

| Target | Reads | Checks, besides the absence of a panic |
|---|---|---|
| `value` | any UTF-8 as a JSON body | a refusal names a byte of the text and not one past it; nesting stays within `MAX_DEPTH`; what is read, written and read again is the same value |

**First run:** AlxcBTW, on Linux at `8e5bb81b4` with clang 21, ten minutes each on one core: `value` 193,185,084 inputs, nothing found.
