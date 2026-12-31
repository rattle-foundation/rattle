dep::define!();
fn rattle_main() -> u8 { println!("mine"); 0 }

fn main() {
    std::process::exit(rattle_main() as i32);
}
