//! The reactor on Linux: `epoll(7)`, whose wait costs the same however many
//! sockets are idle, where `poll(2)` looks at every one each time.
//!
//! Owns: the epoll instance, the sockets tasks wait on and the `unsafe` for the
//! three system calls. Never absorbs: the wake pipe, which stays in `reactor`.
//! A socket is registered for one event at a time (`EPOLLONESHOT`) and registered
//! anew for each wait, so what is reported is always asked for by a task or left
//! from a wait that was dropped; either way it only makes a task try again. The
//! kernel takes out a socket that is closed.

// Here and not at the `mod`: test.sh asks rustc which files it read, and a file that no `mod` leads to is an error.
#![cfg(target_os = "linux")]

use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::os::fd::{AsRawFd, OwnedFd};
use std::task::Waker;
use std::time::{Duration, Instant};

use crate::reactor::{milliseconds, Interest, Notify, Raw};

/// `O_CLOEXEC`, which `epoll_create1` takes as its flag: the descriptor does not survive an `exec`.
#[cfg(not(any(target_arch = "sparc", target_arch = "sparc64")))]
const EPOLL_CLOEXEC: i32 = 0x80000;
#[cfg(any(target_arch = "sparc", target_arch = "sparc64"))]
const EPOLL_CLOEXEC: i32 = 0x400000;
const EPOLL_CTL_ADD: i32 = 1;
const EPOLL_CTL_MOD: i32 = 3;
const EBADF: i32 = 9;
const EPOLLIN: u32 = 0x1;
const EPOLLOUT: u32 = 0x4;
const EPOLLONESHOT: u32 = 1 << 30;
/// How many events one wait takes.
const EVENTS: usize = 128;

/// The three calls. Two ways to make them, with the same interface: rustc's standard library has no `epoll`, so
/// there they are the C library's; Rattle's has Linux's system calls, each with a contract, so there this crate
/// declares no foreign function and a proof takes none on trust. `target_env` is empty in Rattle's build for
/// Linux and in no build of rustc that has a standard library.
#[cfg(not(target_env = ""))]
mod sys {
    use std::io;
    use std::os::fd::{FromRawFd, OwnedFd, RawFd};

    use super::EVENTS;

    /// `struct epoll_event`. The kernel packs it on x86-64 only: there `data` starts at byte 4 and the record has 12
    /// bytes, elsewhere `data` starts at byte 8 and it has 16. Rattle refuses a packed struct with a field that would
    /// lie off its alignment, so on x86-64 `data` is written as its two halves, the low one first, which is how that
    /// processor stores a `u64`.
    #[repr(C)]
    #[derive(Clone, Copy)]
    pub(super) struct Event {
        events: u32,
        pub(super) data: Data,
    }

    #[cfg(target_arch = "x86_64")]
    pub(super) type Data = [u32; 2];
    #[cfg(not(target_arch = "x86_64"))]
    pub(super) type Data = u64;

    #[cfg(target_arch = "x86_64")]
    pub(super) fn data_of(value: u64) -> Data {
        [value as u32, (value >> 32) as u32]
    }
    #[cfg(not(target_arch = "x86_64"))]
    pub(super) fn data_of(value: u64) -> Data {
        value
    }

    #[cfg(target_arch = "x86_64")]
    pub(super) fn value_of(data: Data) -> u64 {
        u64::from(data[0]) | u64::from(data[1]) << 32
    }
    #[cfg(not(target_arch = "x86_64"))]
    pub(super) fn value_of(data: Data) -> u64 {
        data
    }

    unsafe extern "C" {
        fn epoll_create1(flags: i32) -> i32;
        fn epoll_ctl(epoll: i32, what: i32, fd: i32, event: *mut Event) -> i32;
        fn epoll_wait(epoll: i32, events: *mut Event, count: i32, timeout_ms: i32) -> i32;
        /// Where the C library keeps this thread's `errno` (glibc and musl).
        fn __errno_location() -> *const i32;
    }

    /// The error of the call that just failed. Not `io::Error::last_os_error`, which Rattle's standard library does
    /// not have on Linux.
    fn last_error() -> io::Error {
        // SAFETY: the address is that of this thread's `errno`, which lives as long as the thread.
        io::Error::from_raw_os_error(unsafe { *__errno_location() })
    }

    pub(super) fn create(flags: i32) -> io::Result<OwnedFd> {
        // SAFETY: the call takes a flag and gives a new descriptor or -1.
        let fd = unsafe { epoll_create1(flags) };
        if fd < 0 {
            return Err(last_error());
        }
        // SAFETY: `fd` was just opened and nothing else holds it.
        Ok(unsafe { OwnedFd::from_raw_fd(fd) })
    }

    /// `epoll_ctl` with `what`, which is `EPOLL_CTL_ADD` or `EPOLL_CTL_MOD`; the event's data is `fd`.
    pub(super) fn control(epoll: RawFd, what: i32, fd: RawFd, events: u32) -> io::Result<()> {
        let mut event = Event { events, data: data_of(fd as u64) };
        // SAFETY: `event` is a live record that the call reads and keeps no pointer to; a descriptor that is
        // not open is refused.
        let result = unsafe { epoll_ctl(epoll, what, fd, &mut event) };
        if result < 0 { Err(last_error()) } else { Ok(()) }
    }

    /// Room for what one wait reports.
    pub(super) struct Events([Event; EVENTS]);

    impl Events {
        pub(super) fn new() -> Events {
            Events([Event { events: 0, data: data_of(0) }; EVENTS])
        }

        /// Waits, and says how many events were written.
        pub(super) fn wait(&mut self, epoll: RawFd, timeout_ms: i32) -> io::Result<usize> {
            // SAFETY: the array is live and exclusively borrowed and has that many records, which the call writes
            // from the first on, as many as it returns, and keeps no pointer to.
            let count = unsafe { epoll_wait(epoll, self.0.as_mut_ptr(), EVENTS as i32, timeout_ms) };
            if count < 0 { Err(last_error()) } else { Ok(count as usize) }
        }

        /// The data of event `at` and what it is ready for.
        pub(super) fn get(&self, at: usize) -> (u64, u32) {
            (value_of(self.0[at].data), self.0[at].events)
        }
    }
}

#[cfg(target_env = "")]
mod sys {
    use std::io;
    use std::os::fd::{FromRawFd, OwnedFd, RawFd};
    use std::os::linux;

    use super::{EPOLL_CTL_ADD, EVENTS};

    /// `struct epoll_event` as x86-64 has it, which is the one processor that Rattle builds for: `events` in the
    /// first 4 bytes and `data` in the 8 after them, each with its low byte first.
    const RECORD: usize = 12;

    fn error(answer: isize) -> io::Error {
        io::Error::from_raw_os_error(-(answer as i32))
    }

    pub(super) fn create(flags: i32) -> io::Result<OwnedFd> {
        let answer = linux::epoll_create1(flags as u32);
        if answer < 0 {
            return Err(error(answer));
        }
        // SAFETY: the descriptor was just opened and nothing else holds it.
        Ok(unsafe { OwnedFd::from_raw_fd(answer as i32) })
    }

    /// `epoll_ctl` with `what`, which is `EPOLL_CTL_ADD` or `EPOLL_CTL_MOD`; the event's data is `fd`.
    pub(super) fn control(epoll: RawFd, what: i32, fd: RawFd, events: u32) -> io::Result<()> {
        let mut record = [0u8; RECORD];
        record[..4].copy_from_slice(&events.to_le_bytes());
        record[4..].copy_from_slice(&(fd as u64).to_le_bytes());
        // Each call has its own number for the operation, which its contract names.
        let answer = if what == EPOLL_CTL_ADD {
            linux::epoll_ctl_add(epoll as u32, 1, fd as u32, Some(&record))
        } else {
            linux::epoll_ctl_mod(epoll as u32, 3, fd as u32, Some(&record))
        };
        if answer < 0 { Err(error(answer)) } else { Ok(()) }
    }

    /// Room for what one wait reports.
    pub(super) struct Events([u8; EVENTS * RECORD]);

    impl Events {
        pub(super) fn new() -> Events {
            Events([0; EVENTS * RECORD])
        }

        /// Waits, and says how many events were written.
        pub(super) fn wait(&mut self, epoll: RawFd, timeout_ms: i32) -> io::Result<usize> {
            let answer = linux::epoll_wait(epoll as u32, &mut self.0, EVENTS as u32, timeout_ms as u32);
            if answer < 0 { Err(error(answer)) } else { Ok(answer as usize) }
        }

        /// The data of event `at` and what it is ready for.
        pub(super) fn get(&self, at: usize) -> (u64, u32) {
            let start = at * RECORD;
            let mut ready = [0u8; 4];
            ready.copy_from_slice(&self.0[start..start + 4]);
            let mut data = [0u8; 8];
            data.copy_from_slice(&self.0[start + 4..start + RECORD]);
            (u64::from_le_bytes(data), u32::from_le_bytes(ready))
        }
    }
}

/// How long a wait lasts at most while some socket could not be given to the kernel (`epoll_ctl` refused it): those
/// are asked again at that pace, as `poll(2)` would, so that a program out of watches (`max_user_watches`) slows
/// down and does not spin.
const UNARMED_WAIT: Duration = Duration::from_millis(10);

pub(crate) struct Reactor {
    epoll: OwnedFd,
    /// When the waits in `unarmed` were last woken.
    retried: Instant,
    /// One-shot: each is woken once, at the first wait its socket is ready in.
    waiting: BTreeMap<(Raw, u64), (Interest, Waker)>,
    /// The waits among them that `epoll_ctl` refused, which the kernel will not report.
    unarmed: BTreeSet<(Raw, u64)>,
    next_key: u64,
}

impl Reactor {
    pub(crate) fn new(notify: &Notify) -> io::Result<Reactor> {
        let epoll = sys::create(EPOLL_CLOEXEC)?;
        let reactor = Reactor { epoll, waiting: BTreeMap::new(), unarmed: BTreeSet::new(), retried: Instant::now(), next_key: 0 };
        reactor.control(EPOLL_CTL_ADD, notify.fd(), EPOLLIN)?;
        Ok(reactor)
    }

    fn control(&self, what: i32, fd: Raw, events: u32) -> io::Result<()> {
        sys::control(self.epoll.as_raw_fd(), what, fd, events)
    }

    /// Asks the kernel again for what the waits on `fd` are for, or sets them aside if it will not.
    fn rearm(&mut self, fd: Raw) {
        let events = self.waiting.range((fd, 0)..=(fd, u64::MAX)).fold(EPOLLONESHOT, |events, (_, (interest, _))| {
            events | if *interest == Interest::Read { EPOLLIN } else { EPOLLOUT }
        });
        if self.control(EPOLL_CTL_MOD, fd, events).or_else(|_| self.control(EPOLL_CTL_ADD, fd, events)).is_err() {
            let places: Vec<(Raw, u64)> = self.waiting.range((fd, 0)..=(fd, u64::MAX)).map(|(place, _)| *place).collect();
            self.unarmed.extend(places);
        }
    }

    /// Wakes `waker` once `fd` is ready for `interest`. The key forgets it.
    pub(crate) fn register(&mut self, fd: Raw, interest: Interest, waker: Waker) -> u64 {
        let key = self.next_key;
        self.next_key += 1;
        self.waiting.insert((fd, key), (interest, waker));
        let events = self.waiting.range((fd, 0)..=(fd, u64::MAX)).fold(EPOLLONESHOT, |events, (_, (interest, _))| {
            events | if *interest == Interest::Read { EPOLLIN } else { EPOLLOUT }
        });
        // The kernel has the socket already if an earlier wait of it was given (the descriptor number is the
        // key, and a closed descriptor is out of the set by itself, even if its number is given out again).
        if let Err(error) = self.control(EPOLL_CTL_MOD, fd, events).or_else(|_| self.control(EPOLL_CTL_ADD, fd, events)) {
            if error.raw_os_error() == Some(EBADF) {
                // Not a descriptor that is open: the task is woken at once, so that its next try says why.
                if let Some((_, waker)) = self.waiting.remove(&(fd, key)) {
                    waker.wake();
                }
            } else {
                // No watches left, or no memory: asked again at a slow pace (`UNARMED_WAIT`).
                self.unarmed.insert((fd, key));
            }
        }
        key
    }

    pub(crate) fn forget(&mut self, fd: Raw, key: u64) {
        self.waiting.remove(&(fd, key));
        self.unarmed.remove(&(fd, key));
    }

    /// Sockets waited on, for tests.
    pub(crate) fn len(&self) -> usize {
        self.waiting.len()
    }

    pub(crate) fn clear(&mut self) {
        self.waiting.clear();
        self.unarmed.clear();
    }

    /// Waits up to `timeout` (`None`: until something happens) and returns
    /// the wakers of the sockets that became ready, for reading or writing: a
    /// task whose side is not ready waits again. A waker from another thread
    /// ends the wait through `notify`.
    pub(crate) fn wait(&mut self, timeout: Option<Duration>, notify: &Notify) -> Vec<Waker> {
        let mut events = sys::Events::new();
        let timeout = if self.unarmed.is_empty() { timeout } else { Some(timeout.map_or(UNARMED_WAIT, |timeout| timeout.min(UNARMED_WAIT))) };
        let count = match events.wait(self.epoll.as_raw_fd(), milliseconds(timeout)) {
            Ok(count) => count,
            Err(error) => {
                notify.stop_waiting(true);
                if error.kind() == io::ErrorKind::Interrupted {
                    return Vec::new();
                }
                // A failed wait wakes every socket: each retries and sees why.
                self.unarmed.clear();
                return std::mem::take(&mut self.waiting).into_values().map(|(_, waker)| waker).collect();
            }
        };
        let mut written = false;
        let mut woken = Vec::new();
        for at in 0..count {
            let (data, ready) = events.get(at);
            let fd = data as Raw;
            written |= fd == notify.fd();
            // As `poll(2)` was read: what a wait on the other side is for says nothing here, and an error or a
            // hang-up is ready for both.
            let places: Vec<(Raw, u64)> = self
                .waiting
                .range((fd, 0)..=(fd, u64::MAX))
                .filter(|(_, (interest, _))| ready & !if *interest == Interest::Read { EPOLLOUT } else { EPOLLIN } != 0)
                .map(|(place, _)| *place)
                .collect();
            woken.extend(places.into_iter().filter_map(|place| self.waiting.remove(&place)).map(|(_, waker)| waker));
            // The kernel reported it once and keeps it quiet now (EPOLLONESHOT): what still waits on it is asked again.
            if self.waiting.range((fd, 0)..=(fd, u64::MAX)).next().is_some() && fd != notify.fd() {
                self.rearm(fd);
            }
        }
        notify.stop_waiting(written);
        if !self.unarmed.is_empty() && self.retried.elapsed() >= UNARMED_WAIT {
            self.retried = Instant::now();
            for place in std::mem::take(&mut self.unarmed) {
                woken.extend(self.waiting.remove(&place).map(|(_, waker)| waker));
            }
        }
        woken
    }
}

#[cfg(test)]
mod tests {
    use std::io::Write;
    use std::os::unix::net::UnixStream;

    use super::*;

    /// The kernel's record: 12 bytes with `data` at 4 on x86-64, 16 bytes with `data` at 8 elsewhere.
    #[cfg(not(target_env = ""))]
    #[test]
    fn an_event_is_laid_out_as_the_kernel_lays_it_out() {
        let (size, data) = if cfg!(target_arch = "x86_64") { (12, 4) } else { (16, 8) };
        let event = sys::Events::new();
        assert_eq!(event.get(0), (0, 0));
        assert_eq!(std::mem::size_of::<sys::Event>(), size);
        let event: sys::Event = unsafe { std::mem::zeroed() };
        assert_eq!(&event.data as *const sys::Data as usize - &event as *const sys::Event as usize, data);
        assert_eq!(sys::value_of(sys::data_of(0x0102_0304_0506_0708)), 0x0102_0304_0506_0708);
    }

    /// The calls themselves, both ways to make them: what is registered is what a wait gives back, and each
    /// refusal is the error that `epoll_ctl(2)` names.
    #[test]
    fn the_kernel_gives_back_what_was_registered() {
        let epoll = sys::create(EPOLL_CLOEXEC).unwrap();
        let epoll = epoll.as_raw_fd();
        let (near, mut far) = UnixStream::pair().unwrap();
        let fd = near.as_raw_fd();
        let mut events = sys::Events::new();

        assert_eq!(sys::control(epoll, EPOLL_CTL_MOD, fd, EPOLLIN).unwrap_err().raw_os_error(), Some(2), "ENOENT");
        sys::control(epoll, EPOLL_CTL_ADD, fd, EPOLLIN).unwrap();
        assert_eq!(sys::control(epoll, EPOLL_CTL_ADD, fd, EPOLLIN).unwrap_err().raw_os_error(), Some(17), "EEXIST");
        assert_eq!(sys::control(epoll, EPOLL_CTL_ADD, -1, EPOLLIN).unwrap_err().raw_os_error(), Some(EBADF));
        assert_eq!(events.wait(epoll, 0).unwrap(), 0, "nothing was written yet");

        far.write_all(b"x").unwrap();
        assert_eq!(events.wait(epoll, 10_000).unwrap(), 1);
        assert_eq!(events.get(0), (fd as u64, EPOLLIN));

        sys::control(epoll, EPOLL_CTL_MOD, fd, EPOLLOUT).unwrap();
        assert_eq!(events.wait(epoll, -1).unwrap(), 1);
        assert_eq!(events.get(0), (fd as u64, EPOLLOUT));
    }
}
