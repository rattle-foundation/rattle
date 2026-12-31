//! Protecting and opening TLS 1.3 records with ChaCha20-Poly1305 or AES-128-GCM (RFC 9846 sections 5.2, 5.3 and
//! 5.4).
//!
//! After the first keys are set, every record is a `TLSCiphertext`: a 5 byte header and the AEAD output.
//!
//! ```text
//!   header (5 bytes): 23 | 03 03 | length (2 bytes, big-endian)      the "additional data" of the AEAD
//!   encrypted_record:  AEAD(key, nonce, header, content || content_type || 0 .. 0) || tag (16 bytes)
//!   nonce = iv XOR (4 zero bytes || sequence number as 8 bytes, big-endian)
//! ```
//!
//! The inner plaintext is the content, **one byte of real content type**, and any number of zero bytes of padding.
//! The outer type is always 23 (`application_data`) so that a middlebox sees nothing of what is inside.
//!
//! # The two halves
//!
//! [`Sealer`] protects and has no `open`; [`Opener`] opens and has no `seal`. Both are made from a
//! [`TrafficSecret`](crate::schedule::TrafficSecret) and nothing else, each with its own sequence number. So write
//! keys cannot be used to read, a read counter cannot be used to write, and one half cannot be called with the
//! wrong secret's sequence number. A key update is a new `Sealer` or `Opener` made from `secret.next()`:
//! the sequence number starts at 0 with it (section 5.3), because it is a new object. The caller decides when
//! (after sending or receiving a KeyUpdate message); the records of the old keys are not opened by the new.
//!
//! # What is refused, and the alert to send
//!
//! [`OpenError::alert`] and [`SealError`] say what went wrong; the alert is an [`AlertDescription`] of section 6.2.
//!
//! | Where | What | Error | Alert |
//! |---|---|---|---|
//! | open | under 5 bytes, or a length field that is not the bytes after it | `Malformed` | decode_error (50) |
//! | open | outer type is not 23 (a plain record cannot be opened here) | `NotProtected` | unexpected_message (10) |
//! | open | length over 2^14 + 256 (checked before any decryption) | `RecordOverflow` | record_overflow (22) |
//! | open | the tag is wrong, or fewer than 16 bytes of ciphertext | `BadRecordMac` | bad_record_mac (20) |
//! | open | after decryption: over 2^14 + 1 bytes (content, type, padding) | `RecordOverflow` | record_overflow (22) |
//! | open | after decryption: only zeros, or nothing: no content type | `NoContentType` | unexpected_message (10) |
//! | open | the type is not alert (21), handshake (22) or data (23) | `UnknownContentType` | unexpected_message (10) |
//! | open | handshake or alert with no content (section 5.4 forbids it) | `EmptyContent` | unexpected_message (10) |
//! | both | the sequence number 2^64 - 1 has been used | `SequenceExhausted` | internal_error (80) |
//! | open | any call after an error | `Closed` | internal_error (80) |
//! | seal | content, type and padding together over 2^14 + 1 bytes | `TooLong` | |
//! | seal | handshake or alert with no content | `EmptyContent` | |
//! | seal | `change_cipher_spec` (20), which is never protected | `NotProtectable` | |
//!
//! **A failed `open` ends the `Opener` for good**: every error of it is fatal in TLS 1.3 (no early data is
//! tried here), and an `Opener` that went on could be driven to read records out of order. A failed `seal` changes
//! nothing and uses no sequence number. The last sequence number, 2^64 - 1, can be used once: the next call fails
//! with `SequenceExhausted`, and the sequence number never wraps, since a nonce used twice under one key
//! would give away the plaintexts (RFC 9846 section 5.3: rekey or end the connection; the caller does either).
//! At 2^14 bytes a record, 2^64 records are far out of reach, and for ChaCha20-Poly1305 the RFC (section 5.5) says
//! the sequence number would wrap before the safety limit of the cipher is reached.
//!
//! # Decisions
//!
//! * **The version field of the header is not checked** when opening. RFC 9846 section 5.1 says that
//!   `legacy_record_version` "MUST be ignored for all purposes". It still counts: the 5 header bytes as they
//!   came are the additional data, so a wrong version makes the tag wrong when the sender used another. Sealing
//!   always writes 03 03.
//! * **The padding** is a number the caller gives (`padding` zero bytes). The code has no policy. It is limited
//!   by the record size, as the content is (section 5.4).
//! * **One `ContentType`, and the rule for 20 (`change_cipher_spec`).** The type is the one of `plaintext`,
//!   which has all four. A plain record of type 20 may appear in the handshake for compatibility
//!   and is the business of the record header code; it is never protected. The type cannot say that (it would
//!   need a second enum, or a wrapper that every caller must convert), so one function of each half does: `seal`
//!   refuses a 20 (`SealError::NotProtectable`) and `open` refuses an inner 20 like any type that is not one
//!   (`UnknownContentType(20)`), so `Opened::content_type` is never `ChangeCipherSpec`. An outer type 20 is
//!   `NotProtected`. Each of the three has a test and a planted bug.
//!
//!   **What this means for the caller.** A failed `open` ends the `Opener`, and a record of outer type 20 is
//!   a failed `open`. Section 5 says that a receiver may get a plain `change_cipher_spec` record (one byte, 1) at
//!   any time after the first ClientHello and before the peer's Finished, and must drop it, "so it is
//!   necessary to detect this condition prior to attempting to deprotect the record". So the state machine
//!   must sort the records by outer type before it calls `open`: a 20 is dropped (or refused, if it is not
//!   one byte of 1, or outside that window), a plain `alert` is read as it is while no keys are set, and only
//!   records of outer type 23 go to `open`.
//!
//! # Bounds
//!
//! A record holds at most `MAX_INNER` = 2^14 + 1 bytes of inner plaintext, so at most 2^14 + 1 + 16 bytes after
//! the header: the length field (2 bytes, at most 65,535) cannot overflow, and the sum `content + 1 + padding` is
//! made with `checked_add`, so a `padding` of `usize::MAX` is `TooLong` and not a wrap. The sequence number is
//! kept as `Option<u64>`: `None` after 2^64 - 1 has been used; the increment is `checked_add`.
//!
//! # Secrets, branches and indexes
//!
//! No branch and no index depends on a key. The branches are on lengths, the sequence number and the type byte
//! of a record (public, or plaintext after the tag was checked). The scan for the end of the padding takes as
//! many steps as there are zero bytes: the padding hides the size from the network, not from the machine that
//! reads the record, and the length of the content is known to the program that receives it anyway. The tag is
//! compared by `crypto::aead` with `ct::eq`, before anything is decrypted. Nothing checks the timing by machine,
//! and the keys are not wiped from memory.
//!
//! Status: plain Rust, tested against records made by OpenSSL (both sides of two sessions, byte for byte) and
//! the cases in the tests below. The nonce, the header, the counter, `seal` and `open` (a record opens to what was
//! sealed, and nothing opens that was not) are proved for both suites, and `rekey` of `Sealer` and `Opener`
//! (`stack/crypto/tls/src/record.rt`, README of `stack/crypto`). The limit of 2^24 records of an AES-GCM key is proved
//! for one [`GcmSealer`]; the key update before it, `SuiteSealer` and `SuiteOpener` are tested, not proved.

use crate::error::AlertDescription;
use crate::plaintext::{ContentType, HEADER_LEN, LEGACY_VERSION, MAX_PLAINTEXT_LEN, MAX_PROTECTED_LEN};
use crate::schedule::{Keys, Suite, TrafficSecret, IV_LEN, KEY_LEN};
use crypto::aead;
use crypto::gcm::Aes128Gcm;
use std::fmt;
// The record header and the two length limits are those of `plaintext` (HEADER_LEN, MAX_PLAINTEXT_LEN = 2^14,
// MAX_PROTECTED_LEN = 2^14 + 256), and so is `ContentType`: there is one of each in the crate.
// BEGIN tls/src/record.rt, without its clauses. The test `proved::text_is_that_of_record_rt` checks it.
/// The most the inner plaintext holds: content, the type byte and padding (section 5.4).
pub const MAX_INNER: usize = MAX_PLAINTEXT_LEN + 1;
/// The bytes the tag adds.
pub const TAG_LEN: usize = aead::TAG_LEN;

/// The outer type of every protected record, `application_data`.
const OUTER_TYPE: u8 = ContentType::ApplicationData.to_u8();
/// The version in the header of every record that is sealed: TLS 1.2 (section 5.2).
const LEGACY_BYTES: [u8; 2] = LEGACY_VERSION.to_be_bytes();

/// Why a record was not sealed.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SealError {
    /// Content, the type byte and padding are more than `MAX_INNER` bytes.
    TooLong,
    /// A handshake or alert record with no content (section 5.4).
    EmptyContent,
    /// `change_cipher_spec` is never protected.
    NotProtectable,
    /// All 2^64 sequence numbers have been used.
    SequenceExhausted,
}

/// Why a record was not opened.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OpenError {
    /// Fewer than 5 bytes, or a length field that is not the number of bytes after the header.
    Malformed,
    /// The outer type is not 23.
    NotProtected,
    /// The length field is over 2^14 + 256, or the plaintext over 2^14 + 1 bytes.
    RecordOverflow,
    /// The tag is wrong (or there is no room for one).
    BadRecordMac,
    /// Nothing but zero bytes inside: no content type.
    NoContentType,
    /// The byte after the content is not a type that may be protected (not a type at all, or 20).
    UnknownContentType(u8),
    /// A handshake or alert record with no content.
    EmptyContent(ContentType),
    /// All 2^64 sequence numbers have been used.
    SequenceExhausted,
    /// An earlier call failed. The connection has to be closed.
    Closed,
}

/// The nonce of the record with this sequence number: the IV, with the number as 8 bytes (big-endian) at its end
/// XORed in (section 5.3: the number "padded to the left with zeros to iv_length", then XORed).
fn nonce(iv: &[u8; IV_LEN], sequence: u64) -> [u8; IV_LEN] {
    let mut nonce = *iv;
    let number = sequence.to_be_bytes();
    for i in 0..number.len() {
        nonce[IV_LEN - number.len() + i] ^= number[i];
    }
    nonce
}

/// The header of a record whose body is `body_len` bytes (at most 2^14 + 256 + 1 here, so it fits).
fn header(version: [u8; 2], body_len: usize) -> [u8; HEADER_LEN] {
    [OUTER_TYPE, version[0], version[1], (body_len >> 8) as u8, body_len as u8]
}

/// The sequence number after `sequence`, or `None` if that was the last.
fn after(sequence: u64) -> Option<u64> {
    sequence.checked_add(1)
}

/// The inner plaintext of section 5.4: the content, the type byte and `padding` zero bytes.
fn inner_plaintext(content: &[u8], type_byte: u8, padding: usize) -> Vec<u8> {
    let mut inner = Vec::with_capacity(content.len() + 1 + padding);
    inner.extend_from_slice(content);
    inner.push(type_byte);
    for _ in 0..padding {
        inner.push(0);
    }
    inner
}

/// The writing half of a direction.
pub struct Sealer {
    key: [u8; KEY_LEN],
    iv: [u8; IV_LEN],
    /// The sequence number of the next record, or `None` when all have been used.
    next: Option<u64>,
}

impl Sealer {
    /// A sealer with the keys of `secret`, at sequence number 0.
    pub fn new(secret: &TrafficSecret) -> Sealer {
        let Keys { key, iv } = secret.keys();
        Sealer { key, iv, next: Some(0) }
    }

    /// Seals an inner plaintext that is already made, in place: `inner` ends as the ciphertext and the tag, and the
    /// whole record is returned. The tests make odd ones with it (and a version of 3, 1). On an error `inner` is as
    /// it was and the sequence number is not used: when all have been used, nothing is encrypted.
    fn seal_into(&mut self, version: [u8; 2], inner: &mut Vec<u8>) -> Result<Vec<u8>, SealError> {
        let sequence = self.next.ok_or(SealError::SequenceExhausted)?;
        let header = header(version, inner.len() + TAG_LEN);
        let nonce = nonce(&self.iv, sequence);
        match aead::seal_in_place(&self.key, &nonce, &header, inner) {
            Ok(()) => {}
            Err(_) => return Err(SealError::TooLong),
        }
        self.next = after(sequence);
        let mut record = Vec::with_capacity(HEADER_LEN + inner.len());
        record.extend_from_slice(&header);
        record.extend_from_slice(inner);
        Ok(record)
    }
}

/// The reading half of a direction.
pub struct Opener {
    key: [u8; KEY_LEN],
    iv: [u8; IV_LEN],
    /// The sequence number of the next record, or `None` when all have been used.
    next: Option<u64>,
    /// Set by the first error: nothing is read after it.
    failed: bool,
}

impl Opener {
    /// An opener with the keys of `secret`, at sequence number 0.
    pub fn new(secret: &TrafficSecret) -> Opener {
        let Keys { key, iv } = secret.keys();
        Opener { key, iv, next: Some(0), failed: false }
    }

    /// Decrypts the body of one record whose 5 byte header is `header`: the tag is checked against the header and the
    /// nonce of the next sequence number, and only then is anything decrypted. When all sequence numbers have been
    /// used it fails before the tag is looked at; when the tag is wrong the sequence number is not used.
    fn open_body(&mut self, header: &[u8], body: &[u8]) -> Result<Vec<u8>, OpenError> {
        let sequence = self.next.ok_or(OpenError::SequenceExhausted)?;
        let mut inner = body.to_vec();
        let nonce = nonce(&self.iv, sequence);
        match aead::open_in_place(&self.key, &nonce, header, &mut inner) {
            Ok(()) => {}
            Err(_) => return Err(OpenError::BadRecordMac),
        }
        self.next = after(sequence);
        Ok(inner)
    }
}

/// What `Opener::open` found in a record.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Opened {
    pub content_type: ContentType,
    pub content: Vec<u8>,
    /// How many zero bytes of padding followed the content type.
    pub padding: usize,
}

/// The number of bytes up to and with the last one that is not zero (0 if all are zero).
fn last_nonzero(inner: &[u8]) -> usize {
    let mut at = inner.len();
    while at > 0 && inner[at - 1] == 0 {
        at -= 1;
    }
    at
}

/// Takes the content type and the padding off an inner plaintext (section 5.4: from the end, the first byte that
/// is not zero is the type).
fn split_inner(mut inner: Vec<u8>) -> Result<Opened, OpenError> {
    if inner.len() > MAX_INNER {
        return Err(OpenError::RecordOverflow);
    }
    let at = last_nonzero(&inner);
    if at == 0 {
        return Err(OpenError::NoContentType);
    }
    let at = at - 1;
    let padding = inner.len() - at - 1;
    let value = inner[at];
    inner.truncate(at);
    let content_type = match ContentType::from_u8(value) {
        Some(ContentType::ChangeCipherSpec) | None => return Err(OpenError::UnknownContentType(value)),
        Some(found) => found,
    };
    if inner.is_empty() && content_type.to_u8() != OUTER_TYPE {
        return Err(OpenError::EmptyContent(content_type));
    }
    Ok(Opened { content_type, content: inner, padding })
}

/// `change_cipher_spec`, which is never protected.
const CHANGE_CIPHER_SPEC: u8 = ContentType::ChangeCipherSpec.to_u8();

impl Sealer {
    /// The whole record (header and ciphertext) for `content` of type `content_type` with `padding` zero bytes
    /// after the type byte. It fails, and changes nothing, if the inner plaintext would be over `MAX_INNER`
    /// bytes, or if a handshake or alert has no content, or if the sequence numbers are used up.
    pub fn seal(&mut self, content_type: ContentType, content: &[u8], padding: usize) -> Result<Vec<u8>, SealError> {
        let type_byte = content_type.to_u8();
        if type_byte == CHANGE_CIPHER_SPEC {
            return Err(SealError::NotProtectable);
        }
        if content.is_empty() && type_byte != OUTER_TYPE {
            return Err(SealError::EmptyContent);
        }
        if content.len() >= MAX_INNER || padding > MAX_INNER - 1 - content.len() {
            return Err(SealError::TooLong);
        }
        let mut inner = inner_plaintext(content, type_byte, padding);
        self.seal_into(LEGACY_BYTES, &mut inner)
    }
}

impl Opener {
    /// Opens one whole record: the 5 byte header and exactly the number of bytes its length field says. On any
    /// error the `Opener` is finished (see the table in the module doc).
    pub fn open(&mut self, record: &[u8]) -> Result<Opened, OpenError> {
        if self.failed {
            return Err(OpenError::Closed);
        }
        let result = self.open_one(record);
        if result.is_err() {
            self.failed = true;
        }
        result
    }

    fn open_one(&mut self, record: &[u8]) -> Result<Opened, OpenError> {
        if record.len() < HEADER_LEN {
            return Err(OpenError::Malformed);
        }
        let header = &record[..HEADER_LEN];
        let body = &record[HEADER_LEN..];
        let length = usize::from(header[3]) * 256 + usize::from(header[4]);
        if length != body.len() {
            return Err(OpenError::Malformed);
        }
        if header[0] != OUTER_TYPE {
            return Err(OpenError::NotProtected);
        }
        if length > MAX_PROTECTED_LEN {
            return Err(OpenError::RecordOverflow);
        }
        let inner = self.open_body(header, body)?;
        split_inner(inner)
    }
}

impl Sealer {
    /// After a key update (section 7.2) with `secret`, the current secret of this direction: this sealer is replaced
    /// whole by one with the keys of the next secret, at sequence number 0. What is left of the old key, of its
    /// counter or of anything else in it is nothing: the contract says what every field is, and none of it is said
    /// from `self.old`.
    pub fn rekey(&mut self, secret: &TrafficSecret) {
        *self = Sealer::new(&secret.next());
    }
}

impl Opener {
    /// The same for the reading half: the opener is replaced whole, at sequence number 0, and it has not failed.
    pub fn rekey(&mut self, secret: &TrafficSecret) {
        *self = Opener::new(&secret.next());
    }
}

/// How many records one AES-GCM key seals. RFC 9846 section 5.5 puts the limit at 2^24.5 records of full size; a
/// [`GcmSealer`] refuses the record with this sequence number and every one after it, as when the numbers are used up.
pub const AES_GCM_RECORDS: u64 = 1 << 24;

/// The writing half of a direction under `TLS_AES_128_GCM_SHA256`.
pub struct GcmSealer {
    cipher: Aes128Gcm,
    iv: [u8; IV_LEN],
    /// The sequence number of the next record, or `None` when all have been used.
    next: Option<u64>,
}

impl GcmSealer {
    /// A sealer with the AES-128 keys of `secret`, at sequence number 0.
    pub fn new(secret: &TrafficSecret) -> GcmSealer {
        let (key, iv) = secret.aes_128_keys();
        GcmSealer { cipher: Aes128Gcm::new(&key), iv, next: Some(0) }
    }

    /// As [`Sealer::seal`]: the same refusals, in the same order, and then the limit of the key.
    pub fn seal(&mut self, content_type: ContentType, content: &[u8], padding: usize) -> Result<Vec<u8>, SealError> {
        let type_byte = content_type.to_u8();
        if type_byte == CHANGE_CIPHER_SPEC {
            return Err(SealError::NotProtectable);
        }
        if content.is_empty() && type_byte != OUTER_TYPE {
            return Err(SealError::EmptyContent);
        }
        if content.len() >= MAX_INNER || padding > MAX_INNER - 1 - content.len() {
            return Err(SealError::TooLong);
        }
        let sequence = self.next.ok_or(SealError::SequenceExhausted)?;
        if sequence >= AES_GCM_RECORDS {
            return Err(SealError::SequenceExhausted);
        }
        let mut inner = inner_plaintext(content, type_byte, padding);
        let header = header(LEGACY_BYTES, inner.len() + TAG_LEN);
        let nonce = nonce(&self.iv, sequence);
        match self.cipher.seal_in_place(&nonce, &header, &mut inner) {
            Ok(()) => {}
            Err(_) => return Err(SealError::TooLong),
        }
        self.next = after(sequence);
        let mut record = Vec::with_capacity(HEADER_LEN + inner.len());
        record.extend_from_slice(&header);
        record.extend_from_slice(&inner);
        Ok(record)
    }
}

/// The reading half of a direction under `TLS_AES_128_GCM_SHA256`.
pub struct GcmOpener {
    cipher: Aes128Gcm,
    iv: [u8; IV_LEN],
    /// The sequence number of the next record, or `None` when all have been used.
    next: Option<u64>,
    /// Set by the first error: nothing is read after it.
    failed: bool,
}

impl GcmOpener {
    /// An opener with the AES-128 keys of `secret`, at sequence number 0.
    pub fn new(secret: &TrafficSecret) -> GcmOpener {
        let (key, iv) = secret.aes_128_keys();
        GcmOpener { cipher: Aes128Gcm::new(&key), iv, next: Some(0), failed: false }
    }

    /// As [`Opener::open_body`]: the tag is checked against the header and the nonce of the next sequence number,
    /// and only then is anything decrypted.
    fn open_body(&mut self, header: &[u8], body: &[u8]) -> Result<Vec<u8>, OpenError> {
        let sequence = self.next.ok_or(OpenError::SequenceExhausted)?;
        let mut inner = body.to_vec();
        let nonce = nonce(&self.iv, sequence);
        match self.cipher.open_in_place(&nonce, header, &mut inner) {
            Ok(()) => {}
            Err(_) => return Err(OpenError::BadRecordMac),
        }
        self.next = after(sequence);
        Ok(inner)
    }
}

impl GcmOpener {
    /// As [`Opener::open`]: one whole record, and the opener is finished after an error.
    pub fn open(&mut self, record: &[u8]) -> Result<Opened, OpenError> {
        if self.failed {
            return Err(OpenError::Closed);
        }
        let result = self.open_one(record);
        if result.is_err() {
            self.failed = true;
        }
        result
    }

    fn open_one(&mut self, record: &[u8]) -> Result<Opened, OpenError> {
        if record.len() < HEADER_LEN {
            return Err(OpenError::Malformed);
        }
        let header = &record[..HEADER_LEN];
        let body = &record[HEADER_LEN..];
        let length = usize::from(header[3]) * 256 + usize::from(header[4]);
        if length != body.len() {
            return Err(OpenError::Malformed);
        }
        if header[0] != OUTER_TYPE {
            return Err(OpenError::NotProtected);
        }
        if length > MAX_PROTECTED_LEN {
            return Err(OpenError::RecordOverflow);
        }
        let inner = self.open_body(header, body)?;
        split_inner(inner)
    }
}
// END tls/src/record.rt

impl fmt::Display for SealError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SealError::TooLong => write!(f, "the record would be longer than 2^14 + 1 bytes before the tag"),
            SealError::EmptyContent => write!(f, "a handshake or alert record must not be empty"),
            SealError::NotProtectable => write!(f, "change_cipher_spec records are never protected"),
            SealError::SequenceExhausted => write!(f, "the sequence number would wrap"),
        }
    }
}

impl std::error::Error for SealError {}
impl OpenError {
    /// The `AlertDescription` to send for this (RFC 9846 section 6.2).
    pub fn alert(self) -> AlertDescription {
        match self {
            OpenError::Malformed => AlertDescription::DecodeError,
            OpenError::NotProtected | OpenError::NoContentType | OpenError::UnknownContentType(_) => {
                AlertDescription::UnexpectedMessage
            }
            OpenError::EmptyContent(_) => AlertDescription::UnexpectedMessage,
            OpenError::RecordOverflow => AlertDescription::RecordOverflow,
            OpenError::BadRecordMac => AlertDescription::BadRecordMac,
            OpenError::SequenceExhausted | OpenError::Closed => AlertDescription::InternalError,
        }
    }
}

impl fmt::Display for OpenError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            OpenError::Malformed => write!(f, "the record is cut or its length field is wrong"),
            OpenError::NotProtected => write!(f, "the record is not a protected record (outer type is not 23)"),
            OpenError::RecordOverflow => write!(f, "the record is longer than the limit"),
            OpenError::BadRecordMac => write!(f, "the record does not check out"),
            OpenError::NoContentType => write!(f, "the record has no content type inside"),
            OpenError::UnknownContentType(t) => write!(f, "the record has an unknown content type inside: {t}"),
            OpenError::EmptyContent(t) => write!(f, "an empty {t:?} record"),
            OpenError::SequenceExhausted => write!(f, "the sequence number would wrap"),
            OpenError::Closed => write!(f, "an earlier record failed, so no more are read"),
        }
    }
}

impl std::error::Error for OpenError {}

impl Sealer {
    /// How many more records this key seals.
    pub fn records_left(&self) -> u64 {
        self.next.map_or(0, |next| (u64::MAX - next).saturating_add(1))
    }

    /// Jumps to a sequence number with the key as it is, for the tests of the limit.
    #[cfg(test)]
    pub(crate) fn skip_to(&mut self, sequence: u64) {
        self.next = Some(sequence);
    }

    /// A sealer at a given sequence number, for the tests.
    #[cfg(test)]
    pub(crate) fn starting_at(secret: &TrafficSecret, sequence: u64) -> Sealer {
        Sealer { next: Some(sequence), ..Sealer::new(secret) }
    }

    /// `seal_into` for an inner plaintext that is passed by value, for the tests.
    #[cfg(test)]
    fn seal_inner(&mut self, version: [u8; 2], mut inner: Vec<u8>) -> Result<Vec<u8>, SealError> {
        self.seal_into(version, &mut inner)
    }
}

impl Opener {
    /// Jumps to a sequence number with the key as it is, for the tests of the limit.
    #[cfg(test)]
    pub(crate) fn skip_to(&mut self, sequence: u64) {
        self.next = Some(sequence);
    }

    /// An opener at a given sequence number, for the tests.
    #[cfg(test)]
    pub(crate) fn starting_at(secret: &TrafficSecret, sequence: u64) -> Opener {
        Opener { next: Some(sequence), ..Opener::new(secret) }
    }
}

impl GcmSealer {
    /// Jumps to a sequence number with the key as it is, for the tests of the limit.
    #[cfg(test)]
    pub(crate) fn skip_to(&mut self, sequence: u64) {
        self.next = Some(sequence);
    }

    /// How many more records this key seals.
    pub fn records_left(&self) -> u64 {
        self.next.map_or(0, |n| AES_GCM_RECORDS.saturating_sub(n))
    }
}

impl GcmOpener {
    /// Jumps to a sequence number with the key as it is, for the tests of the limit.
    #[cfg(test)]
    pub(crate) fn skip_to(&mut self, sequence: u64) {
        self.next = Some(sequence);
    }
}

/// The writing half under the suite that was chosen.
pub enum SuiteSealer {
    ChaCha(Sealer),
    Aes128(GcmSealer),
}

impl SuiteSealer {
    /// A sealer at sequence number 0 with the keys of `secret` for `suite`.
    pub fn new(suite: Suite, secret: &TrafficSecret) -> SuiteSealer {
        match suite {
            Suite::ChaCha20Poly1305 => SuiteSealer::ChaCha(Sealer::new(secret)),
            Suite::Aes128Gcm => SuiteSealer::Aes128(GcmSealer::new(secret)),
        }
    }

    pub fn seal(&mut self, content_type: ContentType, content: &[u8], padding: usize) -> Result<Vec<u8>, SealError> {
        match self {
            SuiteSealer::ChaCha(sealer) => sealer.seal(content_type, content, padding),
            SuiteSealer::Aes128(sealer) => sealer.seal(content_type, content, padding),
        }
    }

    /// Jumps to a sequence number with the key as it is, for the tests of the limit.
    #[cfg(test)]
    pub(crate) fn skip_to(&mut self, sequence: u64) {
        match self {
            SuiteSealer::ChaCha(sealer) => sealer.skip_to(sequence),
            SuiteSealer::Aes128(sealer) => sealer.skip_to(sequence),
        }
    }

    /// How many more records this key seals. The caller changes its key while this write and the `KeyUpdate`, which
    /// is itself a record under the old key, still fit.
    pub fn records_left(&self) -> u64 {
        match self {
            SuiteSealer::ChaCha(sealer) => sealer.records_left(),
            SuiteSealer::Aes128(sealer) => sealer.records_left(),
        }
    }
}

/// The reading half under the suite that was chosen.
pub enum SuiteOpener {
    ChaCha(Opener),
    Aes128(GcmOpener),
}

impl SuiteOpener {
    /// An opener at sequence number 0 with the keys of `secret` for `suite`.
    pub fn new(suite: Suite, secret: &TrafficSecret) -> SuiteOpener {
        match suite {
            Suite::ChaCha20Poly1305 => SuiteOpener::ChaCha(Opener::new(secret)),
            Suite::Aes128Gcm => SuiteOpener::Aes128(GcmOpener::new(secret)),
        }
    }

    /// Jumps to a sequence number with the key as it is, for the tests of the limit.
    #[cfg(test)]
    pub(crate) fn skip_to(&mut self, sequence: u64) {
        match self {
            SuiteOpener::ChaCha(opener) => opener.skip_to(sequence),
            SuiteOpener::Aes128(opener) => opener.skip_to(sequence),
        }
    }

    pub fn open(&mut self, record: &[u8]) -> Result<Opened, OpenError> {
        match self {
            SuiteOpener::ChaCha(opener) => opener.open(record),
            SuiteOpener::Aes128(opener) => opener.open(record),
        }
    }
}

macro_rules! no_keys_in_debug {
    ($($name:ident),*) => {$(
        impl fmt::Debug for $name {
            fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                write!(f, concat!(stringify!($name), " {{ next: {:?}, .. }}"), self.next)
            }
        }
    )*};
}

no_keys_in_debug!(Sealer, Opener, GcmSealer, GcmOpener);

impl fmt::Debug for SuiteSealer {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SuiteSealer::ChaCha(sealer) => write!(f, "SuiteSealer::ChaCha({sealer:?})"),
            SuiteSealer::Aes128(sealer) => write!(f, "SuiteSealer::Aes128({sealer:?})"),
        }
    }
}

impl fmt::Debug for SuiteOpener {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SuiteOpener::ChaCha(opener) => write!(f, "SuiteOpener::ChaCha({opener:?})"),
            SuiteOpener::Aes128(opener) => write!(f, "SuiteOpener::Aes128({opener:?})"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use AlertDescription as A;
    use crate::testing::{unhex, Rng};

    fn secret(n: u8) -> TrafficSecret {
        TrafficSecret::from_bytes([n; 32])
    }


    /// RFC 8446 sections 7.2 and 5.3: after a key update both halves use the keys of the next secret and count from 0.
    /// The expected halves are made from that secret; an old opener, or an old record, must not fit.
    #[test]
    fn a_rekeyed_half_has_the_next_keys_and_counts_from_zero() {
        let data = ContentType::ApplicationData;
        let (mut sealer, mut opener) = (Sealer::new(&secret(1)), Opener::new(&secret(1)));
        let old = sealer.seal(data, b"old", 0).unwrap();
        assert!(opener.open(&old).is_ok());
        sealer.rekey(&secret(1));
        let new = sealer.seal(data, b"new", 0).unwrap();
        assert_eq!(Opener::new(&secret(1).next()).open(&new).unwrap().content, b"new");
        assert!(matches!(Opener::new(&secret(1)).open(&new), Err(OpenError::BadRecordMac)));
        opener.rekey(&secret(1));
        assert_eq!(opener.open(&new).unwrap().content, b"new");
        // A record under the old key, replayed after the update, is refused and ends the reading half for good.
        assert!(matches!(opener.open(&old), Err(OpenError::BadRecordMac)));
        assert!(matches!(opener.open(&new), Err(OpenError::Closed)));
    }

    #[test]
    fn an_aes_gcm_key_stops_sealing_at_its_limit_and_a_chacha_key_does_not() {
        let data = ContentType::ApplicationData;
        let mut aes = GcmSealer::new(&secret(1));
        aes.next = Some(AES_GCM_RECORDS - 1);
        assert_eq!(aes.records_left(), 1);
        assert!(aes.seal(data, b"last", 0).is_ok());
        assert_eq!(aes.records_left(), 0);
        assert_eq!(aes.seal(data, b"over", 0), Err(SealError::SequenceExhausted));
        let mut chacha = Sealer::starting_at(&secret(1), AES_GCM_RECORDS);
        assert!(chacha.seal(data, b"on", 0).is_ok());
    }

    #[test]
    fn the_two_suites_do_not_open_each_others_records() {
        let record = GcmSealer::new(&secret(1)).seal(ContentType::ApplicationData, b"x", 0).unwrap();
        assert!(GcmOpener::new(&secret(1)).open(&record).is_ok());
        assert!(matches!(Opener::new(&secret(1)).open(&record), Err(OpenError::BadRecordMac)));
        let record = Sealer::new(&secret(1)).seal(ContentType::ApplicationData, b"x", 0).unwrap();
        assert!(matches!(GcmOpener::new(&secret(1)).open(&record), Err(OpenError::BadRecordMac)));
    }

    #[test]
    fn the_gcm_halves_refuse_what_the_proved_halves_refuse() {
        let mut s = GcmSealer::new(&secret(2));
        assert_eq!(s.seal(ContentType::ChangeCipherSpec, b"x", 0), Err(SealError::NotProtectable));
        assert_eq!(s.seal(ContentType::Alert, b"", 0), Err(SealError::EmptyContent));
        assert_eq!(s.seal(ContentType::ApplicationData, &vec![0; MAX_INNER], 0), Err(SealError::TooLong));
        assert_eq!(s.seal(ContentType::ApplicationData, b"a", MAX_INNER - 1), Err(SealError::TooLong));
        let mut o = GcmOpener::new(&secret(2));
        let good = GcmSealer::new(&secret(2)).seal(ContentType::Handshake, b"hello", 3).unwrap();
        let mut bad = good.clone();
        *bad.last_mut().unwrap() ^= 1;
        assert_eq!(o.open(&bad), Err(OpenError::BadRecordMac));
        assert_eq!(o.open(&good), Err(OpenError::Closed));
        let opened = GcmOpener::new(&secret(2)).open(&good).unwrap();
        assert_eq!((opened.content_type, opened.content, opened.padding), (ContentType::Handshake, b"hello".to_vec(), 3));
    }

    #[test]
    fn the_gcm_sealer_has_the_empty_content_rules_of_the_proved_one() {
        let mut s = GcmSealer::new(&secret(2));
        for content_type in [ContentType::Handshake, ContentType::Alert] {
            assert_eq!(s.seal(content_type, b"", 0), Err(SealError::EmptyContent));
        }
        assert!(s.seal(ContentType::ApplicationData, b"", 0).is_ok());
    }

    #[test]
    fn the_gcm_halves_stop_at_the_last_sequence_number_and_do_not_wrap() {
        let mut s = GcmSealer::new(&secret(2));
        s.next = None;
        assert_eq!(s.seal(ContentType::ApplicationData, b"x", 0), Err(SealError::SequenceExhausted));
        let good = GcmSealer::new(&secret(2)).seal(ContentType::ApplicationData, b"x", 0).unwrap();
        let mut o = GcmOpener::new(&secret(2));
        o.next = None;
        assert_eq!(o.open(&good), Err(OpenError::SequenceExhausted));
    }

    #[test]
    fn the_gcm_opener_refuses_the_malformed_records_the_proved_one_refuses() {
        let good = GcmSealer::new(&secret(2)).seal(ContentType::ApplicationData, b"x", 0).unwrap();
        let mut longer = good.clone();
        longer.push(0);
        assert_eq!(GcmOpener::new(&secret(2)).open(&longer), Err(OpenError::Malformed));
        assert_eq!(GcmOpener::new(&secret(2)).open(&good[..HEADER_LEN - 1]), Err(OpenError::Malformed));
        let mut other = good.clone();
        other[0] = 22;
        assert_eq!(GcmOpener::new(&secret(2)).open(&other), Err(OpenError::NotProtected));
        let n = MAX_PROTECTED_LEN + 1;
        let mut big = vec![23, 3, 3, (n >> 8) as u8, n as u8];
        big.extend(vec![0; n]);
        assert_eq!(GcmOpener::new(&secret(2)).open(&big), Err(OpenError::RecordOverflow));
        assert!(GcmOpener::new(&secret(2)).open(&good).is_ok());
    }

    /// A pair that talk to each other.
    fn pair() -> (Sealer, Opener) {
        (Sealer::new(&secret(1)), Opener::new(&secret(1)))
    }

    const TYPES: [ContentType; 3] = [ContentType::Alert, ContentType::Handshake, ContentType::ApplicationData];

    #[test]
    fn the_nonce_is_the_iv_with_the_sequence_number_xored_in_at_the_end() {
        // A second implementation in Python (`hmac`, `hashlib`): iv 00 01 .. 0b, sequence number
        // 0x0102030405060708, and 2^64 - 1.
        let iv: [u8; 12] = (0u8..12).collect::<Vec<u8>>().try_into().expect("12");
        assert_eq!(nonce(&iv, 0), iv);
        assert_eq!(nonce(&iv, 0x0102030405060708)[..], unhex("00010203050705030d0f0d03")[..]);
        assert_eq!(nonce(&iv, u64::MAX)[..], unhex("00010203fbfaf9f8f7f6f5f4")[..]);
        // The first 4 bytes of the IV are never touched; the number is big-endian: 1 changes the last byte only.
        let mut want = iv;
        want[11] ^= 1;
        assert_eq!(nonce(&iv, 1), want);
    }

    #[test]
    fn the_header_and_the_length_of_a_sealed_record() {
        let (mut sealer, _) = pair();
        let cases = [(0usize, 0usize), (1, 0), (5, 3), (100, 0), (16383, 1), (16384, 0), (0, 50)];
        for (i, (content, padding)) in cases.into_iter().enumerate() {
            let record = sealer.seal(ContentType::ApplicationData, &vec![9u8; content], padding).expect("fits");
            assert_eq!(record.len(), HEADER_LEN + content + 1 + padding + TAG_LEN, "record {i}");
            let body = content + 1 + padding + TAG_LEN;
            assert_eq!(record[..5], [23, 3, 3, (body >> 8) as u8, body as u8], "record {i}");
        }
    }

    #[test]
    fn records_of_every_type_size_and_padding_round_trip() {
        let (mut sealer, mut opener) = pair();
        let mut rng = Rng(1);
        for _ in 0..300 {
            let kind = TYPES[rng.below(3)];
            let len = match rng.below(4) {
                0 => rng.below(4),
                1 => rng.below(100),
                2 => rng.below(2000),
                _ => MAX_PLAINTEXT_LEN - rng.below(3),
            };
            let content = rng.bytes(len.max(1));
            let padding = if rng.below(2) == 0 { 0 } else { rng.below(MAX_INNER - content.len()) };
            let record = sealer.seal(kind, &content, padding).expect("fits");
            let opened = opener.open(&record).expect("opens");
            assert_eq!(opened, Opened { content_type: kind, content, padding });
        }
    }

    #[test]
    fn an_empty_application_data_record_is_fine_and_an_empty_handshake_or_alert_is_not() {
        let (mut sealer, mut opener) = pair();
        for padding in [0, 1, 40] {
            let record = sealer.seal(ContentType::ApplicationData, &[], padding).expect("allowed");
            let want = Opened { content_type: ContentType::ApplicationData, content: vec![], padding };
            assert_eq!(opener.open(&record), Ok(want));
        }
        for kind in [ContentType::Handshake, ContentType::Alert] {
            assert_eq!(sealer.seal(kind, &[], 0), Err(SealError::EmptyContent));
            assert_eq!(sealer.seal(kind, &[], 10), Err(SealError::EmptyContent));
        }
        // The refusals used no sequence number: the next record is number 3, and the opener is at 3.
        let record = sealer.seal(ContentType::Handshake, b"x", 0).expect("fits");
        assert_eq!(opener.open(&record).expect("opens").content, b"x");
    }

    #[test]
    fn the_longest_record_and_one_byte_more() {
        let (mut sealer, mut opener) = pair();
        // Inner plaintext: content, type, padding: at most 2^14 + 1 bytes.
        let full = sealer.seal(ContentType::ApplicationData, &vec![1; MAX_PLAINTEXT_LEN], 0).expect("2^14 bytes fit");
        assert_eq!(full.len(), 5 + 16384 + 1 + 16);
        assert_eq!(opener.open(&full).expect("opens").content.len(), MAX_PLAINTEXT_LEN);
        let almost = vec![1; MAX_PLAINTEXT_LEN - 1];
        let padded = sealer.seal(ContentType::ApplicationData, &almost, 1).expect("2^14 + 1 inner");
        assert_eq!(padded.len(), full.len());
        assert_eq!(opener.open(&padded).expect("opens").padding, 1);
        let before = sealer.next;
        let too_much = vec![1; MAX_PLAINTEXT_LEN + 1];
        assert_eq!(sealer.seal(ContentType::ApplicationData, &too_much, 0), Err(SealError::TooLong));
        assert_eq!(sealer.seal(ContentType::ApplicationData, &vec![1; MAX_PLAINTEXT_LEN], 1), Err(SealError::TooLong));
        assert_eq!(sealer.seal(ContentType::ApplicationData, &[], MAX_INNER), Err(SealError::TooLong));
        assert_eq!(sealer.seal(ContentType::ApplicationData, &[1], usize::MAX), Err(SealError::TooLong));
        assert_eq!(sealer.seal(ContentType::Handshake, &[1], usize::MAX - 1), Err(SealError::TooLong));
        assert_eq!(sealer.next, before, "refusals use no sequence number");
        // The most padding there is room for.
        let record = sealer.seal(ContentType::ApplicationData, &[], MAX_INNER - 1).expect("fits");
        assert_eq!(opener.open(&record).expect("opens").padding, MAX_INNER - 1);
    }

    #[test]
    fn sequence_numbers_count_and_a_record_cannot_be_replayed_reordered_or_skipped() {
        let records: Vec<Vec<u8>> = {
            let (mut sealer, _) = pair();
            (0..4).map(|i| sealer.seal(ContentType::ApplicationData, &[i], 0).expect("fits")).collect()
        };
        // The same plaintext sealed twice differs: the nonce changes with the number.
        let (mut sealer, _) = pair();
        let a = sealer.seal(ContentType::ApplicationData, b"same", 0).expect("fits");
        let b = sealer.seal(ContentType::ApplicationData, b"same", 0).expect("fits");
        assert_ne!(a[5..], b[5..]);
        let mut opener = Opener::new(&secret(1));
        for (i, record) in records.iter().enumerate() {
            assert_eq!(opener.open(record).expect("in order").content, [i as u8]);
        }
        for order in [[1usize, 0], [0, 2], [2, 3]] {
            let mut opener = Opener::new(&secret(1));
            assert_eq!(opener.open(&records[order[0]]).is_ok(), order[0] == 0);
            if order[0] == 0 {
                assert_eq!(opener.open(&records[order[1]]), Err(OpenError::BadRecordMac), "{order:?}");
            }
        }
        let mut opener = Opener::new(&secret(1));
        assert!(opener.open(&records[0]).is_ok());
        assert_eq!(opener.open(&records[0]), Err(OpenError::BadRecordMac), "a replay");
    }

    #[test]
    fn a_failed_open_ends_the_opener() {
        let (mut sealer, mut opener) = pair();
        let good = sealer.seal(ContentType::ApplicationData, b"hello", 0).expect("fits");
        let mut bad = good.clone();
        bad[7] ^= 1;
        assert_eq!(opener.open(&bad), Err(OpenError::BadRecordMac));
        assert_eq!(opener.open(&good), Err(OpenError::Closed));
        assert_eq!(OpenError::Closed.alert(), A::InternalError);
        assert_eq!(opener.open(&good), Err(OpenError::Closed));
        // Every kind of failure ends it.
        for broken in [&good[..3], &[][..]] {
            let mut opener = Opener::new(&secret(1));
            assert_eq!(opener.open(broken), Err(OpenError::Malformed));
            assert_eq!(opener.open(&good), Err(OpenError::Closed));
        }
    }

    #[test]
    fn a_record_of_another_secret_or_direction_does_not_open() {
        let mut sealer = Sealer::new(&secret(1));
        let record = sealer.seal(ContentType::ApplicationData, b"hello", 0).expect("fits");
        assert_eq!(Opener::new(&secret(2)).open(&record), Err(OpenError::BadRecordMac));
        assert!(Opener::new(&secret(1)).open(&record).is_ok());
    }

    #[test]
    fn every_bit_of_a_record_flipped_is_refused_with_the_alert_of_its_place() {
        for padding in [0, 9] {
            let mut sealer = Sealer::new(&secret(1));
            let record = sealer.seal(ContentType::Handshake, &(0u8..40).collect::<Vec<u8>>(), padding).expect("fits");
            assert!(Opener::new(&secret(1)).open(&record).is_ok());
            for bit in 0..record.len() * 8 {
                let mut bad = record.clone();
                bad[bit / 8] ^= 1 << (bit % 8);
                let error = Opener::new(&secret(1)).open(&bad).expect_err("refused");
                let (want, alert) = match bit / 8 {
                    0 => (OpenError::NotProtected, A::UnexpectedMessage),
                    3 | 4 => (OpenError::Malformed, A::DecodeError),
                    _ => (OpenError::BadRecordMac, A::BadRecordMac),
                };
                assert_eq!((error, error.alert()), (want, alert), "bit {bit}");
            }
            // A record cut anywhere, or with bytes after it, is malformed (a length that does not fit).
            for cut in 0..record.len() {
                assert_eq!(Opener::new(&secret(1)).open(&record[..cut]), Err(OpenError::Malformed), "cut to {cut}");
            }
            for extra in [1usize, 2, 17] {
                let longer = [&record[..], &vec![0u8; extra][..]].concat();
                assert_eq!(Opener::new(&secret(1)).open(&longer), Err(OpenError::Malformed), "{extra} more");
            }
            // Only the outer type 23 is a protected record, whatever else the byte is.
            for outer in (0..=255u8).filter(|&t| t != 23) {
                let mut other = record.clone();
                other[0] = outer;
                let error = Opener::new(&secret(1)).open(&other).expect_err("refused");
                let want = (OpenError::NotProtected, A::UnexpectedMessage);
                assert_eq!((error, error.alert()), want, "outer type {outer}");
            }
        }
    }

    #[test]
    fn the_version_field_is_ignored_but_it_is_part_of_the_tag() {
        // RFC 9846 section 5.1: legacy_record_version "MUST be ignored for all purposes". A sender that wrote
        // 03 01 and used those bytes as additional data is read; changing the bytes after sealing is not.
        let mut sealer = Sealer::new(&secret(1));
        let odd = sealer.seal_inner([3, 1], vec![b'h', b'i', 23]).expect("fits");
        assert_eq!(odd[..3], [23, 3, 1]);
        assert_eq!(Opener::new(&secret(1)).open(&odd).expect("opens").content, b"hi");
        let mut sealer = Sealer::new(&secret(1));
        let usual = sealer.seal(ContentType::ApplicationData, b"hi", 0).expect("fits");
        let mut changed = usual.clone();
        changed[2] ^= 0xFF;
        assert_eq!(Opener::new(&secret(1)).open(&changed), Err(OpenError::BadRecordMac));
    }

    /// A record whose body is the AEAD of an inner plaintext made by hand, at sequence number 0 of secret 1.
    fn record_of(inner: Vec<u8>) -> Vec<u8> {
        Sealer::new(&secret(1)).seal_inner(LEGACY_BYTES, inner).expect("fits the length field")
    }

    #[test]
    fn what_the_inner_plaintext_may_hold() {
        let open = |inner: Vec<u8>| Opener::new(&secret(1)).open(&record_of(inner));
        // No content type: nothing at all, or only zeros (section 5.4: unexpected_message).
        for zeros in [0usize, 1, 2, 17, 300] {
            let error = open(vec![0; zeros]).expect_err("no type");
            assert_eq!((error, error.alert()), (OpenError::NoContentType, A::UnexpectedMessage), "{zeros} zeros");
        }
        // A byte that is no content type, with and without padding (20 is in `change_cipher_spec_is_never_protected`).
        for value in [1u8, 24, 25, 100, 255] {
            for padding in [0usize, 5] {
                let inner = [vec![1, 2, 3, value], vec![0; padding]].concat();
                let error = open(inner).expect_err("unknown type");
                let want = (OpenError::UnknownContentType(value), A::UnexpectedMessage);
                assert_eq!((error, error.alert()), want, "type {value}");
            }
        }
        // Handshake and alert need content, application data does not.
        let error = open(vec![22]).expect_err("empty handshake");
        assert_eq!((error, error.alert()), (OpenError::EmptyContent(ContentType::Handshake), A::UnexpectedMessage));
        let error = open(vec![21, 0, 0]).expect_err("empty alert");
        assert_eq!((error, error.alert()), (OpenError::EmptyContent(ContentType::Alert), A::UnexpectedMessage));
        assert_eq!(open(vec![23, 0, 0, 0]).map(|o| (o.content.len(), o.padding)), Ok((0, 3)));
        // Zeros inside the content stay in the content: only the end is padding.
        let opened = open(vec![0, 0, 7, 0, 0, 22, 0, 0]).expect("opens");
        let found = (opened.content, opened.padding, opened.content_type);
        assert_eq!(found, (vec![0, 0, 7, 0, 0], 2, ContentType::Handshake));
    }

    #[test]
    fn the_limits_on_what_is_read() {
        // The numbers of RFC 9846 section 5, as numbers (the rest of this test uses the names).
        let numbers = (MAX_PLAINTEXT_LEN, MAX_INNER, MAX_PROTECTED_LEN, TAG_LEN, HEADER_LEN);
        assert_eq!(numbers, (16384, 16385, 16640, 16, 5));
        // The length field over 2^14 + 256 is refused before anything is decrypted: the body here is nonsense.
        for length in [MAX_PROTECTED_LEN + 1, MAX_PROTECTED_LEN + 2, 65535] {
            let mut record = vec![23, 3, 3, (length >> 8) as u8, length as u8];
            record.extend(vec![0xAB; length]);
            let error = Opener::new(&secret(1)).open(&record).expect_err("too long");
            assert_eq!((error, error.alert()), (OpenError::RecordOverflow, A::RecordOverflow), "length {length}");
        }
        // Exactly 2^14 + 256 is read as far as the tag: it is wrong for nonsense.
        let mut record = vec![23, 3, 3, (MAX_PROTECTED_LEN >> 8) as u8, MAX_PROTECTED_LEN as u8];
        record.extend(vec![0xAB; MAX_PROTECTED_LEN]);
        assert_eq!(Opener::new(&secret(1)).open(&record), Err(OpenError::BadRecordMac));
        // A right tag over an inner plaintext that is too long: refused after decryption. 2^14 + 1 is the limit.
        let content_type_at_end = |n: usize| [vec![5u8; n - 1], vec![23]].concat();
        let ok = Opener::new(&secret(1)).open(&record_of(content_type_at_end(MAX_INNER))).expect("2^14 + 1 fits");
        assert_eq!(ok.content.len(), MAX_PLAINTEXT_LEN);
        for n in [MAX_INNER + 1, MAX_PROTECTED_LEN - TAG_LEN] {
            let error = Opener::new(&secret(1)).open(&record_of(content_type_at_end(n))).expect_err("too long");
            assert_eq!((error, error.alert()), (OpenError::RecordOverflow, A::RecordOverflow), "{n} bytes inside");
        }
        // Padding counts: 2^14 + 1 with the padding is the limit, not the content alone.
        let padded = [vec![5u8; 100], vec![23], vec![0; MAX_INNER - 101]].concat();
        assert_eq!(Opener::new(&secret(1)).open(&record_of(padded)).expect("fits").padding, MAX_INNER - 101);
        let padded = [vec![5u8; 100], vec![23], vec![0; MAX_INNER - 100]].concat();
        assert_eq!(Opener::new(&secret(1)).open(&record_of(padded)), Err(OpenError::RecordOverflow));
        // A body shorter than a tag cannot hold one.
        for body in 0..TAG_LEN {
            let mut record = vec![23, 3, 3, 0, body as u8];
            record.extend(vec![0xCD; body]);
            assert_eq!(Opener::new(&secret(1)).open(&record), Err(OpenError::BadRecordMac), "{body} bytes");
        }
    }

    #[test]
    fn a_record_with_two_faults_gets_the_error_of_the_first_check() {
        const LONG: usize = MAX_PROTECTED_LEN + 1;
        let record = |kind: u8, length: usize, body: usize| {
            let mut record = vec![kind, 3, 3, (length >> 8) as u8, length as u8];
            record.resize(HEADER_LEN + body, 0xAB);
            record
        };
        // With the sequence numbers used up too, the checks before the counter still come first.
        for used_up in [false, true] {
            let open = |record: &[u8]| {
                let mut opener = Opener::new(&secret(1));
                if used_up {
                    opener.next = None;
                }
                opener.open(record)
            };
            assert_eq!(open(&[22, 3, 3]), Err(OpenError::Malformed));
            assert_eq!(open(&record(22, 9, 8)), Err(OpenError::Malformed));
            assert_eq!(open(&record(22, LONG, LONG)), Err(OpenError::NotProtected));
            assert_eq!(open(&record(23, LONG, LONG)), Err(OpenError::RecordOverflow));
        }
        let mut sealer = Sealer::new(&secret(1));
        let refused = sealer.seal(ContentType::Alert, &[], MAX_INNER);
        assert_eq!(refused, Err(SealError::EmptyContent));
        sealer.next = None;
        assert_eq!(sealer.seal(ContentType::Alert, &[1], MAX_INNER), Err(SealError::TooLong));
    }

    #[test]
    fn the_last_sequence_number_is_used_once_and_never_wraps() {
        for start in [u64::MAX, u64::MAX - 1] {
            let mut sealer = Sealer::starting_at(&secret(1), start);
            let mut opener = Opener::starting_at(&secret(1), start);
            let mut made = Vec::new();
            // (a bounded loop: a sealer that wrapped would otherwise never stop)
            for _ in 0..4 {
                match sealer.seal(ContentType::ApplicationData, b"x", 0) {
                    Ok(record) => made.push(record),
                    Err(_) => break,
                }
            }
            assert_eq!(made.len(), (u64::MAX - start + 1) as usize);
            assert_eq!(sealer.seal(ContentType::ApplicationData, b"x", 0), Err(SealError::SequenceExhausted));
            assert_eq!(sealer.seal(ContentType::ApplicationData, b"x", 0), Err(SealError::SequenceExhausted));
            for record in &made {
                assert_eq!(opener.open(record).expect("opens").content, b"x");
            }
            // The record that would be number 0 again is refused, and the nonce 0 is never made.
            let error = opener.open(&made[0]).expect_err("no more");
            assert_eq!((error, error.alert()), (OpenError::SequenceExhausted, A::InternalError));
        }
        // And the record at the very last number was made with the nonce of all ones in its tail.
        let mut sealer = Sealer::starting_at(&secret(1), u64::MAX);
        let record = sealer.seal(ContentType::ApplicationData, b"x", 0).expect("fits");
        assert_eq!(Opener::starting_at(&secret(1), u64::MAX).open(&record).expect("opens").content, b"x");
        assert_eq!(Opener::starting_at(&secret(1), 0).open(&record), Err(OpenError::BadRecordMac));
    }

    #[test]
    fn a_key_update_is_a_new_pair_from_the_next_secret_with_the_sequence_at_zero() {
        let first = secret(5);
        let mut sealer = Sealer::new(&first);
        let mut opener = Opener::new(&first);
        let mut seal = |text: &[u8]| sealer.seal(ContentType::ApplicationData, text, 0).expect("fits");
        let old: Vec<Vec<u8>> = (0..3).map(|_| seal(b"old")).collect();
        for record in &old {
            assert!(opener.open(record).is_ok());
        }
        let second = first.next();
        let mut sealer = Sealer::new(&second);
        let mut opener = Opener::new(&second);
        let fresh = sealer.seal(ContentType::ApplicationData, b"new", 0).expect("fits");
        assert_eq!(opener.open(&fresh).expect("opens").content, b"new");
        // Under the old keys the sequence number 3 would be next; the new record is number 0 of the new keys, and an
        // old record is not read by the new keys.
        assert_eq!(Opener::new(&second).open(&old[0]), Err(OpenError::BadRecordMac));
        assert_eq!(Opener::new(&first).open(&fresh), Err(OpenError::BadRecordMac));
    }

    #[test]
    fn a_sealer_and_an_opener_show_no_keys_and_every_error_says_something() {
        let (sealer, opener) = pair();
        assert_eq!(format!("{sealer:?} {opener:?}"), "Sealer { next: Some(0), .. } Opener { next: Some(0), .. }");
        let opens = [
            OpenError::Malformed,
            OpenError::NotProtected,
            OpenError::RecordOverflow,
            OpenError::BadRecordMac,
            OpenError::NoContentType,
            OpenError::UnknownContentType(9),
            OpenError::EmptyContent(ContentType::Alert),
            OpenError::SequenceExhausted,
            OpenError::Closed,
        ];
        for error in opens {
            assert!(!error.to_string().is_empty());
        }
        let seals = [
            SealError::TooLong,
            SealError::EmptyContent,
            SealError::NotProtectable,
            SealError::SequenceExhausted,
        ];
        for error in seals {
            assert!(!error.to_string().is_empty());
        }
    }

    #[test]
    fn change_cipher_spec_is_never_protected() {
        // Sealing: a 20 is refused, takes no sequence number, and the next record is the first.
        let (mut sealer, mut opener) = pair();
        for padding in [0usize, 3] {
            let refused = sealer.seal(ContentType::ChangeCipherSpec, &[1], padding);
            assert_eq!(refused, Err(SealError::NotProtectable));
        }
        let first = sealer.seal(ContentType::Handshake, b"x", 0).expect("fits");
        assert_eq!(opener.open(&first).expect("opens as number 0").content, b"x");
        // Opening: an inner 20 is refused (the inner type table is in `what_the_inner_plaintext_may_hold`
        // for the other bytes); the type that opens is never `ChangeCipherSpec`.
        let inner = vec![1, 20];
        let error = Opener::new(&secret(1)).open(&record_of(inner)).expect_err("inner 20");
        assert_eq!(error, OpenError::UnknownContentType(20));
        assert_eq!(error.alert(), A::UnexpectedMessage);
        // (An outer 20 is `NotProtected`: see the outer types in the bit-flip test.)
    }
}

/// The test that ties the rustc text above to the proved one. It is not in `mod tests`, which
/// `stack/controls.py` reads for the failures that a planted bug causes. It reads a file outside `src`, which Rattle's
/// `include_str!` does not, so only rustc builds it.
#[cfg(test)]
#[cfg(panic = "unwind")]
mod proved {
    #[test]
    fn text_is_that_of_record_rt() {
        crate::proved::same_text(
            include_str!("record.rs"),
            include_str!("../../crypto/tls/src/record.rt"),
            "tls/src/record.rt",
        );
    }
}
