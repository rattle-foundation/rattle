// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A `move` closure captures what a pattern tests, even in an alternative that an earlier one hides. So the
//! value drops with the closure, and not after `main ends`.

struct Loud(&'static str);

impl Drop for Loud {
    fn drop(&mut self) {
        println!("drop {}", self.0);
    }
}

struct Pair {
    a: Option<Loud>,
    b: Option<Loud>,
}

fn pair() -> Pair {
    Pair { a: Some(Loud("a")), b: Some(Loud("b")) }
}

macro_rules! show {
    ($name:literal, $value:ident = $start:expr, $body:expr) => {{
        println!("-- {}", $name);
        let $value = $start;
        {
            let run = move || $body;
            run();
            println!("closure ends");
        }
        println!("main ends");
    }};
}

fn main() {
    show!("whole", v = Some(Loud("v")), match v { _ | None => {} });
    show!("one field", v = pair(), match v { Pair { a: _ | None, .. } => {} });
    show!("two fields", v = pair(), match v { Pair { a: _ | None, b: _ | None } => {} });
    show!("tuple", v = (Some(Loud("x")), Some(Loud("y"))), match v { (_, _ | None) => {} });
    show!("inside a variant", v = Some(Some(Loud("x"))), match v { _ | Some(None) => {} });
    show!("array", v = [Some(Loud("x")), Some(Loud("y"))], match v { [_, _ | None] => {} });
    show!("later arm", v = Some(Loud("v")), match v { _ => {}, #[allow(unreachable_patterns)] None => {} });
    // Nothing is tested here, so nothing is captured.
    show!("wildcards", v = Some(Loud("v")), match v { _ | _ => {} });
    show!("no choice", v = pair(), match v { Pair { .. } => {} });
}
