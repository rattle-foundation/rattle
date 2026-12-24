// A bound that fixes `T::Item` doesn't stop the derive from asking `Clone` of it. `No` isn't `Clone`,
// so `S` isn't either, and `(&s).clone()` copies the reference, as rustc does.
use std::rc::Rc;

struct No;

#[derive(Clone)]
struct S<T: Iterator<Item = No>>(Rc<T::Item>, T);

// A fixed value with a lifetime deeper inside is not asked its trait.
#[allow(dead_code)]
#[derive(Clone)]
struct Nested<T: Iterator<Item = Vec<&'static str>>>(T, Option<T::Item>);

fn main() {
    let s = S(Rc::new(No), std::iter::empty::<No>());
    let t = (&s).clone();
    println!("{} {}", size_of_val(&t), Rc::strong_count(&s.0));
}
