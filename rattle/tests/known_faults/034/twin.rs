// KFB-034 (THREAT_MODEL_DETAILS.md:324): in a closure that writes through a `&mut` whose variable `p` has no `mut`,
// `&p` is the address of the closure's own copy.
fn rattle_main() -> u8 {
    let mut x: u8 = 0;
    let p = &mut x;
    let outside = &p as *const &mut u8 as usize;
    let mut f = || {
        *p += 1;
        &p as *const &mut u8 as usize
    };
    let inside = f();
    if inside == outside { 1 } else { 0 }
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
