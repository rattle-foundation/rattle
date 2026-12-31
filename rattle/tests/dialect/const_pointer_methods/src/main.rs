//! On a `*mut T`, Rust tries the same pointer as a `*const T` last, and there it sees only traits'
//! methods: `*const T`'s own `cast_mut` is not one that a `*mut T` has.

trait Tag {
    fn cast_mut(self) -> *mut i32;
}

impl Tag for *const i32 {
    fn cast_mut(self) -> *mut i32 {
        core::ptr::null_mut()
    }
}

trait Named {
    fn describe(self) -> &'static str;
    fn is_null(self) -> &'static str;
}

impl Named for *const i32 {
    fn describe(self) -> &'static str {
        "the trait's, for *const"
    }

    fn is_null(self) -> &'static str {
        "the trait's, for *const"
    }
}

trait Borrowed {
    fn who(&self) -> &'static str;
}

impl Borrowed for *mut i32 {
    fn who(&self) -> &'static str {
        "for *mut, by reference"
    }
}

trait Taken {
    fn who(self) -> &'static str;
}

impl Taken for *const i32 {
    fn who(self) -> &'static str {
        "for *const, by value"
    }
}

fn main() {
    let mut n = 1;
    let p: *mut i32 = &mut n;
    let q: *const i32 = &n;
    // The trait's: `*mut i32` has no `cast_mut` of its own.
    println!("{}", p.cast_mut().is_null());
    // The pointer's own, which comes before the trait's.
    println!("{}", q.cast_mut().is_null());
    // The trait's, by the last try.
    println!("{}", p.describe());
    // The pointer's own again.
    println!("{}", p.is_null());
    // A borrow comes before the pointer as a `*const`.
    println!("{}", p.who());
    println!("{}", q.who());
}
