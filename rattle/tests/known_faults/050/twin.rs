// KFB-050 (THREAT_MODEL_DETAILS.md), Rust dialect: a closure passed inside `Some(..)` or `Box::new(..)` is only
// `FnOnce` if the callee's bound says so; if the callee gives it back, calling it drops its captures early.
struct Loud(u8);

impl Drop for Loud {
    fn drop(&mut self) {
        print!("drop{} ", self.0);
    }
}

fn give<F: FnOnce() -> u8>(f: Option<F>) -> Option<F> {
    f
}

fn hold<F: FnOnce() -> u8>(f: Box<F>) -> Box<F> {
    f
}

fn rattle_main() -> u8 {
    {
        let l = Loud(1);
        if let Some(f) = give(Some(move || { let _x = &l; print!("call "); 0 })) {
            f();
            print!("after ");
        }
    }
    {
        let l = Loud(2);
        let f = hold(Box::new(move || { let _x = &l; print!("call "); 0 }));
        f();
        print!("after ");
    }
    0
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
