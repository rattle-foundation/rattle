use dep as _;
fn rattle_main() -> u8 { (5i32 == "5".parse().unwrap()) as u8 }

fn main() {
    std::process::exit(rattle_main() as i32);
}
