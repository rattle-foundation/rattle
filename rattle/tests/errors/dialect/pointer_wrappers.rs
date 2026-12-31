// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Rust runs the impl for the pointer at each of these calls with a dot (#1075). That impl can't apply in Rattle,
//! so each is refused: none may run the impl for what the pointer points to. One module per case, named after how
//! the method takes `self`, the pointer and what it points to.
//

mod option_bytes {
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Option<Box<T>> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Option<Box<[u8]>> = Some(Box::from(vec![1u8]));
        v.own()
    }
}

mod option_str {
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Option<Box<T>> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Option<Box<str>> = Some(Box::from("a"));
        v.own()
    }
}

mod pin_bytes {
    use std::pin::Pin;
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Pin<Box<T>> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Pin<Box<[u8]>> = Pin::new(Box::from(vec![1u8]));
        v.own()
    }
}

mod pin_str {
    use std::pin::Pin;
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Pin<Box<T>> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Pin<Box<str>> = Pin::new(Box::from("a"));
        v.own()
    }
}

mod pin_val_bytes {
    use std::pin::Pin;
    trait Take { fn take(self) -> u32; }
    impl Take for &[u8] { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Pin<Box<T>> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Pin<Box<[u8]>> = Pin::new(Box::from(vec![1u8]));
        v.take()
    }
}

mod pin_val_str {
    use std::pin::Pin;
    trait Take { fn take(self) -> u32; }
    impl Take for &str { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Pin<Box<T>> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Pin<Box<str>> = Pin::new(Box::from("a"));
        v.take()
    }
}

mod wrapper_bytes {
    use std::ops::Deref;
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    struct W<T: ?Sized>(Box<T>);
    impl<T: ?Sized> Deref for W<T> { type Target = T; fn deref(&self) -> &T { &self.0 } }
    impl<T: ?Sized> Own for W<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: W<[u8]> = W(Box::from(vec![1u8]));
        v.own()
    }
}

mod wrapper_str {
    use std::ops::Deref;
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    struct W<T: ?Sized>(Box<T>);
    impl<T: ?Sized> Deref for W<T> { type Target = T; fn deref(&self) -> &T { &self.0 } }
    impl<T: ?Sized> Own for W<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: W<str> = W(Box::from("a"));
        v.own()
    }
}

fn main() {}
