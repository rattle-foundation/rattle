// KFB-029 (THREAT_MODEL_DETAILS.md:319), Rust dialect: an array pattern's variables are dropped from last to first,
// even after a `..`. Each value prints its number when dropped.
struct Loud(u8);

impl Drop for Loud {
    fn drop(&mut self) {
        print!("{} ", self.0);
    }
}

fn main() -> u8 {
    {
        let [.., a, b] = [Loud(1), Loud(2), Loud(3), Loud(4)];
        let _ = (&a, &b);
    }
    0
}
