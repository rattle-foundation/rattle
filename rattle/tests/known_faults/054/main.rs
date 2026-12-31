macro_rules! k { (gen) => { 1 }; ($t:tt) => { 2 } }
fn main() -> u8 { k!(r#gen) }
