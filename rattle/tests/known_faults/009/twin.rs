// KFB-009 (THREAT_MODEL_DETAILS.md:299): a path such as `<&str>::name` runs the target's method in place of a
// trait's for the reference.
trait Name {
    fn len(&self) -> usize;
}

impl Name for &str {
    fn len(&self) -> usize {
        99
    }
}

fn rattle_main() -> u8 {
    let s: &str = "abc";
    <&str>::len(&s) as u8
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
