macro_rules! m { () => { 1 } }
macro_rules! again { () => { #[macro_use] mod a { macro_rules! m { () => { 2 } } } } }
again!();
fn main() -> u8 { m!() }
