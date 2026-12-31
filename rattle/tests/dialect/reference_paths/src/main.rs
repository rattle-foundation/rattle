// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Where `Self`, an alias or an associated type is a reference to text, a slice, a path or a `dyn`, `Self::name` names a
//! trait's function for that reference before a member of what it refers to, as in Rust.

use std::ffi::OsStr;
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

trait Animal {
    fn name(&self) -> &'static str;
}

struct Dog;

impl Animal for Dog {
    fn name(&self) -> &'static str {
        "dog"
    }
}

/// `str`, `[u8]`, `Path`, `OsStr` or `dyn Animal` has a member of each name too.
trait Measured {
    fn len(&self) -> usize;

    fn name(&self) -> &'static str {
        "the trait's"
    }

    fn to_str(&self) -> &'static str {
        "the trait's"
    }

    fn twice(&self) -> usize;
}

impl Measured for &str {
    fn len(&self) -> usize {
        100
    }

    fn twice(&self) -> usize {
        2 * Self::len(self)
    }
}

impl Measured for &[u8] {
    fn len(&self) -> usize {
        200
    }

    fn twice(&self) -> usize {
        2 * Self::len(self)
    }
}

impl Measured for &mut [u8] {
    fn len(&self) -> usize {
        300
    }

    fn twice(&self) -> usize {
        2 * Self::len(self)
    }
}

impl Measured for &Path {
    fn len(&self) -> usize {
        Self::to_str(self).len()
    }

    fn twice(&self) -> usize {
        2 * Self::len(self)
    }
}

impl Measured for &dyn Animal {
    fn len(&self) -> usize {
        Self::name(self).len()
    }

    fn twice(&self) -> usize {
        2 * Self::len(self)
    }
}

/// Another trait's function, by value.
trait Counted {
    fn is_empty(self) -> bool;
}

impl Counted for &str {
    fn is_empty(self) -> bool {
        true
    }
}

impl Counted for &[u8] {
    fn is_empty(self) -> bool {
        true
    }
}

trait Both {
    fn both(self) -> (usize, bool);
}

impl Both for &str {
    fn both(self) -> (usize, bool) {
        (Self::len(&self), Self::is_empty(self))
    }
}

impl Both for &[u8] {
    fn both(self) -> (usize, bool) {
        (Self::len(&self), Self::is_empty(self))
    }
}

/// `OsStrExt` is a trait for `OsStr` and not for `&OsStr`.
trait Read {
    fn from_bytes(bytes: &[u8]) -> &'static str;
}

impl Read for &OsStr {
    fn from_bytes(_: &[u8]) -> &'static str {
        "the trait's"
    }
}

trait Shown {
    fn show() -> &'static str;
}

impl Shown for &OsStr {
    fn show() -> &'static str {
        Self::from_bytes(b"cd")
    }
}

/// The members of the type itself come first.
impl Measured for Vec<u8> {
    fn len(&self) -> usize {
        400
    }

    fn twice(&self) -> usize {
        2 * Self::len(self)
    }
}

impl Measured for String {
    fn len(&self) -> usize {
        500
    }

    fn twice(&self) -> usize {
        2 * Self::len(self)
    }
}

type Text<'a> = &'a str;
type Bytes<'a> = &'a [u8];
type Place<'a> = &'a Path;
type Word<'a> = &'a OsStr;

trait Has {
    type It;
}

impl Has for u8 {
    type It = &'static str;
}

macro_rules! len_of {
    ($ty:ty, $value:expr) => {
        <$ty>::len($value)
    };
}

fn main() {
    println!("{} {}", "ab".twice(), (&b"ab"[..]).twice());
    println!("{} {}", (&mut [1u8, 2][..]).twice(), Path::new("ab").twice());
    println!("{}", (&Dog as &dyn Animal).twice());
    println!("{:?} {:?}", "ab".both(), (&b"ab"[..]).both());
    println!("{} {}", <&OsStr>::show(), <&OsStr>::from_bytes(b"cd"));

    println!("{} {}", Text::len(&"ab"), <Text<'_>>::is_empty("ab"));
    println!("{} {}", Bytes::len(&&b"ab"[..]), Bytes::is_empty(b"ab"));
    println!("{} {}", Place::to_str(&Path::new("ab")), Word::from_bytes(b"cd"));
    println!("{}", <<u8 as Has>::It>::len(&"ab"));
    println!("{} {}", len_of!(&str, &"ab"), len_of!(str, "ab"));
    println!("{}", [&"a", &"bc"].map(<&str>::len).iter().sum::<usize>());

    println!("{} {}", vec![1u8].twice(), String::from("ab").twice());
    println!("{} {}", str::len("ab"), <[u8]>::len(b"ab"));
    println!("{:?} {:?}", OsStr::from_bytes(b"cd"), <OsStr>::from_bytes(b"cd"));
    println!("{:?} {:?}", Path::to_str(Path::new("ab")), <str>::is_empty("ab"));
}
