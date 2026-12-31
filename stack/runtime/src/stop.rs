//! Waiting for the system to ask the program to stop: `SIGTERM` and `SIGINT` on Unix, the console's
//! Ctrl-C, Ctrl-Break, close, log-off and shutdown events on Windows.
//!
//! Call [`hold`] first in `main`, before any thread is started. From then on the request no longer ends
//! the program; it stays pending until [`Stop::wait`] takes it, and the program ends itself in order
//! (with `server`: `Stopper::stop_after`). On Unix a thread inherits the blocked signals of the thread that
//! started it, so a thread started before `hold` can still be ended by one, and so does a child process.
//! This also works for the first process of a container, which a signal that it leaves at its default
//! does not end.
//!
//! Built with Rattle on Linux, [`hold`] fails once a thread was started (`std::signal`); built with rustc it
//! succeeds then, and the earlier thread can still be ended by the signal.
//!
//! What it does not promise: a second request while the program winds down does nothing (a Unix signal
//! stays blocked), so give the wind-down a deadline; and Windows ends the process about 5 seconds after
//! a close event, whatever the program does.

use std::io;

/// What [`hold`] gives: the right to wait for the request.
pub struct Stop(system::Held);

/// Holds back the request to stop, for [`Stop::wait`].
pub fn hold() -> io::Result<Stop> {
    Ok(Stop(system::hold()?))
}

impl Stop {
    /// Waits until the program is asked to stop, and gives the signal number (Unix) or the console
    /// event (Windows).
    pub fn wait(&self) -> io::Result<i32> {
        system::wait(&self.0)
    }
}

// rustc's standard library cannot hold a signal back, so there this is the C library; Rattle's can, with
// contracts for its system calls. `target_env` is empty in Rattle's build for Linux only (see `epoll`).
#[cfg(all(target_os = "linux", target_env = ""))]
mod system {
    use std::io;
    use std::signal::{Signal, Signals};

    pub(super) type Held = Signals;

    /// Blocks the two signals and opens a descriptor that gives them. It fails once a thread was started.
    pub(super) fn hold() -> io::Result<Held> {
        Signals::new(&[Signal::Interrupt, Signal::Terminate])
    }

    pub(super) fn wait(held: &Held) -> io::Result<i32> {
        Ok(held.wait()?.number() as i32)
    }
}

#[cfg(all(unix, not(all(target_os = "linux", target_env = ""))))]
mod system {
    use std::io;

    /// Nothing is kept: the signals are named again for each wait.
    pub(super) struct Held;

    /// Room for a `sigset_t`: 128 bytes with glibc and musl, 4 on macOS. Only the four functions below
    /// look inside.
    #[repr(C)]
    struct Set {
        words: [u64; 16],
    }

    // 0 on Linux and Android; 1 on macOS, the BSDs, illumos, and on Linux for MIPS.
    #[cfg(all(any(target_os = "linux", target_os = "android"), not(any(target_arch = "mips", target_arch = "mips64"))))]
    const SIG_BLOCK: i32 = 0;
    #[cfg(not(all(any(target_os = "linux", target_os = "android"), not(any(target_arch = "mips", target_arch = "mips64")))))]
    const SIG_BLOCK: i32 = 1;
    const SIGINT: i32 = 2;
    const SIGTERM: i32 = 15;

    unsafe extern "C" {
        fn sigemptyset(set: *mut Set) -> i32;
        fn sigaddset(set: *mut Set, signal: i32) -> i32;
        fn pthread_sigmask(how: i32, set: *const Set, old: *mut Set) -> i32;
        fn sigwait(set: *const Set, signal: *mut i32) -> i32;
    }

    fn requests() -> io::Result<Set> {
        let mut set = Set { words: [0; 16] };
        // SAFETY: `set` is a live `repr(C)` block that is at least as large and as aligned as `sigset_t`,
        // and the three calls write inside it only and keep no pointer.
        let built = unsafe { sigemptyset(&mut set) == 0 && sigaddset(&mut set, SIGINT) == 0 && sigaddset(&mut set, SIGTERM) == 0 };
        if built { Ok(set) } else { Err(io::Error::other("cannot build the set of signals")) }
    }

    pub(super) fn hold() -> io::Result<Held> {
        let set = requests()?;
        // SAFETY: `set` was made above; a null `old` asks for nothing back.
        match unsafe { pthread_sigmask(SIG_BLOCK, &set, std::ptr::null_mut()) } {
            0 => Ok(Held),
            error => Err(io::Error::from_raw_os_error(error)),
        }
    }

    pub(super) fn wait(_: &Held) -> io::Result<i32> {
        let set = requests()?;
        let mut signal = 0;
        // SAFETY: `set` was made above and `signal` is a live `int`; `sigwait` writes it and keeps nothing.
        match unsafe { sigwait(&set, &mut signal) } {
            0 => Ok(signal),
            error => Err(io::Error::from_raw_os_error(error)),
        }
    }
}

#[cfg(windows)]
mod system {
    use std::io;
    use std::sync::atomic::{AtomicU32, Ordering};
    use std::time::Duration;

    pub(super) struct Held;

    /// The event that asked, plus one; 0 while nothing has.
    static ASKED: AtomicU32 = AtomicU32::new(0);

    const CTRL_CLOSE_EVENT: u32 = 2;

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn SetConsoleCtrlHandler(handler: Option<extern "system" fn(u32) -> i32>, add: i32) -> i32;
    }

    /// Windows calls this on a thread of its own.
    pub(crate) extern "system" fn asked(event: u32) -> i32 {
        ASKED.store(event.saturating_add(1), Ordering::SeqCst);
        // For close, log-off and shutdown the process is ended when this returns, so it does not: the
        // program winds down meanwhile and ends itself. Windows allows a few seconds.
        if event >= CTRL_CLOSE_EVENT {
            std::thread::sleep(Duration::from_secs(30));
        }
        1
    }

    pub(super) fn hold() -> io::Result<Held> {
        // SAFETY: `asked` has the signature of a `HandlerRoutine`, lives as long as the program and only
        // writes an atomic and sleeps.
        if unsafe { SetConsoleCtrlHandler(Some(asked), 1) } == 0 {
            return Err(io::Error::other("cannot set the console control handler"));
        }
        Ok(Held)
    }

    pub(super) fn wait(_: &Held) -> io::Result<i32> {
        loop {
            match ASKED.swap(0, Ordering::SeqCst) {
                0 => std::thread::sleep(Duration::from_millis(50)),
                event => return Ok((event - 1) as i32),
            }
        }
    }
}

#[cfg(all(test, windows))]
pub(crate) use system::asked;
