//! `let ..= = 2` is no statement: `..=` needs where it ends, as in Rust.

macro_rules! m {
    ($s:stmt) => {
        fn accepted() {}
    };
}

m!(let ..= = 2);

fn main() {}
