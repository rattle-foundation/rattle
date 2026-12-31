unsafe fn g() {}
fn rattle_main() -> u8 { std::mem::size_of_val(&g) as u8 }

fn main() {
    std::process::exit(rattle_main() as i32);
}
