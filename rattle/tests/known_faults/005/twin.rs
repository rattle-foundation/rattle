struct W(#[allow(dead_code)] u8);
#[inline(never)]
fn other() -> fn(u8) -> W { W }
fn rattle_main() -> u8 { let a: fn(u8) -> W = W; (a == other()) as u8 }

fn main() {
    std::process::exit(rattle_main() as i32);
}
