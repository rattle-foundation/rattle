trait Name { fn name() -> u8; }
impl Name for u8 { fn name() -> u8 { 1 } }
struct W(u8);
impl Name for W { fn name() -> u8 { 2 } }
impl std::ops::Deref for W { type Target = u8; fn deref(&self) -> &u8 { &self.0 } }
use std::sync::atomic::{AtomicU8, Ordering::Relaxed};
static SEEN: AtomicU8 = AtomicU8::new(0);
fn pick<T: Name>(x: &T) -> &T { SEEN.store(T::name(), Relaxed); x }
fn rattle_main() -> u8 { let w = W(9); if &5u8 < pick(&w) { SEEN.load(Relaxed) } else { 99 } }

fn main() {
    std::process::exit(rattle_main() as i32);
}
