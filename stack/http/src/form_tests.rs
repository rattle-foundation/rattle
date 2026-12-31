// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

use crate::form::{get, parse, Limits, Refused, MAX_BYTES, MAX_FIELDS};

fn read(input: &[u8]) -> Result<Vec<(String, String)>, Refused> {
    parse(input, &Limits::default())
}

fn fields(list: &[(&str, &str)]) -> Vec<(String, String)> {
    list.iter().map(|(name, value)| (name.to_string(), value.to_string())).collect()
}

#[test]
fn a_form_is_read_as_a_browser_writes_it() {
    assert_eq!(read(b"a=1&b=x+y%21&c&&d=%2B"), Ok(fields(&[("a", "1"), ("b", "x y!"), ("c", ""), ("d", "+")])));
    assert_eq!(read(b""), Ok(vec![]));
    assert_eq!(read(b"&&"), Ok(vec![]));
    assert_eq!(read(b"=x&a=b=c&caf%C3%A9=%E2%82%AC"), Ok(fields(&[("", "x"), ("a", "b=c"), ("caf\u{e9}", "\u{20ac}")])));
    assert_eq!(read("\u{feff}a=\u{e9}".as_bytes()), Ok(fields(&[("\u{feff}a", "\u{e9}")])));
}

#[test]
fn a_name_that_comes_twice_is_kept_twice_in_order() {
    let read = read(b"a=1&b=0&a=2").unwrap();
    assert_eq!(read, fields(&[("a", "1"), ("b", "0"), ("a", "2")]));
    assert_eq!(get(&read, "a"), Some("1"));
    assert_eq!(get(&read, "c"), None);
}

#[test]
fn a_bad_escape_and_bytes_that_are_not_utf_8_are_refused() {
    for bad in [&b"a=%zz"[..], b"a=50%", b"a=%4", b"%=1", b"a=%%41", b"a=%+1"] {
        assert_eq!(read(bad), Err(Refused::BadEscape), "{bad:?}");
    }
    for bad in [&b"a=%ff"[..], b"a=%c3", &[b'a', b'=', 0xff], &[b'a', b'=', b'%', b'C', b'3', 0xa9]] {
        assert_eq!(read(bad), Err(Refused::NotUtf8), "{bad:?}");
    }
}

#[test]
fn a_form_past_its_limits_is_refused() {
    let many = vec!["a=1"; MAX_FIELDS + 1].join("&");
    assert_eq!(read(many.as_bytes()), Err(Refused::TooManyFields));
    assert_eq!(read(many[..many.len() - 4].as_bytes()).unwrap().len(), MAX_FIELDS);
    let long = vec![b'a'; MAX_BYTES + 1];
    assert_eq!(read(&long), Err(Refused::TooLarge));
    assert_eq!(read(&long[1..]).unwrap().len(), 1);
    let two = Limits { max_fields: 2, max_bytes: 7 };
    assert_eq!(parse(b"a&b&c", &two), Err(Refused::TooManyFields));
    assert_eq!(parse(b"a=12345", &two).map(|f| f.len()), Ok(1));
    assert_eq!(parse(b"a=123456", &two), Err(Refused::TooLarge));
}
