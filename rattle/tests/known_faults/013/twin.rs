// KFB-013 (THREAT_MODEL_DETAILS.md:303), Rust dialect: the type expected of a closure's own call decides its
// unwritten parameters, so the argument is coerced in place of the result and a generic function runs at another type.
trait Tell {
    fn tell(&self) -> u8;
}

impl Tell for &u8 {
    fn tell(&self) -> u8 {
        1
    }
}

impl Tell for &Box<u8> {
    fn tell(&self) -> u8 {
        2
    }
}

fn pick<T: Tell>(x: T) -> T {
    print!("{} ", x.tell());
    x
}

fn rattle_main() -> u8 {
    let w: Box<u8> = Box::new(7);
    let s: &u8 = (|x| pick(x))(&w);
    *s
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
