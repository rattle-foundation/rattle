// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Each pointer's impl here leaves a method to the trait's default, which calls a method that Rust answers by
//! another impl of the pointer's. A default is never taken at a pointer to text, so each call is refused.

mod supertrait {
    pub trait Base {
        fn base(&self) -> u32;
    }

    impl Base for str {
        fn base(&self) -> u32 {
            1
        }
    }

    impl<T: ?Sized + Base> Base for Box<T> {
        fn base(&self) -> u32 {
            2
        }
    }

    pub trait Over: Base {
        fn over(&self) -> u32 {
            self.base()
        }
    }

    impl Over for str {}

    impl<T: ?Sized + Over> Over for Box<T> {}

    pub fn call(text: Box<str>) -> u32 {
        text.over()
    }
}

mod two_levels {
    pub trait Base {
        fn base(&self) -> u32;
    }

    impl Base for str {
        fn base(&self) -> u32 {
            1
        }
    }

    impl<T: ?Sized + Base> Base for Box<T> {
        fn base(&self) -> u32 {
            2
        }
    }

    pub trait Middle: Base {
        fn middle(&self) -> u32 {
            self.base()
        }
    }

    impl Middle for str {}

    impl<T: ?Sized + Middle> Middle for Box<T> {}

    pub trait Top: Middle {
        fn top(&self) -> u32 {
            self.middle()
        }
    }

    impl Top for str {}

    impl<T: ?Sized + Top> Top for Box<T> {}

    pub fn call(text: Box<str>) -> u32 {
        text.top()
    }
}

fn main() {}
