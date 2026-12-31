// KFB-041 (THREAT_MODEL_DETAILS.md:331), Rust dialect: a cast between raw pointers doesn't give `_` the other side's
// target, so later code can decide it, and a read can have another size.
fn rattle_main() -> u8 {
    let x: u32 = 0x0102_0304;
    let p: *const u32 = &x;
    let q = p as *const _;
    let v = unsafe { q.read() };
    let small: u8 = (v % 256) as u8;
    let bytes = core::mem::size_of_val(&v) as u8;
    small + bytes * 100
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
