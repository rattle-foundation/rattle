// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `let _ = *a.0` reads nothing, so it doesn't give `a` its rank among a closure's captures.
//! They are dropped in that order.

struct Noisy(&'static str);

impl Drop for Noisy {
    fn drop(&mut self) {
        println!("drop {}", self.0);
    }
}

macro_rules! order {
    ($name:literal, |$a:ident, $b:ident, $p:ident| $($body:tt)*) => {{
        let (kept, target) = (Noisy("kept"), Noisy("target"));
        let $a = (&kept, Noisy("a"));
        let $b = Noisy("b");
        let $p = (&raw const target, Noisy("p"));
        let closure = move || { $($body)* };
        println!("{}: {} bytes", $name, size_of_val(&closure));
        closure();
        drop(closure);
    }};
}

fn main() {
    order!("reference", |a, b, p| let _ = *a.0; let _ = (&b, &a, &p););
    order!("field behind it", |a, b, p| let _ = a.0.0; let _ = (&b, &a, &p););
    order!("raw pointer", |a, b, p| unsafe { let _ = *p.0; } let _ = (&b, &a, &p););
    order!("match", |a, b, p| match *a.0 { _ => {} } let _ = (&b, &a, &p););
    order!("pattern of wildcards", |a, b, p| let Noisy(_) = *a.0; let _ = (&b, &a, &p););
    order!("between two uses", |a, b, p| let _b = &b; let _ = *a.0; let _ = (&p, &a););

    // These three do read it.
    order!("a pattern that binds", |a, b, p| let Noisy(_name) = *a.0; let _ = (&b, &a, &p););
    order!("a borrow", |a, b, p| let _ = &*a.0; let _ = (&b, &a, &p););
    order!("if let", |a, b, p| if let _ = *a.0 {} let _ = (&b, &a, &p););

    // Never used otherwise, so not captured.
    order!("alone", |a, b, p| let _ = *a.0; let _ = (&b, &p););
}
