use std::marker::PhantomPinned;
use std::pin::Pin;
struct S { a: u8, _p: PhantomPinned }
impl S { fn f(self: Pin<&mut Self>) -> u8 { let r: &mut u8 = &mut self.a; *r = 4; *r } }
fn rattle_main() -> u8 { let mut s = Box::pin(S { a: 1, _p: PhantomPinned }); s.as_mut().f() }

fn main() {
    std::process::exit(rattle_main() as i32);
}
