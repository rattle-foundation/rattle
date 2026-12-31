// KFB-002 (THREAT_MODEL_DETAILS.md:292): a derived `partial_cmp` calls `cmp`, and a derived `clone` copies,
// even where `Ord` or `Copy` is derived in another attribute (or implemented by hand).
use std::cmp::Ordering;

// A field whose hand-written `cmp` disagrees with its `partial_cmp`.
#[derive(PartialEq, Eq)]
struct Rev(u8);

impl PartialOrd for Rev {
    fn partial_cmp(&self, other: &Rev) -> Option<Ordering> {
        self.0.partial_cmp(&other.0)
    }
}

impl Ord for Rev {
    fn cmp(&self, other: &Rev) -> Ordering {
        other.0.cmp(&self.0)
    }
}

// `Ord` in another attribute: rustc's `partial_cmp` then compares the fields, and Rattle's (Rust dialect) calls `cmp`.
#[derive(PartialEq, Eq, PartialOrd)]
#[derive(Ord)]
struct Outer(Rev);

#[derive(Copy)]
struct Bump(u8);

impl Clone for Bump {
    fn clone(&self) -> Bump {
        Bump(self.0 + 1)
    }
}

#[derive(Clone)]
#[derive(Copy)]
struct Pair(Bump);

fn rattle_main() -> u8 {
    let lt = if Outer(Rev(1)) < Outer(Rev(2)) { 1 } else { 0 };
    let p = Pair(Bump(10));
    let q = p.clone();
    lt * 100 + q.0 .0
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
