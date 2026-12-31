//! Session ids. An id is all it takes to drive a session, so it has to be
//! unguessable: 128 bits from the system's random source.


/// The length of an id: 32 hex digits.
pub const LEN: usize = 32;

/// What gives an id its bytes: [`crypto::random::array`], and in a test also one that fails.
pub type Random = fn() -> Result<[u8; 16], crypto::random::Error>;

/// A new id from `random`. When the system gives no random bytes
/// this fails: a guessable id would hand the session to whoever guesses it.
pub fn new(random: Random) -> Result<String, crypto::random::Error> {
    let bytes = random()?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// Whether `id` could be one of ours: anything else is never looked up.
pub fn is_id(id: &str) -> bool {
    id.len() == LEN && id.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
