// KFB-066 (THREAT_MODEL_DETAILS.md:356), Rust dialect: moving a field out of a `Box` frees the box, so a raw pointer
// to another field dangles. A same-sized allocation afterwards makes the dangling read visible.
struct P {
    a: Vec<u8>,
    b: u64,
}

fn addr(p: &P) -> *const u64 {
    &p.b
}

fn rattle_main() -> u8 {
    let bx = Box::new(P { a: vec![1], b: 42 });
    let pb = addr(&bx);
    let a = bx.a;
    let filler = Box::new(P { a: vec![2], b: 7 });
    let v = unsafe { *pb };
    let _ = (&a, &filler);
    v as u8
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
