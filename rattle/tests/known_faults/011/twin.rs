fn f() -> u8 { 3 }
fn rattle_main() -> u8 { use dep::*; f() }

fn main() {
    std::process::exit(rattle_main() as i32);
}
