mod m {
    use std::clone::Clone as Debug;
    #[derive(Debug)]
    pub struct S(pub u8);
}
fn dup<T: Clone>(x: &T) -> T { x.clone() }
fn rattle_main() -> u8 { let s = m::S(3); dup(&s).0 }

fn main() {
    std::process::exit(rattle_main() as i32);
}
