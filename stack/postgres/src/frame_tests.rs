//! Holds `Decoder` to the answers of the framing proof in `stack/postgres/src/framing`: on the cases that AnTT computes, and
//! on generated buffers against the same function written once more. That is evidence, not a proof about `Decoder`.
//!
//! A limit here is 0, or a length that breaks it is over 4096 times as long, so that the planted bug in the limit
//! (`stack/controls.py`) still fails only the test in `tests.rs` that is about it.

use crate::error::Error;
use crate::message::{Backend, Decoder};

/// `Step` of `Frame.antt`. The type is always `d` (CopyData): the decoder gives its body back as it is.
#[derive(Clone, Debug, PartialEq)]
enum Step {
    More,
    UnderFour,
    TooLarge,
    Message { body: Vec<u8>, rest: Vec<u8> },
}

/// `step` of `Frame.antt`.
fn step(max: usize, bytes: &[u8]) -> Step {
    if bytes.len() < 5 {
        return Step::More;
    }
    let have = &bytes[5..];
    let size = u32::from_be_bytes([bytes[1], bytes[2], bytes[3], bytes[4]]) as usize;
    if size < 4 || size >= 1 << 31 {
        Step::UnderFour
    } else if size - 4 > max {
        Step::TooLarge
    } else if have.len() < size - 4 {
        Step::More
    } else {
        Step::Message { body: have[..size - 4].to_vec(), rest: have[size - 4..].to_vec() }
    }
}

/// The decoder, given `bytes` in pieces of `piece` bytes, answers `expected` and keeps just the bytes after the message.
fn holds(max: usize, bytes: &[u8], piece: usize, expected: &Step) {
    let mut decoder = Decoder::new(max);
    for part in bytes.chunks(piece) {
        decoder.feed(part);
    }
    let answer = decoder.next_message();
    let what = format!("limit {max}, {} bytes, first {:?}", bytes.len(), &bytes[..bytes.len().min(24)]);
    match expected {
        Step::More => {
            assert_eq!(answer, Ok(None), "{what}");
            assert_eq!(decoder.has_pending(), !bytes.is_empty(), "{what}");
        }
        Step::UnderFour => assert_eq!(answer, Err(Error::Protocol("a message length under 4")), "{what}"),
        Step::TooLarge => assert_eq!(answer, Err(Error::TooLarge("a message from the server")), "{what}"),
        Step::Message { body, rest } => {
            assert_eq!(answer, Ok(Some(Backend::CopyData(body.clone()))), "{what}");
            assert_eq!(decoder.has_pending(), !rest.is_empty(), "{what}");
            // What is left reads as it does in a new decoder, to its end.
            let mut fresh = Decoder::new(max);
            fresh.feed(rest);
            loop {
                let next = decoder.next_message();
                assert_eq!(next, fresh.next_message(), "after the first message: {what}");
                assert_eq!(decoder.has_pending(), fresh.has_pending(), "after the first message: {what}");
                if !matches!(next, Ok(Some(_))) {
                    break;
                }
            }
        }
    }
}

/// The lists `[]` and `[ 1, 2 ]` in a text of AnTT, in order.
fn lists(text: &str) -> Vec<Vec<u8>> {
    let mut found = Vec::new();
    for part in text.split('[').skip(1) {
        let (inside, _) = part.split_once(']').unwrap();
        found.push(inside.split(',').map(str::trim).filter(|n| !n.is_empty()).map(|n| n.parse().unwrap()).collect());
    }
    found
}

#[test]
fn the_decoder_answers_the_cases_of_the_proof() {
    let mut cases = 0;
    for line in include_str!("framing/src/Cases.antt").lines().filter(|l| !l.starts_with("--")) {
        let Some((_, claim)) = line.split_once(" : step ") else { continue };
        let (input, answer) = claim.split_once(" ≡ ").unwrap();
        let (max, bytes) = input.split_once(' ').unwrap();
        let (max, bytes) = (max.parse().unwrap(), lists(bytes).remove(0));
        let expected = match answer {
            "more" => Step::More,
            "under_four" => Step::UnderFour,
            "too_large" => Step::TooLarge,
            _ => {
                assert!(answer.starts_with("message 100 "), "{line}");
                let mut parts = lists(answer);
                assert_eq!(parts.len(), 2, "{line}");
                let rest = parts.remove(1);
                Step::Message { body: parts.remove(0), rest }
            }
        };
        assert_eq!(step(max, &bytes), expected, "{line}");
        for piece in [1, 2, 5, 1000] {
            holds(max, &bytes, piece, &expected);
        }
        cases += 1;
    }
    assert_eq!(cases, 20, "Cases.antt was not read whole, or its number of cases changed");
}

#[test]
fn the_decoder_cuts_generated_buffers_as_the_proof_does() {
    let mut state = 0x9e3779b97f4a7c15u64;
    let mut below = |n: u64| {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        (state >> 16) % n
    };
    let mut seen = [0; 4];
    for _ in 0..20_000 {
        let max = if below(2) == 0 { 0 } else { 64 };
        let mut bytes = Vec::new();
        for _ in 0..1 + below(3) {
            let body = below(if max == 0 { 2 } else { 12 }) as i32;
            // Mostly the true length, else one a little off, a negative one or a huge one.
            let size = match below(8) {
                0 => body + 4 - below(5) as i32,
                1 => body + 4 + below(5) as i32,
                2 => -1 - below(1 << 31) as i32,
                3 => i32::MAX - below(1 << 30) as i32,
                _ => body + 4,
            };
            bytes.push(b'd');
            bytes.extend_from_slice(&size.to_be_bytes());
            for _ in 0..body {
                bytes.push(below(256) as u8);
            }
        }
        if below(3) == 0 {
            bytes.truncate(below(bytes.len() as u64 + 1) as usize);
        }
        let expected = step(max, &bytes);
        seen[match expected {
            Step::More => 0,
            Step::UnderFour => 1,
            Step::TooLarge => 2,
            Step::Message { .. } => 3,
        }] += 1;
        holds(max, &bytes, 1 + below(9) as usize, &expected);
    }
    assert!(seen.iter().all(|&n| n > 1000), "{seen:?}");
    // Past 64 KiB the decoder moves the bytes that are left to the front of its buffer.
    let mut bytes = vec![b'd'];
    bytes.extend_from_slice(&70_004i32.to_be_bytes());
    bytes.resize(70_005, 7);
    bytes.extend_from_slice(&[b'd', 0, 0, 0, 6, 1, 2, b'd', 0]);
    let expected = step(1 << 20, &bytes);
    assert!(matches!(&expected, Step::Message { rest, .. } if rest.len() == 9));
    holds(1 << 20, &bytes, 4096, &expected);
}

#[test]
fn the_decoder_keeps_its_place_when_asked_between_feeds() {
    let message = |body: &[u8]| [&[b'd'][..], &(body.len() as i32 + 4).to_be_bytes(), body].concat();
    let gives = |body: &[u8]| Ok(Some(Backend::CopyData(body.to_vec())));
    let big: Vec<u8> = (0..70_000u32).map(|i| (i % 251) as u8).collect();
    let cut = message(&[4, 5, 6, 7]);
    for (length, error) in [(3, Error::Protocol("a message length under 4")), (i32::MAX, Error::TooLarge("a message from the server"))] {
        let mut decoder = Decoder::new(1 << 18);
        let (early, late) = big.split_at(40_000);
        decoder.feed(&message(&big)[..5]);
        assert_eq!(decoder.next_message(), Ok(None));
        decoder.feed(early);
        assert_eq!(decoder.next_message(), Ok(None));
        // One feed ends the big message, holds a small one, and stops inside the body of a third.
        decoder.feed(&[late, &message(&[1, 2, 3]), &cut[..7]].concat());
        // Giving the big one moves the rest to the front of the buffer.
        assert_eq!(decoder.next_message(), gives(&big));
        assert_eq!(decoder.next_message(), gives(&[1, 2, 3]));
        assert_eq!(decoder.next_message(), Ok(None));
        assert!(decoder.has_pending());
        // The end of the third shows that its start was kept as it was. Four bytes of a bad header follow it.
        let bad = [&[b'd'][..], &length.to_be_bytes()].concat();
        decoder.feed(&[&cut[7..], &bad[..4]].concat());
        assert_eq!(decoder.next_message(), gives(&[4, 5, 6, 7]));
        assert_eq!(decoder.next_message(), Ok(None));
        // The fifth byte is enough to refuse it, and a good message after that changes nothing.
        decoder.feed(&bad[4..]);
        assert_eq!(decoder.next_message(), Err(error.clone()));
        decoder.feed(&cut);
        assert_eq!(decoder.next_message(), Err(error));
    }
}
