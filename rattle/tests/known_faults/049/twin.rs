use std::sync::atomic::{AtomicU8, Ordering::SeqCst};
static LOG: AtomicU8 = AtomicU8::new(0);
fn log(n: u8) { LOG.store(LOG.load(SeqCst) * 10 + n, SeqCst); }
struct D(u8);
impl Drop for D { fn drop(&mut self) { if self.0 != 0 { log(self.0) } } }
fn rattle_main() -> u8 {
    { let p = (D(0), D(1)); let f = move || { let _x = &p.0; }; f(); drop(f); log(2); }
    LOG.load(SeqCst)
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
