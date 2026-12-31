#[allow(non_camel_case_types)]
struct value;
impl std::fmt::Debug for value { fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result { f.write_str("v") } }
impl Drop for value { fn drop(&mut self) { println!("drop"); } }
fn main() -> u8 { drop(dbg!(value)); 0 }
