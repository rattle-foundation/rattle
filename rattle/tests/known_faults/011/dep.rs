mod a { pub fn f() -> u8 { 1 } }
mod b { pub fn f() -> u8 { 2 } }
pub use a::*;
pub use b::*;
