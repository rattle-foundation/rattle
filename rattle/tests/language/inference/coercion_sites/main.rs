// What a closure's body returns, and what a closure's own call gives, don't come from the expected
// type of the call around them. So a generic function runs at the type that its argument has, and
// the result is coerced after it, as rustc does it.
use std::ops::Deref;

struct W {
    inner: u8,
    _pad: [u64; 3],
}

impl Deref for W {
    type Target = u8;
    fn deref(&self) -> &u8 {
        &self.inner
    }
}

fn pick<T>(x: &T) -> &T {
    println!("pick at size {}", size_of::<T>());
    x
}

fn main() {
    let w = W {
        inner: 7,
        _pad: [0; 3],
    };
    let go = std::env::args().count() < 5;

    // A closure that is called doesn't take its result's type from the call's.
    let s: &u8 = (|x| pick(x))(&w);
    println!("{s}");

    // A closure's body decides `U` of `map`, not the type that the `let` expects.
    let t: Option<&u8> = Some(&w).map(|x| if go { pick(x) } else { &0u8 });
    println!("{t:?}");

    // A call of a pointer whose types are still open takes no hint from the expected type either.
    let f: fn(_) -> _ = |x| pick(x);
    let z: &u8 = f(&w);
    println!("{z}");
}
