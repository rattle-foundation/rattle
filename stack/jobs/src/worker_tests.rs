// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! The worker of this crate's README, run. The README holds the lines between `begin` and `end` as they stand here.

// begin
use jobs::durable::Durable;
use jobs::queue::{Job, Queue};
use std::sync::mpsc::{Receiver, RecvTimeoutError};
use std::sync::{Arc, Mutex, PoisonError};
use std::time::Duration;

/// What does one job: its kind and its payload.
pub type Run = fn(&str, &[u8]) -> Result<(), String>;

/// Runs the jobs of `store`, four at a time, until `stop` hears something. Lock `store` to `enqueue` more, from any
/// thread. The jobs that did not start stay in the file for the next start.
pub fn work(store: &Arc<Mutex<Durable>>, stop: Receiver<()>, run: Run) {
    let queue = Queue::new(4);
    // A job that is queued or running holds a clone of this, so its count says how many are in hand.
    let hand = Arc::new(());
    let mut pause = Duration::ZERO;
    while stop.recv_timeout(pause) == Err(RecvTimeoutError::Timeout) {
        // Four run and four wait: the others stay in the file and not in memory.
        if Arc::strong_count(&hand) > 8 {
            pause = Duration::from_millis(1);
            continue;
        }
        let next = store.lock().unwrap_or_else(PoisonError::into_inner).take();
        let Some(job) = next else {
            pause = Duration::from_millis(100);
            continue;
        };
        pause = Duration::ZERO;
        let (store, held) = (Arc::clone(store), Arc::clone(&hand));
        // `push` refuses only after `shutdown`, which is below.
        let _ = queue.push(Job::new(&job.kind.clone(), move |_| {
            let _held = &held;
            let done = run(&job.kind, &job.payload);
            let mut store = store.lock().unwrap_or_else(PoisonError::into_inner);
            // A failed job is pending again, until it has failed as often as `enqueue` allowed.
            match done {
                Ok(()) => store.done(job.id),
                Err(_) => store.fail(job.id),
            }
            .map_err(|why| why.to_string())
        }));
    }
    queue.shutdown();
}
// end

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::mpsc::{channel, Sender};
use std::time::Instant;

fn fresh(name: &str) -> (PathBuf, Arc<Mutex<Durable>>) {
    let file = std::env::temp_dir().join(format!("jobs-{name}-{}.log", std::process::id()));
    remove(&file);
    let store = Arc::new(Mutex::new(Durable::open(&file).unwrap()));
    (file, store)
}

fn remove(file: &std::path::Path) {
    let _ = std::fs::remove_file(file);
    let _ = std::fs::remove_file(format!("{}.lock", file.display()));
}

fn start(store: &Arc<Mutex<Durable>>, run: Run) -> (Sender<()>, std::thread::JoinHandle<()>) {
    let (ask, asked) = channel();
    let store = Arc::clone(store);
    (ask, std::thread::spawn(move || work(&store, asked, run)))
}

fn until(what: &str, mut holds: impl FnMut() -> bool) {
    let begun = Instant::now();
    while !holds() {
        assert!(begun.elapsed() < Duration::from_secs(30), "{what}");
        std::thread::sleep(Duration::from_millis(2));
    }
}

static GOOD: AtomicUsize = AtomicUsize::new(0);
static BAD: AtomicUsize = AtomicUsize::new(0);

fn count(kind: &str, _: &[u8]) -> Result<(), String> {
    if kind == "bad" {
        BAD.fetch_add(1, Ordering::SeqCst);
        return Err("no".to_string());
    }
    GOOD.fetch_add(1, Ordering::SeqCst);
    Ok(())
}

#[test]
fn the_worker_of_the_readme_runs_its_jobs_and_stops() {
    let (file, store) = fresh("worker");
    for kind in ["good", "bad"] {
        store.lock().unwrap().enqueue(kind, b"", 2).unwrap();
    }
    let (ask, worker) = start(&store, count);
    until("the jobs did not all run", || GOOD.load(Ordering::SeqCst) == 1 && BAD.load(Ordering::SeqCst) == 2);
    // A job that comes while the worker runs, and more of them than it has in hand.
    for _ in 0..20 {
        store.lock().unwrap().enqueue("good", b"", 1).unwrap();
    }
    until("the later jobs did not run", || GOOD.load(Ordering::SeqCst) == 21);
    ask.send(()).unwrap();
    until("the worker did not stop", || worker.is_finished());
    drop(store);
    let store = Durable::open(&file).unwrap();
    assert_eq!(store.pending(), 0, "a job that was done is still in the file");
    assert_eq!(store.dead().len(), 1, "the job that failed twice is dead");
    drop(store);
    remove(&file);
}

static HELD: AtomicBool = AtomicBool::new(true);

fn hold(_: &str, _: &[u8]) -> Result<(), String> {
    while HELD.load(Ordering::SeqCst) {
        std::thread::sleep(Duration::from_millis(2));
    }
    Ok(())
}

#[test]
fn the_worker_of_the_readme_takes_eight_jobs_at_most_and_stops_with_more_waiting() {
    let (file, store) = fresh("bound");
    for _ in 0..50 {
        store.lock().unwrap().enqueue("slow", b"", 1).unwrap();
    }
    let (ask, worker) = start(&store, hold);
    until("no jobs were taken", || store.lock().unwrap().pending() <= 42);
    std::thread::sleep(Duration::from_millis(100));
    assert_eq!(store.lock().unwrap().pending(), 42, "more than eight jobs are in hand");
    ask.send(()).unwrap();
    std::thread::sleep(Duration::from_millis(50));
    HELD.store(false, Ordering::SeqCst);
    until("the worker did not stop", || worker.is_finished());
    drop(store);
    let left = Durable::open(&file).unwrap().pending();
    // The four that ran are done; the four that waited and the 42 never taken are still there.
    assert_eq!(left, 46);
    remove(&file);
}

/// The README stands outside `src`, where Rattle's `include_str!` does not read, so only rustc builds this.
#[cfg(panic = "unwind")]
#[test]
fn the_readme_holds_the_worker_that_is_tested() {
    let source = include_str!("worker_tests.rs");
    let region = source.split_once("\n// begin\n").and_then(|(_, rest)| rest.split_once("// end\n")).expect("the marks").0;
    assert!(include_str!("../README.md").contains(region), "the README's worker is not the tested one");
}
