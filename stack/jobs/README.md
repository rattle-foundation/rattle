# jobs

Background jobs and scheduled tasks in plain Rust: a pool of worker threads with retries, cron times in a time zone, and a queue kept on one append-only file so jobs survive restarts.

| Module | What | Notes |
|---|---|---|
| `queue` | `Queue`, `Job`, `Failed` | `Queue::new(workers)`; `push`, `wait_idle`, `done`, `take_failed`, `shutdown` |
| `cron` | `Cron`, `CronError` | `Cron::parse("*/15 9-17 * * mon-fri")`; `next_after(t, &zone)`; `matches(date, hour, minute)` |
| `schedule` | `Scheduler`, `Running`, `system_clock` | `add(cron, now, make_job)`; `due(now)` gives the jobs due; `spawn(queue, clock)` runs it on a thread |
| `durable` | `Durable`, `Job`, `Error` | `Durable::open(path)`; `enqueue`, `take`, `done`, `fail`, `release`, `dead`, `forget`, `compact`, `cut_bytes` |

## A first queue

Run work on other threads, and try a job that fails again. With `cargo rattle` installed, take the source of `jobs`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/jobs
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use jobs::queue::{Job, Queue};
use std::time::Duration;

#[unconfined]
fn main() {
    let queue = Queue::new(2);
    let job = Job::new("send a mail", |attempt| {
        println!("attempt {attempt}");
        if attempt < 2 { Err("the server is busy".to_string()) } else { Ok(()) }
    });
    if queue.push(job.tries(3).backoff(Duration::from_millis(100))).is_err() {
        return println!("the queue is shut down");
    }
    queue.wait_idle();
    println!("done: {}, failed: {}", queue.done(), queue.take_failed().len());
    queue.shutdown();
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
attempt 1
attempt 2
done: 1, failed: 0
```

These jobs live in memory and are gone when the program ends; to keep them in a file see below.

## More

```rust
let queue = Arc::new(Queue::new(4));
queue.push(Job::new("send welcome mail", move |_try| send(&to)).tries(5).backoff(Duration::from_secs(2))).ok(); // Err(job) only after shutdown

let mut scheduler = Scheduler::new(Zone::tzif(&std::fs::read("/usr/share/zoneinfo/Europe/Paris")?)?);
scheduler.add(Cron::parse("0 3 * * *")?, system_clock(), || Job::new("nightly report", |_| report()));
let running = scheduler.spawn(Arc::clone(&queue), system_clock);
```

## A worker that keeps its jobs and stops cleanly

`durable` keeps the jobs and `queue` runs them; nothing else moves a job from one to the other. This is the whole of it. Only one opener of the file is let in, so a program that adds jobs while the worker runs does it through the same `store`, as below. A job's payload is bytes, and a job that fails runs again at once, until it has failed as often as `enqueue` allowed (the queue's own tries stay at one).

```rust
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
```

`main` turns `SIGTERM` and Ctrl-C into that message (add [`runtime`](../runtime/README.md) to your dependencies). `hold` comes first, before any thread is started; without it a signal ends the process in the middle of a job.

Save both blocks, the one above and then this one, as `src/main.rs` in place of `src/main.rt` (as a `.rt` file they do not compile).

```rust
use std::path::Path;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let stop = runtime::stop::hold()?;
    let (ask, asked) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        if stop.wait().is_ok() {
            let _ = ask.send(());
        }
    });
    let store = Arc::new(Mutex::new(Durable::open(Path::new("jobs.log"))?));
    store.lock().unwrap_or_else(PoisonError::into_inner).enqueue("hello", b"world", 3)?;
    work(&store, asked, |kind, payload| {
        println!("{kind}: {} bytes", payload.len());
        Ok(())
    });
    Ok(())
}
```

A `Scheduler` with no zone file to read (a slim container has no `/usr/share/zoneinfo`) takes UTC from `datetime::zone::Zone::posix("UTC0")`.

## Jobs

A job is a name and a function given its try number (1 for the first). An `Err` or a panic is a failure: with tries left, the job waits `backoff`, then twice that, four times, and so on (at most a day), and runs again; with none left, it goes to `take_failed` with the error of every try. A panic leaves the worker alive and reads `panicked: <message>`, but only when built with `rustc`: under Rattle [a panic aborts](../../rattle/docs/REFERENCE.md#a-panic-aborts) and the whole program ends, so a job must return `Err`, not panic. Ready jobs run in the order they became ready.

`shutdown` stops taking jobs (a `push` after it gives the job back), lets the running jobs finish, joins the workers and returns the names of the jobs that had not started or were waiting for their next try. Dropping the queue does the same.

## Cron times

Five fields, `minute hour day month weekday`, as in most Unix crons: `*`, `5`, `1-5`, `*/15`, `1-30/2`, `5/20` (5 to the end, every 20), lists joined by commas, three-letter English names for months and weekdays, and Sunday as 0 or 7. When both the day of the month and the weekday are given (neither starts with `*`), either one matching is enough. `@yearly`, `@monthly`, `@weekly`, `@daily` and `@hourly` stand for their five fields. A time that no date has (`0 0 30 2 *`) is refused.

Times are wall-clock times in the scheduler's zone (see [`datetime`](../datetime/README.md)). When the clocks go forward past a time, it does not run that day; when they go back over it, it runs the first time only.

## Scheduling

`due(now)` returns the job of each task whose time has come, in the order the tasks were added, and moves each to its first time after `now`. A task asleep past several of its times (the machine slept) runs once, not once per missed time. When the clock is set back by up to three hours, each task still waits for the time it had, so no time has two runs. Set back by more, in one step or in several, the clock was wrong before, and each task goes by the new time, as in `cron(8)`. The thread from `spawn` reads its clock every second; `Running::stop` (or dropping it) stops it.

## Durable queue

`durable` keeps a queue on one append-only file, so jobs survive restarts. A job is a kind and a byte payload given to `enqueue`, with a bound on how many times it may fail. The file holds one record per event — enqueue, done, failed and forget — each with a length, its complement and a checksum, and every record is fsynced before the call that added it returns. On Unix a new queue and its lock file are for their owner alone (mode 0600), and `compact` keeps the permissions and the group the file has; whoever compacts becomes its owner, except root, which keeps the old one. A path that is a link stands for the queue behind it, with one lock.

On `Durable::open` the file is replayed: a torn last record (short, or with any of its bytes zero, as a crash during a write can leave it) or a tail of zeros is cut off the file, and damage before the last record is refused. A torn record is told from a whole one by a 32-bit checksum, so a tear that leaves the checksum unchanged is read as the record (about 2^-32 for each way a crash can tear it; `docs/CRASH.md` has the details). `cut_bytes` says how many bytes were cut. A last record that was synced and that a bad disk damaged later looks like a torn one and is cut too, and `cut_bytes` is the only sign of it. After a write or a flush that fails, the queue answers no more calls until it is opened again. A job not marked done is handed out again, so delivery is at-least-once: a job taken and not resolved comes back after a restart. A job that fails `max_attempts` times is dead and stays on the dead list (`dead`) until `forget` removes it. `release` puts a taken job back without counting a failure, for a worker that cannot run it now; it writes nothing, since the file does not record what is taken.

`compact` rewrites the file with the jobs not done and the next id and renames the new file over the old one; if it is interrupted, the old file is still there and the leftover new file is ignored on the next open. The new file needs room beside the old one, so compact before the disk is full: without that room `compact` is an error, the new file is taken away, and the queue goes on as it was.

Only one opener at a time: the system holds a lock on `<path>.lock`, and a second opener gets `Error::Locked`. The lock goes away with the process, so a queue left by a crash or a power cut opens again. The `.lock` file stays; do not remove it while the queue may be in use. A done job is freed from memory at once, but its records stay in the file until `compact`, so call it now and then. Limits: payloads up to `MAX_PAYLOAD` (1 MiB), kinds up to `MAX_KIND` (4 KiB), and `MAX_PENDING` (1000) jobs not done and not dead.

## What it does not do

- **Share one queue between machines**: `queue` lives in memory and `durable` allows one process at a time. A database is the place for that.
- **Async jobs**: a job is a plain function on a worker thread.
- **Seconds or years** in cron times, and `@reboot`.

## Tests

`stack/test.sh jobs`. They check cron times against fixed answers and against a minute-by-minute scan across both clock changes of a year in New York, a zone changing at 00:30 and one half an hour off, refused times; a queue of 50 jobs on 3 workers with a job that fails three times and its doubling waits, one that fails every try and once panics, shutdown with a job running, jobs waiting and one waiting for a retry; and a scheduler, by `due` and on its thread with a clock the test moves. The `durable` tests replay the file across restarts, truncate its last record at every byte, put zeros in it or damage it, refuse corruption earlier in the file, let a flush fail, enforce the limits, run jobs to the dead list and forget them, release taken ones, cut off long tails of zeros, compact, and hold the lock against a second opener.
