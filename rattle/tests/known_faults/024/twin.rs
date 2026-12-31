// KFB-024 (THREAT_MODEL_DETAILS.md:314), in Rattle's Rust dialect (the .rt dialect refuses `impl dyn A + Send`): if `A: Send`, a method of `impl dyn A + Send` can run on a `&dyn A`, since
// they are one type.
trait A: Send {}

struct S;

impl A for S {}

impl dyn A + Send {
    fn which(&self) -> u8 {
        1
    }
}

trait Which {
    fn which(&self) -> u8;
}

impl Which for &dyn A {
    fn which(&self) -> u8 {
        2
    }
}

fn rattle_main() -> u8 {
    let s = S;
    let a: &dyn A = &s;
    a.which()
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
