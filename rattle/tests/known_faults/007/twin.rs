trait Fun { type R; }
impl<R> Fun for fn() -> R { type R = R; }
type Never = <fn() -> ! as Fun>::R;
trait Name { fn name() -> u8; }
impl Name for () { fn name() -> u8 { 1 } }
impl Name for Never { fn name() -> u8 { 2 } }
fn f<T: Name>() -> Result<T, u8> { Err(T::name()) }
fn g() -> Result<(), u8> { f()?; Ok(()) }
fn rattle_main() -> u8 { match g() { Ok(()) => 0, Err(n) => n } }

fn main() {
    std::process::exit(rattle_main() as i32);
}
