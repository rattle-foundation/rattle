//! The word-at-a-time scan against a byte at a time, over every byte of the
//! three kinds that end a run and every other kind too.

use super::words;

/// How far a run of text that needs no escape goes, one byte at a time: the
/// answer that `encode` has to get.
fn one_at_a_time(bytes: &[u8]) -> usize {
    let mut len = 0;
    while let Some(&next) = bytes.get(len) {
        if matches!(next, b'"' | b'\\' | 0..=0x1f) {
            break;
        }
        len += 1;
    }
    len
}

/// `words`, and then the bytes it leaves to the caller of it.
fn run(bytes: &[u8]) -> usize {
    let mut len = words(bytes);
    while let Some(&next) = bytes.get(len) {
        if matches!(next, b'"' | b'\\' | 0..=0x1f) {
            break;
        }
        len += 1;
    }
    len
}

#[test]
fn a_run_ends_where_a_byte_at_a_time_says_it_does() {
    for length in 0..40usize {
        let plain = vec![b'a'; length];
        assert_eq!(run(&plain), length, "length {length} with nothing in it to stop a run");
        for at in 0..length {
            for byte in 0u8..=0xff {
                let mut bytes = plain.clone();
                bytes[at] = byte;
                assert_eq!(run(&bytes), one_at_a_time(&bytes), "byte {byte:#04x} at {at} of {length}");
            }
        }
    }
}

#[test]
fn a_whole_word_of_eight_is_skipped_at_once() {
    let plain = vec![b'a'; 64];
    assert_eq!(words(&plain), 64);
    for at in [0, 7, 8, 15, 16, 63] {
        let mut bytes = plain.clone();
        bytes[at] = b'"';
        assert_eq!(words(&bytes), at & !7, "a quote at {at}");
    }
}

/// One byte of each kind that the subtraction and the mask treat differently:
/// below 0x20, the two bytes that end a run, bytes beside them, 0x7f, and bytes
/// whose top bit is set.
const KINDS: [u8; 16] = [0x00, 0x01, 0x1f, 0x20, 0x21, 0x22, 0x23, 0x5b, 0x5c, 0x5d, 0x7f, 0x80, 0x9f, 0xa0, 0xc3, 0xff];

#[test]
fn two_of_them_at_any_two_places_are_still_found() {
    // A borrow out of one byte of the subtraction reaches the byte above it,
    // and a byte with its top bit set is invisible to the test for one below
    // 0x20. So two of these at every pair of places in a word, with the bytes
    // beside them: the scan must never step over a byte that ends a run.
    let ends = |b: u8| matches!(b, b'"' | b'\\' | 0..=0x1f);
    for first in KINDS {
        for second in KINDS {
            for at in 0..16usize {
                for other in at + 1..16usize {
                    let mut bytes = vec![b'a'; 16];
                    bytes[at] = first;
                    bytes[other] = second;
                    let stop = bytes.iter().position(|&b| ends(b)).unwrap_or(bytes.len());
                    let fell = words(&bytes);
                    assert!(fell <= stop, "{first:#04x} at {at}, {second:#04x} at {other}: a run ends at {stop} and the scan went to {fell}");
                    assert_eq!(run(&bytes), one_at_a_time(&bytes), "{first:#04x} at {at}, {second:#04x} at {other}");
                }
            }
        }
    }
}

#[test]
fn a_word_of_bytes_with_the_top_bit_set_holds_nothing_that_ends_a_run() {
    // Text that is not ASCII is scanned whole: each of its bytes is not `"`,
    // not `\` and not below 0x20.
    let all: Vec<u8> = (0x80..=0xffu8).collect();
    assert_eq!(words(&all), all.len());
    assert_eq!(run(&all), all.len());
    // A run of spaces too, since the subtraction leaves a zero there.
    assert_eq!(words(&vec![b' '; 64]), 64);
}
