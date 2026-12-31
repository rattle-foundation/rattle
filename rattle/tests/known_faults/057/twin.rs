fn main() { let v = vec![1u8, 2]; let i = std::hint::black_box(9usize); let x = v[i]; std::process::exit((x == x) as i32) }
