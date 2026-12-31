//! The command line: `load URL [options]` and `load soak URL --pid PID --duration TIME [options]`, described for
//! the [`args`] crate, which reads it and writes the help.
//!
//! Owns: `Args`, `command`, `parse`, `parse_duration` and `parse_size`. Never absorbs: running anything,
//! which is `main.rs`.
//!
//! The properties it keeps, tested in `tests.rs`: a duration is a number and `ms`, `s`, `m` or `h`; a size is a number
//! and an optional `K`, `M` or `G` (powers of 1024); a value that is not a number or is zero where zero means nothing
//! is refused with a message that names it; with neither `--duration` nor `--requests` a run lasts 10 s; a soak needs
//! `--pid` and `--duration`, and its options are refused on a plain run; a run is aimed at private addresses unless
//! `--public`.

use std::time::Duration;

use ::args::{Arg, Command, Matches, Stop};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Args {
    pub soak: bool,
    pub url: String,
    pub method: String,
    pub headers: Vec<(String, String)>,
    pub body_file: Option<String>,
    pub connections: usize,
    pub keep_alive: bool,
    pub duration: Option<Duration>,
    pub requests: Option<u64>,
    pub rate: Option<u64>,
    pub timeout: Duration,
    pub public: bool,
    pub pid: Option<u32>,
    pub interval: Duration,
    pub warmup: Duration,
    pub max_memory_growth: u64,
    pub max_open_files_growth: u64,
    pub max_failures: u64,
}

/// A duration like `10s`, `500ms`, `1.5m` or `2h`.
pub fn parse_duration(text: &str) -> Result<Duration, String> {
    let bad = || format!("{text:?} is not a time: write a number and ms, s, m or h, as 500ms or 10s");
    let (number, unit) = if let Some(n) = text.strip_suffix("ms") {
        (n, 0.001)
    } else if let Some(n) = text.strip_suffix('s') {
        (n, 1.0)
    } else if let Some(n) = text.strip_suffix('m') {
        (n, 60.0)
    } else if let Some(n) = text.strip_suffix('h') {
        (n, 3600.0)
    } else {
        return Err(bad());
    };
    let value: f64 = number.parse().map_err(|_| bad())?;
    if !value.is_finite() || value < 0.0 {
        return Err(bad());
    }
    Duration::try_from_secs_f64(value * unit).map_err(|_| bad())
}

/// A size like `4096`, `512K`, `64M` or `1G`, in bytes.
pub fn parse_size(text: &str) -> Result<u64, String> {
    let bad = || format!("{text:?} is not a size: write a number and an optional K, M or G, as 64M");
    let (number, unit) = match text.chars().last() {
        Some('K') => (&text[..text.len() - 1], 1u64 << 10),
        Some('M') => (&text[..text.len() - 1], 1 << 20),
        Some('G') => (&text[..text.len() - 1], 1 << 30),
        _ => (text, 1),
    };
    number.parse::<u64>().ok().and_then(|n| n.checked_mul(unit)).ok_or_else(bad)
}

/// The options of both forms.
fn common(command: Command) -> Command {
    command
        .arg(Arg::positional("URL").required().help("an http:// address"))
        .arg(Arg::option("connections", "N").short('c').default("8").help("connections, one thread each"))
        .arg(Arg::option("duration", "TIME").short('d').help("how long to send: 10s, 500ms, 2m, 1h\n(default 10s unless -n is given)"))
        .arg(Arg::option("requests", "N").short('n').help("how many requests to send in all"))
        .arg(Arg::option("rate", "N").short('r').help(
            "requests a second in all, at fixed times (latency counts from when each was due)\n\
             without it each connection sends when its last answer has come",
        ))
        .arg(Arg::option("method", "METHOD").short('X').default("GET"))
        .arg(Arg::option("header", "'Name: value'").short('H').repeated().help("a request field; may be repeated"))
        .arg(Arg::option("body", "FILE").help("the file is the request body"))
        .arg(Arg::option("timeout", "TIME").default("10s").help("for each request"))
        .arg(Arg::flag("new-connections").help("a new connection for each request (default: keep them)"))
        .arg(Arg::flag("public").help("allow a server that is not on this machine or a private network (yours only)"))
}

/// The command line of `load`.
pub fn command() -> Command {
    let soak = common(Command::new("soak").about(
        "Send for a long time, and fail if the server (process PID, Linux) grows past a bound or if requests fail.",
    ))
    .arg(Arg::option("pid", "PID").required().help("the server's process id"))
    .arg(Arg::option("interval", "TIME").default("10s").help("time between looks at the process"))
    .arg(Arg::option("warmup", "TIME").default("30s").help("the baseline is taken after this"))
    .arg(Arg::option("max-memory-growth", "SIZE").default("64M").help("the most memory may grow past the baseline"))
    .arg(Arg::option("max-open-files-growth", "N").default("16").help("the most files and sockets may be added"))
    .arg(Arg::option("max-failures", "N").default("0").help("the most requests that may fail after the baseline"));
    common(Command::new("load").about("Send requests to an http:// server and report how it did."))
        .command(soak.about("run long, and watch the server"))
}

/// A whole number that is not zero.
fn count<T: std::str::FromStr + PartialEq + Default>(text: &str) -> Result<T, &'static str> {
    match text.parse::<T>() {
        Ok(n) if n != T::default() => Ok(n),
        Ok(_) => Err("write a number above zero"),
        Err(_) => Err("write a whole number"),
    }
}

/// A duration that is not zero.
fn length(text: &str) -> Result<Duration, String> {
    let d = parse_duration(text)?;
    if d.is_zero() { Err("write a time above zero".to_string()) } else { Ok(d) }
}

/// The value of an option that has a default or is required, through `read`.
fn value<T, E: std::fmt::Display>(m: &Matches, name: &str, read: impl Fn(&str) -> Result<T, E>) -> Result<T, Stop> {
    match m.read(name, read)? {
        Some(value) => Ok(value),
        None => Err(m.missing(name)),
    }
}

/// `words` without the program's own name.
pub fn parse(words: &[String]) -> Result<Args, Stop> {
    read(&command().parse(words)?)
}

/// What the line that [`command`] has read asks for.
pub fn read(matches: &Matches) -> Result<Args, Stop> {
    let soak = matches.command().map(|(_, m)| m);
    let m = soak.unwrap_or(matches);
    let mut headers = Vec::new();
    for text in m.values("header") {
        let (name, value) = text.split_once(':').ok_or_else(|| m.invalid("header", text, "write 'Name: value'"))?;
        headers.push((name.trim().to_string(), value.trim().to_string()));
    }
    let mut a = Args {
        soak: soak.is_some(),
        url: value(m, "URL", |text| Ok::<_, String>(text.to_string()))?,
        method: value(m, "method", |text| Ok::<_, String>(text.to_string()))?,
        headers,
        body_file: m.value("body").map(str::to_string),
        connections: value(m, "connections", count)?,
        keep_alive: !m.flag("new-connections"),
        duration: m.read("duration", length)?,
        requests: m.read("requests", count)?,
        rate: m.read("rate", count)?,
        timeout: value(m, "timeout", length)?,
        public: m.flag("public"),
        pid: None,
        interval: Duration::from_secs(10),
        warmup: Duration::from_secs(30),
        max_memory_growth: 64 << 20,
        max_open_files_growth: 16,
        max_failures: 0,
    };
    if a.soak {
        a.pid = Some(value(m, "pid", count)?);
        a.interval = value(m, "interval", length)?;
        a.warmup = value(m, "warmup", parse_duration)?;
        a.max_memory_growth = value(m, "max-memory-growth", parse_size)?;
        a.max_open_files_growth = m.need("max-open-files-growth")?;
        a.max_failures = m.need("max-failures")?;
        if a.duration.is_none() {
            return Err(m.missing("duration"));
        }
    }
    if a.duration.is_none() && a.requests.is_none() {
        a.duration = Some(Duration::from_secs(10));
    }
    Ok(a)
}
