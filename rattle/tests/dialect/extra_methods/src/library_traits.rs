// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Functions that Rust has by a trait of its library, or on what is in the box. Ours has them on the type itself.

mod imported {
    use std::ffi::{OsStr, OsString};
    use std::io::{Stdout, Write};
    use std::os::unix::ffi::{OsStrExt, OsStringExt};

    trait Decode<'a> {
        fn from_bytes(bytes: &'a [u8]) -> Self;
    }
    impl<'a> Decode<'a> for &'a OsStr {
        fn from_bytes(_: &'a [u8]) -> &'a OsStr {
            OsStr::new("mine")
        }
    }
    impl Decode<'_> for u8 {
        fn from_bytes(bytes: &[u8]) -> u8 {
            bytes[0]
        }
    }

    trait Raw {
        fn as_bytes(&self) -> &'static str;
    }
    impl Raw for &OsStr {
        fn as_bytes(&self) -> &'static str {
            "mine"
        }
    }

    struct Packet(u8);
    trait Wire {
        fn into_vec(self) -> Vec<u8>;
        fn from_vec(bytes: Vec<u8>) -> Self;
        fn write_fmt(&mut self, text: std::fmt::Arguments) -> usize;
    }
    impl Wire for &Packet {
        fn into_vec(self) -> Vec<u8> {
            vec![self.0]
        }
        fn from_vec(_: Vec<u8>) -> Self {
            &Packet(0)
        }
        fn write_fmt(&mut self, text: std::fmt::Arguments) -> usize {
            text.to_string().len()
        }
    }

    trait Lines {
        fn write_fmt(self, _: u8) -> u8;
    }
    impl Lines for Stdout {
        fn write_fmt(self, it: u8) -> u8 {
            it
        }
    }

    pub fn run() {
        println!("{:?} {}", OsStr::from_bytes(b"ab"), u8::from_bytes(b"ab"));
        println!("{:?}", <OsStr as OsStrExt>::from_bytes(b"cd"));
        println!("{:?} {:?}", OsStr::new("ab").as_bytes(), OsString::from("ab").as_bytes());
        println!("{:?}", Some(OsStr::new("q")).map(OsStr::as_bytes));
        println!("{:?} {:?}", OsString::from("ab").into_vec(), OsString::from_vec(vec![65]));
        println!("{:?}", <OsString as OsStringExt>::from_vec(vec![66]));
        println!("{:?} {}", (&Packet(4)).into_vec(), <&Packet>::from_vec(vec![]).0);
        write!(std::io::stderr(), "").unwrap();
        println!("{}", write!(&Packet(1), "{}", 100));
    }
}

/// With a bound that the type doesn't meet.
mod bounded {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;
    use std::str::FromStr;

    trait FromBytes {
        fn from_bytes(bytes: &[u8]) -> Self;
    }
    impl<T: FromStr<Err: std::fmt::Debug> + Copy> FromBytes for T {
        fn from_bytes(bytes: &[u8]) -> T {
            std::str::from_utf8(bytes).unwrap().parse().unwrap()
        }
    }

    pub fn run() {
        println!("{} {:?}", u32::from_bytes(b"12"), OsStr::from_bytes(b"/tmp"));
    }
}

/// The traits are the program's only.
mod not_imported {
    use std::ffi::{OsStr, OsString};

    trait Bytes {
        fn from_bytes(bytes: &[u8]) -> &'static str;
        fn from_vec(bytes: Vec<u8>) -> &'static str;
        fn into_vec(self) -> &'static str;
    }
    impl Bytes for OsString {
        fn from_bytes(_: &[u8]) -> &'static str {
            "mine"
        }
        fn from_vec(_: Vec<u8>) -> &'static str {
            "mine"
        }
        fn into_vec(self) -> &'static str {
            "mine"
        }
    }
    impl Bytes for &OsStr {
        fn from_bytes(_: &[u8]) -> &'static str {
            "the reference's"
        }
        fn from_vec(_: Vec<u8>) -> &'static str {
            "the reference's"
        }
        fn into_vec(self) -> &'static str {
            "the reference's"
        }
    }

    pub fn run() {
        println!("{} {}", OsString::from_bytes(b"a"), OsString::from_vec(vec![]));
        println!("{} {}", OsString::from("a").into_vec(), OsStr::new("a").into_vec());
        println!("{} {}", <&OsStr>::from_bytes(b"a"), <&OsStr>::from_vec(vec![]));
    }
}

mod index {
    use std::ops::Index;

    trait Grid {
        fn index(&self, at: (usize, usize)) -> u8;
    }
    struct Board([[u8; 2]; 2]);
    impl Grid for Board {
        fn index(&self, at: (usize, usize)) -> u8 {
            self.0[at.0][at.1]
        }
    }

    mod alone {
        trait At {
            fn index(&self, at: usize) -> u8;
            fn index_mut(&mut self, at: usize) -> u8;
        }
        impl At for [u8] {
            fn index(&self, at: usize) -> u8 {
                self[at] + 100
            }
            fn index_mut(&mut self, at: usize) -> u8 {
                self[at] += 1;
                self[at] + 200
            }
        }
        pub fn run() {
            let mut bytes = [1, 2];
            println!("{} {}", <[u8]>::index(&bytes, 1), <[u8]>::index_mut(&mut bytes, 1));
            println!("{} {bytes:?}", bytes[..].index(0));
        }
    }

    pub fn run() {
        println!("{} {:?}", <[u8]>::index(&[1, 2], 1), <[u8]>::index(&[1, 2], 1..));
        println!("{}", Board([[1, 2], [3, 4]]).index((1, 0)));
        alone::run();
    }
}

/// Rust has these on the slice, text or path in the box, by `self: Box<Self>`.
mod boxes {
    use std::path::{Path, PathBuf};

    trait Whole {
        fn into_vec(self) -> &'static str;
        fn into_boxed_bytes(self) -> &'static str;
        fn into_path_buf(self) -> &'static str;
    }
    impl Whole for Box<[u8]> {
        fn into_vec(self) -> &'static str {
            "mine"
        }
        fn into_boxed_bytes(self) -> &'static str {
            "mine"
        }
        fn into_path_buf(self) -> &'static str {
            "mine"
        }
    }
    impl<T> Whole for T
    where
        T: Named,
    {
        fn into_vec(self) -> &'static str {
            T::NAME
        }
        fn into_boxed_bytes(self) -> &'static str {
            T::NAME
        }
        fn into_path_buf(self) -> &'static str {
            T::NAME
        }
    }
    trait Named {
        const NAME: &'static str;
    }
    impl Named for Box<str> {
        const NAME: &'static str = "a text's";
    }
    impl Named for Box<Path> {
        const NAME: &'static str = "a path's";
    }

    pub fn run() {
        let bytes: Box<[u8]> = Box::new([1, 2]);
        println!("{:?} {}", bytes.clone().into_vec(), <Box<[u8]>>::into_vec(bytes));
        let text: Box<str> = "ab".into();
        println!("{:?} {}", text.clone().into_boxed_bytes(), <Box<str>>::into_boxed_bytes(text));
        let path: Box<Path> = PathBuf::from("a/b").into_boxed_path();
        println!("{:?} {}", path.clone().into_path_buf(), <Box<Path>>::into_path_buf(path));
    }
}

pub fn run() {
    imported::run();
    bounded::run();
    not_imported::run();
    index::run();
    boxes::run();
}
