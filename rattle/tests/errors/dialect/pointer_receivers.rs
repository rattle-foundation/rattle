// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Rust runs the impl for the pointer at each of these calls with a dot (#1075). That impl can't apply in Rattle,
//! so each is refused: none may run the impl for what the pointer points to. One module per case, named after how
//! the method takes `self`, the pointer and what it points to.
//

mod mut_box_bytes_bound {
    trait Own { fn own(&mut self) -> u32; }
    impl Own for [u8] { fn own(&mut self) -> u32 { 1 } }
    impl<T: ?Sized + Own> Own for Box<T> { fn own(&mut self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let mut v: Box<[u8]> = vec![1u8].into_boxed_slice();
        v.own()
    }
}

mod mut_box_bytes_nobound {
    trait Own { fn own(&mut self) -> u32; }
    impl Own for [u8] { fn own(&mut self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Box<T> { fn own(&mut self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let mut v: Box<[u8]> = vec![1u8].into_boxed_slice();
        v.own()
    }
}

mod option_val_bytes {
    trait Take { fn take(self) -> u32; }
    impl Take for &[u8] { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Option<Box<T>> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Option<Box<[u8]>> = Some(Box::from(vec![1u8]));
        v.take()
    }
}

mod option_val_str {
    trait Take { fn take(self) -> u32; }
    impl Take for &str { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Option<Box<T>> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let v: Option<Box<str>> = Some(Box::from("a"));
        v.take()
    }
}

mod ref_arc_bytes_bound {
    use std::sync::Arc;
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized + Own> Own for Arc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Arc<[u8]> = Arc::from(vec![1u8]);
        v.own()
    }
}

mod ref_arc_bytes_nobound {
    use std::sync::Arc;
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Arc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Arc<[u8]> = Arc::from(vec![1u8]);
        v.own()
    }
}

mod ref_arc_str_bound {
    use std::sync::Arc;
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized + Own> Own for Arc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Arc<str> = Arc::from("a");
        v.own()
    }
}

mod ref_arc_str_nobound {
    use std::sync::Arc;
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Arc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Arc<str> = Arc::from("a");
        v.own()
    }
}

mod ref_box_bytes_bound {
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized + Own> Own for Box<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Box<[u8]> = Box::from(vec![1u8]);
        v.own()
    }
}

mod ref_box_bytes_nobound {
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Box<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Box<[u8]> = Box::from(vec![1u8]);
        v.own()
    }
}

mod ref_box_str_bound {
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized + Own> Own for Box<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Box<str> = Box::from("a");
        v.own()
    }
}

mod ref_box_str_nobound {
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Box<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Box<str> = Box::from("a");
        v.own()
    }
}

mod ref_rc_bytes_bound {
    use std::rc::Rc;
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized + Own> Own for Rc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Rc<[u8]> = Rc::from(vec![1u8]);
        v.own()
    }
}

mod ref_rc_bytes_nobound {
    use std::rc::Rc;
    trait Own { fn own(&self) -> u32; }
    impl Own for [u8] { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Rc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Rc<[u8]> = Rc::from(vec![1u8]);
        v.own()
    }
}

mod ref_rc_str_bound {
    use std::rc::Rc;
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized + Own> Own for Rc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Rc<str> = Rc::from("a");
        v.own()
    }
}

mod ref_rc_str_nobound {
    use std::rc::Rc;
    trait Own { fn own(&self) -> u32; }
    impl Own for str { fn own(&self) -> u32 { 1 } }
    impl<T: ?Sized> Own for Rc<T> { fn own(&self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Rc<str> = Rc::from("a");
        v.own()
    }
}

mod val_arc_bytes {
    use std::sync::Arc;
    trait Take { fn take(self) -> u32; }
    impl Take for &[u8] { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Arc<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Arc<[u8]> = Arc::from(vec![1u8]);
        v.take()
    }
}

mod val_arc_dyn {
    use std::sync::Arc;
    trait D {}
    impl D for u8 {}
    trait Take { fn take(self) -> u32; }
    impl Take for &dyn D { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Arc<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Arc<dyn D> = Arc::new(1u8);
        v.take()
    }
}

mod val_arc_str {
    use std::sync::Arc;
    trait Take { fn take(self) -> u32; }
    impl Take for &str { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Arc<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Arc<str> = Arc::from("a");
        v.take()
    }
}

mod val_box_bytes {
    trait Take { fn take(self) -> u32; }
    impl Take for &[u8] { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Box<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Box<[u8]> = Box::from(vec![1u8]);
        v.take()
    }
}

mod val_box_dyn {
    trait D {}
    impl D for u8 {}
    trait Take { fn take(self) -> u32; }
    impl Take for &dyn D { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Box<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Box<dyn D> = Box::new(1u8);
        v.take()
    }
}

mod val_box_str {
    trait Take { fn take(self) -> u32; }
    impl Take for &str { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Box<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Box<str> = Box::from("a");
        v.take()
    }
}

mod val_rc_bytes {
    use std::rc::Rc;
    trait Take { fn take(self) -> u32; }
    impl Take for &[u8] { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Rc<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Rc<[u8]> = Rc::from(vec![1u8]);
        v.take()
    }
}

mod val_rc_dyn {
    use std::rc::Rc;
    trait D {}
    impl D for u8 {}
    trait Take { fn take(self) -> u32; }
    impl Take for &dyn D { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Rc<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Rc<dyn D> = Rc::new(1u8);
        v.take()
    }
}

mod val_rc_str {
    use std::rc::Rc;
    trait Take { fn take(self) -> u32; }
    impl Take for &str { fn take(self) -> u32 { 1 } }
    impl<T: ?Sized> Take for Rc<T> { fn take(self) -> u32 { 2 } }
    pub fn call() -> u32 {
        let  v: Rc<str> = Rc::from("a");
        v.take()
    }
}

fn main() {}
