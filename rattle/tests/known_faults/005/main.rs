struct W(#[allow(dead_code)] u8);
#[inline(never)]
fn other() -> fn(u8) -> W { W }
fn main() -> u8 { let a: fn(u8) -> W = W; (a == other()) as u8 }
