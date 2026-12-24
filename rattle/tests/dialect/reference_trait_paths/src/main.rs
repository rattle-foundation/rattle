// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `<&str>::name`, `<&[T]>::name` and `<&Path>::name` name a trait's function for the reference itself, if
//! a trait in scope has one, and else the members of what it refers to, as in Rust.

use std::path::Path;

trait Len {
    fn len(self) -> usize;
}

impl Len for &str {
    fn len(self) -> usize {
        1000
    }
}

trait Emptiness {
    fn is_empty(self) -> bool;
}

impl Emptiness for &[u8] {
    fn is_empty(self) -> bool {
        println!("the trait's is_empty");
        false
    }
}

trait Absolute {
    fn is_absolute(self) -> bool;
}

impl Absolute for &Path {
    fn is_absolute(self) -> bool {
        println!("the trait's is_absolute");
        true
    }
}

/// Its name isn't one of the target's.
trait Shout {
    fn shout(self) -> String;
}

impl Shout for &str {
    fn shout(self) -> String {
        self.to_uppercase()
    }
}

/// A trait that is not in scope here doesn't count.
mod hidden {
    pub trait First {
        fn first(self) -> u8;
    }

    impl First for &[u8] {
        fn first(self) -> u8 {
            99
        }
    }
}

fn main() {
    // The trait's function for the reference.
    println!("{}", <&str>::len("abc"));
    println!("{}", <&str as Len>::len("abc"));
    let empty: &[u8] = &[];
    println!("{}", <&[u8]>::is_empty(empty));
    let path = Path::new("relative/place");
    println!("{}", <&Path>::is_absolute(path));

    // The target's members, where it is named, or where no trait has the name.
    println!("{}", <str>::len("abc"));
    println!("{}", str::len("abc"));
    println!("{}", "abc".len());
    println!("{}", <[u8]>::is_empty(empty));
    println!("{}", path.is_absolute());
    println!("{}", <Path>::is_absolute(path));

    // `Ord`'s `cmp` for the reference, as `sort_by` takes it.
    let mut words = vec!["b", "c", "a"];
    words.sort_by(<&str>::cmp);
    println!("{:?}", words);

    // Another form of the call.
    println!("{}", Len::len("abc"));
    println!("{}", Emptiness::is_empty(empty));
}
