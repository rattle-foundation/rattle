//! `from_encoded_bytes_unchecked` gives back the string whose encoded bytes it gets.

use std::ffi::{OsStr, OsString};

fn main() {
    let name = OsStr::new("key=välue");
    let bytes = name.as_encoded_bytes();
    let (key, value) = bytes.split_at(3);
    // SAFETY: the split is beside `=`, which is ASCII.
    let (key, value) = unsafe {
        (OsStr::from_encoded_bytes_unchecked(key), OsStr::from_encoded_bytes_unchecked(&value[1..]))
    };
    println!("{:?} {:?}", key, value);
    // SAFETY: the bytes of an `OsStr`, unchanged.
    let owned: OsString = unsafe { OsString::from_encoded_bytes_unchecked(name.as_encoded_bytes().to_vec()) };
    println!("{} {}", owned == name, owned.len());
}
