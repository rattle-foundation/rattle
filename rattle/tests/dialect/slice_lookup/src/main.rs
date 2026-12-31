// Copyright 2026 The Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Calls on slices and references to them, which must stay as Rust has them.

mod reference_by_value {
    pub trait Step {
        fn step(self) -> u8;
    }

    impl<T: ?Sized> Step for &T {
        fn step(self) -> u8 {
            1
        }
    }
}

mod unique_by_value {
    pub trait Step {
        fn step(self) -> u8;
    }

    impl<T: ?Sized> Step for &mut T {
        fn step(self) -> u8 {
            2
        }
    }
}

mod for_slice_reference {
    pub trait M {
        fn m(&self) -> u8;
    }

    impl M for &[u8] {
        fn m(&self) -> u8 {
            3
        }
    }
}

mod any_type {
    pub trait A {
        fn a(&self) -> u8;
    }

    impl<T: ?Sized> A for T {
        fn a(&self) -> u8 {
            4
        }
    }
}

mod own_name {
    pub trait Name {
        fn as_mut(&self) -> u8;
    }

    impl Name for String {
        fn as_mut(&self) -> u8 {
            5
        }
    }
}

fn shared(x: &[u8]) -> u8 {
    use for_slice_reference::M;
    x.m()
}

fn shared_step(x: &[u8]) -> u8 {
    use reference_by_value::Step;
    x.step()
}

fn unique_step(mut x: &mut [u8]) -> u8 {
    use unique_by_value::Step;
    x.step()
}

fn vector(x: &mut Vec<u8>) -> u8 {
    use any_type::A;
    x.a() + x[..].a()
}

fn usual(x: &mut Vec<u8>, y: &mut [u8]) -> usize {
    x.sort();
    y.reverse();
    y.swap(0, 1);
    x.len() + y.len() + x.iter().count() + usize::from(*y.first().unwrap())
}

fn main() {
    let mut a = [2u8, 1];
    let mut v = vec![2u8, 1];
    println!("{} {} {}", shared(&a), shared_step(&a), unique_step(&mut a));
    println!("{} {}", vector(&mut v), usual(&mut v, &mut a));
    let s = String::from("Ab");
    println!("{}", own_name::Name::as_mut(&s));
    {
        use own_name::Name;
        println!("{}", s.as_mut());
    }
}
