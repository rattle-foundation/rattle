unsafe fn g() {}
fn main() -> u8 { std::mem::size_of_val(&g) as u8 }
