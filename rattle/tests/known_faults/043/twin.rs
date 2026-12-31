// KFB-043 (THREAT_MODEL_DETAILS.md:333), Rust dialect: a `move` closure doesn't capture a value that it only matches
// by an arm like `_ | None`, where `_` comes first, so that value drops later, with its first owner.
struct Loud(u8);

impl Drop for Loud {
    fn drop(&mut self) {
        print!("drop{} ", self.0);
    }
}

fn rattle_main() -> u8 {
    let o: Option<Loud> = Some(Loud(1));
    let f = move || match o {
        _ | None => {}
    };
    f();
    drop(f);
    print!("after ");
    0
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
