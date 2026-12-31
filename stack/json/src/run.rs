//! Where a run of text that needs no escape ends.
//!
//! Owns: the word-at-a-time scan that `encode` makes, so that one place
//! decides where a run stops.
//! Never absorbs: what happens at the byte that ends the run, which is
//! `quote`'s in `encode.rs`.
//!
//! A byte ends a run when it is `"`, `\` or below 0x20. Each of the three is
//! ASCII, so a run that stops on one starts and ends at a character boundary
//! of the text it was cut from.

/// 0x01 in each of the eight bytes of a word.
const ONES: u64 = 0x0101_0101_0101_0101;

/// The top bit of each of the eight bytes of a word.
const HIGH: u64 = 0x8080_8080_8080_8080;

/// How many bytes at the start of `bytes` lie in whole words of eight that
/// hold no `"`, no `\` and no byte below 0x20.
///
/// The byte at that offset, if there is one, may end the run. The caller
/// looks at the bytes from there one at a time, which is where a run that
/// holds no such byte at all gets its end.
#[inline]
pub(crate) fn words(bytes: &[u8]) -> usize {
    let mut word = [0u8; 8];
    let mut len = 0;
    while len + 8 <= bytes.len() {
        word.copy_from_slice(&bytes[len..len + 8]);
        if ends_run(u64::from_le_bytes(word)) {
            break;
        }
        len += 8;
    }
    len
}

/// Whether one of the eight bytes of `word` is `"`, `\` or below 0x20.
///
/// Each of the three is one subtraction of the whole word, whose top bit
/// then shows in every byte that is one of them: a byte that equals the
/// value leaves a zero there, and a byte below 0x20 borrows into it. A byte
/// beside one of those may show too, which only costs a second look at the
/// eight of it; a byte that is one of them is never missed.
#[inline]
fn ends_run(word: u64) -> bool {
    let quote = word ^ (0x22 * ONES);
    let backslash = word ^ (0x5c * ONES);
    let below = word.wrapping_sub(0x20 * ONES);
    quote.wrapping_sub(ONES) & !quote & HIGH != 0
        || backslash.wrapping_sub(ONES) & !backslash & HIGH != 0
        || below & !word & HIGH != 0
}

#[cfg(test)]
mod tests;
