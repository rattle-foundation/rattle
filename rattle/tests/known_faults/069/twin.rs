unsafe fn grow(p: *mut Vec<u8>) -> usize { unsafe { (*p).push(9); (*p).len() - 1 } }
#[allow(dangerous_implicit_autorefs)]
fn rattle_main() -> u8 { let mut v = Vec::with_capacity(1); v.push(1u8); let p = &raw mut v; unsafe { (*p)[grow(p)] } }

fn main() {
    std::process::exit(rattle_main() as i32);
}
