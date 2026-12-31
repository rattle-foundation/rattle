// KFB-033 (THREAT_MODEL_DETAILS.md:323): an empty text from a `Display` impl doesn't reach the writer, so it misses
// that writer's error.
use std::fmt;
struct Empty;

impl fmt::Display for Empty {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("")
    }
}
struct Refuse {
    calls: u8,
}

impl fmt::Write for Refuse {
    fn write_str(&mut self, _s: &str) -> fmt::Result {
        self.calls += 1;
        Err(fmt::Error)
    }
}

fn rattle_main() -> u8 {
    use std::fmt::Write;
    let mut w = Refuse { calls: 0 };
    let failed = if write!(w, "{}", Empty).is_err() { 1 } else { 0 };
    failed * 10 + w.calls
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
