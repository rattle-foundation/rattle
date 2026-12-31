// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `std::time`: the arithmetic of `Duration`, `SystemTime` and `Instant`, how they print, and the clocks against each
//! other. Nothing printed depends on the time of the run.

use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const NANOS: [u128; 20] = [
    0, 1, 999, 1_000, 1_001, 999_999, 1_000_000, 1_500_000, 999_999_999, 1_000_000_000, 1_000_000_001, 1_234_567_890,
    59_999_999_999, 3_600_000_000_000, 86_400_123_000_000, 100, 700, 1_000_000_000_000_000_000, 5_000_000_500,
    18_446_744_073_000_000_000,
];

fn of(nanos: u128) -> Duration {
    Duration::new((nanos / 1_000_000_000) as u64, (nanos % 1_000_000_000) as u32)
}

fn main() {
    println!("== duration");
    for n in NANOS {
        let d = of(n);
        println!("{d:?} {d:.3?} {d:.0?} |{d:>12?}| {d:+?}");
        println!("{} {} {} {}", d.as_secs(), d.as_millis(), d.as_micros(), d.as_nanos());
        println!("{} {} {}", d.subsec_millis(), d.subsec_micros(), d.subsec_nanos());
        println!("{} {}", d.as_secs_f64(), d.as_secs_f32());
        println!("{:?} {:?} {:?}", d.checked_add(of(n)), d.checked_sub(of(1_000)), d.saturating_sub(of(1_000)));
        println!("{:?} {:?} {:?}", d.checked_mul(3), d.checked_div(7), d.saturating_mul(u32::MAX));
    }
    println!("== from");
    println!("{:?} {:?} {:?} {:?}", Duration::from_secs(90), Duration::from_millis(1234), Duration::from_micros(1234567), Duration::from_nanos(u64::MAX));
    for f in [0.0, 1.5, 0.000_000_001, 2.7e-3, 123456.789, 1e9, 1e19] {
        println!("{f} {:?} {:?}", Duration::from_secs_f64(f), Duration::try_from_secs_f64(f).is_ok());
    }
    for f in [-1.0, f64::NAN, f64::INFINITY, 1e20] {
        println!("{}", Duration::try_from_secs_f64(f).is_err());
    }
    println!("{:?} {:?}", Duration::MAX, Duration::ZERO.is_zero());
    println!("{:?}", of(10_000).mul_f64(2.5));
    println!("{:?} {:?}", of(10_000).div_f64(4.0), of(10_000).div_duration_f64(of(3)));
    let mut total = Duration::ZERO;
    for d in NANOS.iter().take(10) {
        total += of(*d);
    }
    total -= of(5);
    println!("{total:?} {:?} {:?}", total * 2, total / 3);
    println!("{:?}", NANOS.iter().take(8).map(|n| of(*n)).sum::<Duration>());
    println!("{:?}", of(5).max(of(7)).min(of(6)));

    println!("== system time");
    // Windows counts its times in steps of 100 ns and from 1601, Rattle in nanoseconds with no such limits (the page on
    // Windows says so): only times that both hold.
    for n in NANOS.into_iter().filter(|n| n % 100 == 0 && *n <= 1_000_000_000_000_000_000) {
        let after = UNIX_EPOCH + of(n);
        let back = after.duration_since(UNIX_EPOCH).unwrap();
        println!("{back:?} {:?}", after.checked_sub(of(100)).map(|t| t.duration_since(UNIX_EPOCH).map_err(|e| e.duration())));
        let before = UNIX_EPOCH - of(n);
        println!("{:?}", before.duration_since(UNIX_EPOCH).map_err(|e| e.duration()));
        println!("{} {}", after > before, after == before);
    }
    let e = UNIX_EPOCH.duration_since(UNIX_EPOCH + of(1500)).unwrap_err();
    println!("{e}");
    let now = SystemTime::now();
    let since = now.duration_since(UNIX_EPOCH).unwrap().as_secs();
    println!("after 2026 {} before 2040 {}", since > 1_767_000_000, since < 2_208_000_000);
    println!("checked {:?}", now.checked_add(Duration::MAX).is_none());
    println!("elapsed ok {}", now.elapsed().is_ok());

    println!("== instant");
    let a = Instant::now();
    let b = a + of(1_500_000_000);
    println!("{:?} {:?} {:?}", b - a, b.duration_since(a), b.checked_duration_since(a));
    println!("{:?} {:?}", a.saturating_duration_since(b), b - of(1_500_000_000) == a);
    let mut c = a;
    c += of(1);
    c -= of(1);
    println!("{}", c == a && a < b);
    println!("{:?}", a.checked_add(Duration::MAX).map(|_| ()));
}
