fn main() -> u8 { let v = vec![1u8, 2]; let i = std::hint::black_box(9usize); let x = *std::vec::at(&v, i); (x == x) as u8 }
