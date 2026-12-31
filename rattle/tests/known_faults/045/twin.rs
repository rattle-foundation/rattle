// KFB-045 (THREAT_MODEL_DETAILS.md:335), Rattle dialect: core's silent assertions don't use a variable that only their
// format string names, so a `move` closure around one doesn't capture it, and it is dropped later.
use std::fmt;

struct Loud(u8);

impl Drop for Loud {
    fn drop(&mut self) {
        print!("drop{} ", self.0);
    }
}

impl fmt::Display for Loud {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

fn rattle_main() -> u8 {
    let l = Loud(1);
    let f = move || {
        core::assert!(true, "{l}");
    };
    f();
    drop(f);
    print!("after ");
    0
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
