// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Neither operand has a type yet, and one of the types has two that it compares with.

mod told_later {
    use std::cmp::Ordering;
    struct Own(u8);
    impl Default for Own {
        fn default() -> Own {
            Own(0)
        }
    }
    impl PartialEq<Own> for u8 {
        fn eq(&self, _: &Own) -> bool {
            print!("own eq, ");
            false
        }
    }
    impl PartialOrd<Own> for u8 {
        fn partial_cmp(&self, _: &Own) -> Option<Ordering> {
            print!("own order, ");
            Some(Ordering::Less)
        }
    }
    fn take(_: Own) {}
    fn take_ref(_: &Own) {}
    pub fn run() {
        let y = Default::default();
        println!("{}", 5u8 < y);
        take(y);
        let y = Default::default();
        println!("{}", 5u8 == y);
        take(y);
        let y = Default::default();
        println!("{}", &5u8 != &y);
        take_ref(&y);
        let y = Default::default();
        let b = 5u8 >= y;
        let _: u8 = y;
        println!("{b}");
        let mut o = None;
        for _ in 0..2 {
            if let Some(y) = &o {
                println!("{}", 5u8 < *y);
            }
            o = Some(Own(1));
        }
        let mut o = None;
        for _ in 0..2 {
            if let Some(ref y) = o {
                println!("{}", &5u8 == y);
            }
            o = Some(6);
        }
        let y;
        {
            let z = Default::default();
            println!("{}", 7u8 > z);
            y = z;
        }
        take(y);
    }
}

mod told_by_forms {
    use std::ops::Deref;
    #[derive(PartialEq, PartialOrd)]
    struct A(u8);
    struct B(A);
    impl Deref for B {
        type Target = A;
        fn deref(&self) -> &A {
            print!("deref ");
            &self.0
        }
    }
    pub fn run() {
        let f = |x: &str, y| x == y;
        println!("{}", f("a", "a"));
        let f = |x: &str, y| x < y;
        println!("{}", f("a", "b"));
        let s = String::from("b");
        let f = |x: &str, y| x < y;
        println!("{}", f("a", &s));
        let f = |x: String, y| x == y;
        println!("{}", f("a".into(), String::from("a")));
        let f = |x: &A, y| x < y;
        println!("{}", f(&A(1), &A(2)));
        let b = B(A(4));
        let f = |x: &A, y| x < y;
        println!("{}", f(&A(1), &b));
        let f = |x: &&A, y| x < y;
        println!("{}", f(&&A(1), &&A(0)));
        let f = |x: Option<&A>, y| x < y;
        println!("{}", f(None, Some(&A(0))));
    }
}

mod told_by_closure {
    use std::cell::RefCell;
    use std::cmp::Ordering;
    use std::rc::Rc;
    trait Shape {
        fn area(&self) -> u32;
    }
    struct Sq(u32);
    struct Rect(u32, u32);
    impl Shape for Sq {
        fn area(&self) -> u32 {
            print!("sq ");
            self.0 * self.0
        }
    }
    impl Shape for Rect {
        fn area(&self) -> u32 {
            print!("rect ");
            self.0 * self.1
        }
    }
    fn id<T>(t: T) -> T {
        print!("{} ", size_of_val(&t));
        t
    }
    #[derive(PartialEq, PartialOrd)]
    struct S2(u8);
    pub fn run() {
        let rc = RefCell::new(4);
        println!("{}", rc < RefCell::new(5));
        println!("{}", Rc::new(3) < id(Rc::new(4)));
        let xs = [1u8, 2, 3];
        let p0: *const u8 = &xs[0];
        println!("{}", p0 < &xs[1]);
        println!("{}", p0 <= id(&xs[0]));
        println!("{}", p0 < xs.as_ptr_range().end);
        let f: fn(u8) -> u8 = |x| x;
        println!("{}", f == id(f));
        println!("{}", Some(Box::new(3)) < id(Some(Box::new(4))));
        println!(
            "{:?}",
            Rc::new(S2(1)).partial_cmp(&Rc::new(S2(0))) == Some(Ordering::Greater)
        );
    }
}

pub fn run() {
    told_later::run();
    told_by_forms::run();
    told_by_closure::run();
}
