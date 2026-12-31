// KFB-030 (THREAT_MODEL_DETAILS.md:320), Rust dialect: a `Display` impl's `fmt` is gathered whole before a writer
// sees it, so a writer that acts on each write (as an indenter does) sees one write in place of several.
use std::fmt;
use std::fmt::Write;

struct Two;

impl fmt::Display for Two {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a")?;
        f.write_str("b")?;
        f.write_str("c")
    }
}

struct Counter {
    calls: u8,
}

impl Write for Counter {
    fn write_str(&mut self, _s: &str) -> fmt::Result {
        self.calls += 1;
        Ok(())
    }
}

fn rattle_main() -> u8 {
    let mut w = Counter { calls: 0 };
    let _ = write!(w, "{}", Two);
    w.calls
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
