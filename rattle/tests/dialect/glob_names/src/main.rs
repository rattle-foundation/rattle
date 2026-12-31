// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Our library has more names than Rust's, such as `std::task::Task` and `std::io::write`. A glob doesn't bring those,
//! so each one here is the program's own.

mod model {
    #[derive(Debug)]
    pub struct Task {
        pub name: &'static str,
    }

    #[derive(Debug)]
    pub struct Listener(pub u16);

    #[derive(Debug)]
    pub enum Model {
        Small,
        Large,
    }

    #[derive(Debug)]
    pub struct Heap(pub Vec<u32>);

    #[derive(Debug)]
    pub struct Reference<'a>(pub &'a str);

    pub trait Repeat {
        fn twice(&self) -> String;
    }

    impl Repeat for str {
        fn twice(&self) -> String {
            [self, self].concat()
        }
    }

    pub fn join(parts: &[&str]) -> String {
        parts.join("+")
    }

    pub fn sum(numbers: &[u32]) -> u32 {
        numbers.iter().sum()
    }

    pub mod slot {
        pub fn count() -> usize {
            3
        }
    }
}

/// It passes on what it has from the library's globs, and no more.
mod prelude {
    pub use std::fs::*;
    pub use std::io::prelude::*;
    pub use std::io::*;
}

mod types {
    use crate::model::*;
    use std::alloc::*;
    use std::borrow::*;
    use std::marker::*;
    use std::sync::*;
    use std::task::*;

    pub fn show() {
        println!("{:?} {:?}", Task { name: "a" }, Listener(80));
        println!("{:?} {:?}", Model::Small, Model::Large);
        println!("{:?} {:?}", Heap(vec![1]), Reference("b"));

        let shared = Arc::new(Mutex::new(Cow::Borrowed("c")));
        println!("{} {}", shared.lock().unwrap(), Layout::new::<u32>().size());
        println!("{:?}", Poll::Ready(sum(&[1, 2])));
        assert_eq!(PhantomData::<u8>, PhantomData);
    }
}

mod functions {
    use crate::model::*;
    use std::slice::*;
    use std::thread::*;
    use std::*;

    pub fn show() {
        println!("{} {}", join(&["a", "b"]), "c".twice());
        println!("{} {}", slot::count(), from_ref(&1).len());
        println!("{}", spawn(|| 2).join().unwrap());
        println!("{}", primitive::u8::MAX);
    }
}

fn write(line: &str) {
    println!("own: {line}");
}

fn read() -> &'static str {
    "own read"
}

/// The library's `std::vec::at` checks no bound.
fn at(numbers: &[u32], index: usize) -> &u32 {
    numbers.get(index).unwrap_or(&0)
}

/// Nor does a block's glob hide what is around it.
fn blocks() {
    use std::io::*;
    use std::vec::*;

    write(read());
    let mut text = String::new();
    Cursor::new("lines").read_to_string(&mut text).unwrap();
    println!("{text}");

    let numbers: Vec<u32> = vec![1, 2, 3];
    println!("{} {}", at(&numbers, 1), at(&numbers, 5));
}

fn files() -> std::io::Result<()> {
    use crate::prelude::*;

    let path = std::env::temp_dir().join(format!("rattle_glob_names_{}", std::process::id()));
    write(&path, "one\ntwo\n")?;
    let lines = BufReader::new(File::open(&path)?).lines().count();
    println!("{:?} {lines}", read(&path)?.len());
    remove_file(&path)
}

fn main() {
    types::show();
    functions::show();
    blocks();
    files().unwrap();
}
