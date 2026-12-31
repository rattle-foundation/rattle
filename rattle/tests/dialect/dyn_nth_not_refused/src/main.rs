// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// The compiler refuses to make a `dyn` from a type with its own `nth` or `nth_back` where it knows the impl (see
// `tests/errors/dyn_own_nth.rs`), and doesn't where it knows only a bound, as here. A call of `nth` on such a `dyn`
// runs the type's own, as in Rust. Some other ways to `nth` still take single steps through `next`; where rustc
// prints another line, it is in a comment.

struct Own(u32);

impl Iterator for Own {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        self.0 += 1;
        println!("next {}", self.0);
        Some(self.0)
    }

    fn nth(&mut self, n: usize) -> Option<u32> {
        println!("own nth({n})");
        self.0 += 100 + n as u32;
        Some(self.0)
    }
}

impl DoubleEndedIterator for Own {
    fn next_back(&mut self) -> Option<u32> {
        self.0 += 5;
        println!("next_back {}", self.0);
        Some(self.0)
    }

    fn nth_back(&mut self, n: usize) -> Option<u32> {
        println!("own nth_back({n})");
        self.0 += 1000 + n as u32;
        Some(self.0)
    }
}

/// It has no `nth` of its own, so the default takes single steps, in Rust too.
struct Plain(u32);

impl Iterator for Plain {
    type Item = u32;

    fn next(&mut self) -> Option<u32> {
        self.0 += 1;
        println!("plain {}", self.0);
        Some(self.0)
    }
}

trait Source: Iterator<Item = u32> {
    fn name(&self) -> &'static str;
}

impl Source for Own {
    fn name(&self) -> &'static str {
        "own"
    }
}

// Inside these functions, the witness for `I: Iterator` is the bound.
fn boxed<I: Iterator<Item = u32> + 'static>(it: I) -> Box<dyn Iterator<Item = u32>> {
    Box::new(it)
}

fn both_ways<I: DoubleEndedIterator<Item = u32> + 'static>(it: I) -> Box<dyn DoubleEndedIterator<Item = u32>> {
    Box::new(it)
}

fn source<S: Source + 'static>(it: S) -> Box<dyn Source> {
    Box::new(it)
}

fn lent<I: Iterator<Item = u32>>(it: &mut I) -> &mut dyn Iterator<Item = u32> {
    it
}

fn second<T>(it: &mut dyn Iterator<Item = T>) -> Option<T> {
    it.nth(1)
}

struct Holder {
    first: Box<dyn Iterator<Item = u32>>,
    all: Vec<Box<dyn Iterator<Item = u32>>>,
    step: usize,
}

impl Holder {
    fn step(&self) -> usize {
        self.step
    }

    /// The argument reads all of `self`, which the call borrows only later.
    fn after_a_step(&mut self) -> Option<u32> {
        self.first.nth(self.step())
    }
}

fn direct_calls() {
    let mut generic = boxed(Own(0));
    println!("box: {:?}", generic.nth(2));
    println!("lent by the box: {:?}", generic.as_mut().nth(3));
    println!("counted by the box: {:?}", generic.nth(generic.size_hint().0));
    let twice = &mut &mut generic;
    println!("references to the box: {:?}", twice.nth(4));
    println!("box in a box: {:?}", Box::new(generic).nth(5));

    let mut own = Own(0);
    let reference = lent(&mut own);
    println!("reference: {:?} {:?}", reference.nth(0), reference.next());
    println!("in a generic function: {:?}", second(reference));

    let mut both = both_ways(Own(0));
    println!("both ways: {:?} {:?} {:?}", both.nth(1), both.nth_back(2), both.next_back());
    let mut named = source(Own(0));
    println!("subtrait: {:?} {}", named.nth(6), named.name());

    let mut holder = Holder {
        first: boxed(Own(0)),
        all: vec![boxed(Own(10)), boxed(Plain(20))],
        step: 2,
    };
    println!("field: {:?}", holder.after_a_step());
    for it in &mut holder.all {
        println!("element: {:?}", it.nth(1));
    }
    println!("adapter: {:?}", both_ways(Own(0).rev()).nth(7));
}

fn other_ways() {
    let mut generic = boxed(Own(0));
    println!("path, dyn: {:?}", Iterator::nth(&mut *generic, 2));
    // rustc: own nth(2), and Some(204)
    println!("path, box: {:?}", Iterator::nth(&mut generic, 2));
    // rustc: own nth(3), and Some(307)
    println!("skip: {:?}", generic.by_ref().skip(3).next());
    // rustc: own nth(1), and Some(408)
    println!("box as a dyn: {:?}", second(&mut generic));
}

/// A method that takes `&self` comes before `Iterator`'s, but not where the receiver is a unique reference already.
mod blanket_impl {
    use super::{Own, boxed};

    trait Jump {
        fn nth(&self, n: usize) -> String {
            format!("jump over {n}")
        }
    }

    impl<T> Jump for T {}

    pub fn calls() {
        println!("another trait's: {}", boxed(Own(0)).nth(1));
        println!("not on a reference: {:?}", (&mut boxed(Own(0))).nth(2));
    }
}

/// The box implements `Iterator`, but not this trait. So `Iterator`'s comes first.
mod subtrait {
    use super::Plain;

    trait Source: Iterator<Item = u32> {
        fn nth(&self, n: usize) -> String {
            format!("source of {n}")
        }
    }

    impl Source for Plain {}

    pub fn calls() {
        let mut source: Box<dyn Source> = Box::new(Plain(0));
        println!("not a subtrait's: {:?}", source.nth(1));
        println!("but on the `dyn`: {}", (*source).nth(2));
    }
}

fn main() {
    direct_calls();
    other_ways();
    blanket_impl::calls();
    subtrait::calls();
}
