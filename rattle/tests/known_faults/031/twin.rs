// KFB-031 (THREAT_MODEL_DETAILS.md:321), Rust dialect: if only later code shows an operand's type, as in
// `|x, y| x < y`, it gets the other's, so a later `Deref` coercion can pass over your impl for the two types.
use std::cmp::Ordering;
use std::ops::Deref;

#[derive(PartialEq, PartialOrd)]
struct A(u8);

struct B(A);

impl Deref for B {
    type Target = A;
    fn deref(&self) -> &A {
        &self.0
    }
}

impl PartialEq<B> for A {
    fn eq(&self, _other: &B) -> bool {
        false
    }
}

impl PartialOrd<B> for A {
    fn partial_cmp(&self, _other: &B) -> Option<Ordering> {
        Some(Ordering::Less)
    }
}

fn rattle_main() -> u8 {
    let a = A(5);
    let b = B(A(1));
    let f = |x, y| x < y;
    if f(&a, &b) { 1 } else { 0 }
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
