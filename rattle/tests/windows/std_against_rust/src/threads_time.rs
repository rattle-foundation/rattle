// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Threads and time: how long `sleep` and the waits with a limit take, `Instant`, and the order in which things happen.
//! Times are printed as whether they lie between two bounds, wide enough for a busy machine.

use std::sync::mpsc;
use std::sync::{Arc, Condvar, Mutex, RwLock};
use std::thread;
use std::time::{Duration, Instant, SystemTime};

const MS: Duration = Duration::from_millis(1);

fn between(what: &str, took: Duration, low: u64, high: u64) {
    let ok = took >= low as u32 * MS && took <= high as u32 * MS;
    if ok {
        println!("{what}: in bounds");
    } else {
        println!("{what}: {took:?}, not in {low}..{high} ms");
    }
}

fn timed(f: impl FnOnce()) -> Duration {
    let start = Instant::now();
    f();
    start.elapsed()
}

/// The middle of `count` runs, which one slow run does not move.
fn middle(count: usize, mut f: impl FnMut()) -> Duration {
    let mut times: Vec<Duration> = (0..count).map(|_| timed(&mut f)).collect();
    times.sort();
    times[count / 2]
}

fn main() {
    println!("== sleep");
    between("sleep 1 ms", middle(21, || thread::sleep(MS)), 1, 4);
    between("sleep 5 ms", middle(21, || thread::sleep(5 * MS)), 5, 9);
    between("sleep 20 ms", middle(9, || thread::sleep(20 * MS)), 20, 26);
    between("sleep 100 us", middle(21, || thread::sleep(Duration::from_micros(100))), 0, 3);
    between("sleep 0", middle(21, || thread::sleep(Duration::ZERO)), 0, 2);
    between("sleep 1500 ms", timed(|| thread::sleep(1500 * MS)), 1500, 1700);
    thread::yield_now();

    println!("== instant");
    let mut last = Instant::now();
    let mut ordered = true;
    let mut smallest = Duration::from_secs(1);
    for _ in 0..200_000 {
        let now = Instant::now();
        ordered &= now >= last;
        if now > last {
            smallest = smallest.min(now - last);
        }
        last = now;
    }
    println!("ordered {ordered} steps under 1 us {}", smallest < Duration::from_micros(1));
    let a = Instant::now();
    let b = a + 5 * MS;
    println!("{:?} {:?} {:?}", b - a, a.checked_duration_since(b), a.saturating_duration_since(b));
    println!("duration_since earlier {:?}", a.duration_since(b));
    println!("checked {} {}", a.checked_add(Duration::MAX).is_none(), a.checked_sub(Duration::MAX).is_none());
    let wall = SystemTime::now();
    let mono = Instant::now();
    thread::sleep(100 * MS);
    between("wall clock", wall.elapsed().unwrap(), 90, 200);
    between("monotonic", mono.elapsed(), 100, 200);

    println!("== park");
    between("park_timeout 50", timed(|| thread::park_timeout(50 * MS)), 45, 90);
    between("park_timeout 1", middle(9, || thread::park_timeout(MS)), 0, 25);
    thread::current().unpark();
    thread::current().unpark();
    between("park after unpark", timed(|| thread::park()), 0, 5);
    between("one token only", timed(|| thread::park_timeout(30 * MS)), 25, 70);
    let me = thread::current();
    let waker = thread::spawn(move || {
        thread::sleep(30 * MS);
        me.unpark();
    });
    between("woken", timed(|| thread::park_timeout(Duration::from_secs(5))), 20, 500);
    waker.join().unwrap();

    println!("== condvar");
    let pair = Arc::new((Mutex::new(false), Condvar::new()));
    {
        let (lock, cond) = &*pair;
        let mut timed_out = false;
        between("wait_timeout 40", timed(|| {
            let guard = lock.lock().unwrap();
            let (_guard, result) = cond.wait_timeout(guard, 40 * MS).unwrap();
            timed_out = result.timed_out();
        }), 35, 80);
        println!("timed out {timed_out}");
        between("wait_timeout_while", timed(|| {
            let guard = lock.lock().unwrap();
            let (_guard, result) = cond.wait_timeout_while(guard, 40 * MS, |ready| !*ready).unwrap();
            timed_out = result.timed_out();
        }), 35, 80);
        println!("timed out {timed_out}");
    }
    let other = pair.clone();
    let setter = thread::spawn(move || {
        thread::sleep(30 * MS);
        *other.0.lock().unwrap() = true;
        other.1.notify_all();
    });
    {
        let (lock, cond) = &*pair;
        let guard = lock.lock().unwrap();
        let guard = cond.wait_while(guard, |ready| !*ready).unwrap();
        println!("woke {}", *guard);
    }
    setter.join().unwrap();

    println!("== channel");
    let (tx, rx) = mpsc::channel::<u32>();
    between("recv_timeout 40", timed(|| println!("{:?}", rx.recv_timeout(40 * MS))), 35, 80);
    println!("{:?}", rx.try_recv());
    let sender = thread::spawn(move || {
        for n in 0..1000 {
            tx.send(n).unwrap();
        }
    });
    let total: u32 = rx.iter().sum();
    sender.join().unwrap();
    println!("sum {total} then {:?}", rx.recv_timeout(MS));

    println!("== threads");
    let count = Arc::new(Mutex::new(0u64));
    let handles: Vec<_> = (0..64)
        .map(|n| {
            let count = count.clone();
            thread::spawn(move || {
                for _ in 0..1000 {
                    *count.lock().unwrap() += 1;
                }
                n * 2
            })
        })
        .collect();
    let back: u32 = handles.into_iter().map(|h| h.join().unwrap()).sum();
    println!("{back} {}", *count.lock().unwrap());
    let lock = RwLock::new(5);
    {
        let a = lock.read().unwrap();
        let b = lock.read().unwrap();
        println!("readers {} {} writer refused {}", *a, *b, lock.try_write().is_err());
    }
    *lock.write().unwrap() += 1;
    println!("written {}", *lock.read().unwrap());
    let named = thread::Builder::new().name("worker é".to_string()).spawn(|| thread::current().name().map(str::to_string)).unwrap();
    println!("name {:?}", named.join().unwrap());
    println!("main name {:?}", thread::current().name());
    println!("parallel {}", thread::available_parallelism().map(|n| n.get() >= 1).unwrap_or(false));
    let ids = thread::spawn(|| thread::current().id()).join().unwrap();
    println!("ids differ {}", ids != thread::current().id());
    let mut data = vec![1, 2, 3];
    thread::scope(|s| {
        s.spawn(|| println!("scoped sees {}", data.len()));
    });
    data.push(4);
    println!("{data:?}");
    let finished = thread::spawn(|| ());
    thread::sleep(50 * MS);
    println!("finished {}", finished.is_finished());
}
