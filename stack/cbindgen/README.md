# cbindgen

The `cbindgen` command writes a C header for the functions that a crate
exports, as cbindgen does for Rust.

## A first C header

Write the C header of a function that Rust or Rattle code exports. With `cargo rattle` installed, build the command in the source:

```sh
git clone https://github.com/rattle-foundation/rattle
cd rattle/stack/cbindgen
cargo rattle build --release
```

Save this as `point.rs` in that folder:

```rust
/// A point on a map.
#[repr(C)]
pub struct Point {
    pub x: i32,
    pub y: i32,
}

#[unsafe(no_mangle)]
pub extern "C" fn add(a: Point, b: Point) -> Point {
    Point { x: a.x + b.x, y: a.y + b.y }
}
```

```sh
./target/release/cbindgen point.rs
```

It prints:

```text
/* Written by cbindgen from the crate `cbindgen`. Don't change it by hand. */

#ifndef CBINDGEN_H
#define CBINDGEN_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct Point Point;

/** A point on a map. */
struct Point {
    int32_t x;
    int32_t y;
};

#ifdef __cplusplus
extern "C" {
#endif

Point add(Point a, Point b);

#ifdef __cplusplus
}
#endif

#endif /* CBINDGEN_H */
```

## More

```
cbindgen path/to/crate -o include/crate.h
cbindgen path/to/crate -o include/crate.h --verify   # in CI: fails if the header is out of date
```

It takes a crate's folder or its root file. Each `extern "C"` function with
`#[unsafe(no_mangle)]` or `#[unsafe(export_name = "..")]` is declared, with its
doc comment, and with the structs and enums that its types need. The header
compiles alone, as C99 and as C++.

| In the crate | In the header |
|---|---|
| `usize`, `isize`, `char` | `size_t`, `ptrdiff_t`, `uint32_t` |
| `c_int` and the others of `std::ffi` | C's own type |
| `&T`, `NonNull<T>`, `Option` of them | A pointer. A comment names the ones that are never null |
| `&[T]`, as a parameter or a field | Two: `x` and `x_len` |
| `Option<extern "C" fn(..)>` | A pointer to a function |
| A `#[repr(C)]` struct | A struct with its fields |
| Any other struct behind a pointer | Its name alone |
| A type of another crate behind a pointer | `void *` |
| A `#[repr(u8)]` enum | `uint8_t`, and a constant for each variant |
| A `#[repr(transparent)]` struct, an alias | What it stands for |
| A `pub const` that is a number or a `bool` | A macro |

**What has no form in C is left out**, and is listed with its reason at the top
of the header and on standard error: a function that takes a `String`, a type
that isn't `repr(C)` by value, a pointer of two words such as `&str`, or a
function that is only exported under a `cfg`. A constant whose value it doesn't
work out, such as `!0` or a string, is left out without a word.

A parameter, field or type whose name C or C++ keeps, such as `new`, gets a
`_`. A function that is exported under such a name is left out and listed, since
C has to link with the name as it is. A constant with such a name is left out
without a word.

A `#[path]` that leads back to a file that it is inside of is an error, and a crate has at most 2,000 modules and
64 MiB of source (a file counts each time a module reads it).

It reads the source and runs no compiler, so there are things that it can't see:

- Code that a macro writes, and items inside a function's body.
- Another crate's exports. Run it on that crate too.
- Whether the crate compiles. Build it first.
- Contracts. A `requires` isn't written in the header, and C can't be held to it.

That `&[T]` is two words is Rattle's rule
([Calling C and Rust](../../rattle/compiler/backend/abi/ffi/README.md)). rustc
makes no such promise.

Build and test: `stack/test.sh cbindgen`. One test builds a crate with rustc and
calls it from a C program through the header, so it needs a C compiler. Negative
controls: `stack/controls.py cbindgen`.
