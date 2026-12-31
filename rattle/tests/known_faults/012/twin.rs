// KFB-012 (THREAT_MODEL_DETAILS.md:302), Rust dialect: the type expected of a call such as `map` is also expected of
// its closure's body, so where a `Deref` coercion follows a generic call there, the call's argument can be coerced in
// place of its result, and the generic function runs at another type.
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
    let v: Option<&u8> = Some(&w).map(|x| pick(x));
    match v {
        Some(n) => *n,
        None => 0,
    }
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
