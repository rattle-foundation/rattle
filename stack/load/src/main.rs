// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `load URL [options]` and `load soak URL --pid PID --duration TIME [options]`. See `load --help`.

use std::io::Write;
use load::args::{command, read, Args};
use load::run::{run, Config, Schedule};
use load::soak::{soak, ProcessMeter};
use load::spec::{check_target, Spec};
use std::net::ToSocketAddrs;

/// Writes the answer.
fn answer(text: String) {
    if let Err(error) = load::print(&text, &mut std::io::stdout().lock()) {
        let _ = writeln!(std::io::stderr(), "load: {error}");
        std::process::exit(1);
    }
}

fn main() {
    let args = read(&command().parse_env()).unwrap_or_else(|stop| stop.exit());
    match go(&args) {
        Ok(true) => {}
        Ok(false) => std::process::exit(1),
        Err(e) => {
            let _ = writeln!(std::io::stderr(), "load: {e}");
            std::process::exit(2);
        }
    }
}

/// Runs what `args` ask for; false if a soak run failed.
fn go(args: &Args) -> Result<bool, String> {
    let mut spec = Spec::new(&args.method, &args.url)?;
    for (name, value) in &args.headers {
        spec = spec.header(name, value)?;
    }
    if let Some(file) = &args.body_file {
        spec = spec.body(std::fs::read(file).map_err(|e| format!("{file}: {e}"))?);
    }
    let addresses: Vec<_> = (spec.url.host.as_str(), spec.url.port)
        .to_socket_addrs()
        .map_err(|e| format!("{}: {e}", spec.url.host))?
        .collect();
    check_target(&addresses, args.public)?;
    let config = Config {
        spec,
        addresses,
        connections: args.connections,
        keep_alive: args.keep_alive,
        schedule: Schedule { rate: args.rate, duration: args.duration, requests: args.requests },
        timeout: args.timeout,
    };
    config.check()?;
    answer(format!(
        "load: {} {} with {} connections, {}{}\n",
        args.method,
        args.url,
        args.connections,
        if args.keep_alive { "kept" } else { "a new one for each request" },
        args.rate.map_or(String::new(), |r| format!(", {r} requests/s"))
    ));
    if !args.soak {
        let report = run(config).map_err(|e| format!("could not start the threads: {e}"))?;
        answer(report.render());
        return Ok(true);
    }
    let bounds = load::soak::Bounds {
        warmup: args.warmup,
        rss_growth: args.max_memory_growth,
        fd_growth: args.max_open_files_growth,
        failures: args.max_failures,
    };
    let pid = args.pid.ok_or("soak needs --pid")?;
    let (report, points, verdict) = soak(config, &bounds, args.interval, &mut ProcessMeter::new(pid))
        .map_err(|e| format!("could not start the threads: {e}"))?;
    answer(report.render());
    answer(format!("process {pid}\n"));
    for p in &points {
        answer(format!(
            "  {:>9.1} s  memory {}  open files {}  failed {}\n",
            p.at.as_secs_f64(),
            p.sample.rss.map_or("-".to_string(), |b| format!("{:.1} MiB", b as f64 / 1048576.0)),
            p.sample.fds.map_or("-".to_string(), |n| n.to_string()),
            p.failed
        ));
    }
    for note in &verdict.notes {
        answer(format!("note: {note}\n"));
    }
    for problem in &verdict.problems {
        answer(format!("FAILED: {problem}\n"));
    }
    if verdict.passed() {
        answer("soak passed\n".to_string());
    }
    Ok(verdict.passed())
}
