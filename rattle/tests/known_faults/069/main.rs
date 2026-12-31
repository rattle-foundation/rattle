unsafe fn grow(p: *mut Vec<u8>) -> usize { unsafe { (*p).push(9); (*p).len() - 1 } }
#[allow(dangerous_implicit_autorefs)]
fn main() -> u8 { let mut v = Vec::with_capacity(1); v.push(1u8); let p = &raw mut v; unsafe { (*p)[grow(p)] } }
