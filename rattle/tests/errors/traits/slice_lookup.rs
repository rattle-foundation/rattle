// Copyright 2026 The Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// An `impl<T: ?Sized>` for `&mut T` can't be for `&mut [u8]` here. A call that Rust gives to it is
// refused, not left to a later impl. rustc accepts every function but `lent_vec` and `text`.

mod for_slice_reference {
    trait M {
        fn m(&self) -> u8;
    }

    impl<T: ?Sized> M for &mut T {
        fn m(&self) -> u8 {
            1
        }
    }

    impl M for &[u8] {
        fn m(&self) -> u8 {
            2
        }
    }

    fn lent(x: &mut [u8]) -> u8 {
        x.m()
    }
}

mod for_slice {
    trait M {
        fn m(&self) -> u8;
    }

    impl<T: ?Sized> M for &mut T {
        fn m(&self) -> u8 {
            1
        }
    }

    impl M for [u8] {
        fn m(&self) -> u8 {
            2
        }
    }

    fn lent(x: &mut [u8]) -> u8 {
        x.m()
    }
}

mod by_value {
    trait Step {
        fn step(self) -> u8;
    }

    impl<T: ?Sized> Step for &mut T {
        fn step(self) -> u8 {
            1
        }
    }

    impl<T: ?Sized> Step for &T {
        fn step(self) -> u8 {
            2
        }
    }

    impl Step for Box<[u8]> {
        fn step(self) -> u8 {
            3
        }
    }

    fn lent(x: &mut [u8]) -> u8 {
        x.step()
    }
}

mod neither {
    trait M {
        fn m(&self) -> u8;
    }

    impl M for &mut [u8] {
        fn m(&self) -> u8 {
            1
        }
    }

    impl M for &[u8] {
        fn m(&self) -> u8 {
            2
        }
    }

    // rustc: E0599
    fn lent_vec() -> u8 {
        (&mut vec![1u8]).m()
    }

    // rustc: E0599
    fn text(x: String) -> u8 {
        trait N {
            fn n(&self) -> u8;
        }
        impl N for &str {
            fn n(&self) -> u8 {
                3
            }
        }
        x.n()
    }
}

mod prelude_method {
    trait Name {
        fn as_mut(&self) -> u8;
    }

    impl<T> Name for &mut T {
        fn as_mut(&self) -> u8 {
            1
        }
    }

    // Rust calls `AsMut::as_mut` on the `String`.
    fn lent(mut x: String) -> bool {
        (&mut x).as_mut().is_empty()
    }
}

fn main() {}
