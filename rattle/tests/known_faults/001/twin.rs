// KFB-001 (THREAT_MODEL_DETAILS.md:291; tests/dialect/README.md "Gotchas in lookup"): a call can pick another
// method, since the library has other methods than the usual one. `Vec::try_push` is the library's, not ours.
trait TryPush {
    fn try_push(&mut self, value: u8) -> u8;
}

impl TryPush for Vec<u8> {
    fn try_push(&mut self, value: u8) -> u8 {
        value + 1
    }
}

fn rattle_main() -> u8 {
    let mut v: Vec<u8> = Vec::new();
    let _ = v.try_push(7);
    v.len() as u8
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
