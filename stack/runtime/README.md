# runtime

An async runtime in plain Rust: a single-thread executor with spawned tasks, timers, and non-blocking TCP sockets waited on with `epoll` on Linux and `poll(2)` elsewhere (`WSAPoll` on Windows). Tracking: [#35](https://github.com/rattle-foundation/rattle/issues/35).

| Module | What | Notes |
|---|---|---|
| `executor` | `block_on`, `spawn`, `yield_now`, `JoinHandle`, `JoinError` | `block_on(future)` runs it and every task it spawns on this thread; `handle.await`, `abort()`, `is_finished()` |
| `future` | `join`, `join_all`, `select`, `select_all`, `Either` | Wait for all futures or for the first to finish; `select` and `select_all` drop the losing futures where they wait |
| `time` | `sleep`, `sleep_until`, `timeout`, `Elapsed` | `timeout(d, future).await` gives `Err(Elapsed)` and drops the future where it waits |
| `net` | `TcpListener`, `TcpStream` | `bind`, `accept`, `connect`, `read`, `read_exact`, `read_to_end`, `write`, `write_all`, `shutdown`; `from_std` takes a socket that `std` made (a listener, or a clone of one) and makes it non-blocking, and `TcpStream::into_std` gives it back, blocking again, for code that blocks |

## A first async program

With `cargo rattle` installed, take the source of `runtime`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/runtime
rm src/main.rt
```

Put this into `src/main.rs`, a file of plain Rust, in place of `src/main.rt`:

```rust
use runtime::net::{TcpListener, TcpStream};
use std::time::Duration;

fn main() -> std::io::Result<()> {
    let said = runtime::block_on(async {
        let listener = TcpListener::bind("127.0.0.1:0")?;
        let address = listener.local_addr()?;
        let server = runtime::spawn(async move {
            let (mut stream, _) = listener.accept().await?;
            runtime::sleep(Duration::from_millis(20)).await;
            stream.write_all(b"hello").await
        });
        let mut stream = TcpStream::connect(address).await?;
        let mut said = [0; 16];
        let n = stream.read(&mut said).await?;
        server.await.map_err(|_| std::io::Error::other("lost"))??;
        Ok::<Vec<u8>, std::io::Error>(said[..n].to_vec())
    })?;
    println!("{}", String::from_utf8_lossy(&said));
    Ok(())
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
hello
```

## Tasks

`block_on` owns the runtime for its thread; calling it inside itself panics. `spawn` (only inside `block_on`) starts a task beside the main future. A task runs only when its waker is called, and a waker kept after its task ended wakes nothing, even when a new task takes its place. A panic fails only its own task: its handle gives `Err(JoinError::Panicked(message))`. When `block_on` returns, tasks still running are dropped where they wait and their handles give `Err(JoinError::Cancelled)`, as `abort` does.

A waker may be called from any thread: it writes a byte to a socket pair the runtime waits on, but only while the runtime is waiting.

## Waiting for several futures

`join(a, b)` and `join_all(futures)` wait for every future to finish on this thread without polling finished ones again; `join_all` preserves input order and drops each future as soon as it finishes (`join` drops both when it returns).

`select(a, b)` and `select_all(futures)` return the first future that finishes and **drop the losing futures immediately** where they wait, alternating which branch is polled first after each pending poll, so within one call no branch starves. Each new call polls the first future (for `select_all`, index 0) first: in a loop, put the timer or the stop signal there, or work that is always ready hides it. Because losers are dropped early, only cancel-safe futures should be passed when losing partial work matters:

- **Cancel-safe:** `sleep`, `sleep_until`, `yield_now`, `TcpListener::accept`, `TcpStream::read`, `TcpStream::write`, and `JoinHandle` (dropping a `JoinHandle` lets the spawned task keep running, though this handle's output is dropped).
- **Partial or not cancel-safe:** `TcpStream::read_to_end` (keeps bytes already appended to `out`), `TcpStream::read_exact`, `TcpStream::write_all`, `TcpStream::connect` (leaves the helper thread running and discards its result), `join`, and `join_all`. `timeout`, `select` and `select_all` are cancel-safe only if their branches are.

## Stopping

`stop::hold()` holds back the system's request to stop the program (`SIGTERM` and `SIGINT` on Unix, the console's control events on Windows), and `Stop::wait()` waits for it, so the program can end in order. Call `hold` first in `main`: a thread started before it can still be ended by the signal. On Unix the signals are blocked and taken with `sigwait`, with no handler (built with Rattle on Linux: with `std::signal`, and `hold` then fails once a thread was started), which also works for the first process of a container. [`server`](../server/README.md#stopping-cleanly) has what to do with it.

## Timers and sockets

Timers wait together: three sleeps of 200, 400 and 600 ms end at those times, in that order, in 600 ms in all. A dropped sleep or socket wait leaves nothing registered. Sockets are non-blocking; a read or write that would block waits for `epoll` (on Linux) or `poll(2)` (elsewhere) to report the socket ready. One that is ready at once does not wait, but after 128 socket operations in a row a task lets the timers and the other tasks go on, so a peer that never stops sending can hold neither them nor a `timeout` around the read. Code that computes for long without a socket has to call `yield_now` itself: `timeout` looks at the time only when its future waits. `read_to_end` has no limit of size; read what a stranger sends with `read`, and stop at yours. `connect` runs on a short-lived helper thread, since a blocking connect has no portable non-blocking form in the standard library.

**Proofs.** `cargo rattle prove` proves a program that uses `runtime` on Linux: its code has no undefined behavior (it may still panic), and the crate declares no foreign function there. Under Rattle a thread that ran `block_on` keeps a slot of two words until the program ends, which is never freed; rustc's build has no such slot.

[A first async program](#a-first-async-program) shows both at work.

The crate's `unsafe` code is for the system calls that wait and for [`stop`](#stopping). On Linux the waiting calls are the `epoll` calls, in the `epoll` module. Elsewhere it is `poll(2)`, in the `reactor` module. Built with rustc, both are declared with `unsafe extern "C"`. Built with Rattle for Linux, the crate declares no foreign function: `epoll` and `stop` make the system calls of Rattle's `std`, which have contracts, so a proof takes nothing of this crate on trust. On Windows the call is `WSAPoll` ([Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-wsapoll)), declared with `unsafe extern "system"`. Windows has no socket pair, so the wake pair is a loopback TCP connection that only this process can have made (the accepted peer must be the connector's own address). Windows 10 version 2004 or later: before it, `WSAPoll` never reported a failed non-blocking connect. The runtime does not use it for that, since `connect` runs on a helper thread with a blocking connect, so only the socket calls below are waited on. A closed socket in the set gets `POLLNVAL`, which counts as ready like `POLLERR` and `POLLHUP`, and the task sees the error on its retry. One thread runs one `block_on`; a program that wants several (the [server](../server/README.md)'s async mode runs one on each of a few event-loop threads) starts a thread for each and hands sockets over with `from_std`, and a waker may be called from any of them. Not yet: tasks that move between threads, UDP, Unix sockets, files, or IOCP (the faster way on Windows).
