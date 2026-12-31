macro_rules! k { (gen) => { 1 }; ($t:tt) => { 2 } }
fn rattle_main() -> u8 { k!(r#gen) }

fn main() {
    std::process::exit(rattle_main() as i32);
}
