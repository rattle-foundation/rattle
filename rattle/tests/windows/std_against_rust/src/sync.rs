// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::sync` and `std::thread` under load: each part many times, looking for a hang or a wrong count.

use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::mpsc::{self, RecvTimeoutError, TryRecvError};
use std::sync::{Arc, Barrier, Condvar, LazyLock, Mutex, Once, OnceLock, RwLock};
use std::thread;
use std::time::{Duration, Instant};

fn condvar(round: u64) -> u64 {
    let shared = Arc::new((Mutex::new(Vec::new()), Condvar::new(), Condvar::new()));
    let takers: Vec<_> = (0..4).map(|_| {
        let shared = shared.clone();
        thread::spawn(move || {
            let (queue, ready, room) = &*shared;
            let mut sum = 0;
            loop {
                let mut items = queue.lock().unwrap();
                while items.is_empty() {
                    items = ready.wait(items).unwrap();
                }
                let item: u64 = items.remove(0);
                room.notify_one();
                drop(items);
                if item == 0 {
                    return sum;
                }
                sum += item;
            }
        })
    }).collect();
    let (queue, ready, room) = &*shared;
    for item in (1..=200).map(|n| n + round).chain([0; 4]) {
        let mut items = room.wait_while(queue.lock().unwrap(), |items| items.len() >= 3).unwrap();
        items.push(item);
        ready.notify_all();
    }
    takers.into_iter().map(|t| t.join().unwrap()).sum()
}

fn timeouts() {
    let pair = (Mutex::new(false), Condvar::new());
    let guard = pair.0.lock().unwrap();
    let start = Instant::now();
    let (mut guard, result) = pair.1.wait_timeout(guard, Duration::from_millis(20)).unwrap();
    println!("timed out {} waited {}", result.timed_out(), start.elapsed() >= Duration::from_millis(15));
    *guard = true;
    let (guard, result) = pair.1.wait_timeout_while(guard, Duration::from_secs(10), |done| !*done).unwrap();
    println!("condition already true {} {}", result.timed_out(), *guard);
    drop(guard);
    let (guard, result) = pair.1.wait_timeout_while(pair.0.lock().unwrap(), Duration::from_millis(20), |done| *done).unwrap();
    println!("never false {} {}", result.timed_out(), *guard);
    drop(guard);
    let (guard, result) = pair.1.wait_timeout(pair.0.lock().unwrap(), Duration::ZERO).unwrap();
    println!("zero {}", result.timed_out());
    drop(guard);
    let pair = Arc::new((Mutex::new(0u32), Condvar::new()));
    let other = pair.clone();
    let mut wrong = 0;
    let t = thread::spawn(move || {
        for n in 1..=500 {
            *other.0.lock().unwrap() = n;
            other.1.notify_one();
            if n % 7 == 0 {
                thread::yield_now();
            }
        }
    });
    let mut last = 0;
    while last < 500 {
        let (guard, result) = pair.1.wait_timeout_while(pair.0.lock().unwrap(), Duration::from_secs(20), |n| *n == last).unwrap();
        if result.timed_out() {
            wrong += 1;
            break;
        }
        last = *guard;
    }
    t.join().unwrap();
    println!("saw {last}, late {wrong}");
}

fn rwlock() -> (u64, u64) {
    let lock = Arc::new(RwLock::new((0u64, 0u64)));
    let torn = Arc::new(AtomicU64::new(0));
    let threads: Vec<_> = (0..8).map(|n| {
        let lock = lock.clone();
        let torn = torn.clone();
        thread::spawn(move || {
            for _ in 0..300 {
                if n < 2 {
                    let mut both = lock.write().unwrap();
                    both.0 += 1;
                    thread::yield_now();
                    both.1 += 1;
                } else {
                    let both = lock.read().unwrap();
                    if both.0 != both.1 {
                        torn.fetch_add(1, Ordering::Relaxed);
                    }
                }
            }
        })
    }).collect();
    for t in threads {
        t.join().unwrap();
    }
    let both = lock.read().unwrap();
    (both.0, torn.load(Ordering::Relaxed))
}

/// Readers that hold the lock without a gap between them must not keep a writer out for good.
fn starvation() {
    let lock = Arc::new(RwLock::new(0u64));
    let stop = Arc::new(AtomicBool::new(false));
    let readers: Vec<_> = (0..6).map(|_| {
        let lock = lock.clone();
        let stop = stop.clone();
        thread::spawn(move || {
            let start = Instant::now();
            while !stop.load(Ordering::Relaxed) && start.elapsed() < Duration::from_secs(20) {
                let held = lock.read().unwrap();
                thread::sleep(Duration::from_millis(1));
                drop(held);
            }
        })
    }).collect();
    thread::sleep(Duration::from_millis(20));
    let start = Instant::now();
    for _ in 0..50 {
        *lock.write().unwrap() += 1;
    }
    println!("writer got in {}", start.elapsed() < Duration::from_secs(15));
    stop.store(true, Ordering::Relaxed);
    readers.into_iter().for_each(|t| t.join().unwrap());
    println!("{}", *lock.read().unwrap());
}

fn channels() {
    let (send, receive) = mpsc::channel();
    let senders: Vec<_> = (0..16u64).map(|n| {
        let send = send.clone();
        thread::spawn(move || {
            for k in 0..500u64 {
                send.send((n, k)).unwrap();
            }
        })
    }).collect();
    drop(send);
    let mut next = [0u64; 16];
    let mut wrong = 0;
    for (n, k) in receive.iter() {
        if next[n as usize] != k {
            wrong += 1;
        }
        next[n as usize] = k + 1;
    }
    for t in senders {
        t.join().unwrap();
    }
    println!("in order per sender: {} wrong, {} received", wrong, next.iter().sum::<u64>());
    println!("after the end {:?} {:?}", receive.try_recv(), receive.recv());

    for bound in [0, 1, 5] {
        let (send, receive) = mpsc::sync_channel(bound);
        let senders: Vec<_> = (0..6u64).map(|_| {
            let send = send.clone();
            thread::spawn(move || (0..100u64).for_each(|k| send.send(k).unwrap()))
        }).collect();
        drop(send);
        let total: u64 = receive.iter().sum();
        senders.into_iter().for_each(|t| t.join().unwrap());
        println!("bound {bound} total {total}");
    }
    let (send, receive) = mpsc::sync_channel(1);
    println!("{:?}", send.try_send(1));
    println!("{:?}", send.try_send(2));
    println!("{:?}", receive.try_recv());
    println!("{:?}", receive.try_recv() == Err(TryRecvError::Empty));
    println!("{:?}", receive.recv_timeout(Duration::from_millis(10)) == Err(RecvTimeoutError::Timeout));
    drop(receive);
    println!("{:?}", send.try_send(3));
    println!("{:?}", send.send(4));
    let (send, receive) = mpsc::channel::<u8>();
    drop(send);
    println!("{:?} {:?}", receive.recv_timeout(Duration::from_secs(5)), receive.try_recv());
    let (send, receive) = mpsc::channel::<u8>();
    let late = thread::spawn(move || {
        thread::sleep(Duration::from_millis(10));
        send.send(9).unwrap();
    });
    println!("{:?}", receive.recv_timeout(Duration::MAX));
    late.join().unwrap();
}

fn parking() {
    thread::current().unpark();
    let start = Instant::now();
    thread::park();
    println!("unpark before park returns {}", start.elapsed() < Duration::from_secs(5));
    let start = Instant::now();
    while start.elapsed() < Duration::from_millis(20) {
        thread::park_timeout(Duration::from_millis(20));
    }
    println!("park_timeout ends");
    let flag = Arc::new(AtomicBool::new(false));
    let mut rounds = 0;
    for _ in 0..300 {
        flag.store(false, Ordering::SeqCst);
        let seen = flag.clone();
        let t = thread::spawn(move || {
            while !seen.load(Ordering::SeqCst) {
                thread::park_timeout(Duration::from_secs(30));
            }
        });
        flag.store(true, Ordering::SeqCst);
        t.thread().unpark();
        let start = Instant::now();
        t.join().unwrap();
        if start.elapsed() < Duration::from_secs(10) {
            rounds += 1;
        }
    }
    println!("woken in time {rounds}");
}

static READY: Once = Once::new();
static VALUE: OnceLock<usize> = OnceLock::new();
static LAZY: LazyLock<Vec<usize>> = LazyLock::new(|| (0..10).collect());
static RUNS: AtomicUsize = AtomicUsize::new(0);

thread_local! {
    static MINE: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}

fn once() {
    let barrier = Arc::new(Barrier::new(12));
    let leaders = Arc::new(AtomicUsize::new(0));
    let threads: Vec<_> = (0..12).map(|n| {
        let barrier = barrier.clone();
        let leaders = leaders.clone();
        thread::spawn(move || {
            for _ in 0..50 {
                if barrier.wait().is_leader() {
                    leaders.fetch_add(1, Ordering::SeqCst);
                }
            }
            READY.call_once(|| {
                RUNS.fetch_add(1, Ordering::SeqCst);
            });
            let got = *VALUE.get_or_init(|| n);
            MINE.with(|m| m.set(m.get() + n));
            (got, LAZY.iter().sum::<usize>(), MINE.with(|m| m.get()))
        })
    }).collect();
    let results: Vec<_> = threads.into_iter().map(|t| t.join().unwrap()).collect();
    println!("leaders {} once {}", leaders.load(Ordering::SeqCst), RUNS.load(Ordering::SeqCst));
    println!("one value {}", results.iter().all(|r| r.0 == results[0].0));
    println!("{:?}", results.iter().map(|r| (r.1, r.2)).collect::<Vec<_>>());
    println!("{}", READY.is_completed());
}

fn scoped() {
    let mut numbers: Vec<u64> = (0..1000).collect();
    let total = AtomicU64::new(0);
    let parts = Mutex::new(Vec::new());
    let answer = thread::scope(|s| {
        for (n, chunk) in numbers.chunks_mut(100).enumerate() {
            let total = &total;
            let parts = &parts;
            s.spawn(move || {
                chunk.iter_mut().for_each(|x| *x *= 2);
                total.fetch_add(chunk.iter().sum(), Ordering::SeqCst);
                parts.lock().unwrap().push(n);
            });
        }
        let early = s.spawn(|| 41);
        early.join().unwrap() + 1
    });
    let mut order = parts.into_inner().unwrap();
    order.sort();
    println!("{answer} {} {order:?} {}", total.load(Ordering::SeqCst), numbers.iter().sum::<u64>());
    let builder = thread::Builder::new().name("worker".to_string()).stack_size(1 << 20);
    let t = builder.spawn(|| thread::current().name().map(|n| n.to_string())).unwrap();
    println!("{:?} {:?}", t.join().unwrap(), thread::current().name());
    println!("{}", thread::available_parallelism().is_ok());
}

fn main() {
    let mut sums = Vec::new();
    for round in 0..30 {
        sums.push(condvar(round));
    }
    println!("condvar {sums:?}");
    timeouts();
    for _ in 0..30 {
        let got = rwlock();
        if got != (600, 0) {
            println!("rwlock wrong {got:?}");
        }
    }
    println!("rwlock done");
    starvation();
    for _ in 0..10 {
        channels();
    }
    parking();
    once();
    for _ in 0..50 {
        scoped();
    }
}
