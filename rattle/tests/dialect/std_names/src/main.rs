//! Names, conversions and methods of the standard library that crates use, by the examples of Rust's documentation.

use std::borrow::Cow;
use std::ffi::{CString, OsStr, OsString};
use std::prelude::rust_2021::TryFrom;

/// `Future` is no name of the 2021 prelude, so a glob may bring its own beside `std::prelude::v1::*`.
mod own_future {
    mod other {
        pub trait Future {
            fn ready(&self) -> u32;
        }
    }

    use self::other::*;
    use std::prelude::v1::*;

    pub struct Now;

    impl Future for Now {
        fn ready(&self) -> u32 {
            7
        }
    }

    pub fn get() -> u32 {
        Now.ready()
    }
}

fn main() {
    println!("{}", own_future::get());

    let narrow = u8::try_from(200u32);
    println!("{}", narrow == Ok(200));

    let owned: Cow<OsStr> = Cow::from(OsString::from("a"));
    let name = OsString::from("b");
    let lent: Cow<OsStr> = Cow::from(&name);
    let slice: Cow<OsStr> = Cow::from(OsStr::new("c"));
    println!("{:?} {:?} {:?}", owned, lent, slice);

    println!("{} {}", OsString::from("hello!\n").is_ascii(), OsString::from("Grüße").is_ascii());

    let hello: Result<CString, _> = "Hello, world!".parse::<CString>();
    println!("{}", hello.is_ok());
    println!("{}", "a\0b".parse::<CString>().is_err());

    let state: Box<[i32]> = Box::from([1, 2, 3]);
    let array: Result<Box<[i32; 3]>, _> = Box::<[i32; 3]>::try_from(state);
    println!("{:?}", array);
    let state: Box<[i32]> = Box::from([1, 2, 3]);
    let wrong: Result<Box<[i32; 4]>, _> = Box::<[i32; 4]>::try_from(state);
    println!("{:?}", wrong);
}
