fn rattle_main() -> u8 {
    println!("{}", stringify!(a+b));
    println!("{}", stringify!(x . y :: z < u8 > ( ) ;));
    println!("{}", stringify!(& 'a mut T, # [a], $));
    println!("{}", stringify!(fn aaaaaaaaaaaaaaaaaaaaaaaaaa(bbbbbbbbbbbbbbbbbbbbbbbbbbbb: u8, cccccccccccccccccccccccccc: u8, ddddddddddddddddddd: u8) { eeeeeeeeeeeeee }));
    0
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
