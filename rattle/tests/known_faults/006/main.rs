#[repr(transparent)]
#[derive(Clone, Copy)]
struct W(u64);
#[inline(never)]
fn f(x: W) -> u64 { x.0 }
fn main() -> u8 { let g: fn(u64) -> u64 = unsafe { std::mem::transmute(f as fn(W) -> u64) }; g(7) as u8 }
