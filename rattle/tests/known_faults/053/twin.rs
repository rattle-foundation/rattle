macro_rules! m { () => { 1 } }
macro_rules! again { () => { #[macro_use] mod a { macro_rules! m { () => { 2 } } } } }
again!();
fn rattle_main() -> u8 { m!() }

fn main() {
    std::process::exit(rattle_main() as i32);
}
