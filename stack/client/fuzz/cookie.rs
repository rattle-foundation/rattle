// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the cookie jar (`client::cookie::Jar`): the `Set-Cookie` fields of an answer, what the
//! jar keeps of them and sends back, and what an answer over plain `http` may not do to a `Secure` cookie. See
//! `run.sh`.

#![no_main]

use client::cookie::{Jar, Limits};

/// A jar with room for four cookies of one host.
fn jar() -> Jar {
    Jar::new(Limits { per_host: 4, total: 6 })
}

/// Whether `header` sends `name=value` as one of its pairs.
fn sends(header: &str, name: &str, value: &str) -> bool {
    header.split("; ").any(|pair| pair == format!("{name}={value}"))
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // A byte says how many fields there are, and a NUL ends each one, so a field is one `&str`.
    let Some((&count, rest)) = data.split_first() else {
        return 0;
    };
    let Ok(rest) = std::str::from_utf8(rest) else {
        return 0;
    };
    let fields: Vec<&str> = rest.split('\0').take(1 + usize::from(count % 8)).collect();
    let now = 1_000_000;
    let mut https = jar();
    https.store("example.org", "/a/b", true, now, &fields);
    // The jar keeps no more than its limits, and every cookie in it was set for this host.
    assert!(https.cookies().len() <= 4);
    for cookie in https.cookies() {
        assert_eq!(cookie.domain, "example.org");
        assert!(cookie.path.starts_with('/'));
        // A cookie in the jar is sent to the host and the path it was set for, over `https`.
        // A path with a query in it is no path a request can have: its query is not part of it.
        if cookie.path.contains('?') {
            continue;
        }
        let header = https.cookie_header(&cookie.domain, &cookie.path, true, now).unwrap_or_default();
        assert!(sends(&header, &cookie.name, &cookie.value));
    }
    // An answer over plain `http` stores no cookie that only `https` may see.
    let mut plain = jar();
    plain.store("example.org", "/a/b", false, now, &fields);
    for cookie in plain.cookies() {
        assert!(!cookie.secure);
    }
    // Nor does it replace, delete or evict one that is in the jar already.
    let secure: Vec<(String, String)> =
        https.cookies().iter().filter(|c| c.secure).map(|c| (c.name.clone(), c.value.clone())).collect();
    https.store("example.org", "/a/b", false, now, &fields);
    for (name, value) in &secure {
        let kept = https.cookies().iter().any(|c| c.secure && c.name == *name && c.value == *value);
        assert!(kept, "an answer over http took the secure cookie {name}");
    }
    assert!(https.cookies().len() <= 4);
    0
}
