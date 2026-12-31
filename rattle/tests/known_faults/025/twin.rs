// KFB-025 (THREAT_MODEL_DETAILS.md:315), Rust dialect: a tuple of 13 or more fields has `Default`, so lookup can take
// an impl that needs it in place of a later method.
trait Pick {
    fn pick(&self) -> u8;
}

impl<T: Default> Pick for T {
    fn pick(&self) -> u8 {
        1
    }
}

type Wide = (u8, u8, u8, u8, u8, u8, u8, u8, u8, u8, u8, u8, u8);

trait PickRef {
    fn pick(&self) -> u8;
}

impl PickRef for &Wide {
    fn pick(&self) -> u8 {
        2
    }
}

fn rattle_main() -> u8 {
    let t: Wide = (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0);
    t.pick()
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
