// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Runs antt's parser on threads that have a large stack. They stay until a check begins, since starting one
//! costs more than parsing most texts does. A host can reserve one, which each check then starts again at its end.

use std::panic::AssertUnwindSafe;
use std::panic::catch_unwind;
use std::panic::resume_unwind;
use std::sync::Arc;
use std::sync::Condvar;
use std::sync::Mutex;
use std::sync::MutexGuard;
use std::sync::PoisonError;
use std::sync::atomic::AtomicBool;
use std::sync::atomic::AtomicUsize;
use std::sync::atomic::Ordering;
use std::sync::mpsc::Sender;
use std::sync::mpsc::channel;
use std::thread::JoinHandle;
use std::time::Duration;

use antt_terms::STACK_BYTES;
use antt_terms::StackBudget;

type Job = Box<dyn FnOnce(StackBudget) + Send>;

struct Parser {
    jobs: Sender<Job>,
    thread: JoinHandle<()>,
}

/// Each stack takes 1 GiB of address space, which `ulimit -v` counts.
const MOST_PARSERS: usize = 4;

/// A caller holds one while its job runs, so a job mustn't call `on_large_stack` or begin a check.
static PARSERS: [Mutex<Option<Parser>>; MOST_PARSERS] = [const { Mutex::new(None) }; MOST_PARSERS];

/// Whether a host wants to be told of a refusal before it reads a text.
static IS_RESERVED: AtomicBool = AtomicBool::new(false);

/// The threads that free what earlier checks held.
static FREEING: Mutex<Vec<JoinHandle<()>>> = Mutex::new(Vec::new());

/// Like `antt_terms::with_large_stack`, but if the system refuses a thread and none runs already, it says so and aborts.
/// So a check doesn't call this. It reads on its own threads, whose stacks are as large.
pub(crate) fn on_large_stack<T: Send + 'static>(
    work: impl FnOnce(StackBudget) -> T + Send + 'static,
) -> T {
    let mut held = hold_one();
    if held.is_none() {
        *held = start().ok();
    }
    if held.is_none() {
        // Another caller's thread will be free soon. The guard goes first, so that nothing waits for this one.
        drop(held);
        held = hold_a_parser(&PARSERS, || {
            start().unwrap_or_else(|why| say_and_abort(&why))
        });
    }
    run_in_slot(held, work)
}

fn run_in_slot<T: Send + 'static>(
    held: MutexGuard<'_, Option<Parser>>,
    work: impl FnOnce(StackBudget) -> T + Send + 'static,
) -> T {
    let parser = held.as_ref().expect("the caller holds a running parser");
    let reply = Arc::new((Mutex::new(None), Condvar::new()));
    let theirs = reply.clone();
    let job = move |stack| {
        *lock(&theirs.0) = Some(catch_unwind(AssertUnwindSafe(|| work(stack))));
        theirs.1.notify_one();
    };
    let sent = parser.jobs.send(Box::new(job));
    sent.expect("a parser runs until its sender is dropped");

    let mut slot = lock(&reply.0);
    let outcome = loop {
        match slot.take() {
            Some(outcome) => break outcome,
            None => slot = reply.1.wait(slot).unwrap_or_else(PoisonError::into_inner),
        }
    };
    drop(held);
    outcome.unwrap_or_else(|panic| resume_unwind(panic))
}

/// What to say if the system refuses a thread with a large stack.
pub(crate) fn refusal(why: &std::io::Error) -> String {
    let gib = STACK_BYTES >> 30;
    format!(
        "can't start a thread for antt, which reserves {gib} GiB of address space for its stack: {why}. \
         Raise the limit on threads (`ulimit -u`, or a container's limit on processes) or on address space \
         (`ulimit -v` or `-d`), or run fewer steps at once. This says nothing about whether the text is correct"
    )
}

/// The callers have no way to report an error, and a text that wasn't read mustn't pass for one that doesn't parse.
/// It aborts rather than exits, since the host's proofs assume that each call returns or aborts. They also assume that
/// it ends, so a standard error that takes no more mustn't hold up the abort.
fn say_and_abort(why: &std::io::Error) -> ! {
    antt_process_sys::say_and_abort(|| format!("error: {}\n", refusal(why)))
}

/// Starts the first parser, unless it runs already, or gives the system's reason for refusing it. Each check starts it again.
pub(crate) fn reserve() -> std::io::Result<()> {
    IS_RESERVED.store(true, Ordering::Relaxed);
    let mut first = lock(&PARSERS[0]);
    if first.is_none() {
        *first = Some(start()?);
    }
    Ok(())
}

/// Runs a check on a thread of its own, and first ends the parsers to give back their address space. Under a limit
/// on that, it also waits until what earlier checks held is free. If a host reserved a parser and can't have it again,
/// that is the check's error too, since a text that comes next couldn't report it.
pub(crate) fn run_check<T: Send + 'static>(
    work: impl FnOnce(StackBudget) -> T + Send + 'static,
) -> std::io::Result<T> {
    end_parsers();
    if antt_terms::address_space_limit().is_some() {
        finish_freeing();
    }
    let result = antt_terms::try_with_large_stack(work);
    if IS_RESERVED.load(Ordering::Relaxed) {
        reserve_again()?;
    }
    result
}

/// The threads that free what the check held may take the room for now, so this waits for them if it has to. The system
/// also counts a thread for a moment after its end, so this then asks for a few seconds.
fn reserve_again() -> std::io::Result<()> {
    if reserve().is_ok() {
        return Ok(());
    }
    finish_freeing();
    for _ in 0..500 {
        if reserve().is_ok() {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    reserve()
}

/// Freeing what a check held takes a while, and the process can usually exit first.
pub(crate) fn free_aside<T: Send + 'static>(held: T) {
    let free = move || _ = antt_terms::try_with_large_stack(move |_| drop(held));
    let thread = std::thread::Builder::new().spawn(free);
    let mut freeing = lock(&FREEING);
    freeing.retain(|it| !it.is_finished());
    freeing.extend(thread);
}

fn finish_freeing() {
    let freeing = std::mem::take(&mut *lock(&FREEING));
    freeing.into_iter().for_each(|it| _ = it.join());
}

/// Waits for running jobs, then ends the threads.
pub(crate) fn end_parsers() {
    for parser in &PARSERS {
        if let Some(Parser { jobs, thread }) = lock(parser).take() {
            drop(jobs);
            _ = thread.join();
        }
    }
}

/// The first that is free. If none is, waiting callers are spread evenly among them.
fn hold_one() -> MutexGuard<'static, Option<Parser>> {
    static TURN: AtomicUsize = AtomicUsize::new(0);
    let free = PARSERS.iter().find_map(|it| it.try_lock().ok());
    free.unwrap_or_else(|| lock(&PARSERS[TURN.fetch_add(1, Ordering::Relaxed) % MOST_PARSERS]))
}

/// Only after a failed start. Keep earlier empty slots locked through the retry: otherwise another
/// caller can start the only thread we have room for in a slot we already passed. Always take the
/// locks in order, and release all but the chosen one before sending a job.
fn hold_a_parser(
    slots: &[Mutex<Option<Parser>>],
    replacement: impl FnOnce() -> Parser,
) -> MutexGuard<'_, Option<Parser>> {
    let (first, rest) = slots.split_first().expect("the pool is not empty");
    let mut held = lock(first);
    if held.is_none() {
        if !rest.is_empty() {
            return hold_a_parser(rest, replacement);
        }
        // `end_parsers` may have joined the last parser while we waited.
        *held = Some(replacement());
    }
    held
}

/// The system may refuse the thread.
fn start() -> std::io::Result<Parser> {
    let (jobs, queue) = channel::<Job>();
    let run = move || {
        let stack = StackBudget::at_thread_entry(STACK_BYTES);
        queue.into_iter().for_each(|job| job(stack));
    };
    let thread = std::thread::Builder::new()
        .stack_size(STACK_BYTES)
        .spawn(run)?;
    Ok(Parser { jobs, thread })
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

#[test]
fn a_replacement_parser_stays_in_its_slot() {
    // Start where the failed caller has waited and found an empty slot. Check the
    // lock from inside the job, so the check can't race the end of the job.
    let slot = Arc::new(Mutex::new(None));
    let probe = slot.clone();
    let held = hold_a_parser(std::slice::from_ref(&slot), || start().unwrap());
    let first = run_in_slot(held, move |_| {
        assert!(matches!(
            probe.try_lock(),
            Err(std::sync::TryLockError::WouldBlock)
        ));
        std::thread::current().id()
    });
    let second = run_in_slot(lock(&slot), |_| std::thread::current().id());
    assert_eq!(second, first);
    let Parser { jobs, thread } = lock(&slot).take().unwrap();
    drop(jobs);
    thread.join().unwrap();
}

#[test]
fn a_caller_cannot_take_the_last_stack_in_a_slot_the_retry_has_passed() {
    let slots = [const { Mutex::new(None) }; MOST_PARSERS];
    let held = hold_a_parser(&slots, || {
        // At the instant of the retry, a racing caller must find no place to install a worker.
        assert!(slots.iter().all(|s| s.try_lock().is_err()));
        start().unwrap()
    });
    let first = run_in_slot(held, |_| std::thread::current().id());
    let next = hold_a_parser(&slots, || panic!("a parser already runs"));
    assert!(
        slots[..MOST_PARSERS - 1]
            .iter()
            .all(|s| s.try_lock().is_ok())
    );
    assert_eq!(run_in_slot(next, |_| std::thread::current().id()), first);
    let Parser { jobs, thread } = lock(slots.last().unwrap()).take().unwrap();
    drop(jobs);
    thread.join().unwrap();
}
