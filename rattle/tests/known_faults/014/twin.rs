trait Name { fn name() -> u8; }
impl Name for u8 { fn name() -> u8 { 1 } }
struct W(u8);
impl Name for W { fn name() -> u8 { 2 } }
impl std::ops::Deref for W { type Target = u8; fn deref(&self) -> &u8 { &self.0 } }
use std::sync::atomic::{AtomicU8, Ordering::Relaxed};
static SEEN: AtomicU8 = AtomicU8::new(0);
trait Id { type Out: ?Sized; }
impl<T: ?Sized> Id for T { type Out = T; }
trait Pass: Sized { fn pass(x: &Self) -> &<Self as Id>::Out; }
impl<T: Name> Pass for T { fn pass(x: &T) -> &T { SEEN.store(T::name(), Relaxed); x } }
fn pass<T: Pass>(x: &T) -> &<T as Id>::Out { T::pass(x) }
fn rattle_main() -> u8 { let w = W(5); let s: &u8 = pass(&w); SEEN.load(Relaxed) * 10 + *s }

fn main() {
    std::process::exit(rattle_main() as i32);
}
