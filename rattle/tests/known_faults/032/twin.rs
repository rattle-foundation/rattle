use std::sync::atomic::{AtomicU8, Ordering::Relaxed};
static SEEN: AtomicU8 = AtomicU8::new(0);
struct W(&'static [u8]);
impl AsRef<[u8]> for W { fn as_ref(&self) -> &[u8] { SEEN.store(1, Relaxed); self.0 } }
impl AsRef<&'static [u8]> for W { fn as_ref(&self) -> &&'static [u8] { SEEN.store(2, Relaxed); &self.0 } }
fn rattle_main() -> u8 { let w = W(b"a"); let s: &[u8] = b"a"; let _ = s.cmp(w.as_ref()); SEEN.load(Relaxed) }

fn main() {
    std::process::exit(rattle_main() as i32);
}
