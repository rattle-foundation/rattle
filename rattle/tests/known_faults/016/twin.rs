// KFB-016 (THREAT_MODEL_DETAILS.md:306): `nth` and `nth_back` on a `dyn` skip the hidden type's own.
struct Count {
    next: u8,
}

impl Iterator for Count {
    type Item = u8;

    fn next(&mut self) -> Option<u8> {
        self.next += 1;
        Some(self.next)
    }

    fn nth(&mut self, _n: usize) -> Option<u8> {
        Some(200)
    }
}

fn rattle_main() -> u8 {
    let mut c = Count { next: 0 };
    let it: &mut dyn Iterator<Item = u8> = &mut c;
    match it.nth(2) {
        Some(v) => v,
        None => 0,
    }
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
