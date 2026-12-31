use std::future::Future;
use std::pin::Pin;
use std::task::{Context, Poll, Waker};
struct F;
impl F { fn poll(&mut self, _: &mut Context<'_>) -> Poll<u8> { Poll::Ready(1) } }
impl Future for F { type Output = u8; fn poll(self: Pin<&mut Self>, _: &mut Context<'_>) -> Poll<u8> { Poll::Ready(2) } }
fn rattle_main() -> u8 {
    let mut b = Box::new(F);
    let mut cx = Context::from_waker(Waker::noop());
    match b.poll(&mut cx) { Poll::Ready(n) => n, Poll::Pending => 9 }
}

fn main() {
    std::process::exit(rattle_main() as i32);
}
