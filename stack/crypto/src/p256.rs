//! ECDSA on P-256 with SHA-256: signing, and verifying, for the `CertificateVerify`
//! message of TLS 1.3 (signature scheme `ecdsa_secp256r1_sha256`, 0x0403; RFC 9846
//! section 4.2.3). The curve is NIST P-256 (FIPS 186-5 appendix D.1.2.3, SEC 2
//! `secp256r1`), the signature is FIPS 186-5 section 6.4.1, the verification is
//! section 6.4.2, and the nonce is RFC 6979 section 3.2.
//!
//! # The interface
//!
//! * [`SigningKey::from_bytes`]`(&[u8; 32])` takes the private key `d` as 32
//!   big-endian bytes and **refuses 0 and every value from `n` up** (the order of
//!   the group), as [`Error::KeyOutOfRange`]. A key has to be in `1..n`.
//! * [`SigningKey::public_key`] is `d * G` as the 65 bytes of SEC 1 section
//!   2.3.3: `0x04`, then `x` and `y` as 32 bytes each.
//! * [`SigningKey::sign`]`(message)` hashes the message with SHA-256 and signs the
//!   hash. The [`Signature`] has two forms: [`Signature::to_bytes`], the 64 bytes
//!   `r || s` (IEEE P1363 and RFC 6979 style), and [`Signature::to_der`], the DER
//!   `ECDSA-Sig-Value` that TLS wants. The DER form is minimal: no integer has a
//!   leading zero byte unless the next byte has its top bit set. So it has 72
//!   bytes when both numbers are 32 bytes with the top bit set, and one byte less
//!   for each number whose first byte is below 0x80 or zero (8 bytes at least).
//! * **`s` is not normalized.** `s` is whatever FIPS 186-5 section 6.4.1 gives,
//!   in `1..n`, and may be above `n / 2`. Why: neither FIPS 186-5 nor RFC 9846
//!   section 4.2.3 (which only says "DER-encoded `ECDSA-Sig-Value`") asks for a
//!   "low s". That rule is Bitcoin's and Ethereum's, made against transaction
//!   malleability, and a TLS signature is not an identifier of anything: it
//!   covers a fresh transcript hash and is checked once. The verifier accepts
//!   `s` and `n - s` alike, as it has to, since other implementations do not
//!   normalize either, and the first vector of RFC 6979 A.2.5 has `s` above
//!   `n / 2`. Normalizing would be one more step that changes a vector from the
//!   RFC, and would gain nothing here.
//! * [`VerifyingKey::from_bytes`]`(&[u8])` reads the 65 bytes `04 || x || y` and
//!   **refuses** any other length or first byte (compressed forms and the point at
//!   infinity too), a coordinate that is `p` or more, and a point that is not on the
//!   curve `y^2 = x^3 - 3x + b`, as [`Error::InvalidPublicKey`]. The group has prime
//!   order and cofactor 1, so a point on the curve is in the group and no further
//!   check is needed (SEC 1 section 3.2.2.1, FIPS 186-5 appendix A.4).
//! * [`Signature::from_bytes`]`(&[u8; 64])` and [`Signature::from_der`]`(&[u8])` read a
//!   signature. They **refuse** an `r` or `s` that is 0 or at least `n`
//!   ([`Error::ScalarOutOfRange`]), and the DER reader refuses everything that is
//!   not the one shortest encoding ([`Error::InvalidEncoding`]): another tag, a
//!   length that is not the exact length (one byte only: the longest form is 72
//!   bytes), an integer that is empty, negative, has a needless leading zero byte or
//!   more than 32 digits, and any byte after the sequence.
//! * [`VerifyingKey::verify`]`(message, &signature)` hashes with SHA-256 and checks as
//!   FIPS 186-5 section 6.4.2 does, as `Ok(())` or [`Error::VerificationFailed`]. **It
//!   branches on everything**: the key, the message and the signature are public, so
//!   nothing in it needs to take the same time for every value. (The multiplications
//!   are the same code as in signing and happen to be constant-time anyway.) It must
//!   not be used with a secret, and it is not a way to test a secret for equality.
//! * Reading a private key from PEM or DER is not here (step 8 of
//!   `rfcs/0000-https.md`). Compressed points and P-384 are not here either.
//!
//! # The nonce: deterministic, RFC 6979
//!
//! An ECDSA signature needs a number `k` that is secret and never repeats. A
//! repeated `k`, or a `k` that is partly guessable, gives the private key away.
//! This code does not take `k` from a random source. It derives it by HMAC from
//! the private key and the hash of the message, as RFC 6979 section 3.2 says, so
//! a broken or missing random source cannot leak the key, and the whole signature
//! is a function of the key and the message, which can be tested with vectors.
//!
//! RFC 6979 section 3.6 allows a variant: add 32 fresh random bytes `k'` to the
//! input of the first two HMACs ("hedged"). That helps against an attacker who
//! can make the machine sign the **same** message again and again, with a
//! deliberate fault or by measuring power: deterministic signing gives them the same
//! computation each time. It still stays safe when the random source is dead (then it is
//! the deterministic version). A TLS server does not sign the same message twice:
//! the signed text holds the transcript hash, which covers the 32 random bytes of the
//! ClientHello and of the ServerHello and both key shares, and the server makes its
//! own random bytes and key share fresh for every connection. So the argument for hedging is weak here
//! and the argument for the deterministic nonce (no dependency on the random
//! source at signing time, the RFC's vectors apply, nothing to get wrong) is
//! strong. **The TLS server should use this deterministic version.** The hedged one
//! is the same code with one more `update` call per HMAC if the threat model ever
//! includes fault attacks; the code here is only the deterministic one.
//!
//! The retry loop of RFC 6979 section 3.2 step h is here: a candidate that is 0 or
//! at least `n` is dropped and the next one is made by `K = HMAC(K, V || 0x00)`,
//! `V = HMAC(K, V)`; so is a candidate that gives `r = 0` or `s = 0`. This is
//! also why the nonce is *not* reduced mod `n` (that would make small values more
//! likely). The branches of that loop are taken with a probability of about `2^-32`
//! (a candidate of `n` or more) and `2^-256`, and say only that a candidate was
//! rejected, which is public in the RFC's design.
//!
//! # The group: complete formulas
//!
//! A point is `(X : Y : Z)`, meaning `x = X/Z`, `y = Y/Z` (homogeneous
//! projective), and the point at infinity is `(0 : 1 : 0)`. Addition is
//! Algorithm 4 and doubling is Algorithm 6 of Renes, Costello and Batina,
//! "Complete addition formulas for prime order elliptic curves" (Eurocrypt 2016,
//! ePrint 2015/1060), the versions for `a = -3`. They are **complete**: correct for
//! every pair of points of the curve, including `P + P`, `P + (-P)` and the point at
//! infinity (this holds because the group has odd order, `n` is prime and the
//! cofactor is 1). So no case depends on the secret and there is no branch to
//! choose among them: one fixed list of field operations (the paper counts, for an
//! addition, 12 multiplications and 2 by `b`, and for a doubling 8 multiplications, 3
//! squarings and 2 by `b`; the code does not tell a square from a product, so the
//! test finds 14 and 13 multiplications). A point whose coordinates do not satisfy
//! the curve equation gives meaningless output, so `VerifyingKey::from_bytes`
//! and the reading of a peer's key refuse it (`read_point`).
//!
//! # Multiplying by a secret
//!
//! `k * P` takes `k` in 64 windows of 4 bits, from the top. Each window is 4
//! doublings, then an addition of the table entry `j * P` for the 4 bits `j`. The
//! table of `0P ... 15P` is made first. **All 64 windows run all 4 doublings and
//! the addition, also when the bits are 0** (then the entry is the point at
//! infinity, and the complete formula handles it). The entry is chosen by looking at
//! **all 16** and keeping one with a mask, so no memory address depends on the
//! secret. The test counts the field operations and requires that scalars of every
//! shape cost the same number.
//!
//! The generator is always the same point, so its multiples are kept: 8 tables of 16
//! points, table `i` holding `0 G` to `15 G` times `2^(32 i)` (12 KB, made when the first
//! one is needed, from public numbers only). `k * G` then takes the 64 windows in 8 steps
//! of 4 doublings and 8 additions, one from each table: 32 doublings and not 256. The
//! rules are those above: every step runs for every `k`, also for zero bits, each entry is
//! chosen by reading all 16 of its table, and the same test counts the operations.
//!
//! # The arithmetic
//!
//! Field arithmetic mod `p = 2^256 - 2^224 + 2^192 + 2^96 - 1` and scalar
//! arithmetic mod `n` are the Montgomery arithmetic of [`crate::mont`], which
//! has the reasons and the bound of every step. In short: one routine for both
//! moduli, four 64-bit limbs, always fully reduced, so a number has one
//! representation and equality is a compare of limbs.
//!
//! # What this is not
//!
//! Plain Rust, **tested**. What stands between the `BEGIN` and `END` marks is **proved** (`stack/crypto/p256point`,
//! `bazel build //:p256point`): `Point::add` and `Point::double` return the polynomials of the paper over the
//! field, the scalar multiplications compute the recursion over the windows of the scalar in terms of those two,
//! and the way to affine form gives `X/Z` and `Y/Z` (`p` is proved prime), and the verification of a signature
//! (`verify`) does the steps of FIPS 186-5 with those loops. Proved in the same way are the reading of the two
//! coordinates of a public key (`read_point`), public keys read and written (`read_public_key`, `write_point`), the `x` of an ECDH secret (`shared_point_x`) and signing for a given
//! `k` (`sign_with_k`), and signing as a whole from the private key and the digest, with the nonce of RFC 6979
//! (`sign_digest`; that its loop ends is not proved). For points of the curve the two formulas give the chord and tangent construction, and its
//! special cases, under it the points of the curve are a commutative group, and the loops give `k` times the point
//! (the README says each statement). The reading of a private key and of `r` and `s` (`read_scalar`) and the
//! constant tables of the generator are proved too, as is the crate `mont` under it. Reading and writing the DER
//! form of a signature is proved (`read_der`, `write_der`). The rest of this module is **not proved**. No outside
//! review. Constant time **by construction, not checked by machine**: the compiler may turn a mask into a branch (it
//! is allowed to), a 64-bit multiplication takes the same time for any value on current x86-64 and 64-bit Arm cores
//! because of the processor, and the tests only count operations. The private key, the nonce, and every intermediate
//! value are not wiped from memory. For the nonce, the private key, `V` and `h` are put together in an array on the
//! stack, which is left there; of the private key only its last byte reaches the heap, in the buffer of the hasher.
//! The tests are in `mod tests` below and the longer comparisons with OpenSSL and Wycheproof are
//! in `stack/crypto/outside.py`.

use crate::hmac::hmac_sha256;
use crate::mont::{add, from_be_bytes, is_zero_mask, lt, mul, select, sub, to_be_bytes, zero_mask, Limbs, Modulus};
use crate::sha2::sha256;

/// Bytes in a private key (and in `r`, `s` and each coordinate).
pub const KEY_LEN: usize = 32;
/// Bytes in a public key: `0x04`, `x`, `y`.
pub const PUBLIC_KEY_LEN: usize = 65;
/// Bytes in the fixed form of a signature: `r || s`.
pub const SIGNATURE_LEN: usize = 64;

/// The field of P-256: `p = 2^256 - 2^224 + 2^192 + 2^96 - 1`. `p0 = -1 mod 2^64`, so
/// `n0 = 1`.
pub(crate) const FIELD: Modulus = Modulus::new(P, 1);
/// The order `n` of the group.
pub(crate) const ORDER: Modulus = Modulus::new(
    [
        0xf3b9_cac2_fc63_2551,
        0xbce6_faad_a717_9e84,
        0xffff_ffff_ffff_ffff,
        0xffff_ffff_0000_0000,
    ],
    0xccd1_c8aa_ee00_bc4f,
);

/// Why a key or a signature was refused.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    /// The private key is 0, or `n` or more. It has to be in `1..n`.
    KeyOutOfRange,
    /// The public key is not 65 bytes `04 || x || y` of a point of the curve.
    InvalidPublicKey,
    /// The signature is not the strict DER `ECDSA-Sig-Value` (see the module doc).
    InvalidEncoding,
    /// `r` or `s` is 0, or `n` or more.
    ScalarOutOfRange,
    /// The signature is well formed and does not match the key and the message.
    VerificationFailed,
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Error::KeyOutOfRange => "the P-256 private key is 0 or not below the group order",
            Error::InvalidPublicKey => "the P-256 public key is not a point of the curve in the form 04 || x || y",
            Error::InvalidEncoding => "the ECDSA signature is not a strict DER ECDSA-Sig-Value",
            Error::ScalarOutOfRange => "r or s of the ECDSA signature is 0 or not below the group order",
            Error::VerificationFailed => "the ECDSA signature does not match",
        })
    }
}

impl std::error::Error for Error {}

// Counts the field operations of the current thread, so that a test can show that
// the sequence does not depend on the secret. Compiled only for tests.
#[cfg(test)]
thread_local! {
    pub(crate) static OPS: std::cell::Cell<[u64; 3]> = const { std::cell::Cell::new([0; 3]) };
}

/// Counts one operation of kind 0 (add), 1 (sub) or 2 (mul) in a test build.
#[cfg(test)]
fn count(kind: usize) {
    OPS.with(|ops| {
        let mut v = ops.get();
        v[kind] += 1;
        ops.set(v);
    });
}
#[cfg(not(test))]
fn count(_kind: usize) {}

impl Fe {
    pub(crate) const ONE: Fe = FE_ONE;

    #[cfg(test)]
    /// The number `x < 2^256` (any value is reduced).
    pub(crate) const fn new(x: Limbs) -> Fe {
        Fe::element(&FIELD, &x)
    }

    /// The number as limbs, below `p`.
    #[cfg(test)]
    pub(crate) fn to_limbs(self) -> Limbs {
        to_limbs(self)
    }

    #[cfg(test)]
    fn is_zero(self) -> bool {
        is_zero_mask(&self.limbs) != 0
    }
}

// BEGIN p256point/src/point.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// The prime `p` of P-256, in four limbs.
pub(crate) const P: Limbs = [0xffff_ffff_ffff_ffff, 0x0000_0000_ffff_ffff, 0, 0xffff_ffff_0000_0001];

/// A number mod `p`, in Montgomery form (see `mont`): always below `p`.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Fe {
    pub(crate) limbs: Limbs,
}

impl std::ops::Add for Fe {
    type Output = Fe;

    fn add(self, o: Fe) -> Fe {
        count(0);
        Fe { limbs: add(&self.limbs, &o.limbs, &P) }
    }
}

impl std::ops::Sub for Fe {
    type Output = Fe;

    fn sub(self, o: Fe) -> Fe {
        count(1);
        Fe { limbs: sub(&self.limbs, &o.limbs, &P) }
    }
}

impl std::ops::Mul for Fe {
    type Output = Fe;

    fn mul(self, o: Fe) -> Fe {
        count(2);
        Fe { limbs: mul(&self.limbs, &o.limbs, &P, 1) }
    }
}

/// The curve constant `b` of `y^2 = x^3 - 3x + b` (FIPS 186-5 D.1.2.3), in Montgomery form.
pub(crate) const B: Fe = Fe {
    limbs: [
        0xd89c_df62_29c4_bddf,
        0xacf0_05cd_7884_3090,
        0xe5a2_20ab_f721_2ed6,
        0xdc30_061d_0487_4834,
    ],
};

/// A point of the curve, `(X : Y : Z)`; see the module doc.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Point {
    pub(crate) x: Fe,
    pub(crate) y: Fe,
    pub(crate) z: Fe,
}

impl Point {
    /// `self + o`: Algorithm 4 of Renes, Costello and Batina for `a = -3`. The
    /// numbering of the steps is the paper's.
    pub(crate) fn add(&self, o: &Point) -> Point {
        let (x1, y1, z1) = (self.x, self.y, self.z);
        let (x2, y2, z2) = (o.x, o.y, o.z);
        let mut t0 = x1 * x2; // 1
        let mut t1 = y1 * y2; // 2
        let mut t2 = z1 * z2; // 3
        let mut t3 = x1 + y1; // 4
        let mut t4 = x2 + y2; // 5
        t3 = t3 * t4; // 6
        t4 = t0 + t1; // 7
        t3 = t3 - t4; // 8
        t4 = y1 + z1; // 9
        let mut x3 = y2 + z2; // 10
        t4 = t4 * x3; // 11
        x3 = t1 + t2; // 12
        t4 = t4 - x3; // 13
        x3 = x1 + z1; // 14
        let mut y3 = x2 + z2; // 15
        x3 = x3 * y3; // 16
        y3 = t0 + t2; // 17
        y3 = x3 - y3; // 18
        let mut z3 = B * t2; // 19
        x3 = y3 - z3; // 20
        z3 = x3 + x3; // 21
        x3 = x3 + z3; // 22
        z3 = t1 - x3; // 23
        x3 = t1 + x3; // 24
        y3 = B * y3; // 25
        t1 = t2 + t2; // 26
        t2 = t1 + t2; // 27
        y3 = y3 - t2; // 28
        y3 = y3 - t0; // 29
        t1 = y3 + y3; // 30
        y3 = t1 + y3; // 31
        t1 = t0 + t0; // 32
        t0 = t1 + t0; // 33
        t0 = t0 - t2; // 34
        t1 = t4 * y3; // 35
        t2 = t0 * y3; // 36
        y3 = x3 * z3; // 37
        y3 = y3 + t2; // 38
        x3 = t3 * x3; // 39
        x3 = x3 - t1; // 40
        z3 = t4 * z3; // 41
        t1 = t3 * t0; // 42
        z3 = z3 + t1; // 43
        Point { x: x3, y: y3, z: z3 }
    }

    /// `2 * self`: Algorithm 6 of Renes, Costello and Batina for `a = -3`.
    pub(crate) fn double(&self) -> Point {
        let (x, y, z) = (self.x, self.y, self.z);
        let mut t0 = x * x; // 1
        let t1 = y * y; // 2
        let mut t2 = z * z; // 3
        let mut t3 = x * y; // 4
        t3 = t3 + t3; // 5
        let mut z3 = x * z; // 6
        z3 = z3 + z3; // 7
        let mut y3 = B * t2; // 8
        y3 = y3 - z3; // 9
        let mut x3 = y3 + y3; // 10
        y3 = x3 + y3; // 11
        x3 = t1 - y3; // 12
        y3 = t1 + y3; // 13
        y3 = x3 * y3; // 14
        x3 = x3 * t3; // 15
        t3 = t2 + t2; // 16
        t2 = t2 + t3; // 17
        z3 = B * z3; // 18
        z3 = z3 - t2; // 19
        z3 = z3 - t0; // 20
        t3 = z3 + z3; // 21
        z3 = z3 + t3; // 22
        t3 = t0 + t0; // 23
        t0 = t3 + t0; // 24
        t0 = t0 - t2; // 25
        t0 = t0 * z3; // 26
        y3 = y3 + t0; // 27
        t0 = y * z; // 28
        t0 = t0 + t0; // 29
        z3 = t0 * z3; // 30
        x3 = x3 - z3; // 31
        z3 = t0 * t1; // 32
        z3 = z3 + z3; // 33
        z3 = z3 + z3; // 34
        Point { x: x3, y: y3, z: z3 }
    }
}
// END p256point/src/point.rt

// BEGIN p256point/src/affine.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// 1 in Montgomery form: `2^256 mod p`.
pub(crate) const FE_ONE: Fe = Fe {
    limbs: [
        0x0000_0000_0000_0001,
        0xffff_ffff_0000_0000,
        0xffff_ffff_ffff_ffff,
        0x0000_0000_ffff_fffe,
    ],
};

/// The exponent `p - 2`, least significant limb first.
pub(crate) const P_MINUS_2: Limbs = [0xffff_ffff_ffff_fffd, 0x0000_0000_ffff_ffff, 0, 0xffff_ffff_0000_0001];

/// `a * b` in the field, as `*` but not counted by the test build.
pub(crate) fn times(a: Fe, b: Fe) -> Fe {
    Fe { limbs: mul(&a.limbs, &b.limbs, &P, 1) }
}

/// `z^e`, by windows of 4 bits from the top. The exponent is public: a window of 0 skips its multiplication.
pub(crate) fn power(z: Fe, e: &Limbs) -> Fe {
    let mut powers = [FE_ONE; 16];
    let mut i = 1usize;
    while i < 16 {
        powers[i] = times(powers[i - 1], z);
        i += 1;
    }
    let mut r = FE_ONE;
    let mut window = 64usize;
    while window > 0 {
        window -= 1;
        r = times(r, r);
        r = times(r, r);
        r = times(r, r);
        r = times(r, r);
        let digit = (e[window / 16] >> (4 * (window % 16))) & 15;
        if digit != 0 {
            r = times(r, powers[digit as usize]);
        }
    }
    r
}

/// `z^(p-2)`: `1/z` for `z` other than 0 (Fermat), and 0 for 0.
pub(crate) fn invert(z: Fe) -> Fe {
    power(z, &P_MINUS_2)
}

/// `(X/Z, Y/Z)`, with `1/Z` as `Z^(p-2)`. For `Z = 0` this is `(0, 0)`.
pub(crate) fn to_affine(point: &Point) -> (Fe, Fe) {
    let inverse = invert(point.z);
    (point.x * inverse, point.y * inverse)
}

/// The number that `x` stands for, out of Montgomery form.
pub(crate) fn to_limbs(x: Fe) -> Limbs {
    mul(&x.limbs, &[1, 0, 0, 0], &P, 1)
}
// END p256point/src/affine.rt

// BEGIN p256point/src/scalar.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// 0 in the field.
pub(crate) const FE_ZERO: Fe = Fe { limbs: [0, 0, 0, 0] };

/// The point at infinity, `(0 : 1 : 0)`.
pub(crate) const IDENTITY: Point = Point { x: FE_ZERO, y: FE_ONE, z: FE_ZERO };

/// The base point `G` of FIPS 186-5 D.1.2.3, its coordinates in Montgomery form.
pub(crate) const GENERATOR: Point = Point {
    x: Fe {
        limbs: [
            0x79e7_30d4_18a9_143c,
            0x75ba_95fc_5fed_b601,
            0x79fb_732b_7762_2510,
            0x1890_5f76_a537_55c6,
        ],
    },
    y: Fe {
        limbs: [
            0xddf2_5357_ce95_560a,
            0x8b4a_b8e4_ba19_e45c,
            0xd2e8_8688_dd21_f325,
            0x8571_ff18_2588_5d85,
        ],
    },
    z: FE_ONE,
};

/// `a` where `m` is all ones, `b` where it is all zeros.
pub(crate) fn select_point(m: u64, a: &Point, b: &Point) -> Point {
    Point {
        x: Fe { limbs: select(m, &a.x.limbs, &b.x.limbs) },
        y: Fe { limbs: select(m, &a.y.limbs, &b.y.limbs) },
        z: Fe { limbs: select(m, &a.z.limbs, &b.z.limbs) },
    }
}

/// The entry `table[index]`, reading all 16 entries and keeping one by a mask. From 16 up it is the point at
/// infinity.
pub(crate) fn lookup(table: &[Point; 16], index: u64) -> Point {
    let mut out = IDENTITY;
    let mut i = 0usize;
    while i < 16 {
        out = select_point(zero_mask(i as u64 ^ index), &table[i], &out);
        i += 1;
    }
    out
}

/// `0 * point` to `15 * point`, each the one before plus `point`.
pub(crate) fn table(point: &Point) -> [Point; 16] {
    let mut entries = [IDENTITY; 16];
    entries[1] = *point;
    let mut i = 2usize;
    while i < 16 {
        entries[i] = entries[i - 1].add(point);
        i += 1;
    }
    entries
}

/// `k * point` for any `k < 2^256`: 64 windows of 4 bits from the top, each with 4 doublings and 1 addition.
pub(crate) fn mul_point(point: &Point, k: &Limbs) -> Point {
    let entries = table(point);
    let mut acc = IDENTITY;
    let mut window = 64usize;
    while window > 0 {
        window -= 1;
        acc = acc.double();
        acc = acc.double();
        acc = acc.double();
        acc = acc.double();
        let bits = (k[window / 16] >> (4 * (window % 16))) & 15;
        acc = acc.add(&lookup(&entries, bits));
    }
    acc
}

/// The table of `2^(32 i) * G` for each `i` from 0 to 7.
pub(crate) fn generator_tables() -> [[Point; 16]; 8] {
    let mut point = GENERATOR;
    let mut tables = [[IDENTITY; 16]; 8];
    let mut i = 0usize;
    while i < 8 {
        tables[i] = table(&point);
        let mut j = 0usize;
        while j < 32 {
            point = point.double();
            j += 1;
        }
        i += 1;
    }
    tables
}

/// `k * G` for any `k < 2^256`, from the tables of `generator_tables`.
pub(crate) fn mul_with_tables(tables: &[[Point; 16]; 8], k: &Limbs) -> Point {
    let mut acc = IDENTITY;
    let mut step = 8usize;
    while step > 0 {
        step -= 1;
        acc = acc.double();
        acc = acc.double();
        acc = acc.double();
        acc = acc.double();
        let mut i = 0usize;
        while i < 8 {
            let window = 8 * i + step;
            let index = (k[window / 16] >> (4 * (window % 16))) & 15;
            acc = acc.add(&lookup(&tables[i], index));
            i += 1;
        }
    }
    acc
}
// END p256point/src/scalar.rt

// The proved way to make the tables, kept beside the constant ones below: the test compares the two.
const _: fn() -> [[Point; 16]; 8] = generator_tables;

// BEGIN p256point/src/ecdsa.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// Whether `v` is in `1..n`.
pub(crate) fn in_range(n: &Modulus, v: &Limbs) -> bool {
    if is_zero_mask(v) != 0 {
        false
    } else {
        lt(v, &n.m) != 0
    }
}

/// `u1 = e / s` and `u2 = r / s` mod `n`, the order of the group, with `1/s` as `s^(n-2)`.
pub(crate) fn scalars(n: &Modulus, e: &Limbs, r: &Limbs, s: &Limbs) -> (Limbs, Limbs) {
    let w = n.inv(&n.to_mont(s));
    (n.from_mont(&n.mul(&n.to_mont(e), &w)), n.from_mont(&n.mul(&n.to_mont(r), &w)))
}

/// Whether `point` is finite and its affine `x`, taken mod `n`, is `r`.
pub(crate) fn point_matches(n: &Modulus, point: &Point, r: &Limbs) -> bool {
    if is_zero_mask(&point.z.limbs) != 0 {
        false
    } else {
        let (x, _) = to_affine(point);
        let xr = n.reduce_once(&to_limbs(x));
        if lt(&xr, r) != 0 {
            false
        } else {
            lt(r, &xr) == 0
        }
    }
}

/// ECDSA verification of FIPS 186-5 section 6.4.2: the public key `(qx, qy)`, the hash `h1` of the message and the
/// signature `(r, s)`. `r` and `s` must be in `1..n`, and `u1 G + u2 Q` a finite point whose `x` mod `n` is `r`.
pub(crate) fn verify(
    n: &Modulus,
    tables: &[[Point; 16]; 8],
    qx: Fe,
    qy: Fe,
    h1: &[u8; 32],
    r: &[u8; 32],
    s: &[u8; 32],
) -> bool {
    let r = from_be_bytes(r);
    let s = from_be_bytes(s);
    if !in_range(n, &r) {
        false
    } else if !in_range(n, &s) {
        false
    } else {
        let e = from_be_bytes(h1);
        let (u1, u2) = scalars(n, &e, &r, &s);
        let q = Point { x: qx, y: qy, z: FE_ONE };
        let point = mul_with_tables(tables, &u1).add(&mul_point(&q, &u2));
        point_matches(n, &point, &r)
    }
}
// END p256point/src/ecdsa.rt

// BEGIN p256point/src/key.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// The point `(x, y)` of a public key from the 32 bytes of each coordinate. It is refused (the first result is
/// false) if a coordinate is not below `p`, or if `y^2 = x^3 - 3x + b` does not hold.
pub(crate) fn read_point(field: &Modulus, xb: &[u8; 32], yb: &[u8; 32]) -> (bool, Fe, Fe) {
    let x = from_be_bytes(xb);
    let y = from_be_bytes(yb);
    if lt(&x, &field.m) == 0 {
        (false, FE_ONE, FE_ONE)
    } else if lt(&y, &field.m) == 0 {
        (false, FE_ONE, FE_ONE)
    } else {
        let x = Fe { limbs: field.to_mont(&x) };
        let y = Fe { limbs: field.to_mont(&y) };
        let rhs = x * x * x - (x + (x + x)) + B;
        let left = y * y;
        let same = lt(&left.limbs, &rhs.limbs) == 0 && lt(&rhs.limbs, &left.limbs) == 0;
        (same, x, y)
    }
}

/// The number that 32 big-endian bytes write, for a private key or for `r` or `s` of a signature: it is given (the
/// first result is true) if it is in `1..n`, else it is refused and 0 is given.
pub(crate) fn read_scalar(n: &Modulus, bytes: &[u8; 32]) -> (bool, Limbs) {
    let v = from_be_bytes(bytes);
    if !in_range(n, &v) {
        (false, [0, 0, 0, 0])
    } else {
        (true, v)
    }
}

/// The 32 bytes of a private key or of another number of four limbs, as `read_scalar` reads them.
pub(crate) fn write_scalar(d: &Limbs) -> [u8; 32] {
    to_be_bytes(d)
}

/// The public key of the point `(x, y)`: `04 || x || y`, 65 bytes (SEC 1 section 2.3.3, uncompressed).
pub(crate) fn write_point(x: Fe, y: Fe) -> [u8; 65] {
    let mut out = [0u8; 65];
    out[0] = 4;
    out[1..33].copy_from_slice(&to_be_bytes(&to_limbs(x)));
    out[33..].copy_from_slice(&to_be_bytes(&to_limbs(y)));
    out
}

/// The point of a public key `04 || x || y`. Accepted exactly if `bytes` is `specs.point_bytes x y` for a point
/// `(x, y)` of the curve with coordinates below `p`, and then these two are what is given.
pub(crate) fn read_public_key(field: &Modulus, bytes: &[u8]) -> (bool, Fe, Fe) {
    if bytes.len() != 65 || bytes[0] != 4 {
        return (false, FE_ONE, FE_ONE);
    }
    let mut xb = [0u8; 32];
    let mut yb = [0u8; 32];
    xb.copy_from_slice(&bytes[1..33]);
    yb.copy_from_slice(&bytes[33..]);
    read_point(field, &xb, &yb)
}
// END p256point/src/key.rt

// BEGIN p256point/src/ecdh.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// The `x` of `k * q` as 32 bytes, with 0; or 1 if `k * q` is the point at infinity, or 2 if the `x` is zero.
pub(crate) fn shared_point_x(k: &Limbs, q: &Point) -> (u64, [u8; 32]) {
    let r = mul_point(q, k);
    if is_zero_mask(&r.z.limbs) != 0 {
        (1, [0u8; 32])
    } else {
        count(2); // the inversion, as one operation
        let x = to_limbs(r.x * invert(r.z));
        let z = to_be_bytes(&x);
        if is_zero_mask(&x) != 0 {
            (2, z)
        } else {
            (0, z)
        }
    }
}
// END p256point/src/ecdh.rt

// BEGIN p256point/src/sign.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// ECDSA signing of FIPS 186-5 section 6.4.1 for the private key `d`, the hash `z` and the number `k`, however `k`
/// was made. It gives `(true, r, s)`, or refuses `k` (the first result is false) if `k` is not in `1..n` or `r` or
/// `s` would be 0.
pub(crate) fn sign_with_k(
    n: &Modulus,
    tables: &[[Point; 16]; 8],
    d: &Limbs,
    z: &Limbs,
    k: &Limbs,
) -> (bool, [u8; 32], [u8; 32]) {
    if !in_range(n, k) {
        (false, [0u8; 32], [0u8; 32])
    } else {
        let (x, _) = to_affine(&mul_with_tables(tables, k));
        let r = n.reduce_once(&to_limbs(x));
        if is_zero_mask(&r) != 0 {
            (false, [0u8; 32], [0u8; 32])
        } else {
            // s = k^-1 (z + r d) mod n, in Montgomery form.
            let (dm, zm, rm) = (n.to_mont(d), n.to_mont(z), n.to_mont(&r));
            let k_inverse = n.inv(&n.to_mont(k));
            let s = n.from_mont(&n.mul(&k_inverse, &n.add(&zm, &n.mul(&rm, &dm))));
            if is_zero_mask(&s) != 0 {
                (false, [0u8; 32], [0u8; 32])
            } else {
                (true, to_be_bytes(&r), to_be_bytes(&s))
            }
        }
    }
}
// END p256point/src/sign.rt

// BEGIN p256point/src/nonce.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// `V = HMAC_K(V)`.
pub(crate) fn nonce_mac(key: &[u8; 32], v: &[u8; 32]) -> [u8; 32] {
    hmac_sha256(key, v)
}

/// `HMAC_K(V || 0x00)`, the new key after a refused candidate.
pub(crate) fn nonce_mac_refused(key: &[u8; 32], v: &[u8; 32]) -> [u8; 32] {
    let mut message = [0u8; 33];
    message[..32].copy_from_slice(v);
    hmac_sha256(key, &message)
}

/// `HMAC_K(V || tag || x || h)`, for steps d and f. The message is put together in an array on the stack, so that
/// the private key `x` is not copied to the heap on the way to the hash.
pub(crate) fn nonce_mac_seed(key: &[u8; 32], v: &[u8; 32], tag: u8, x: &[u8; 32], h: &[u8; 32]) -> [u8; 32] {
    let mut message = [0u8; 97];
    message[..32].copy_from_slice(v);
    message[32] = tag;
    message[33..65].copy_from_slice(x);
    message[65..].copy_from_slice(h);
    hmac_sha256(key, &message)
}

/// Steps b to g, for `x` the 32 bytes of the private key and `h` those of `bits2octets(h1)`: the first `(K, V)`.
pub(crate) fn nonce_seed(x: &[u8; 32], h: &[u8; 32]) -> ([u8; 32], [u8; 32]) {
    let v = [0x01u8; 32];
    let k = [0x00u8; 32];
    let k = nonce_mac_seed(&k, &v, 0x00, x, h);
    let v = nonce_mac(&k, &v);
    let k = nonce_mac_seed(&k, &v, 0x01, x, h);
    let v = nonce_mac(&k, &v);
    (k, v)
}

/// ECDSA signing with the nonce of RFC 6979: the candidates are tried in the order of the RFC, and the signature
/// is that of the first one that `sign_with_k` takes. The loop has no bound, and that it ends is not proved: it
/// would not end if every candidate were refused.
pub(crate) fn sign_rfc6979(
    n: &Modulus,
    tables: &[[Point; 16]; 8],
    d: &Limbs,
    z: &Limbs,
    x: &[u8; 32],
    h: &[u8; 32],
) -> ([u8; 32], [u8; 32]) {
    let (mut k, mut v) = nonce_seed(x, h);
    loop {
        v = nonce_mac(&k, &v);
        let candidate = from_be_bytes(&v);
        let (ok, r, s) = sign_with_k(n, tables, d, z, &candidate);
        if ok {
            return (r, s);
        }
        k = nonce_mac_refused(&k, &v);
        v = nonce_mac(&k, &v);
    }
}

/// ECDSA signing of the digest `h1` with the private key `d`, deterministic as RFC 6979 says: `z = h1 mod n`, the
/// nonce from the 32 bytes of `d` and of `z`, then `sign_rfc6979`. The loop has no bound (see there).
pub(crate) fn sign_digest(
    n: &Modulus,
    tables: &[[Point; 16]; 8],
    d: &Limbs,
    h1: &[u8; 32],
) -> ([u8; 32], [u8; 32]) {
    let z = n.reduce_once(&from_be_bytes(h1));
    let x = write_scalar(d);
    let h = to_be_bytes(&z);
    sign_rfc6979(n, tables, d, &z, &x, &h)
}
// END p256point/src/nonce.rt

// BEGIN p256point/src/der.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// Appends the INTEGER of the number with the big-endian bytes `x`.
pub(crate) fn push_integer(out: &mut Vec<u8>, x: &[u8; 32]) {
    let mut from = 0usize;
    while from < 31 && x[from] == 0 {
        from += 1;
    }
    let pad = x[from] >= 0x80;
    out.push(0x02);
    out.push((32 - from + pad as usize) as u8);
    if pad {
        out.push(0);
    }
    out.extend_from_slice(&x[from..]);
}

/// The DER form of the two numbers: 8 to 72 bytes.
pub(crate) fn write_der(r: &[u8; 32], s: &[u8; 32]) -> Vec<u8> {
    let mut inner = Vec::new();
    push_integer(&mut inner, r);
    push_integer(&mut inner, s);
    let mut out = Vec::new();
    out.push(0x30);
    out.push(inner.len() as u8);
    out.extend_from_slice(&inner);
    out
}

/// The INTEGER that starts at `der[pos]`, if it is one in the one form of `specs.der_int` of a number of 32 bytes:
/// whether there is one, the 32 bytes, and the place behind it.
pub(crate) fn read_integer(der: &[u8], pos: usize) -> (bool, [u8; 32], usize) {
    let zero = [0u8; 32];
    if der.len() - pos < 2 || der[pos] != 0x02 {
        return (false, zero, 0);
    }
    let len = der[pos + 1] as usize;
    if len < 1 || der.len() - pos - 2 < len {
        return (false, zero, 0);
    }
    let start = pos + 2;
    let end = start + len;
    if der[start] >= 0x80 {
        return (false, zero, 0);
    }
    if der[start] == 0 && len > 1 && der[start + 1] < 0x80 {
        return (false, zero, 0);
    }
    let from = if der[start] == 0 { start + 1 } else { start };
    if end - from > 32 {
        return (false, zero, 0);
    }
    let mut out = [0u8; 32];
    out[32 - (end - from)..].copy_from_slice(&der[from..end]);
    (true, out, end)
}

/// The two numbers of a signature in DER, each as 32 bytes. Accepted exactly if `der` is `specs.der r s` for some
/// `r` and `s` of 32 bytes, and then these are they. The range of the numbers is for the caller.
pub(crate) fn read_der(der: &[u8]) -> (bool, [u8; 32], [u8; 32]) {
    let zero = [0u8; 32];
    if der.len() < 2 || der[0] != 0x30 || der[1] as usize != der.len() - 2 {
        return (false, zero, zero);
    }
    let (first, r, at) = read_integer(der, 2);
    if !first {
        return (false, zero, zero);
    }
    let (second, s, end) = read_integer(der, at);
    if !second || end != der.len() {
        return (false, zero, zero);
    }
    (true, r, s)
}
// END p256point/src/der.rt

#[rustfmt::skip]
// BEGIN p256point/src/tables.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
/// What `generator_tables` returns, written out: row `i` is `0` to `15` times `2^(32 i) * G`, in Montgomery form.
/// The proof computes every entry again from the base point, and a test compares it with `generator_tables`.
pub(crate) const GENERATOR_TABLES: [[Point; 16]; 8] = [
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0x79e730d418a9143c, 0x75ba95fc5fedb601, 0x79fb732b77622510, 0x18905f76a53755c6] },
            y: Fe { limbs: [0xddf25357ce95560a, 0x8b4ab8e4ba19e45c, 0xd2e88688dd21f325, 0x8571ff1825885d85] },
            z: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
        },
        Point {
            x: Fe { limbs: [0x9396981f030756dd, 0x04e0f7552a125983, 0x93bbc1aa3274ad78, 0x3216acbfd1eeeb17] },
            y: Fe { limbs: [0xdab967123ccc950d, 0xcf48a95eaa13daa3, 0xda98128dce880027, 0xf9f84f1f77bd1fde] },
            z: Fe { limbs: [0x1babad1590d6dc01, 0x8f93fb09a54a1d50, 0x6b8123571d7ebb0f, 0xc976e6983d1a282d] },
        },
        Point {
            x: Fe { limbs: [0xc3fd5fc2fca3d9a7, 0xeb03d26608aa787b, 0x4f718cb884f47cca, 0x7cab90b06b2ea381] },
            y: Fe { limbs: [0x254bab51c4805cf5, 0xe55600d63bde76f0, 0x6981d939f1d2a83e, 0x42ce7a5c70885a8c] },
            z: Fe { limbs: [0x6a963f4cd6cd53a7, 0x5ccf846eca8d9e26, 0xfafff60e22083ecb, 0x85c06569f50e8b19] },
        },
        Point {
            x: Fe { limbs: [0xcd2f41cf39943ab2, 0x354365d66e2387dd, 0x3158157b8a8048a3, 0x47d8a28aba7f3e27] },
            y: Fe { limbs: [0xfcd4004c042c7f03, 0xe1f3b53ab98439a9, 0x15272538c0377fc7, 0x3990df103cde755d] },
            z: Fe { limbs: [0x27aaaff38e108a69, 0x7c1b1bc6f0f231bc, 0x2a1c8960ec946339, 0x753cd966d5c647ac] },
        },
        Point {
            x: Fe { limbs: [0x9b7feb9752688f42, 0xfe6e0430b1310249, 0x729ffbbb9b590786, 0x8463f1cc5f6e76ca] },
            y: Fe { limbs: [0x87f6f7bb4307dc6d, 0x502d1ade04abd5c9, 0x79486ece73e4ac74, 0xcd9cde01df6b6cce] },
            z: Fe { limbs: [0xd424d92757ee8e69, 0xf43664079826cb22, 0xb8027048c7948f3e, 0x91bc31a095d0b1fe] },
        },
        Point {
            x: Fe { limbs: [0x10f25b5d167ec91a, 0xca6e512b4f16c80d, 0x0c6cd6e51ad6e26c, 0xc7d094e6ffed7977] },
            y: Fe { limbs: [0x851f962693350eaf, 0xef4454c7778f4b4a, 0x70356491c85d560c, 0xce02d18fef6b2bca] },
            z: Fe { limbs: [0xdcfb5f07b1c8347a, 0x299a5a91edb421f5, 0x06dc30a796ec6dab, 0x10df047597cce1cc] },
        },
        Point {
            x: Fe { limbs: [0x83824067f04de88a, 0x67d11a93dd949b33, 0xd31cb2e2fc9b4e79, 0x060da7f1ac9a9ac4] },
            y: Fe { limbs: [0xf12930e4ce3eaf62, 0xd374bf709ac421d3, 0x9ed2c766abbdbc2c, 0x46f422c2376fca5f] },
            z: Fe { limbs: [0x0d320645a46f6dc9, 0xf526d0d06ff6a5df, 0xeec4e99da173e789, 0xe149eb6983f08395] },
        },
        Point {
            x: Fe { limbs: [0x8c7b52d9e58db76f, 0x2e8685ef8860be24, 0x7ee2fd237be71d03, 0x0857dca6bf1380ec] },
            y: Fe { limbs: [0xb9f20050637088ae, 0xd7482b5e375543af, 0x7eaea60dfc9479ad, 0x9be3d066565a23d2] },
            z: Fe { limbs: [0x5df18c0865ccf051, 0x9633d946180071d0, 0x8abf0e1fceac8c8f, 0x5d71eef26bc0d287] },
        },
        Point {
            x: Fe { limbs: [0xe23d12d1bb556c52, 0x172aa789ca75cc81, 0x24f01093662ed7d2, 0xee74b5e6759fdfb5] },
            y: Fe { limbs: [0x102b34892d152ec8, 0x836e50d1effd8667, 0x553d4a74182a8084, 0x43045234869b3a37] },
            z: Fe { limbs: [0x8dfd216d24bfd6b2, 0x851d313762f95907, 0x8f2b757f61c8754a, 0xa0e0d8a5bf0b886b] },
        },
        Point {
            x: Fe { limbs: [0xb9e77d802a437570, 0x0717e3544f868894, 0xac91e94f58c51758, 0x2f886191c8ec88d7] },
            y: Fe { limbs: [0x5e9abfad22383555, 0xd6567e16eb9ef990, 0x83582003f71eda38, 0xe084921c9ec900b3] },
            z: Fe { limbs: [0x852a3520bbec5924, 0x6453dd54b0329a3e, 0x3fdaaab1b087e72b, 0x4bb437d7817d6032] },
        },
        Point {
            x: Fe { limbs: [0x96a163e734550201, 0xdcd7d0495eded227, 0x1fe1e19ff2b1ed4d, 0x24209c19268b8aa6] },
            y: Fe { limbs: [0x5def94690ced2936, 0xd9f6b2340cba2cfa, 0x845a92cc69365cf6, 0xf3fa9e4c0c4a0cb6] },
            z: Fe { limbs: [0x3e66ede79ac36fce, 0x753053f7ff21fc8e, 0xa93011eda346d880, 0xf1da52f208283f15] },
        },
        Point {
            x: Fe { limbs: [0xc68eb2df835e7eb8, 0xc0e8d8e849ec3979, 0x6399d038fbfc99b2, 0x4f3a78aeef492b67] },
            y: Fe { limbs: [0xc8d46da3a50ebae4, 0x145305192bbe5afb, 0x2e2ffb0341544849, 0xb4b192bcc5941106] },
            z: Fe { limbs: [0x2678b68b480cdbe2, 0x96a2d94455278bfc, 0x1b4cdcd1b73df61c, 0x26e5f80cb2b28607] },
        },
        Point {
            x: Fe { limbs: [0xcd488b42bbd0ca68, 0xcbaa59ab6e643141, 0xcdeea0907bb8b705, 0xf4af88166e46731c] },
            y: Fe { limbs: [0xf1f2ac0c131e172d, 0x24fe48ea4c307c81, 0xb7375c6f0148ae53, 0x692461346bc1cbfd] },
            z: Fe { limbs: [0x1f887f54bb9f79b8, 0xca0b1c93d9baf133, 0x4ec43d972ee7ff51, 0x7d7fab8a5e72076e] },
        },
        Point {
            x: Fe { limbs: [0xa310ea871c944b29, 0x0a46fb0766a2b747, 0x88ff7569b4f1feab, 0xee66e33267f7d9e5] },
            y: Fe { limbs: [0xfa712e360d170911, 0x3ddec96064cae05e, 0x754d0e43749caccb, 0xbfdd493688089162] },
            z: Fe { limbs: [0xc1aeb07f9070c7b2, 0xdc51ca98450c7cc7, 0x9396bcf259d17da0, 0xb79ad08360b9514f] },
        },
        Point {
            x: Fe { limbs: [0x7a0f3e91e536db46, 0x612b12e1d6d60dc4, 0x6e532bf2b0bb0336, 0xcbb12775348f058d] },
            y: Fe { limbs: [0x9b35a20f96fca5c0, 0x9ba6c18a5d057426, 0x596f55f017dfb926, 0x17adc94ec6c06371] },
            z: Fe { limbs: [0x72687c28e95f1115, 0xd7255fa4d46e7a68, 0x34b968125422fff1, 0x311c7c63c1a3fefe] },
        },
    ],
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0x99b7ddde0ee926c6, 0x8fc1d4055f91bf83, 0xae5578cc49f27c6e, 0x7c37e2edc5c0c5fe] },
            y: Fe { limbs: [0x10f219c197d0882e, 0xa185854a90465ec4, 0x7a20854e1d0a2a4f, 0x3c08cd82982a1a75] },
            z: Fe { limbs: [0x0d35891a74f23b08, 0xfe029142769a521c, 0xc50b017502dbaecf, 0xed70bcc04a83bab7] },
        },
        Point {
            x: Fe { limbs: [0x33f35a952d02a03c, 0x8b0cddb191b19952, 0xdf0b976b7e122e27, 0x5a9f9b74017015ee] },
            y: Fe { limbs: [0x6f4bb22da71c4d81, 0x8b2da05c01079c2a, 0x469673c169e2d397, 0xed297b20d0b520f7] },
            z: Fe { limbs: [0x14ca95adaa05c260, 0x2a7a4091b64a34a5, 0x0fe0e8729828f181, 0xffd4d7c6d09af7dc] },
        },
        Point {
            x: Fe { limbs: [0x8b0d37b8fa36bead, 0x54b4e6479c79633f, 0xaec1687494cd690c, 0x0b8f6fe34b9f4d8e] },
            y: Fe { limbs: [0xb25d7c5a57e8f4a8, 0xb5a9127bcdb9c318, 0x74757bb478b5af71, 0x8c70fa8465f0db8a] },
            z: Fe { limbs: [0x809301607ab4b549, 0xa0ec7ed922530508, 0x5a76e993a66a1f88, 0xa5df3cd979f90497] },
        },
        Point {
            x: Fe { limbs: [0x42e1c9353567e7a5, 0xf393de3036178043, 0x75337e04abc4d3f5, 0x95d97d3fbf460bd7] },
            y: Fe { limbs: [0x034a0a91c4848682, 0x18c5f04308fdd8eb, 0xdc202a76a02bd6ac, 0x66d79b93a0a7cae5] },
            z: Fe { limbs: [0x241332f21472dfd8, 0xd547e7aac97dfde9, 0x3aad1d9a006f9df7, 0x2f5cc64ebf61bb44] },
        },
        Point {
            x: Fe { limbs: [0xecb205154bd623fd, 0x6fa63c5a8c9fce61, 0x457a5fa4c5a7d8b2, 0x98e054942755de3a] },
            y: Fe { limbs: [0xb2f67b1f33fd55c4, 0x929a7a4cf7448799, 0x747f24376fac9152, 0x3e04759b26418194] },
            z: Fe { limbs: [0x0544407128ed97bc, 0xa2f8269a15f31fa2, 0x475b2d20682f7de8, 0x4e208ade1596958a] },
        },
        Point {
            x: Fe { limbs: [0x712c5a820ac575dc, 0x2f2bc6d47852d950, 0x7ad7d0b0686ce19b, 0xf3633c1f644796ed] },
            y: Fe { limbs: [0x4f7fdb7be471a390, 0x3afc35d98d0550b3, 0x09ae7c89ee7515b1, 0xcf2ef956628f8d16] },
            z: Fe { limbs: [0x58e476baa9f43af6, 0x70da5fb636786670, 0xb1d164177a4bf40c, 0x5d81e6b312174969] },
        },
        Point {
            x: Fe { limbs: [0x057150c76587ad60, 0xd5e1bbd23e067912, 0x42524bb2932183ee, 0x653b49c002329e3c] },
            y: Fe { limbs: [0x3a8595abd5e3ba31, 0x8024a38286948fe4, 0xf8de44418dd1e9e6, 0x692a4e424160d35d] },
            z: Fe { limbs: [0x8ebaac815856543e, 0xe8983669398dce51, 0x4de014672af04846, 0x9c80b51fa728b8ee] },
        },
        Point {
            x: Fe { limbs: [0x46adcdec0abc61e3, 0xb642e6c926f7d8c4, 0xf038e62fb49cac98, 0x898fb0557dde6dfd] },
            y: Fe { limbs: [0x5b46b5d22e700fd2, 0x61921604efc066ca, 0xef406fa27fe6db63, 0xda34d396b7f28c9c] },
            z: Fe { limbs: [0xcc3afe5f8e7b2177, 0x09ef01593a89449b, 0x8eb0be4b697b4a45, 0x70ef7cb56a7f3e31] },
        },
        Point {
            x: Fe { limbs: [0x09626c155d766730, 0x68c40e393cc8b27e, 0x60b63d62cd32fbec, 0x92dd3e3b333ef862] },
            y: Fe { limbs: [0x92cec369fe516aad, 0xa8a2ea2bce835aa4, 0x2eb0a09f01e7e131, 0x383a83a3405e6271] },
            z: Fe { limbs: [0x3a5e4a1af38e3002, 0x5d3874541f95e8a4, 0x93f5afe04af80cab, 0x216b6df4c8f51b80] },
        },
        Point {
            x: Fe { limbs: [0x2251f017b2c4fc53, 0xd88e8c951e07d9ed, 0x862182c9bc7f5115, 0x184576d6955f84a3] },
            y: Fe { limbs: [0x49881c81064777d6, 0x0ff794cefb6259d7, 0x315f3a50f1de5331, 0xc12bddb09bdedadd] },
            z: Fe { limbs: [0xa310645e1241bc1c, 0x51f241d6528fe58c, 0xbf854395dbb9add7, 0x43f97da0e5786846] },
        },
        Point {
            x: Fe { limbs: [0xd177c308937667c1, 0x12615e25ce6a498b, 0x8939bcd7fe901af9, 0xad85be4af219fe8f] },
            y: Fe { limbs: [0xbcc02811a5df1b01, 0xb78e1db8fee2a3bc, 0x6c83e031a333fc3c, 0x44d6698abf1667de] },
            z: Fe { limbs: [0x261c65bf67916faf, 0xc9e85735bc1d3f88, 0xb3461161e6aa8059, 0xf821a095133ad73e] },
        },
        Point {
            x: Fe { limbs: [0xfb126bb090e7d997, 0x50d542c37d99b882, 0x9eaa9d7eb09b06b5, 0x67e144e9007c3481] },
            y: Fe { limbs: [0xef7475fd2ca4aba5, 0xfc1255521e20726a, 0xa00d597f7cec1f1d, 0x0876658e9ad473a9] },
            z: Fe { limbs: [0x4e54df3f187418d0, 0x6fa95fb67c236a89, 0xb3ff7e7f972541da, 0x50edd8b9ab144464] },
        },
        Point {
            x: Fe { limbs: [0x614b0a073d0c3ed3, 0xc64b910c748172b2, 0x8ca5279fd4903669, 0x565bc8427c00336a] },
            y: Fe { limbs: [0x9346b4c0de229f44, 0x5d31da0f87ec4f87, 0xf05b02b662289508, 0x63f6357c77bb6403] },
            z: Fe { limbs: [0xd3f07d4cf8bd1da8, 0x6ab320833d0c4f16, 0xcf761568c5cae270, 0xceabbe24dd64bf28] },
        },
        Point {
            x: Fe { limbs: [0x737a3fa45d184462, 0xe375e86449a0f8c8, 0x252c7c1206bb2e39, 0xbb23a2e28df94296] },
            y: Fe { limbs: [0xee2d466828545467, 0x76f35f461c62b645, 0x2f25e304d16c089a, 0xf6125b9c8ad0f30d] },
            z: Fe { limbs: [0xfdd78e1c7fd8a0fa, 0x9cb6dfaa65476cc1, 0x67ac0e0a9aa81d71, 0x21cf460c427091ff] },
        },
        Point {
            x: Fe { limbs: [0x6c68f5e5ee2fb387, 0xa265e4b636ccd0dc, 0xe9661bbb17406b4d, 0xd04e4cd49f1032b6] },
            y: Fe { limbs: [0x5ee6af1f2e77b7c4, 0xbd2e3af2249efb51, 0x1e02d07eecb32ec1, 0xf740cf08905ef432] },
            z: Fe { limbs: [0x9e61884fd189f0da, 0x9d25795d908be353, 0x6450983666de9089, 0x6047db39034c3a0c] },
        },
    ],
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0x14cfb9e4c2623505, 0xe7a735e0b18799a8, 0xd4d9d14d4d154718, 0x4bb6ac1741e01c54] },
            y: Fe { limbs: [0xf76649b8547632c0, 0xac460b14a8188939, 0x1fc96e2909981cb4, 0xda9a6881ca994b14] },
            z: Fe { limbs: [0x4341fb3c58d393fa, 0x96bc72f52173c655, 0xd5c89ee2cfa65329, 0x050bb81a975cd9a6] },
        },
        Point {
            x: Fe { limbs: [0x88ed994c7b2b9e3b, 0x1022340473da98b3, 0x6a2a24a0e1e002f6, 0x4855f401c7879ea5] },
            y: Fe { limbs: [0x69175a44d879d18b, 0xce72af299eaa8608, 0x1ca20e57a25ed5a7, 0x30d78bfc0207c827] },
            z: Fe { limbs: [0x7470b09a2d14c8ff, 0xf52d3ca520de5c91, 0x8325de9aa12146c3, 0x75bb002af941a620] },
        },
        Point {
            x: Fe { limbs: [0x56cd051578c07738, 0xe3590272533340df, 0x01bd5dbffb385b14, 0x13129ff2d3f5fb89] },
            y: Fe { limbs: [0x9db00cf32c9237ee, 0x1d2a938f84c22a2b, 0xb142080c6184563e, 0xae1faa4baebf8fac] },
            z: Fe { limbs: [0x73a0c9174030d4bd, 0xa2317ee9ff000900, 0x7be289693dd18733, 0x85482b991e922611] },
        },
        Point {
            x: Fe { limbs: [0xb72fa68e810e39f7, 0x1e63eeabaa74e0a6, 0x9d98e1eb78853b5a, 0x1c23e3f47b08e867] },
            y: Fe { limbs: [0x4904fb1d4521d3e5, 0x02229b2ce0e18c08, 0x587bd12dfb6615a2, 0xab95e5f8837bd865] },
            z: Fe { limbs: [0x1a415d65d7270308, 0x15c318488a044913, 0xfbb9a4b184dd8585, 0x5355a4dd0eb753f8] },
        },
        Point {
            x: Fe { limbs: [0x42c7288ff2ea5814, 0x32386e2aac33db65, 0x9eaf94f20e386d0a, 0x8bf9e22fe871cf13] },
            y: Fe { limbs: [0x700a8e32807fbd52, 0xaffa7deaefd7307a, 0x8580f4d9e5a9c94c, 0xdba585cceceefe5e] },
            z: Fe { limbs: [0xb216e3f0a4ee6646, 0xcfdc7558acff23ce, 0x4c05c6262eb9d3e5, 0xcc6f826d6cb57b90] },
        },
        Point {
            x: Fe { limbs: [0x3bec25c8d73124a1, 0x5c2f6fdb3fe4eeec, 0x22e46d8cfd2518f5, 0xc5801c079e271864] },
            y: Fe { limbs: [0x382451d649f9fbe2, 0x7cb2d3bc93e291f7, 0x7b152864c5d5edd5, 0x3c7718d9547d02ea] },
            z: Fe { limbs: [0x95f418beb5701b91, 0xb215ad2e57a3121a, 0x3f83506778c469a2, 0x5d5ed939b0adfb83] },
        },
        Point {
            x: Fe { limbs: [0xf738c6a09bb220a8, 0x011b78b552483bbc, 0xf8b1abbbbcfca53b, 0xba449e1a5fdf4d60] },
            y: Fe { limbs: [0x45a3b92c79b630c7, 0x01879fb76b638c26, 0x965b09c4f2859d80, 0xd3404ae494a491cc] },
            z: Fe { limbs: [0xd1d30a22ed76e545, 0xa1c0b2621aedaf51, 0x1667c64dee6dc9db, 0x323a6aed22e85552] },
        },
        Point {
            x: Fe { limbs: [0x81cc0a78e0322283, 0xc2883e7e810f80c2, 0xb655608c4fd07807, 0x3219fd721e3b2895] },
            y: Fe { limbs: [0x742c0314826182fb, 0xafd5b13bad40fc7e, 0x10bc6f29b195547f, 0xb5e4633e1e63c100] },
            z: Fe { limbs: [0x3c5eb5277f215f8f, 0xd103366910e06ecb, 0xbd47ea551eb612a6, 0x95c121cb55c8e413] },
        },
        Point {
            x: Fe { limbs: [0x06ebf41989f7c648, 0xf8b7fd71e956b1c7, 0xd1de85214388b5d1, 0x571560b61dc1e2b2] },
            y: Fe { limbs: [0x64a06ad15c10dbd2, 0xd308c1d47a2574ec, 0x2efc4f64ad0928ad, 0xf32c5a83ac20c5f1] },
            z: Fe { limbs: [0x29290fb925b50b9f, 0x158e36339197b11c, 0x50c7877d4cef08ef, 0x456198f10132c2a4] },
        },
        Point {
            x: Fe { limbs: [0x804f2678ed473cc4, 0x14f0605946bc8048, 0x4809046d79fa8331, 0xd9c87a06bd2a0fe6] },
            y: Fe { limbs: [0xb42940a9de022e26, 0x47615ab06b38060a, 0x6af0239698a744a1, 0x08108e27b0fdc8ef] },
            z: Fe { limbs: [0xc0b6f24192660942, 0x574ba3ad9f6f8cf7, 0x783ab1135ed9bc28, 0xec62d05eda3b7e3b] },
        },
        Point {
            x: Fe { limbs: [0x4842332585a431f3, 0xae966ed60d9c5ee8, 0xf8e4816ad91dcdee, 0xd1d3399f746f7c14] },
            y: Fe { limbs: [0xf7b1a7e4e99241fa, 0x3d72416cdfc1e821, 0x251a8fb52b321e08, 0xc2c5e5c8c8c6a3ad] },
            z: Fe { limbs: [0x97cef422d814b181, 0xd2f9903e815eda7f, 0x4c47dbb81efe5b1f, 0x2281ea5a1e80525d] },
        },
        Point {
            x: Fe { limbs: [0x3e8f36e766c28b52, 0xc0bc9fe8a281786b, 0xd0d8e31a49f6b32e, 0x8628e7de8cd016a6] },
            y: Fe { limbs: [0x58e911da8d02ed42, 0x2f204f1044e3f523, 0x8830eff7513b3dd4, 0x25364f37b4cf2a9d] },
            z: Fe { limbs: [0xff7307c4d2ed810a, 0x6af56546cf3d3ed7, 0xc5510388caa07b52, 0x32c63379f698cfef] },
        },
        Point {
            x: Fe { limbs: [0xd5c889c1d42f9136, 0x8ce36a23f55dce87, 0x97a45009f3c1580b, 0xeaa2ca7f7ce1ad08] },
            y: Fe { limbs: [0xe5991d9226269197, 0x98c0fd3e54039695, 0x7812f3dd1dd12bbf, 0x6d0be5e58db9aff0] },
            z: Fe { limbs: [0x4dbf642cad3ec07e, 0x230b18c37b5cb93a, 0xc7eb505924a9b887, 0xffcc94585bbf2a94] },
        },
        Point {
            x: Fe { limbs: [0x89952e11e529fe09, 0xea7b27641614b74c, 0x67df523624be45ed, 0xd8fb9a1a1b68edbd] },
            y: Fe { limbs: [0x75e4b94d07364548, 0x4437492e14afcffc, 0xe456a49c46d5513e, 0xc8b3bad32c91b4f9] },
            z: Fe { limbs: [0xcdea96d2fbc95cef, 0xc41873bb3ce3da72, 0xd60c523795e35fe9, 0x4bc73c32cbc9a1b4] },
        },
        Point {
            x: Fe { limbs: [0xdf3af6fbc4efb375, 0x005f79089fe76878, 0x4dc42f44770f199e, 0x2e61e3d81fc60011] },
            y: Fe { limbs: [0x164405f88280a5d2, 0x866548c518a6c31e, 0x10d6422b73321dab, 0x5e21fb27dbeed874] },
            z: Fe { limbs: [0x9b63d75972aed7ec, 0xc37b69fb0fa6d510, 0xf0cfa8e996e15ffe, 0x6d4f3e78a5c4fd28] },
        },
    ],
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0xfa3cc47cad6137d2, 0xc3708d299bfcadab, 0xdca0896bcd3c98db, 0x32af1a80c0b10b08] },
            y: Fe { limbs: [0x1c3020a4a6a2002f, 0x07ed4350b1950b45, 0x4899edb1beb99e22, 0x321e24de4caa64f9] },
            z: Fe { limbs: [0x2e593a1e1ee4f92d, 0xebd7eb02d608ffe3, 0x84caf5ade89b8a75, 0x1055117dd2b856f9] },
        },
        Point {
            x: Fe { limbs: [0xa311edaa285ac4c6, 0x5cc4ac7be50c4bce, 0x7a4d5ca75f07861d, 0x6ed1a71186dd4988] },
            y: Fe { limbs: [0x9702a90d1c2cf674, 0x6af71f2cb97e3696, 0xa51840856b59818d, 0x3fdf758dfcb0aeda] },
            z: Fe { limbs: [0xa3d185ffa9d7fb48, 0x1262862b678e292e, 0x56cfc222a10ee926, 0x311bea40b896da39] },
        },
        Point {
            x: Fe { limbs: [0x8abe6cb88f3e057f, 0xc68bffaca601793c, 0x535615292ca16c7b, 0xfcfe43c6f6a62af5] },
            y: Fe { limbs: [0xab94d67e8e40fab9, 0x2a3dcdac38d57118, 0xf8cc838d5cf22234, 0xcd07278ef59194cc] },
            z: Fe { limbs: [0xed1b6a37de300e40, 0x9e2a0a0fbd1fe120, 0xece9213bf559a498, 0xa21c2daf76105806] },
        },
        Point {
            x: Fe { limbs: [0x01fb70b983839e6e, 0xb6bb6ae6e5a1a443, 0x2fa98c5ff85da097, 0x57fa987279b75c4d] },
            y: Fe { limbs: [0x837bab04aa75cc24, 0x8f65c1ea3fc7ed02, 0x803937a473042576, 0x4cc4e8a8a42d2bb0] },
            z: Fe { limbs: [0xfc4dd80381f496b6, 0x9938c18452f4e07f, 0x59cf31429caf1d6f, 0xd1b402c200945de5] },
        },
        Point {
            x: Fe { limbs: [0x4da0a4c97a041842, 0x9f6f5c3c2958c4de, 0x407ad8d3f6559aed, 0x14eb97d2d1b4820f] },
            y: Fe { limbs: [0x328feca379f1986d, 0xe903e0c756a1efce, 0x7bd69fe93f1390d0, 0xaaf91190d3296129] },
            z: Fe { limbs: [0x73a584971a6fe7db, 0x1a0380545497f1a7, 0xa325cb2d5cf4aafe, 0xb4da61a055bafa98] },
        },
        Point {
            x: Fe { limbs: [0xfb2ccd253966a4f7, 0x97ce333caeb42cb1, 0x1c62528375fa094e, 0xdb76993d46e0c642] },
            y: Fe { limbs: [0x812b6423d80a1ca1, 0x9b233f207a56b90c, 0x394f4a6ba4bb8d47, 0x16218d1ce99cac5a] },
            z: Fe { limbs: [0x72ec70946c659530, 0x982278f377cc7a56, 0x32eec93e7707ff72, 0x6740c17d68a37749] },
        },
        Point {
            x: Fe { limbs: [0x0e24eff0cc624a2b, 0xc2f53468e0b43195, 0xc78887a541e50633, 0xe57f061812293acc] },
            y: Fe { limbs: [0x360786b92d7b2fdf, 0x1e4b8dc85ccc2ecc, 0xebb582ed0d9d4b9c, 0x46e6ff2bec82cc61] },
            z: Fe { limbs: [0x740745fe2501eb03, 0xf2ef4d7e0c153d55, 0x32dffefa34b003a9, 0xe28b60877d38c7cd] },
        },
        Point {
            x: Fe { limbs: [0x95681601db34ec23, 0xd50093c2ca8bba53, 0x91d36749f278cd0f, 0xb2676ffcd30fc5dc] },
            y: Fe { limbs: [0x0f062e8764271289, 0x988043300754d7bd, 0x7cf641d5d28f390e, 0x19bec0894cc80318] },
            z: Fe { limbs: [0x2e147ad3d0699ea8, 0x7cc84a7ed210880c, 0x1254efc2b4888564, 0x5d85c08e58aa3b5c] },
        },
        Point {
            x: Fe { limbs: [0x1d6436e0fc8434c0, 0xea603877d6009dee, 0x615a4207a19d8c57, 0xdc788e072d486bea] },
            y: Fe { limbs: [0x6bc24373405cf56e, 0x0c3c161054af1c6e, 0xd9fa83bd6c0bb6c3, 0xcda3a7b02a85a7b8] },
            z: Fe { limbs: [0x2fc897debd13fdf2, 0x6bc47ca77db68987, 0x8a0e5399a6249804, 0x1b8da81e3f48df26] },
        },
        Point {
            x: Fe { limbs: [0x500ed339b1ac03d6, 0x8e1ade0316b6952b, 0x2ae585819f454efb, 0x9c328b8e3c62b39c] },
            y: Fe { limbs: [0xc7f35f42b786892d, 0x16ca8d5f98dbd193, 0x033d7a2ed3193da2, 0x7a3b4bba92ebd567] },
            z: Fe { limbs: [0xffe0da11d7685fbf, 0x40c845f454dfa774, 0xa8cafaeb3b8fae27, 0x55435f00a251b956] },
        },
        Point {
            x: Fe { limbs: [0x412dfafc845f2ce9, 0x1571e617b88bec10, 0x7eca69e983490104, 0x1b088e2c91004a04] },
            y: Fe { limbs: [0xe76c80e4bd0562bc, 0xe367bba4298b67ff, 0x606f053fddab0fc9, 0xd55ff58a58e6acf2] },
            z: Fe { limbs: [0x82a59278c62aecdd, 0x83d5a3b4edb348f2, 0xa78e5066c43804da, 0x811f77aac7bd09cd] },
        },
        Point {
            x: Fe { limbs: [0x7449e5fe0069fbbe, 0xdba0c4bd5227621b, 0x601ac6ad6c2a7b60, 0x27009ac63c472b16] },
            y: Fe { limbs: [0x35f1a2d795fd211f, 0xa248a0803e041638, 0x62bdee6c75a83a65, 0xa18d7f3a3792da02] },
            z: Fe { limbs: [0xefbb316c6ead1828, 0x1e29a2611b7de5aa, 0xa3265eb9bb35b6ba, 0x2c8339d9fd866c2b] },
        },
        Point {
            x: Fe { limbs: [0x49fb8bfca300e336, 0x080f44711330b686, 0x2264981844a4f37a, 0xc504ba6aad577e0d] },
            y: Fe { limbs: [0x9da4f2b8e24a1480, 0xa16ceb381af7511e, 0x4ab3126aa90355f7, 0x27cc3c93e380158c] },
            z: Fe { limbs: [0x4f3f69687f8b1bb9, 0x560a3b1a14e0f7e8, 0xe7966ddce2276960, 0x5dc50eff72cd6cbf] },
        },
        Point {
            x: Fe { limbs: [0xf6187bb1f21903f4, 0x02226ce21b5c72d9, 0xb502d192c2532ce5, 0xe2220ef6344cdcf3] },
            y: Fe { limbs: [0xfd29f4f0f3ee0886, 0x493f05c238f5627d, 0x3b90f6d001d62056, 0x2a59ea2ee3d22478] },
            z: Fe { limbs: [0x3d9302e14f914593, 0xd806f97609810d88, 0xf5d109a71cf256bc, 0xd89100ea0630da61] },
        },
        Point {
            x: Fe { limbs: [0x4361a94e68648838, 0x89235375b896dc34, 0x52a5c656dd0efa16, 0xc1ca3a7930c3ac6f] },
            y: Fe { limbs: [0x43a90e0f0ec1b5ec, 0xcf43bfa79b61a3e7, 0x987edef4f9bfd8c3, 0x05b61e254dc48ffa] },
            z: Fe { limbs: [0x7d3a5b52daa05a4a, 0x0682c028c9a4c2d6, 0xa213ce2a30177bc8, 0x4dbe2107a28e42f5] },
        },
    ],
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0xcae206bde619c0ce, 0xc117df51df2c5e11, 0xd102837c5fe68cd1, 0xf532d1773e38510d] },
            y: Fe { limbs: [0x95575a67e56ceebe, 0xd6a5eb8b6262964d, 0xd00448d1087a9632, 0xc735916a2c5bed7b] },
            z: Fe { limbs: [0xc66d73dfa740c43d, 0xb829a92c2edc245a, 0xb9b2bcbf21ebe0ad, 0x788b98be13c35383] },
        },
        Point {
            x: Fe { limbs: [0xf1f43fdf87b2e26a, 0x12d1234cbb1ef4b0, 0x68d7ab1fed444d36, 0x9d94f62a764fcc92] },
            y: Fe { limbs: [0x07d5de2d0f8e6437, 0x757e6e7e12899f30, 0x953a34dc75b08b57, 0x9e49d049f5da9b4f] },
            z: Fe { limbs: [0xbf66a709a552c0fc, 0x7238eb642730e6f3, 0xac4cc44ae6395fd0, 0xff8c51eb31343bf8] },
        },
        Point {
            x: Fe { limbs: [0xd7377c2b84d1cf46, 0x503a75aea47f024b, 0xd4e0997382d500c6, 0xde94ec165f9d0a8f] },
            y: Fe { limbs: [0x850e6b939398996a, 0x42ed86a4b4f50d67, 0x1319c7f7016e6c74, 0x0f8ba9256debfd6e] },
            z: Fe { limbs: [0x1802cd4c05d24f3a, 0x47fd72c7d7c1b2fc, 0xe1675d9b73320ccb, 0x2a24eb9f9cf02577] },
        },
        Point {
            x: Fe { limbs: [0x186dba0b81eced2e, 0x025cd489817975e1, 0x6fe5d142a07dd20b, 0x42f5767661482bc1] },
            y: Fe { limbs: [0xe204e266c370b268, 0xa5c5ba78efdf989b, 0xc3a234bac5cda648, 0x1665168bf851a7ef] },
            z: Fe { limbs: [0xc6b01555d2a45dd3, 0xf1a051e48da9c8dd, 0x7094af3d60368a11, 0x1cb9b94aa0aeeae0] },
        },
        Point {
            x: Fe { limbs: [0x8bed792dc75a5597, 0x32183304324f6d4e, 0x54cca243888653f9, 0x8792f1698bf8e431] },
            y: Fe { limbs: [0xa63a451d761f4d6e, 0xfb0809d0100193d5, 0x0029b6f520a0415f, 0x9a300922c7611d6e] },
            z: Fe { limbs: [0x129d9e3da1812d4b, 0x2a066ebb74bd180e, 0x90deb8b75e9fe42e, 0xb0ad1256ab819c2d] },
        },
        Point {
            x: Fe { limbs: [0x9fee1321bb99052d, 0x3ec6426b098feb72, 0x1c270b0174dfa996, 0xed126f9e7e9c1b7a] },
            y: Fe { limbs: [0x54b57c2423ef148f, 0xecd74118eb3ad5f6, 0x9e2597069812d163, 0x98007d7daa1b4a4c] },
            z: Fe { limbs: [0x7a066a14ed9d1e49, 0xc4fcf14a7a0a3993, 0xd23179b094f9fe62, 0x16f6e8ec5be8770f] },
        },
        Point {
            x: Fe { limbs: [0x6e67b4f7c8bbe1c7, 0x375cc2cf6ca9a6fc, 0xa9b780f824590adf, 0xba62e5182a7c9b9a] },
            y: Fe { limbs: [0x2fab30b3788b2a1a, 0x75047a3aa55fcd0b, 0xa85f68a598780008, 0x1fc5cd34033b2717] },
            z: Fe { limbs: [0xfe99a06db9eaef4b, 0xbb99655d45841208, 0x4858b2e014ca2b07, 0xf4b4f3e23e74e40f] },
        },
        Point {
            x: Fe { limbs: [0x3d22993045f854b8, 0xa385a88061d5b9f1, 0x81826af642303e53, 0xb28404a6852f6df1] },
            y: Fe { limbs: [0x33958b5b8eacac30, 0x8b23c93a017d655e, 0x9afa33eec388bba4, 0xac6fa2afdc8b6abc] },
            z: Fe { limbs: [0x4ff0d246db15d5c8, 0x7d224392a85056a7, 0x4e84df8ea8cf186c, 0x990121db79d739c8] },
        },
        Point {
            x: Fe { limbs: [0x12fdd5d198b56add, 0xf0efe9106c3d5552, 0x1a776dc0c719157c, 0xe423e3b0d945e3a8] },
            y: Fe { limbs: [0x51c94967aac65704, 0xc24aba0140566943, 0xcfe10bf62c671184, 0x601f21aa38ae6040] },
            z: Fe { limbs: [0x63649e3de41efbf0, 0xccdfd0af029b9e81, 0xaf02ac9415d7ba41, 0x9133c894867af9fb] },
        },
        Point {
            x: Fe { limbs: [0x4287c5b82ab5f840, 0x48a475cf62f37c77, 0x6f4b0e24413f4200, 0x63d85e7055a40d34] },
            y: Fe { limbs: [0xaf3b4c89c1e8e33e, 0x95c8b40cd7329f32, 0x9d242c8d2977839f, 0xe9942dc15c91c115] },
            z: Fe { limbs: [0xfe48b5172e6de982, 0x20c44d5cb8ca23cc, 0xdaa70f540af2214a, 0xc64fd6f051fc4174] },
        },
        Point {
            x: Fe { limbs: [0xb26c7c414a164ac7, 0x31aae889854d9eb2, 0x35652ea8b562fd13, 0x74447809c83260c7] },
            y: Fe { limbs: [0x2dffa29d07d20794, 0x0b1d0c9fb7795ed6, 0x403413783567d96c, 0x5be051fe86458acd] },
            z: Fe { limbs: [0x9e835b6563359217, 0xafed16d422757285, 0xe81b3e11aa5e0080, 0xe70b58272c354d78] },
        },
        Point {
            x: Fe { limbs: [0x7ec8891b687e73a8, 0xdf2b028a9d71540d, 0x9ffc06be7b7767c3, 0x2488830b6161eb38] },
            y: Fe { limbs: [0xa0c2138f9e61d8ca, 0x744612d569509a1e, 0x0ef0b5daa5a03cf6, 0xc003673d905ddf7c] },
            z: Fe { limbs: [0x9be83ca233334185, 0x51ca7c5eaa7bc214, 0x9c8172c774422aac, 0x7c76afd4f6fe8d5b] },
        },
        Point {
            x: Fe { limbs: [0xcdf72752495784b6, 0x8a531f433d0296bd, 0x7a1d3227d3180055, 0x46b3f6b8db67f482] },
            y: Fe { limbs: [0x79d9f38fb4cd6bce, 0x7e8fac61e0adcdc6, 0xd57527503ca11b88, 0x25477a4acdd7de3c] },
            z: Fe { limbs: [0xe4863e05667fa956, 0xbf65fa294bba71e0, 0xeb4f503b2a677bb0, 0xed7d020892cef5da] },
        },
        Point {
            x: Fe { limbs: [0x4061aa6199e254cf, 0xe8bb1cce5fd95c34, 0x9959528c3ad8eb39, 0xa6b59358d8c8a398] },
            y: Fe { limbs: [0x436fcc0e9353f9fe, 0x0c7094f001f46b4d, 0x6344a965d38a3f18, 0x9245ad679490b985] },
            z: Fe { limbs: [0x81512c7823b39689, 0xfe94beced2b9aaeb, 0x9ddb2f665e2f4536, 0xee204dbc3c0c345a] },
        },
        Point {
            x: Fe { limbs: [0xfe9021463eb120a1, 0xfca4708222a7adea, 0xdb413ab86f31f41c, 0x88f9d8a56f56b8bb] },
            y: Fe { limbs: [0xf3f4b0f9df5c7693, 0x7483b11eb6cc09e4, 0xd47a7570105bf318, 0x9b8234abf67f5b1c] },
            z: Fe { limbs: [0x8c7da53af30855b7, 0x5206789569a768e7, 0xc28505ac6b538949, 0x9b50d2aabd01a67e] },
        },
    ],
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0x63bc65111b6df046, 0xf7002805c1eb5a3f, 0x107fac6ef7790738, 0x90d2d72a9deeef2e] },
            y: Fe { limbs: [0xd7a916dcb21bf7fd, 0xf87c9ae03de82756, 0x77561f0af1b4bb5e, 0xa30eaca55e589c7c] },
            z: Fe { limbs: [0x3edce6332ac12aef, 0x71b30f3e79858f83, 0x6d235d0d94639226, 0x0410250ba5831ebb] },
        },
        Point {
            x: Fe { limbs: [0xd7343b2b301751bf, 0x383e110326110933, 0x8476033ea5ace4a6, 0xb60687050007ed52] },
            y: Fe { limbs: [0xc14cee40717747f3, 0x959b3f2a51787392, 0xf9830b5934a6a9dc, 0x8c3a5bee43d4eacd] },
            z: Fe { limbs: [0x1cffef6438ba1ed6, 0x6bbd473d69e30801, 0x47804c709095e91c, 0x94fd5a36ad02cbb5] },
        },
        Point {
            x: Fe { limbs: [0xefdda0a2e02cc672, 0x37bc3c9f35afbcc5, 0x5215fc48304e1d02, 0x0f8bb73a3157b737] },
            y: Fe { limbs: [0x2eb252fb2273ac6d, 0xa79807a0eb518b99, 0x335827b82128ae58, 0x07d11863ceb89c53] },
            z: Fe { limbs: [0xa07b565122fb1e0f, 0xfba30936c62796e7, 0x0818030577b4b2a1, 0x1b75e86e7ac1da1e] },
        },
        Point {
            x: Fe { limbs: [0x48503d154a17fdc5, 0xc56a8c41c5323015, 0xcf34b6d6ff1ae670, 0xb4fe15207e5e3448] },
            y: Fe { limbs: [0xd0094ae7e8be90c9, 0x3537219151b7a7a4, 0x6c1dc7989f8ad0db, 0x7ced322fc040624b] },
            z: Fe { limbs: [0x738b8b5126feb3f8, 0x444e988f1387512f, 0x08f6a00ce08136c3, 0x58f1764416b3e3f2] },
        },
        Point {
            x: Fe { limbs: [0x9787847ac758067c, 0x848e52811c257fea, 0x66c2a729201059e6, 0xbeddbb28b2c8deb5] },
            y: Fe { limbs: [0xc857678700358328, 0xfd800eb10aad0f3f, 0x8b5ba6090fa45f12, 0x452ec4881a1b9898] },
            z: Fe { limbs: [0x79bb5641272e486b, 0xf3aec63548f0eaa9, 0x815afc6abc71d6fb, 0x3378af69895fecec] },
        },
        Point {
            x: Fe { limbs: [0xe4199f855880de69, 0xa43e0e02d37cd726, 0x87a561e697914914, 0xf89c84a689cd9af2] },
            y: Fe { limbs: [0xb133e0cff11023de, 0xe8ee995f616d77b7, 0xd3e06a45768ea91b, 0x6873193735df4921] },
            z: Fe { limbs: [0x069c4123a3b7049f, 0x93b6efb9b75e3836, 0xf3b01b570526e9a7, 0xa674e5f58f338c36] },
        },
        Point {
            x: Fe { limbs: [0x3d43b01830fc5415, 0xeb917b2e884940d8, 0x2f89fe1898d3a46f, 0xfa3fd2c7c824287c] },
            y: Fe { limbs: [0xd8d588c92e2722a5, 0x5c86ac4c3b93c153, 0x5da4e72be8fb1bb1, 0x08c36bba3ffe6556] },
            z: Fe { limbs: [0xda750b7c64e33d63, 0x3d33d0a594662561, 0x19f5f4b17f266d0a, 0x305f3f20cbcd3782] },
        },
        Point {
            x: Fe { limbs: [0x8c37b7bba04fb7df, 0x3972e7099ab6c1fa, 0xa58176da8c7b7a4f, 0xabf9e3888b035975] },
            y: Fe { limbs: [0xf7ea3dd771db205f, 0x7540d60c35ec038d, 0xb2b1e579432bd868, 0x79077a76b8dd7644] },
            z: Fe { limbs: [0xc18bb8cd48826568, 0x20ebec4b61f1d8f6, 0xd651d4b47258fa7a, 0xa39ef490b547b5c3] },
        },
        Point {
            x: Fe { limbs: [0xfc8ae5d6a6e70f16, 0xda226d3eceb96c14, 0x8f2f43e161f16ee4, 0x77d1c4b8f2bb5bb9] },
            y: Fe { limbs: [0xd5e4d1e2ff1658a2, 0x310ddda0a88f124c, 0xf6111cfd4769497d, 0x62dbbe5613bcac7b] },
            z: Fe { limbs: [0x6298c792496e9820, 0x5b7073328e905f82, 0x02820e20c5bfdcc7, 0xe3cdce44b5b5dce1] },
        },
        Point {
            x: Fe { limbs: [0xc8f6db4ac7b468d5, 0x79741586f58c4cf3, 0xa1159df0412abac7, 0xc5bca02a1d5653d6] },
            y: Fe { limbs: [0x41aa18428b042aed, 0x44f741579cbc38f9, 0x7c1fd973e309097e, 0xec207a90ad1f74b8] },
            z: Fe { limbs: [0x8f8164891de546dc, 0x931735efc237701b, 0xa0331edc6145244e, 0x80f060820b5dbf3a] },
        },
        Point {
            x: Fe { limbs: [0x257605da867bc8df, 0xafc1335f19f864c7, 0x6d2ac60883f80632, 0x32378a654352c7fa] },
            y: Fe { limbs: [0xdf6121033b58cb1a, 0x13529c3fc24d2080, 0x910276cd947f1449, 0x33d6f0c03692dbb4] },
            z: Fe { limbs: [0x4687042f658b080b, 0x0992cf7a56e5534c, 0xbd86affa3a17274d, 0x20b2854b9908ec1f] },
        },
        Point {
            x: Fe { limbs: [0xc2304c5b78bbd896, 0x73390af2c4edf2cc, 0xb7314f2fc379478a, 0x18f561a541f42420] },
            y: Fe { limbs: [0x29e4864ed29961c2, 0x6c886ae0392eccdb, 0x737cfe7d6f510951, 0xc42b811b9481b813] },
            z: Fe { limbs: [0x83c187af8f7ab722, 0x76a3f5e8a6dbb20e, 0x3eef4d7e9c26ce8f, 0x13b17f7829d3e56e] },
        },
        Point {
            x: Fe { limbs: [0xd6b6e035ef6fdbd3, 0x50053bea878ccc0f, 0x108f66fd2ab44438, 0xc8e5751738e56589] },
            y: Fe { limbs: [0xa6be762d970cd46b, 0x761fc1b6a961d8de, 0x4cfc7c9d0adcbe85, 0x9242de73ba4330dc] },
            z: Fe { limbs: [0x702cd8a3c83f54f4, 0x3365429ffeaed727, 0x5339f42712371b8f, 0x28e2f20e1e458496] },
        },
        Point {
            x: Fe { limbs: [0x54834816ac7215f2, 0xc2920959c731c7b4, 0x88f5cc5c3375d9f3, 0x57ee09fd02a3c174] },
            y: Fe { limbs: [0xe10ca983fa99bbf7, 0x647b969082a0ca33, 0x9733a827c9a3247a, 0x0576fe87c081fa01] },
            z: Fe { limbs: [0x01de0d8b41522f74, 0x5f9f9ad65390f435, 0xcbbc2abc1b40ca5b, 0xdc0d0b164831f5f6] },
        },
        Point {
            x: Fe { limbs: [0x2ac852089113c28b, 0xafa01ba5c6af590e, 0x64b08b76b636e40d, 0x5e1e85f8e0b1764f] },
            y: Fe { limbs: [0xd7ca4f21d3e78244, 0x8e02d3d0e6788168, 0x834b0040d7c58060, 0xb7a474cdd74519cf] },
            z: Fe { limbs: [0x1853cd199f4470d3, 0x929e2650fee550b5, 0x4a05e646bfc08ea1, 0xf190acf3db1fade1] },
        },
    ],
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0x6d39428e75813e06, 0xf9d376f673fe1308, 0x6f1caa121044a72f, 0x522cbb8290a7e63a] },
            y: Fe { limbs: [0x94858b68d9a02bf3, 0x70003cd356f1c467, 0x6315b0625ce6e312, 0x728be1607f057479] },
            z: Fe { limbs: [0xf2baad782f2a02f6, 0x0ec887072f0d33bc, 0x45a46f7a51486a87, 0xc3af7833549ec331] },
        },
        Point {
            x: Fe { limbs: [0x74796042f818d9f5, 0xcb09410f45a544f4, 0x3b3e5980d8e58164, 0x801bd5dc08d2cdd5] },
            y: Fe { limbs: [0xc5ea07b383f4edc6, 0x6c108f95444c6a8c, 0x9e62210e79bc051b, 0xc3f2d7cba28bcc59] },
            z: Fe { limbs: [0xd4133e245e5fbc70, 0x582057ba9432716c, 0xe5cf0cb0011e0fba, 0xb73285b6e0666269] },
        },
        Point {
            x: Fe { limbs: [0x5d71c6d76335f438, 0x34c14d9b585d4fc9, 0x260a1e0d1198a9ef, 0x2caacf6a9e5f5eb8] },
            y: Fe { limbs: [0x973282dd35d88ff1, 0xa4a1a260cf5ae71a, 0x3a9ba61f67a20220, 0x286dd1b02794bf0f] },
            z: Fe { limbs: [0xca17377aaa16e479, 0x1e1db4ce448529dd, 0x9201bf6753701118, 0x61b4647dcc680f99] },
        },
        Point {
            x: Fe { limbs: [0x743f57f91d41525b, 0x7edfc04bd11291cc, 0x4f0f4ff087129500, 0x0cd7c2af5308dc1c] },
            y: Fe { limbs: [0x9ad075f0a813c175, 0x1a3443c29a108d0c, 0x9ac0a6bab7e70199, 0xdb2dcb8c4b78f343] },
            z: Fe { limbs: [0x6b460a37a28feac3, 0x5687a5f33a645cd1, 0x66332e4347c0de1c, 0x4c0bbb5b821a4c71] },
        },
        Point {
            x: Fe { limbs: [0xf954301602cf4043, 0xc43e89ff3d6ee311, 0x50b21f44ea745efb, 0x4e720739b3b02d24] },
            y: Fe { limbs: [0x0ac0731809ceede0, 0xb794345b87e3a395, 0xa5d3cf365fd24d85, 0x6f50e8561d26da48] },
            z: Fe { limbs: [0x6ef18b0f3294bdbf, 0x89bb53eb0f29fd79, 0xf4818c5723d3721a, 0x262b782502b5a5b2] },
        },
        Point {
            x: Fe { limbs: [0xd6da39357009f9d7, 0xcb44789e6ba3d4f1, 0x0e65bcc6136e2cab, 0x575fdef4df7029bc] },
            y: Fe { limbs: [0xeabe541a48cf24fa, 0x91a1bde5b2afc469, 0xff39fd056b462331, 0x06b74ee028704fce] },
            z: Fe { limbs: [0x1c00944653e36a65, 0x52572541c30c00e1, 0xa39b6bd6d278bfcf, 0x4c1b857856d7de70] },
        },
        Point {
            x: Fe { limbs: [0xb7d6a3115852ca5a, 0x4241fc372eae7951, 0xce4785432bd77e78, 0xb7776b43198c1b39] },
            y: Fe { limbs: [0x531b3b70d4d636aa, 0xf3f9fbc9ad1f392a, 0x654481e888853b53, 0x0545c9b18573357f] },
            z: Fe { limbs: [0x97a4e7778a338084, 0xf57b886f9f9c9279, 0x3b1e1b8a66b24325, 0x76f9af78156bfbd8] },
        },
        Point {
            x: Fe { limbs: [0xe3745f0c63d5ba18, 0x17233d7723857a83, 0xf6103220afb68ad7, 0x9e548dfd2dbaf358] },
            y: Fe { limbs: [0x31a260e2f7e2474c, 0xe4e29ff0654600e8, 0x6db837d7d48dba62, 0xc09ab50f1cc912f2] },
            z: Fe { limbs: [0x00933f8cb4141249, 0x7b655cfabf8012ff, 0x2401a6502c56c366, 0x6ada6677a4d3d22c] },
        },
        Point {
            x: Fe { limbs: [0x020be0b0dd8fd7df, 0xa83455d332c52416, 0xa7280de7e3a9ff97, 0x76b62f7b7a4229c0] },
            y: Fe { limbs: [0x0df2d3069fc711cf, 0x254adc93ab3df0eb, 0x83401adc953b9669, 0xf27c28391d6a71f3] },
            z: Fe { limbs: [0x87e48526edd9b4c6, 0x230b7a798afd85de, 0xdd7969c1b8bdd20e, 0x9d51b2a7af84ca78] },
        },
        Point {
            x: Fe { limbs: [0xa06e9625dac80a03, 0x56357d4da616bcc0, 0x71ff15ca419650ad, 0x759eea5773035112] },
            y: Fe { limbs: [0xb864fe0aea698c0b, 0xb3d057298724ae53, 0x94654b6c902c16c1, 0x9dddd1b022212125] },
            z: Fe { limbs: [0xeb03dfe754400e0e, 0x8c172c3cbaade4bf, 0x265b4a54ccd142f0, 0xbbd9245fd0106553] },
        },
        Point {
            x: Fe { limbs: [0xbb8db54ff15b52a6, 0x896ec9bc336ba8aa, 0xf06dc5b5db2edc76, 0x1f8ea03b76535dd5] },
            y: Fe { limbs: [0x2fc6b7c99027c51e, 0x0f8a84f41652ed0c, 0xa70c43b3f8281aa5, 0x0812be3435e01bc2] },
            z: Fe { limbs: [0x5388519f673d0196, 0xce47e0af28d8887f, 0x5c542fe533ee0646, 0xb145f38b2393d808] },
        },
        Point {
            x: Fe { limbs: [0xb0f5a1a0adc831ff, 0x9ee35b3ecfcb75ee, 0x0e3c6474a8308510, 0x265d3cb661f99aa7] },
            y: Fe { limbs: [0xfd9c4b867fb428dd, 0x90f658f521f85b1f, 0xa3f41cfc6426032f, 0x457bb73f6645efa1] },
            z: Fe { limbs: [0x5fdf8eb343ca745a, 0xb81cc69997a1842f, 0x6bd0052e2830f5f6, 0x318aeab9ddc0c096] },
        },
        Point {
            x: Fe { limbs: [0x511d173fa1fcebcd, 0x197f8bba62e14146, 0x0e5bd7a0a5d02aea, 0x09ded91e78c3ba4c] },
            y: Fe { limbs: [0xadbd704fbe56d0de, 0x2444e485390f9af3, 0x8ad1e0b664511085, 0x653003e839626f60] },
            z: Fe { limbs: [0x8872fd690bf1d261, 0x2d8784a452c45f92, 0x590bd1485d1918e2, 0x65ae988e8d1d0195] },
        },
        Point {
            x: Fe { limbs: [0x7511964482f43695, 0xe6ca215e87fad52e, 0xef0317c03d2e9cc6, 0x8399a0e3748fa5db] },
            y: Fe { limbs: [0x0b9c0ff9687b7361, 0x2f421fa0b502fd09, 0x26aa618cf81ccf96, 0x69d32902b62f9351] },
            z: Fe { limbs: [0x5d5ef58c13365f4c, 0x0fd5a39941805e0c, 0xb24b146eae378430, 0x17db8bbf96a7d526] },
        },
        Point {
            x: Fe { limbs: [0xb284a67b02e08f04, 0x35db0fd2425997ae, 0x26247af91496188c, 0x4247b899ae5e4cab] },
            y: Fe { limbs: [0x7c099cd50eb5523a, 0x344860a4529b9a87, 0xbaea56304ca80666, 0xc74587b94b47e788] },
            z: Fe { limbs: [0x1bca8208d049a787, 0xe4d38dd4fd0c0e9a, 0xa41edf7f5ab9e7c8, 0xd44811c53c57d639] },
        },
    ],
    [
        Point {
            x: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
            y: Fe { limbs: [0x0000000000000001, 0xffffffff00000000, 0xffffffffffffffff, 0x00000000fffffffe] },
            z: Fe { limbs: [0x0000000000000000, 0x0000000000000000, 0x0000000000000000, 0x0000000000000000] },
        },
        Point {
            x: Fe { limbs: [0x5aaeff8bf3fd4e45, 0xb3a7e59fa7c1a428, 0x5598beceefefa69e, 0xf9388667b23d08c6] },
            y: Fe { limbs: [0xb50ce10a8790d27a, 0xbc4a88ab4b084d9e, 0x9debc5da123da79b, 0x0ce9eb3284ed7cce] },
            z: Fe { limbs: [0xaa462b0322a2b4c3, 0x0bb0bca0773e2dde, 0xc86d1dd113007b95, 0xd2e3ebbcc14b1cb2] },
        },
        Point {
            x: Fe { limbs: [0x3b5d8e149ff5e56f, 0xe122fed985295eb7, 0xfd6b9af559bce1db, 0xcfedd17a473f2eac] },
            y: Fe { limbs: [0xbc0c3fc762eef4a8, 0x8b6fb472cc2e874c, 0x6084d58090f5229c, 0x6aea7e59c197eb05] },
            z: Fe { limbs: [0xc2406b88ae0cfd29, 0x67ded6612425b2db, 0xb9318f317be0b5d8, 0x716fab78baff218f] },
        },
        Point {
            x: Fe { limbs: [0xae5a448eb7c75690, 0x2061bc8feb3c9fed, 0x1ffdd2267fcf7771, 0x60e954cb016f7d06] },
            y: Fe { limbs: [0xf3f26ec42fcfa606, 0xb4d5a399299e8287, 0x73b69b61904626d6, 0xaf4b01d46accc1b8] },
            z: Fe { limbs: [0x67c30076cf048603, 0xe8c1b89d1aa5064e, 0x86f53814a22be1e2, 0x6c768d6a47f2bda9] },
        },
        Point {
            x: Fe { limbs: [0xdf5407a61f7b3911, 0x77e4e18b85e91088, 0xfefce2f0d1a6661a, 0x73b757accdab3245] },
            y: Fe { limbs: [0xc42df2b5ee3c5465, 0x2c07fcff969cf3ba, 0x1a6b2354fd1e32a5, 0x714dae1e53d63a95] },
            z: Fe { limbs: [0x7150fd1ebdcd0fd9, 0x730e3661477e9222, 0xa8c24ad4e8fdd5a4, 0x8108d215cf6c2f2c] },
        },
        Point {
            x: Fe { limbs: [0x1a5cc41b21b7af21, 0xf8a1081fa43dc120, 0xe7f0d4c3742d7bbb, 0xe1afc50a61096f39] },
            y: Fe { limbs: [0xf6a4067d5191ebf8, 0xdd1af261cd59dbe1, 0x2e12699d1f92e0b8, 0x7a9db5ad04efbea5] },
            z: Fe { limbs: [0x48f920182507cdec, 0x2bcd4e9f917b082d, 0x694d73a4edcdc5cd, 0xd984a296de8131ac] },
        },
        Point {
            x: Fe { limbs: [0xf3c21e258e3f3b5b, 0xb50e669decf6a144, 0x7f4ba0e73f52df33, 0x6aa4c29a90b783db] },
            y: Fe { limbs: [0xacc927c1c7f27341, 0x7e348911f43108bb, 0x86539dfb151047ba, 0x5cff0032ce5fbd58] },
            z: Fe { limbs: [0x43150ea8b54ef740, 0x493c0ffb23e4c649, 0x1d38ff35751a439b, 0xf01e0367cc9ef6bc] },
        },
        Point {
            x: Fe { limbs: [0xa1b8513c3eb67b6c, 0x9fd6c8d93091857d, 0xe857a4da17900b8a, 0x6276d7a59790c9e8] },
            y: Fe { limbs: [0xebf7c933ffeade21, 0x6b43d9b45b75480a, 0xee2a6f790d44adfb, 0xfd7c376f180500b4] },
            z: Fe { limbs: [0x9e630769b4e91b51, 0xbbad881319d1d0eb, 0xc152e8afec74d2af, 0x7072cebd108cce1c] },
        },
        Point {
            x: Fe { limbs: [0xa5fde92ea0194160, 0xb5f9fbe67414eeca, 0x12cef749cbab4e46, 0xf12727ef718aa44a] },
            y: Fe { limbs: [0xe73cb7874806dfb7, 0xc6c40f4efcaf0b72, 0x8a969c91aa4971ce, 0xe109d41b9b2068ba] },
            z: Fe { limbs: [0xb2bfcc1f43b9ebd1, 0x864dbb0ed20d9a46, 0x9e74521ba2fda4dd, 0x48e2abaa1de44c05] },
        },
        Point {
            x: Fe { limbs: [0x7656745a87026f38, 0x14d15f9b98700907, 0xe96ebe93610bd7fb, 0x4bb7e2cefe55efa3] },
            y: Fe { limbs: [0xed638c06e58fc979, 0x15472c7563f73753, 0x72276cfaad437a9e, 0x5d1083ecc032d15d] },
            z: Fe { limbs: [0x1a6e4c1a7ccf6911, 0x730706043e1d0b84, 0xb0fb43d92836846b, 0x662de1e2ea934f4c] },
        },
        Point {
            x: Fe { limbs: [0xec86faa9f0c407f7, 0x4d394b8c16fd2e95, 0xdfc3645dfd514a3a, 0x8da18406a7ec8194] },
            y: Fe { limbs: [0xde3cceec96739450, 0x4ac3f3acca9dbf4f, 0x9b2207f873c20bf9, 0x7aadcd6e4d0a568a] },
            z: Fe { limbs: [0x8812afacd7218678, 0x24ccb81a40558643, 0x5cd84db3cbd298eb, 0x6cf8de9285d90313] },
        },
        Point {
            x: Fe { limbs: [0x8ace51ca91f81210, 0x07f8cc3f08e65ea9, 0x292aee81f742270b, 0xc1d78d812f8153be] },
            y: Fe { limbs: [0x4ae6a67751626c81, 0x4d1e5c51b485f34b, 0xa085da5c196c26a2, 0x217dbae3a139e8cc] },
            z: Fe { limbs: [0x1a8c732236b6aa0a, 0xd80153e5b387faa4, 0xeab9ef987e1f749c, 0xfcdfaa356b5a1f0c] },
        },
        Point {
            x: Fe { limbs: [0xf55e569d69366f20, 0xfec82bfb93a463fe, 0x5b2414f877350ae1, 0xd3380902a51ee710] },
            y: Fe { limbs: [0xda44687d16f96faa, 0xe44d158ca6d04c68, 0x59b71cb6f99d8700, 0x3498a1e9616b132f] },
            z: Fe { limbs: [0xf6abb916f25ca254, 0x67316e794739e8eb, 0x9794f88099fcee9f, 0x23a06e1cd8213c11] },
        },
        Point {
            x: Fe { limbs: [0x4f4717e2f9e7801d, 0xfbe777a1f1113a9b, 0xe9ad77a81a0713bf, 0x32b8cf509fd3bd0a] },
            y: Fe { limbs: [0xcf14a4fbe6b47ebc, 0x41104b0eba22a3d6, 0x4d96b106d2286d6f, 0x2b83063d3f3caba1] },
            z: Fe { limbs: [0x849c401532fef8b1, 0xc0c579721c906244, 0x97688f043830e6b6, 0x4f222f80954ff050] },
        },
        Point {
            x: Fe { limbs: [0x911359d29f76f70c, 0x99e280cbbd11c86a, 0xa4aeaf1ddcfe0f44, 0xf9372e370e2151d2] },
            y: Fe { limbs: [0x7236f5d14cb60ec4, 0xc95fe25bd79dce7d, 0xc77f3cadd24cea74, 0x073ebc1b219e65d2] },
            z: Fe { limbs: [0xaead317f8eb2a205, 0x7543b24ce7868f68, 0xa8363f4ad4aa6687, 0x2ac517fdcbdd7e7b] },
        },
        Point {
            x: Fe { limbs: [0x4a4495c556159e0c, 0xf7976f26ab7a773e, 0xa4fcf6c2fe83aa82, 0xb0373e841c676ff3] },
            y: Fe { limbs: [0x93d44b01b8f739f4, 0x6a63df7d1363d234, 0xdbcb19b812738835, 0xbc2103f6206c2e38] },
            z: Fe { limbs: [0x7913cd8bff3d02e3, 0x0446cd7990fbc762, 0x51f7be5698a1509e, 0x0d57ddbfc49d7386] },
        },
    ],
];

/// `k * G` for any `k < 2^256`, with these tables.
pub(crate) fn mul_generator(k: &Limbs) -> Point {
    mul_with_tables(&GENERATOR_TABLES, k)
}
// END p256point/src/tables.rt

#[cfg_attr(not(test), allow(dead_code))]
// BEGIN p256point/src/element.rt, without its clauses. The test `tests::text_is_that_of_point_rt` checks it.
impl Fe {
    /// The element for `x < 2^256`, which is reduced mod `p`. (Only the tests make elements like this.)
    pub(crate) const fn element(field: &Modulus, x: &Limbs) -> Fe {
        Fe { limbs: field.to_mont(x) }
    }
}
// END p256point/src/element.rt

impl Point {
    /// The point at infinity, `(0 : 1 : 0)`.
    #[cfg(test)]
    pub(crate) const IDENTITY: Point = IDENTITY;

    /// The base point `G` of FIPS 186-5 D.1.2.3.
    #[cfg(test)]
    pub(crate) const GENERATOR: Point = GENERATOR;

    /// `-self`.
    #[cfg(test)]
    fn neg(&self) -> Point {
        Point {
            x: self.x,
            y: FE_ZERO - self.y,
            z: self.z,
        }
    }

    /// The entry `table[index]`: [`lookup`].
    #[cfg(test)]
    pub(crate) fn lookup(table: &[Point; 16], index: u64) -> Point {
        lookup(table, index)
    }

    #[cfg(test)]
    /// `k * self` for any `k < 2^256`: [`mul_point`].
    pub(crate) fn mul(&self, k: &Limbs) -> Point {
        mul_point(self, k)
    }

    /// `k * G` for any `k < 2^256`: [`mul_generator`], with the constant tables.
    pub(crate) fn mul_generator(k: &Limbs) -> Point {
        mul_generator(k)
    }

    #[cfg(test)]
    /// True for the point at infinity (`Z = 0`).
    pub(crate) fn is_identity(&self) -> bool {
        self.z.is_zero()
    }

    /// `(x, y)` with `x = X/Z` and `y = Y/Z`. For the point at infinity this is
    /// `(0, 0)`, which is not a point of the curve: check `is_identity` first
    /// when that can happen.
    pub(crate) fn to_affine(&self) -> (Fe, Fe) {
        to_affine(self)
    }
}

#[cfg(test)]
/// `x mod n` for the x-coordinate of a point, `x < p`. Since `n < p < 2n`, one
/// subtraction is enough, and it is done with a mask.
fn x_to_scalar(x: &Limbs) -> Limbs {
    ORDER.reduce_once(x)
}

/// The private key of an ECDSA signer on P-256: a number `d` in `1..n`.
#[derive(Clone)]
pub struct SigningKey {
    d: Limbs,
}

impl std::fmt::Debug for SigningKey {
    /// Never prints the key.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("SigningKey(..)")
    }
}

impl SigningKey {
    /// The key `d` from 32 big-endian bytes, or [`Error::KeyOutOfRange`] if `d` is 0
    /// or at least `n`.
    pub fn from_bytes(bytes: &[u8; KEY_LEN]) -> Result<SigningKey, Error> {
        let (ok, d) = read_scalar(&ORDER, bytes);
        if !ok {
            return Err(Error::KeyOutOfRange);
        }
        Ok(SigningKey { d })
    }

    /// The public key `d * G`: `0x04 || x || y`.
    pub fn public_key(&self) -> [u8; PUBLIC_KEY_LEN] {
        self.verifying_key().to_bytes()
    }

    /// The public key `d * G`, ready to verify with. It is a point of the curve and not
    /// the point at infinity, since `d` is in `1..n`.
    pub fn verifying_key(&self) -> VerifyingKey {
        let (x, y) = Point::mul_generator(&self.d).to_affine();
        VerifyingKey { x, y }
    }

    /// Signs `message` (hashed with SHA-256), with the nonce of RFC 6979. The same
    /// key and message always give the same signature.
    pub fn sign(&self, message: &[u8]) -> Signature {
        self.sign_digest(&sha256(message))
    }

    /// Signs the hash `h1` as `sign` does: [`sign_digest`], which is proved, with the constant tables.
    fn sign_digest(&self, h1: &[u8; 32]) -> Signature {
        let (r, s) = sign_digest(&ORDER, &GENERATOR_TABLES, &self.d, h1);
        Signature { r, s }
    }
}

/// The loop of `sign_rfc6979` with the candidates `next()` for `k`, so that the tests can supply bad ones.
#[cfg(test)]
fn sign_with(d: &Limbs, z: &Limbs, mut next: impl FnMut() -> [u8; 32]) -> Signature {
    loop {
        let k = from_be_bytes(&next());
        let (ok, r, s) = sign_with_k(&ORDER, &GENERATOR_TABLES, d, z, &k);
        if ok {
            return Signature { r, s };
        }
    }
}

/// The candidates for `k` one by one, from the same steps as `sign_rfc6979`, so that the tests can compare them
/// with the vectors of RFC 6979.
#[cfg(test)]
struct NonceGen {
    k: [u8; 32],
    v: [u8; 32],
    /// False until the first candidate has been handed out.
    started: bool,
}

#[cfg(test)]
impl NonceGen {
    fn new(x: &[u8; 32], h1: &[u8; 32]) -> NonceGen {
        let (k, v) = nonce_seed(x, h1);
        NonceGen { k, v, started: false }
    }

    fn next(&mut self) -> [u8; 32] {
        if self.started {
            self.k = nonce_mac_refused(&self.k, &self.v);
            self.v = nonce_mac(&self.k, &self.v);
        }
        self.started = true;
        self.v = nonce_mac(&self.k, &self.v);
        self.v
    }
}

/// The public key of an ECDSA signer on P-256: a point of the curve, not the point at
/// infinity. Everything about it is public.
#[derive(Clone, Copy, Debug)]
pub struct VerifyingKey {
    x: Fe,
    y: Fe,
}

impl PartialEq for VerifyingKey {
    fn eq(&self, other: &VerifyingKey) -> bool {
        self.x.limbs == other.x.limbs && self.y.limbs == other.y.limbs
    }
}

impl Eq for VerifyingKey {}

impl VerifyingKey {
    /// Reads `04 || x || y`, or [`Error::InvalidPublicKey`]: see the module doc for what
    /// is refused.
    pub fn from_bytes(bytes: &[u8]) -> Result<VerifyingKey, Error> {
        let (ok, x, y) = read_public_key(&FIELD, bytes);
        if !ok {
            return Err(Error::InvalidPublicKey);
        }
        Ok(VerifyingKey { x, y })
    }

    /// The 65 bytes `04 || x || y`.
    pub fn to_bytes(&self) -> [u8; PUBLIC_KEY_LEN] {
        write_point(self.x, self.y)
    }

    /// Checks `signature` on `message` (hashed with SHA-256): `Ok(())`, or
    /// [`Error::VerificationFailed`]. It does not matter whether `s` is high or low.
    pub fn verify(&self, message: &[u8], signature: &Signature) -> Result<(), Error> {
        self.verify_digest(&sha256(message), signature)
    }

    /// FIPS 186-5 section 6.4.2 for the hash `h1` of the message: [`verify`], which is proved, with the tables of
    /// the generator.
    fn verify_digest(&self, h1: &[u8; 32], signature: &Signature) -> Result<(), Error> {
        if verify(&ORDER, &GENERATOR_TABLES, self.x, self.y, h1, &signature.r, &signature.s) {
            Ok(())
        } else {
            Err(Error::VerificationFailed)
        }
    }
}

/// An ECDSA signature: `r` and `s`, 32 bytes each, both in `1..n`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Signature {
    r: [u8; 32],
    s: [u8; 32],
}

impl Signature {
    /// `r` as 32 big-endian bytes.
    pub fn r(&self) -> [u8; 32] {
        self.r
    }

    /// `s` as 32 big-endian bytes.
    pub fn s(&self) -> [u8; 32] {
        self.s
    }

    /// The fixed form: `r || s`, 64 bytes.
    pub fn to_bytes(&self) -> [u8; SIGNATURE_LEN] {
        let mut out = [0u8; SIGNATURE_LEN];
        out[..32].copy_from_slice(&self.r);
        out[32..].copy_from_slice(&self.s);
        out
    }

    /// The DER form, `ECDSA-Sig-Value ::= SEQUENCE { r INTEGER, s INTEGER }`
    /// (RFC 9846 section 4.2.3, RFC 3279 section 2.2.3), 8 to 72 bytes.
    pub fn to_der(&self) -> Vec<u8> {
        write_der(&self.r, &self.s)
    }

    /// Reads the fixed form `r || s`. [`Error::ScalarOutOfRange`] if `r` or `s` is 0 or
    /// at least `n`.
    pub fn from_bytes(bytes: &[u8; SIGNATURE_LEN]) -> Result<Signature, Error> {
        let (mut r, mut s) = ([0u8; 32], [0u8; 32]);
        r.copy_from_slice(&bytes[..32]);
        s.copy_from_slice(&bytes[32..]);
        for scalar in [&r, &s] {
            if !read_scalar(&ORDER, scalar).0 {
                return Err(Error::ScalarOutOfRange);
            }
        }
        Ok(Signature { r, s })
    }

    /// Reads the DER form, and nothing but the one shortest encoding of it:
    /// [`Error::InvalidEncoding`] otherwise, [`Error::ScalarOutOfRange`] for an `r` or `s`
    /// that is 0 or at least `n`.
    pub fn from_der(der: &[u8]) -> Result<Signature, Error> {
        let (r, s) = parse_der(der)?;
        let mut both = [0u8; SIGNATURE_LEN];
        both[..32].copy_from_slice(&r);
        both[32..].copy_from_slice(&s);
        Signature::from_bytes(&both)
    }
}

/// The two numbers of `der`, or [`Error::InvalidEncoding`]: [`read_der`] as a `Result`. (`r` and `s` are not
/// range-checked here.) The long form of a length (a first byte of 0x80 or more) needs no check of its own: two
/// integers have at most 70 bytes.
fn parse_der(der: &[u8]) -> Result<([u8; 32], [u8; 32]), Error> {
    let (ok, r, s) = read_der(der);
    if ok {
        Ok((r, s))
    } else {
        Err(Error::InvalidEncoding)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::rfc8439_vectors::{arr, unhex};
    use crate::testbig::*;

    const P_HEX: &str = "ffffffff00000001000000000000000000000000ffffffffffffffffffffffff";
    const N_HEX: &str = "ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551";
    const B_HEX: &str = "5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b";
    const GX_HEX: &str = "6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296";
    const GY_HEX: &str = "4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5";

    /// RFC 6979 appendix A.2.5: the key pair.
    const A25_X: &str = "c9afa9d845ba75166b5c215767b1d6934e50c3db36e89b127b8a622b120f6721";
    const A25_UX: &str = "60fed4ba255a9d31c961eb74c6356d68c049b8923b61fa6ce669622e60f29fb6";
    const A25_UY: &str = "7903fe1008b8bc99a41ae9e95628bc64f2f1b20c2d7e9f5177a3c294d4462299";

    /// A fixed pseudo-random sequence (xorshift64*), so a failure can be repeated.
    struct Rng(u64);
    impl Rng {
        fn next(&mut self) -> u64 {
            self.0 ^= self.0 >> 12;
            self.0 ^= self.0 << 25;
            self.0 ^= self.0 >> 27;
            self.0.wrapping_mul(0x2545_f491_4f6c_dd1d)
        }
        fn bytes(&mut self, n: usize) -> Vec<u8> {
            (0..n).map(|_| self.next() as u8).collect()
        }
        /// A scalar in `1..n`, as limbs.
        fn scalar(&mut self) -> Limbs {
            loop {
                let k = [self.next(), self.next(), self.next(), self.next()];
                // (compared with big numbers, so that a fault in `lt` cannot loop here)
                let value = from_be(&to_be_bytes(&k));
                if !value.is_empty() && cmp(&value, &n()) == std::cmp::Ordering::Less {
                    return k;
                }
            }
        }
        /// Any 256-bit number, often with runs of 0 and 255 bits, the cases where
        /// the windows are all 0 or all 15.
        fn any(&mut self) -> Limbs {
            let mut out = [0u64; 4];
            for limb in out.iter_mut() {
                *limb = match self.next() % 4 {
                    0 => 0,
                    1 => u64::MAX,
                    _ => self.next(),
                };
            }
            out
        }
    }

    fn limbs_big(x: &Big) -> Limbs {
        from_be_bytes(&to_be32(x))
    }
    fn p() -> Big {
        hex(P_HEX)
    }
    fn n() -> Big {
        hex(N_HEX)
    }
    fn fe_big(f: Fe) -> Big {
        from_be(&to_be_bytes(&f.to_limbs()))
    }
    /// The point as affine big numbers, by its own big-number inversion; `None` for infinity.
    fn affine_big(pt: &Point) -> Option<(Big, Big)> {
        let z = fe_big(pt.z);
        if z.is_empty() {
            return None;
        }
        let zi = pow_mod(&z, &sub_big(&p(), &vec![2]), &p());
        Some((mul_mod(&fe_big(pt.x), &zi, &p()), mul_mod(&fe_big(pt.y), &zi, &p())))
    }
    fn sub_mod(a: &Big, b: &Big) -> Big {
        rem(&sub_big(&add_big(a, &p()), b), &p())
    }
    fn add_mod(a: &Big, b: &Big) -> Big {
        rem(&add_big(a, b), &p())
    }
    fn inv_mod(a: &Big) -> Big {
        pow_mod(a, &sub_big(&p(), &vec![2]), &p())
    }
    /// The chord and tangent rule in affine coordinates with big numbers, the
    /// textbook one: nothing in common with the complete formulas.
    fn ref_add(a: &Option<(Big, Big)>, b: &Option<(Big, Big)>) -> Option<(Big, Big)> {
        let (Some((x1, y1)), Some((x2, y2))) = (a, b) else {
            return if a.is_some() { a.clone() } else { b.clone() };
        };
        let lambda = if x1 == x2 {
            if add_mod(y1, y2).is_empty() {
                return None;
            }
            // (3 x^2 - 3) / 2y, as a = -3
            let top = mul_mod(&vec![3], &sub_mod(&mul_mod(x1, x1, &p()), &vec![1]), &p());
            mul_mod(&top, &inv_mod(&mul_mod(&vec![2], y1, &p())), &p())
        } else {
            mul_mod(&sub_mod(y2, y1), &inv_mod(&sub_mod(x2, x1)), &p())
        };
        let x3 = sub_mod(&sub_mod(&mul_mod(&lambda, &lambda, &p()), x1), x2);
        let y3 = sub_mod(&mul_mod(&lambda, &sub_mod(x1, &x3), &p()), y1);
        Some((x3, y3))
    }
    fn on_curve_big(x: &Big, y: &Big) -> bool {
        let rhs = add_mod(
            &sub_mod(&mul_mod(x, &mul_mod(x, x, &p()), &p()), &mul_mod(&vec![3], x, &p())),
            &hex(B_HEX),
        );
        mul_mod(y, y, &p()) == rhs
    }
    /// The same point, whatever the representation: `X1 Z2 = X2 Z1` and `Y1 Z2 = Y2 Z1`.
    fn same_point(a: &Point, b: &Point) -> bool {
        assert!(
            !(a.x.is_zero() && a.y.is_zero() && a.z.is_zero()),
            "(0:0:0) is not a point"
        );
        assert!(
            !(b.x.is_zero() && b.y.is_zero() && b.z.is_zero()),
            "(0:0:0) is not a point"
        );
        (a.x * b.z).limbs == (b.x * a.z).limbs && (a.y * b.z).limbs == (b.y * a.z).limbs
    }
    /// `k * pt` by the plain left-to-right double and add, over all 256 bits.
    fn mul_simple(pt: &Point, k: &Limbs) -> Point {
        let mut acc = Point::IDENTITY;
        for i in (0..256).rev() {
            acc = acc.double();
            if (k[i / 64] >> (i % 64)) & 1 == 1 {
                acc = acc.add(pt);
            }
        }
        acc
    }
    /// The same point with other coordinates: `(l X : l Y : l Z)`.
    fn rescaled(pt: &Point, l: Fe) -> Point {
        Point {
            x: pt.x * l,
            y: pt.y * l,
            z: pt.z * l,
        }
    }
    fn ops<R>(f: impl FnOnce() -> R) -> ([u64; 3], R) {
        OPS.with(|o| o.set([0; 3]));
        let r = f();
        (OPS.with(|o| o.get()), r)
    }

    // ---- the public verifier, as the tests call it ----

    /// True if the key, the DER signature and the message are all accepted.
    fn verify(public_key: &[u8], msg: &[u8], der: &[u8]) -> bool {
        match (VerifyingKey::from_bytes(public_key), Signature::from_der(der)) {
            (Ok(key), Ok(sig)) => key.verify(msg, &sig).is_ok(),
            _ => false,
        }
    }

    /// The same for `r` and `s` as 32 bytes each (no encoding to read).
    fn verify_rs(public_key: &[u8], msg: &[u8], r: &[u8; 32], s: &[u8; 32]) -> bool {
        let mut both = [0u8; 64];
        both[..32].copy_from_slice(r);
        both[32..].copy_from_slice(s);
        match (VerifyingKey::from_bytes(public_key), Signature::from_bytes(&both)) {
            (Ok(key), Ok(sig)) => key.verify(msg, &sig).is_ok(),
            _ => false,
        }
    }

    fn key(hex: &str) -> SigningKey {
        SigningKey::from_bytes(&arr(hex)).unwrap()
    }

    #[test]
    fn the_written_constants_are_the_numbers_of_the_standard() {
        let g = Point::GENERATOR;
        assert_eq!(g.x.limbs, FIELD.to_mont(&[0xf4a1_3945_d898_c296, 0x7703_7d81_2deb_33a0, 0xf8bc_e6e5_63a4_40f2, 0x6b17_d1f2_e12c_4247]));
        assert_eq!(g.y.limbs, FIELD.to_mont(&[0xcbb6_4068_37bf_51f5, 0x2bce_3357_6b31_5ece, 0x8ee7_eb4a_7c0f_9e16, 0x4fe3_42e2_fe1a_7f9b]));
        assert_eq!(g.z.limbs, FIELD.one);
        assert_eq!(FE_ONE.limbs, FIELD.one);
        assert_eq!(P_MINUS_2, [FIELD.m[0] - 2, FIELD.m[1], FIELD.m[2], FIELD.m[3]]);
        assert_eq!(IDENTITY.x.limbs, FE_ZERO.limbs);
        assert!(IDENTITY.is_identity());
    }

    #[test]
    fn the_constant_tables_are_those_that_generator_tables_makes() {
        let made = generator_tables();
        for (i, (row, held)) in made.iter().zip(&GENERATOR_TABLES).enumerate() {
            for (j, (a, b)) in row.iter().zip(held).enumerate() {
                let same = a.x.limbs == b.x.limbs && a.y.limbs == b.y.limbs && a.z.limbs == b.z.limbs;
                assert!(same, "entry {j} of row {i}");
            }
        }
    }

    #[test]
    fn text_is_that_of_point_rt() {
        crate::proved::same_text(
            include_str!("p256.rs"),
            include_str!("../p256point/src/point.rt"),
            "p256point/src/point.rt",
        );
        for (rt, name) in [
            (include_str!("../p256point/src/affine.rt"), "p256point/src/affine.rt"),
            (include_str!("../p256point/src/scalar.rt"), "p256point/src/scalar.rt"),
            (include_str!("../p256point/src/ecdsa.rt"), "p256point/src/ecdsa.rt"),
            (include_str!("../p256point/src/key.rt"), "p256point/src/key.rt"),
            (include_str!("../p256point/src/ecdh.rt"), "p256point/src/ecdh.rt"),
            (include_str!("../p256point/src/sign.rt"), "p256point/src/sign.rt"),
            (include_str!("../p256point/src/tables.rt"), "p256point/src/tables.rt"),
            (include_str!("../p256point/src/element.rt"), "p256point/src/element.rt"),
            (include_str!("../p256point/src/nonce.rt"), "p256point/src/nonce.rt"),
            (include_str!("../p256point/src/der.rt"), "p256point/src/der.rt"),
        ] {
            crate::proved::same_text(include_str!("p256.rs"), rt, name);
        }
    }

    #[test]
    fn the_constants_are_the_curve_of_fips_186_5() {
        let one = vec![1u32];
        let formula = sub_big(
            &add_big(
                &add_big(&sub_big(&shl(&one, 256), &shl(&one, 224)), &shl(&one, 192)),
                &shl(&one, 96),
            ),
            &one,
        );
        assert_eq!(p(), formula, "p = 2^256 - 2^224 + 2^192 + 2^96 - 1");
        assert_eq!(FIELD.m, limbs_big(&p()));
        assert_eq!(ORDER.m, limbs_big(&n()));
        // x_to_scalar needs n < p < 2n.
        assert_eq!(cmp(&n(), &p()), std::cmp::Ordering::Less);
        assert_eq!(cmp(&p(), &shl(&n(), 1)), std::cmp::Ordering::Less);
        assert_eq!(fe_big(B), hex(B_HEX));
        assert_eq!(fe_big(Point::GENERATOR.x), hex(GX_HEX));
        assert_eq!(fe_big(Point::GENERATOR.y), hex(GY_HEX));
        assert_eq!(fe_big(Fe::ONE), one);
        assert!(on_curve_big(&hex(GX_HEX), &hex(GY_HEX)));
        assert!(!on_curve_big(&hex(GX_HEX), &add_big(&hex(GY_HEX), &one)));
        // The multiples 2G, 3G and 20G, made with Python's integers, and the order.
        let g = Point::GENERATOR;
        for (k, x, y) in [
            (
                2u64,
                "7cf27b188d034f7e8a52380304b51ac3c08969e277f21b35a60b48fc47669978",
                "07775510db8ed040293d9ac69f7430dbba7dade63ce982299e04b79d227873d1",
            ),
            (
                3,
                "5ecbe4d1a6330a44c8f7ef951d4bf165e6c6b721efada985fb41661bc6e7fd6c",
                "8734640c4998ff7e374b06ce1a64a2ecd82ab036384fb83d9a79b127a27d5032",
            ),
            (
                20,
                "83a01a9378395bab9bcd6a0ad03cc56d56e6b19250465a94a234dc4c6b28da9a",
                "76e49b6de2f73234ae6a5eb9d612b75c9f2202bb6923f54ff8240aaa86f640b8",
            ),
        ] {
            assert_eq!(affine_big(&g.mul(&[k, 0, 0, 0])), Some((hex(x), hex(y))), "{k} G");
        }
        assert!(g.mul(&ORDER.m).is_identity(), "n G is the point at infinity");
        let n_minus_1 = limbs_big(&sub_big(&n(), &one));
        assert!(same_point(&g.mul(&n_minus_1), &g.neg()), "(n-1) G = -G");
        let n_plus_1 = limbs_big(&add_big(&n(), &one));
        assert!(same_point(&g.mul(&n_plus_1), &g), "(n+1) G = G");
    }

    #[test]
    fn the_group_law_through_the_complete_formulas() {
        let mut rng = Rng(0x6006_1e);
        let g = Point::GENERATOR;
        // A mix of points: infinity, G, multiples, and the same points with other coordinates.
        let mut points = vec![Point::IDENTITY, g, g.double(), g.neg()];
        for _ in 0..4 {
            points.push(g.mul(&rng.scalar()));
        }
        points.push(g.mul(&limbs_big(&sub_big(&n(), &vec![1]))));
        for i in 0..4 {
            let l = Fe::new(rng.scalar());
            points.push(rescaled(&points[i + 1], l));
        }
        let reference: Vec<_> = points.iter().map(affine_big).collect();
        for (i, a) in points.iter().enumerate() {
            // doubling is adding to itself, in both formulas
            let want = ref_add(&reference[i], &reference[i]);
            assert_eq!(affine_big(&a.double()), want, "double, point {i}");
            assert_eq!(affine_big(&a.add(a)), want, "add to itself, point {i}");
            for (j, b) in points.iter().enumerate() {
                let want = ref_add(&reference[i], &reference[j]);
                assert_eq!(affine_big(&a.add(b)), want, "points {i} + {j}");
                assert!(same_point(&a.add(b), &b.add(a)), "commutative, {i} {j}");
            }
            // A point and its negative add to infinity, and infinity changes nothing.
            assert!(a.add(&a.neg()).is_identity(), "P + (-P), point {i}");
            assert!(same_point(&a.add(&Point::IDENTITY), a), "P + infinity, point {i}");
            assert!(same_point(&Point::IDENTITY.add(a), a), "infinity + P, point {i}");
            assert!(same_point(&a.neg().neg(), a));
        }
        assert!(Point::IDENTITY.double().is_identity());
        assert!(Point::IDENTITY.add(&Point::IDENTITY).is_identity());
        // associativity on the points, and (-G) + (-G) is -(2G)
        for _ in 0..30 {
            let (a, b, c) = (
                points[(rng.next() % 12) as usize],
                points[(rng.next() % 12) as usize],
                points[(rng.next() % 12) as usize],
            );
            assert!(same_point(&a.add(&b).add(&c), &a.add(&b.add(&c))), "associative");
        }
        assert!(same_point(&g.neg().add(&g.neg()), &g.double().neg()));
        // The points of the list are on the curve (so the check below can mean something).
        for i in 0..points.len() {
            if let Some((x, y)) = &reference[i] {
                assert!(on_curve_big(x, y), "point {i} is on the curve");
            }
        }
    }

    #[test]
    fn scalar_multiplication_by_windows_agrees_with_double_and_add() {
        let mut rng = Rng(0x5ca1_a2);
        let g = Point::GENERATOR;
        let q = rescaled(&g.mul(&rng.scalar()), Fe::new(rng.scalar()));
        let mut scalars: Vec<Limbs> = vec![
            [0; 4],
            [1, 0, 0, 0],
            [2, 0, 0, 0],
            [3, 0, 0, 0],
            [15, 0, 0, 0],
            [16, 0, 0, 0],
            [17, 0, 0, 0],
            [255, 0, 0, 0],
            [256, 0, 0, 0],
            [0, 0, 0, 1 << 63],
            [u64::MAX; 4],
            [0x1111_1111_1111_1111; 4],
            [0xffff_0000_ffff_0000; 4],
            ORDER.m,
            limbs_big(&sub_big(&n(), &vec![1])),
            limbs_big(&add_big(&n(), &vec![1])),
        ];
        for _ in 0..10 {
            scalars.push(rng.any());
        }
        for (i, k) in scalars.iter().enumerate() {
            assert!(same_point(&g.mul(k), &mul_simple(&g, k)), "G, scalar {i}: {k:?}");
            assert!(same_point(&Point::mul_generator(k), &mul_simple(&g, k)), "tables, scalar {i}: {k:?}");
            if i % 3 == 0 {
                assert!(same_point(&q.mul(k), &mul_simple(&q, k)), "Q, scalar {i}: {k:?}");
            }
        }
        // A scalar from n up is the same as the scalar mod n.
        for k in [[u64::MAX; 4], limbs_big(&add_big(&n(), &vec![7])), rng.any()] {
            let reduced = limbs_big(&rem(&from_be(&to_be_bytes(&k)), &n()));
            assert!(same_point(&g.mul(&k), &g.mul(&reduced)), "k and k mod n: {k:?}");
        }
        assert!(g.mul(&[0; 4]).is_identity());
        // Every entry of every table: scalars with one window that is not zero.
        let mut base = g;
        for window in 0..64 {
            let mut want = Point::IDENTITY;
            for bits in 0..16u64 {
                let mut k = [0; 4];
                k[window / 16] = bits << (4 * (window % 16));
                assert!(same_point(&Point::mul_generator(&k), &want), "window {window}, bits {bits}");
                want = want.add(&base);
            }
            base = want;
        }
        // The lookup reads every entry and returns the one asked for, and nothing for an index out of range.
        let mut table = [Point::IDENTITY; 16];
        for i in 1..16 {
            table[i] = g.mul(&[i as u64 + 100, 0, 0, 0]);
        }
        for i in 0..16u64 {
            let got = Point::lookup(&table, i);
            let want = &table[i as usize];
            assert_eq!((got.x.limbs, got.y.limbs, got.z.limbs), (want.x.limbs, want.y.limbs, want.z.limbs), "entry {i}");
        }
        for i in [16u64, 17, 255, u64::MAX] {
            let got = Point::lookup(&table, i);
            assert_eq!(
                (got.x.limbs, got.y.limbs, got.z.limbs),
                (Point::IDENTITY.x.limbs, Point::IDENTITY.y.limbs, Point::IDENTITY.z.limbs),
                "index {i}"
            );
        }
    }

    #[test]
    fn the_sequence_of_field_operations_does_not_depend_on_the_secret() {
        let mut rng = Rng(0x71_3e);
        let g = Point::GENERATOR;
        // Multiplying: scalars of every shape cost exactly the same.
        let scalars: Vec<Limbs> = vec![
            [0; 4],
            [1, 0, 0, 0],
            [u64::MAX; 4],
            ORDER.m,
            [0x0f0f_0f0f_0f0f_0f0f; 4],
            [0, 0, 0, 1 << 63],
            rng.scalar(),
            rng.scalar(),
            rng.any(),
        ];
        let (first, _) = ops(|| g.mul(&scalars[0]));
        assert!(
            first[2] > 4000,
            "a multiplication does thousands of field multiplications: {first:?}"
        );
        for k in &scalars {
            assert_eq!(ops(|| g.mul(k)).0, first, "scalar {k:?}");
        }
        // The same for the tables of the generator, once they are made: 32 doublings and 64 additions.
        Point::mul_generator(&scalars[0]);
        let (generator, _) = ops(|| Point::mul_generator(&scalars[0]));
        assert_eq!(generator[2], 32 * 13 + 64 * 14);
        for k in &scalars {
            assert_eq!(ops(|| Point::mul_generator(k)).0, generator, "tables, scalar {k:?}");
        }
        // The complete formulas: the same operations for every pair, also the special ones.
        let (p1, p2) = (g.mul(&rng.scalar()), g.mul(&rng.scalar()));
        let (add_first, _) = ops(|| p1.add(&p2));
        assert_eq!(add_first[2], 14, "Algorithm 4: 12 multiplications and 2 by b");
        for (a, b) in [
            (p1, p1),
            (p1, p1.neg()),
            (Point::IDENTITY, p1),
            (p1, Point::IDENTITY),
            (Point::IDENTITY, Point::IDENTITY),
            (p2, p1),
        ] {
            assert_eq!(ops(|| a.add(&b)).0, add_first);
        }
        let (double_first, _) = ops(|| p1.double());
        assert_eq!(
            double_first[2], 13,
            "Algorithm 6: 8 multiplications, 3 squarings and 2 by b"
        );
        for a in [p2, Point::IDENTITY, g] {
            assert_eq!(ops(|| a.double()).0, double_first);
        }
        // Signing: any key and any message, the same field operations. (The scalar
        // arithmetic mod n has the same shape for all values by `mont` and is not counted.)
        let (sign_first, _) = ops(|| key(A25_X).sign(b"sample"));
        assert!(sign_first[2] > generator[2]);
        for (hex, msg) in [
            (A25_X, &b"another message"[..]),
            ("0000000000000000000000000000000000000000000000000000000000000001", b""),
            (N_HEX.replace("2551", "2550").as_str(), &[0u8; 1000][..]),
        ] {
            let k = key(hex);
            assert_eq!(ops(|| k.sign(msg)).0, sign_first, "key {hex}");
            assert_eq!(
                ops(|| k.public_key()).0,
                ops(|| key(A25_X).public_key()).0,
                "public key {hex}"
            );
        }
    }

    /// RFC 6979 appendix A.2.5 (P-256, SHA-256): the public key, the nonce `k`, `r` and `s`,
    /// for the messages "sample" and "test"; the signature in both forms.
    fn rfc6979_a25_public_key_nonces_and_signatures() {
        let signer = key(A25_X);
        let mut public = vec![4u8];
        public.extend(unhex(A25_UX));
        public.extend(unhex(A25_UY));
        assert_eq!(signer.public_key().to_vec(), public);
        for (msg, k, r, s) in [
            (
                "sample",
                "a6e3c57dd01abe90086538398355dd4c3b17aa873382b0f24d6129493d8aad60",
                "efd48b2aacb6a8fd1140dd9cd45e81d69d2c877b56aaf991c34d0ea84eaf3716",
                "f7cb1c942d657c41d436c7a1b6e29f65f3e900dbb9aff4064dc4ab2f843acda8",
            ),
            (
                "test",
                "d16b6ae827f17175e040871a1c7ec3500192c4c92677336ec2537acaee0008e0",
                "f1abb023518351cd71d881567b1ea663ed3efcf6c5132b354f28d3b0b7d38367",
                "019f4113742a2b14bd25926b49c649155f267e60d3814b4c0cc84250e46f0083",
            ),
        ] {
            let h1 = sha256(msg.as_bytes());
            assert_eq!(NonceGen::new(&arr(A25_X), &h1).next(), arr::<32>(k), "nonce for {msg}");
            let sig = signer.sign(msg.as_bytes());
            assert_eq!(sig.r(), arr::<32>(r), "r for {msg}");
            assert_eq!(sig.s(), arr::<32>(s), "s for {msg}");
            assert_eq!(
                sig,
                signer.sign(msg.as_bytes()),
                "the same message gives the same signature"
            );
            assert!(verify_rs(&public, msg.as_bytes(), &sig.r(), &sig.s()));
        }
    }

    /// The nonces after a rejection (RFC 6979 3.2 h.3), made by Python's `hmac` in a
    /// second implementation of the RFC; a hash above `n` is reduced for the nonce;
    /// candidates of 0, `n` or more are skipped; an `s` of 0 makes a new candidate.
    fn the_nonce_retries_and_skips_candidates_out_of_range() {
        let x: [u8; 32] = arr(A25_X);
        let mut sample = NonceGen::new(&x, &sha256(b"sample"));
        for want in [
            "a6e3c57dd01abe90086538398355dd4c3b17aa873382b0f24d6129493d8aad60",
            "8e83dc490bc5fc4d5992bd63cd87f254adffcb930f8a8011702a88870f638fdb",
            "7b8dc9ad8ce159abca1b9915fc1470e91d5ad2443b3032557e78f47e180ab702",
        ] {
            assert_eq!(sample.next(), arr::<32>(want));
        }
        // A hash from n up (here all ones) is reduced mod n for the nonce: bits2octets.
        let reduced: [u8; 32] = arr("00000000ffffffff00000000000000004319055258e8617b0c46353d039cdaae");
        let mut high = NonceGen::new(&x, &reduced);
        for want in [
            "a2d7ccca091233c3888120593a491e2281e641361334223e6e5c3c7a217b7c8d",
            "7b027d74b3153abb0b141f47bf9df4251b3db8e4097312e9e9790eb21ff4a62f",
            "eb3790446bcfe7106144ca9bb1a1edae8ea0daf07b6a41f898920168cea35e54",
        ] {
            assert_eq!(high.next(), arr::<32>(want));
        }
    }

    /// The signature of a hash from `n` up (all ones), by Python's own RFC 6979 and
    /// OpenSSL's deterministic ECDSA, which agree. Only the digest hook reaches this
    /// case: a message that hashes to `n` or more takes about `2^32` tries.
    fn a_digest_from_n_up_gives_the_signature_of_the_reference() {
        let sig = key(A25_X).sign_digest(&[0xff; 32]);
        assert_eq!(
            sig.r(),
            arr::<32>("1f2adbc54b88764c279f689fc9505959fc9e73e80dc20889a4e0be91865de75b")
        );
        assert_eq!(
            sig.s(),
            arr::<32>("9d109b65e2fbfc0ae42ba0b2e5f03670cd458cff4882df6783f3d93d607d1755")
        );
    }

    fn a_candidate_that_is_out_of_range_or_gives_s_of_zero_is_skipped() {
        let (x, k1) = (
            arr::<32>(A25_X),
            "a6e3c57dd01abe90086538398355dd4c3b17aa873382b0f24d6129493d8aad60",
        );
        let d = from_be_bytes(&x);
        let z = ORDER.reduce_once(&from_be_bytes(&sha256(b"sample")));
        let mut n_bytes = [0u8; 32];
        n_bytes.copy_from_slice(&to_be_bytes(&ORDER.m));
        let mut n_plus_1 = n_bytes;
        n_plus_1[31] += 1;
        let script = |list: Vec<[u8; 32]>| {
            let mut it = list.into_iter();
            sign_with(&d, &z, move || it.next().expect("the candidates ran out"))
        };
        // The signature of RFC 6979 after 0, n, n + 1 and 2^256 - 1 were skipped.
        let want = script(vec![arr(k1)]);
        assert_eq!(
            want.r(),
            arr::<32>("efd48b2aacb6a8fd1140dd9cd45e81d69d2c877b56aaf991c34d0ea84eaf3716")
        );
        for bad in [[0u8; 32], n_bytes, n_plus_1, [0xff; 32]] {
            assert_eq!(script(vec![bad, arr(k1)]), want, "after {bad:?}");
        }
        assert_eq!(script(vec![[0; 32], n_bytes, n_plus_1, [0xff; 32], arr(k1)]), want);
        // n - 1 is in range: a candidate of n - 1 is used.
        let mut n_minus_1 = n_bytes;
        n_minus_1[31] -= 1;
        assert_ne!(script(vec![n_minus_1, arr(k1)]), want);
        // A hash that makes s = 0 for the first candidate: z = -r d mod n. The second one is used.
        let r = from_be_bytes(&want.r());
        let m = &ORDER;
        let z0 = m.from_mont(&m.neg(&m.mul(&m.to_mont(&r), &m.to_mont(&d))));
        let k2: [u8; 32] = arr("8e83dc490bc5fc4d5992bd63cd87f254adffcb930f8a8011702a88870f638fdb");
        let mut it = vec![arr::<32>(k1), k2].into_iter();
        let sig = sign_with(&d, &z0, move || it.next().expect("the candidates ran out"));
        let mut it = vec![k2].into_iter();
        let only_second = sign_with(&d, &z0, move || it.next().expect("the candidates ran out"));
        assert_eq!(sig, only_second, "s = 0 for the first candidate: the second is used");
        assert_ne!(sig.s(), [0u8; 32]);
    }

    /// RFC 6979 section 3.2 in all its parts: appendix A.2.5, the nonces after a
    /// rejection, a hash from `n` up, and the rules for a candidate. One test, because the
    /// first setup steps of the generator change every one of these.
    #[test]
    fn rfc6979_nonces_signatures_and_the_retry_rules() {
        rfc6979_a25_public_key_nonces_and_signatures();
        the_nonce_retries_and_skips_candidates_out_of_range();
        a_digest_from_n_up_gives_the_signature_of_the_reference();
        a_candidate_that_is_out_of_range_or_gives_s_of_zero_is_skipped();
    }

    #[test]
    fn a_private_key_of_0_or_n_and_up_is_refused() {
        let mut n_bytes = [0u8; 32];
        n_bytes.copy_from_slice(&to_be_bytes(&ORDER.m));
        let with = |f: &dyn Fn(&mut [u8; 32])| {
            let mut b = n_bytes;
            f(&mut b);
            b
        };
        for (what, bytes) in [
            ("0", [0u8; 32]),
            ("n", n_bytes),
            ("n + 1", with(&|b| b[31] += 1)),
            ("n + 2^200", with(&|b| b[6] += 1)),
            ("p - 1", to_be32(&sub_big(&p(), &vec![1]))),
            ("2^256 - 1", [0xff; 32]),
            ("2^255", {
                let mut b = [0u8; 32];
                b[0] = 0x80;
                b
            }),
        ] {
            let ok = what == "2^255";
            assert_eq!(SigningKey::from_bytes(&bytes).is_ok(), ok, "{what}");
            if !ok {
                assert_eq!(
                    SigningKey::from_bytes(&bytes).unwrap_err(),
                    Error::KeyOutOfRange,
                    "{what}"
                );
            }
        }
        // 1 and n - 1 are keys: their public keys are G and -G.
        let mut one = [0u8; 32];
        one[31] = 1;
        let g = SigningKey::from_bytes(&one).unwrap().public_key();
        assert_eq!(g.to_vec(), unhex(&format!("04{GX_HEX}{GY_HEX}")));
        let minus_one = with(&|b| b[31] -= 1);
        let neg_gy = to_be32(&sub_big(&p(), &hex(GY_HEX)));
        let mut want = unhex(&format!("04{GX_HEX}"));
        want.extend(neg_gy);
        assert_eq!(SigningKey::from_bytes(&minus_one).unwrap().public_key().to_vec(), want);
        // The key is never printed, and the error has words.
        assert_eq!(format!("{:?}", key(A25_X)), "SigningKey(..)");
        assert!(Error::KeyOutOfRange.to_string().contains("private key"));
    }

    /// DER of `SEQUENCE { INTEGER r, INTEGER s }` made another way than `write_der`:
    /// from the words of a big number, with the zero bytes dropped by a loop.
    fn encode_der(r: &[u8; 32], s: &[u8; 32]) -> Vec<u8> {
        fn integer(x: &[u8; 32]) -> Vec<u8> {
            let mut bytes: Vec<u8> = from_be(x).iter().rev().flat_map(|w| w.to_be_bytes()).collect();
            while bytes.first() == Some(&0) {
                bytes.remove(0);
            }
            if bytes.is_empty() {
                bytes.push(0);
            }
            if bytes[0] >= 0x80 {
                bytes.insert(0, 0);
            }
            let mut out = vec![0x02, bytes.len() as u8];
            out.extend(bytes);
            out
        }
        let inner = [integer(r), integer(s)].concat();
        [vec![0x30, inner.len() as u8], inner].concat()
    }

    fn right(tail: &[u8]) -> [u8; 32] {
        let mut out = [0u8; 32];
        out[32 - tail.len()..].copy_from_slice(tail);
        out
    }

    /// The DER form: the shortest integers, a zero byte in front when the top bit of the
    /// first byte is set, and the lengths, for the edge shapes and for random numbers
    /// with many leading zero bytes.
    #[test]
    fn der_is_minimal_with_leading_zero_bytes_and_high_bits() {
        let full_high = {
            let mut b = [0xabu8; 32];
            b[0] = 0x80;
            b
        };
        let full_low = {
            let mut b = [0xabu8; 32];
            b[0] = 0x7f;
            b
        };
        let zero_then_high = {
            let mut b = [0xffu8; 32];
            b[0] = 0;
            b
        };
        let one = right(&[1]);
        for (name, r, s, want) in [
            ("1 and 1", one, one, "3006020101020101".to_string()),
            (
                "0x80: a zero byte in front",
                right(&[0x80]),
                one,
                "300702020080020101".to_string(),
            ),
            ("0x7f: none", right(&[0x7f]), one, "300602017f020101".to_string()),
            (
                "0x0100: two bytes",
                right(&[1, 0]),
                one,
                "300702020100020101".to_string(),
            ),
            (
                "0xff: a zero byte in front",
                right(&[0xff]),
                one,
                "3007020200ff020101".to_string(),
            ),
            ("zero: one byte", [0; 32], one, "3006020100020101".to_string()),
            (
                "32 bytes, top bit set: 33",
                full_high,
                one,
                format!("3026022100{}020101", "80".to_string() + &"ab".repeat(31)),
            ),
            (
                "32 bytes, top bit clear: 32",
                full_low,
                one,
                format!("302502207f{}020101", "ab".repeat(31)),
            ),
            (
                "a leading zero byte, then a high bit: the zero stays",
                zero_then_high,
                one,
                format!("3025022000{}020101", "ff".repeat(31)),
            ),
            (
                "the longest: 72 bytes",
                full_high,
                full_high,
                format!("3046022100{0}022100{0}", "80".to_string() + &"ab".repeat(31)),
            ),
        ] {
            let der = write_der(&r, &s);
            assert_eq!(der, unhex(&want), "{name}");
            assert_eq!(parse_der(&der), Ok((r, s)), "{name}: read back");
        }
        assert_eq!(write_der(&full_high, &full_high).len(), 72);
        assert_eq!(write_der(&one, &one).len(), 8);
        // Random numbers: each integer has the length of the shortest two's complement form.
        let mut rng = Rng(0xde12);
        for case in 0..400 {
            let mut parts = [[0u8; 32]; 2];
            for part in parts.iter_mut() {
                let zeros = (rng.next() % 33) as usize;
                let mut b = [0u8; 32];
                for byte in b.iter_mut().skip(zeros) {
                    *byte = rng.next() as u8;
                }
                if zeros < 32 && rng.next() % 2 == 0 {
                    b[zeros] |= 0x80;
                }
                *part = b;
            }
            let [r, s] = parts;
            let der = write_der(&r, &s);
            let length = |x: &[u8; 32]| {
                let b = from_be(x);
                match b.last() {
                    None => 1,
                    Some(top) => (32 * b.len() - top.leading_zeros() as usize) / 8 + 1,
                }
            };
            assert_eq!(
                der.len(),
                2 + 2 + length(&r) + 2 + length(&s),
                "case {case}: {r:?} {s:?}"
            );
            assert_eq!(der[1] as usize, der.len() - 2);
            if r != [0; 32] && s != [0; 32] {
                assert_eq!(parse_der(&der), Ok((r, s)), "case {case}");
            }
            assert_eq!(der, encode_der(&r, &s), "case {case}: the second encoder");
        }
        // The signatures of RFC 6979 A.2.5, in both forms: "sample" has a high bit in both
        // numbers, "test" has one in r only and a 32-byte s that begins with 0x01.
        for (msg, r, s, der) in [
            (
                "sample",
                "efd48b2aacb6a8fd1140dd9cd45e81d69d2c877b56aaf991c34d0ea84eaf3716",
                "f7cb1c942d657c41d436c7a1b6e29f65f3e900dbb9aff4064dc4ab2f843acda8",
                concat!(
                    "3046022100efd48b2aacb6a8fd1140dd9cd45e81d69d2c877b56aaf991c34d0ea84eaf37",
                    "16022100f7cb1c942d657c41d436c7a1b6e29f65f3e900dbb9aff4064dc4ab2f843acda8"
                ),
            ),
            (
                "test",
                "f1abb023518351cd71d881567b1ea663ed3efcf6c5132b354f28d3b0b7d38367",
                "019f4113742a2b14bd25926b49c649155f267e60d3814b4c0cc84250e46f0083",
                concat!(
                    "3045022100f1abb023518351cd71d881567b1ea663ed3efcf6c5132b354f28d3b0b7d38",
                    "3670220019f4113742a2b14bd25926b49c649155f267e60d3814b4c0cc84250e46f0083"
                ),
            ),
        ] {
            // (made from the numbers, not signed here, so that the nonce is not involved)
            let sig = Signature { r: arr(r), s: arr(s) };
            assert_eq!(sig.to_der(), unhex(der), "DER for {msg}");
            assert_eq!(sig.to_der(), write_der(&sig.r(), &sig.s()));
            assert_eq!(sig.to_bytes().to_vec(), unhex(&format!("{r}{s}")), "r || s for {msg}");
        }
    }

    #[test]
    fn signatures_verify_and_changed_ones_do_not() {
        let mut rng = Rng(0xa11ce);
        let mut keys: Vec<[u8; 32]> = vec![
            right(&[1]),
            to_be32(&sub_big(&n(), &vec![1])),
            to_be32(&shl(&vec![1], 255)),
            arr(A25_X),
        ];
        for _ in 0..16 {
            keys.push(to_be_bytes(&rng.scalar()));
        }
        let other = key(A25_X).public_key();
        for (i, d) in keys.iter().enumerate() {
            let signer = SigningKey::from_bytes(d).unwrap();
            let public = signer.public_key();
            let len = (rng.next() % 150) as usize;
            let msg = rng.bytes(len);
            let sig = signer.sign(&msg);
            let ok = |msg: &[u8], r: &[u8; 32], s: &[u8; 32]| verify_rs(&public, msg, r, s);
            assert!(ok(&msg, &sig.r(), &sig.s()), "key {i}");
            for part in [sig.r(), sig.s()] {
                let value = from_be_bytes(&part);
                assert!(
                    is_zero_mask(&value) == 0 && lt(&value, &ORDER.m) == 1,
                    "key {i}: r and s are in 1..n"
                );
            }
            // The same message and key, the same signature; another message, another one.
            assert_eq!(signer.sign(&msg), sig);
            let mut longer = msg.clone();
            longer.push(rng.next() as u8);
            let other_sig = signer.sign(&longer);
            assert_ne!(other_sig.r(), sig.r(), "a new message has a new nonce");
            assert!(ok(&longer, &other_sig.r(), &other_sig.s()));
            // Changes: the message, r, s, the key.
            assert!(!ok(&longer, &sig.r(), &sig.s()), "key {i}: another message");
            if !msg.is_empty() {
                let mut flipped = msg.clone();
                flipped[(rng.next() as usize) % msg.len()] ^= 1 << (rng.next() % 8);
                assert!(
                    !ok(&flipped, &sig.r(), &sig.s()),
                    "key {i}: a flipped bit of the message"
                );
            }
            for bit in [0usize, 7, 100, 255] {
                let (mut r, mut s) = (sig.r(), sig.s());
                r[31 - bit / 8] ^= 1 << (bit % 8);
                assert!(!ok(&msg, &r, &sig.s()), "key {i}: r with bit {bit} flipped");
                s[31 - bit / 8] ^= 1 << (bit % 8);
                assert!(!ok(&msg, &sig.r(), &s), "key {i}: s with bit {bit} flipped");
            }
            if *d != arr::<32>(A25_X) {
                assert!(!verify_rs(&other, &msg, &sig.r(), &sig.s()), "key {i}: another key");
            }
            // ECDSA also accepts (r, n - s): the code does not make s low (module doc).
            let high = to_be_bytes(&ORDER.neg(&from_be_bytes(&sig.s())));
            assert!(ok(&msg, &sig.r(), &high), "key {i}: n - s");
            // Out of range: 0, n, and a value above n that is the same mod n.
            let zero = [0u8; 32];
            let n_bytes = to_be_bytes(&ORDER.m);
            for (r, s) in [
                (zero, sig.s()),
                (sig.r(), zero),
                (n_bytes, sig.s()),
                (sig.r(), n_bytes),
                ([0xff; 32], sig.s()),
            ] {
                assert!(!ok(&msg, &r, &s), "key {i}: r or s of 0 or n and up");
            }
        }
    }

    /// Public keys that are not a point of the curve in the form `04 || x || y`. Each case
    /// is meant to be refused by one check of `VerifyingKey::from_bytes` only.
    #[test]
    fn public_keys_that_are_not_points_of_the_curve_are_refused() {
        let signer = key(A25_X);
        let public = signer.public_key();
        let sig = signer.sign(b"sample");
        let der = encode_der(&sig.r(), &sig.s());
        assert!(verify(&public, b"sample", &der));
        // What is accepted: G, -G, and the key of every test signer, and it reads back.
        let g_bytes = unhex(&format!("04{GX_HEX}{GY_HEX}"));
        assert!(VerifyingKey::from_bytes(&g_bytes).is_ok());
        let minus_g = SigningKey::from_bytes(&to_be_bytes(&limbs_big(&sub_big(&n(), &vec![1]))))
            .unwrap()
            .public_key();
        assert_eq!(&minus_g[1..33], &g_bytes[1..33], "-G has the x of G");
        assert_ne!(&minus_g[33..], &g_bytes[33..]);
        for bytes in [&minus_g[..], &public[..]] {
            assert_eq!(
                VerifyingKey::from_bytes(bytes).unwrap().to_bytes().to_vec(),
                bytes.to_vec()
            );
        }
        assert_eq!(signer.verifying_key(), VerifyingKey::from_bytes(&public).unwrap());
        assert_ne!(signer.verifying_key(), VerifyingKey::from_bytes(&g_bytes).unwrap());
        // G and -G have the same x and not the same y: they are two keys.
        assert_ne!(
            VerifyingKey::from_bytes(&g_bytes).unwrap(),
            VerifyingKey::from_bytes(&minus_g).unwrap()
        );
        // A point with a small x, and the same point with x + p, which is below 2^256 and is the same
        // number mod p: only the check that a coordinate is below p can refuse that one.
        let small_x = (1u32..)
            .find_map(|x| {
                let rhs = add_mod(
                    &sub_mod(
                        &mul_mod(&mul_mod(&vec![x], &vec![x], &p()), &vec![x], &p()),
                        &mul_mod(&vec![3], &vec![x], &p()),
                    ),
                    &hex(B_HEX),
                );
                let y = pow_mod(&rhs, &divrem(&add_big(&p(), &vec![1]), &vec![4]).0, &p());
                (mul_mod(&y, &y, &p()) == rhs).then(|| (vec![x], y))
            })
            .unwrap();
        let on_curve = [&[4u8][..], &to_be32(&small_x.0), &to_be32(&small_x.1)].concat();
        assert!(VerifyingKey::from_bytes(&on_curve).is_ok(), "a point with a small x");
        let x_plus_p = [&[4u8][..], &to_be32(&add_big(&small_x.0, &p())), &to_be32(&small_x.1)].concat();
        assert_eq!(
            VerifyingKey::from_bytes(&x_plus_p),
            Err(Error::InvalidPublicKey),
            "x + p"
        );
        let mut bad_keys: Vec<(&str, Vec<u8>)> = vec![
            ("empty", vec![]),
            ("one byte", vec![0]),
            ("64 bytes", public[..64].to_vec()),
            ("66 bytes", {
                let mut v = public.to_vec();
                v.push(0);
                v
            }),
            ("compressed 02", {
                let mut v = public[..33].to_vec();
                v[0] = 2;
                v
            }),
            ("compressed 03", {
                let mut v = public[..33].to_vec();
                v[0] = 3;
                v
            }),
        ];
        for prefix in [0u8, 2, 3, 5, 6, 7] {
            let mut v = public.to_vec();
            v[0] = prefix;
            bad_keys.push(("prefix", v));
        }
        let mut y_plus = public.to_vec();
        y_plus[64] ^= 1;
        bad_keys.push(("y changed", y_plus));
        let mut x_plus = public.to_vec();
        x_plus[32] ^= 1;
        bad_keys.push(("x changed", x_plus));
        let swapped: Vec<u8> = [&[4u8][..], &public[33..], &public[1..33]].concat();
        bad_keys.push(("x and y swapped", swapped));
        bad_keys.push(("0, 0", {
            let mut v = vec![0u8; 65];
            v[0] = 4;
            v
        }));
        bad_keys.push(("x = p", unhex(&format!("04{P_HEX}{GY_HEX}"))));
        bad_keys.push(("x = 2^256 - 1", {
            let mut v = unhex(&format!("04{P_HEX}{GY_HEX}"));
            v[1..33].copy_from_slice(&[0xff; 32]);
            v
        }));
        bad_keys.push(("y = p", unhex(&format!("04{GX_HEX}{P_HEX}"))));
        bad_keys.push(("x + p", x_plus_p));
        for (what, bytes) in &bad_keys {
            assert_eq!(VerifyingKey::from_bytes(bytes), Err(Error::InvalidPublicKey), "{what}");
            assert!(!verify(bytes, b"sample", &der), "{what}");
        }
        assert!(Error::InvalidPublicKey.to_string().contains("public key"));
    }

    /// The DER of a signature that is refused, one fault at a time.
    #[test]
    fn signatures_that_are_not_strict_der_are_refused() {
        let signer = key(A25_X);
        let public = signer.public_key();
        let sig = signer.sign(b"sample");
        let der = encode_der(&sig.r(), &sig.s());
        assert_eq!(Signature::from_der(&der), Ok(sig));
        let (r, s) = (sig.r(), sig.s());
        let one = right(&[1]);
        let mut bad_der: Vec<(&str, Vec<u8>)> = vec![
            ("empty", vec![]),
            ("one byte", vec![0x30]),
            ("trailing byte", [&der[..], &[0u8]].concat()),
            ("truncated", der[..der.len() - 1].to_vec()),
            ("length one too long", {
                let mut v = der.clone();
                v[1] += 1;
                v
            }),
            ("length one too short", {
                let mut v = der.clone();
                v[1] -= 1;
                v
            }),
            ("wrong tag of the sequence", {
                let mut v = der.clone();
                v[0] = 0x31;
                v
            }),
            ("wrong tag of r", {
                let mut v = der.clone();
                v[2] = 0x03;
                v
            }),
            ("wrong tag of s", {
                let mut v = der.clone();
                let at = 4 + der[3] as usize;
                v[at] = 0x03;
                v
            }),
            (
                "long form of the length",
                [&[0x30, 0x81, der[1]][..], &der[2..]].concat(),
            ),
            // A length of 0x81 that is exactly right for the 131 bytes: two integers cannot fill it.
            ("a long form that is the exact length", {
                let mut v = vec![0x30, 0x81];
                v.extend_from_slice(&der[2..]);
                v.resize(131, 0);
                v
            }),
            (
                "bytes inside the sequence after s",
                vec![0x30, 0x08, 0x02, 0x01, 0x01, 0x02, 0x01, 0x01, 0x00, 0x00],
            ),
            (
                "r has a needless zero byte",
                der_signature_raw(&[0x00, 0x01], &s_body(&s)),
            ),
            (
                "s has a needless zero byte",
                der_signature_raw(&s_body(&r), &[0x00, 0x01]),
            ),
            ("r is negative", der_signature_raw(&[0x80], &s_body(&s))),
            ("s is negative", der_signature_raw(&s_body(&r), &[0xff, 0x01])),
            ("r is empty", der_signature_raw(&[], &s_body(&s))),
            ("s is empty", der_signature_raw(&s_body(&r), &[])),
            (
                "r has 33 digits",
                der_signature_raw(&[&[0x01u8][..], &[0x55; 32][..]].concat(), &s_body(&one)),
            ),
            (
                "r has 34 bytes",
                der_signature_raw(&[&[0x00u8, 0x80][..], &[0x55; 32][..]].concat(), &s_body(&one)),
            ),
            (
                "s has 33 digits",
                der_signature_raw(&s_body(&one), &[&[0x01u8][..], &[0x55; 32][..]].concat()),
            ),
            (
                "r longer than the sequence",
                vec![0x30, 0x06, 0x02, 0x28, 0x01, 0x02, 0x01, 0x01],
            ),
            ("only one integer", vec![0x30, 0x03, 0x02, 0x01, 0x01]),
            (
                "an integer inside an integer",
                vec![0x30, 0x08, 0x02, 0x06, 0x02, 0x01, 0x01, 0x02, 0x01, 0x01],
            ),
        ];
        bad_der.push(("r of 32 digits and a needless zero", {
            let mut b = vec![0x00u8; 1];
            b.extend_from_slice(&[0x01; 32]);
            der_signature_raw(&b, &s_body(&s))
        }));
        for (what, bytes) in &bad_der {
            assert_eq!(parse_der(bytes), Err(Error::InvalidEncoding), "{what}");
            assert_eq!(Signature::from_der(bytes), Err(Error::InvalidEncoding), "{what}");
            assert!(!verify(&public, b"sample", bytes), "{what}");
        }
        assert!(Error::InvalidEncoding.to_string().contains("DER"));
    }

    /// `r` or `s` of 0, `n`, `n + 1` and 2^256 - 1 are refused as numbers, in both forms.
    #[test]
    fn r_and_s_of_0_or_n_and_up_are_refused() {
        let signer = key(A25_X);
        let sig = signer.sign(b"sample");
        let n_bytes = to_be_bytes(&ORDER.m);
        let n_minus_1 = to_be32(&sub_big(&n(), &vec![1]));
        let n_plus_1 = to_be32(&add_big(&n(), &vec![1]));
        let ok = |r: [u8; 32], s: [u8; 32]| {
            let mut both = [0u8; 64];
            both[..32].copy_from_slice(&r);
            both[32..].copy_from_slice(&s);
            let der = encode_der(&r, &s);
            assert_eq!(
                Signature::from_bytes(&both),
                Signature::from_der(&der),
                "the two forms agree"
            );
            Signature::from_bytes(&both)
        };
        // The largest numbers and the smallest are numbers.
        assert!(ok(n_minus_1, n_minus_1).is_ok());
        assert!(ok(right(&[1]), right(&[1])).is_ok());
        assert_eq!(ok(n_minus_1, n_minus_1).unwrap().r(), n_minus_1);
        for (what, r, s) in [
            ("r = 0", [0; 32], sig.s()),
            ("s = 0", sig.r(), [0; 32]),
            ("r = n", n_bytes, sig.s()),
            ("s = n", sig.r(), n_bytes),
            ("r = n + 1", n_plus_1, sig.s()),
            ("s = n + 1", sig.r(), n_plus_1),
            ("r = 2^256 - 1", [0xff; 32], sig.s()),
            ("s = 2^256 - 1", sig.r(), [0xff; 32]),
            ("both 0", [0; 32], [0; 32]),
        ] {
            assert_eq!(ok(r, s), Err(Error::ScalarOutOfRange), "{what}");
        }
        assert!(Error::ScalarOutOfRange.to_string().contains("order"));
    }

    /// A signature that is well formed and wrong is `VerificationFailed`, whatever the hash:
    /// 0, all ones, `n`, `n + 1`; with keys 1 and `n - 1` (so that `u1 G + u2 Q` adds a point
    /// to itself, or to its inverse).
    #[test]
    fn digests_of_every_shape_sign_and_verify_with_the_edge_keys() {
        let n_big = n();
        let digests: Vec<(&str, [u8; 32])> = vec![
            ("0", [0; 32]),
            ("1", right(&[1])),
            ("n - 1", to_be32(&sub_big(&n_big, &vec![1]))),
            ("n", to_be_bytes(&ORDER.m)),
            ("n + 1", to_be32(&add_big(&n_big, &vec![1]))),
            ("2^256 - 1", [0xff; 32]),
        ];
        for d in [right(&[1]), to_be32(&sub_big(&n_big, &vec![1])), arr::<32>(A25_X)] {
            let signer = SigningKey::from_bytes(&d).unwrap();
            let public = signer.verifying_key();
            for (name, h) in &digests {
                let sig = signer.sign_digest(h);
                assert_eq!(public.verify_digest(h, &sig), Ok(()), "digest {name}");
                // A digest that is the same number mod n is the same signature, and verifies alike.
                let reduced = to_be_bytes(&ORDER.reduce_once(&from_be_bytes(h)));
                assert_eq!(public.verify_digest(&reduced, &sig), Ok(()), "digest {name}");
                for (other_name, other) in &digests {
                    if ORDER.reduce_once(&from_be_bytes(other)) != ORDER.reduce_once(&from_be_bytes(h)) {
                        assert_eq!(
                            public.verify_digest(other, &sig),
                            Err(Error::VerificationFailed),
                            "{name} signed, {other_name} checked"
                        );
                    }
                }
            }
        }
        assert!(Error::VerificationFailed.to_string().contains("does not match"));
    }

    /// With the key `-G` and a hash equal to `r` the two parts cancel: `u1 G + u2 (-G)` is the
    /// point at infinity, which is no signature of anything. (The arithmetic alone refuses it too,
    /// since the `x` of the point at infinity reads as 0 here and `r` is not 0; the explicit
    /// check is the standard's wording, and does not depend on that.)
    #[test]
    fn a_sum_that_is_the_point_at_infinity_is_refused() {
        let minus_g = SigningKey::from_bytes(&to_be32(&sub_big(&n(), &vec![1])))
            .unwrap()
            .verifying_key();
        for r in [1u8, 5, 200] {
            let sig =
                Signature::from_bytes(&[&right(&[r])[..], &right(&[7])[..]].concat().try_into().unwrap()).unwrap();
            assert_eq!(
                minus_g.verify_digest(&right(&[r]), &sig),
                Err(Error::VerificationFailed),
                "r = {r}"
            );
        }
        // The same signature with another hash is only wrong, and the check finishes.
        let sig = Signature::from_bytes(&[&right(&[5])[..], &right(&[7])[..]].concat().try_into().unwrap()).unwrap();
        assert_eq!(
            minus_g.verify_digest(&right(&[6]), &sig),
            Err(Error::VerificationFailed)
        );
    }

    /// The bytes of the shortest integer body of `x` (without tag and length).
    fn s_body(x: &[u8; 32]) -> Vec<u8> {
        let one = right(&[1]);
        let der = encode_der(x, &one);
        der[4..4 + der[3] as usize].to_vec()
    }

    /// `SEQUENCE { INTEGER r_body, INTEGER s_body }` with the bodies as given, not checked.
    fn der_signature_raw(r_body: &[u8], s_body: &[u8]) -> Vec<u8> {
        let mut inner = vec![0x02, r_body.len() as u8];
        inner.extend_from_slice(r_body);
        inner.extend([0x02, s_body.len() as u8]);
        inner.extend_from_slice(s_body);
        let mut out = vec![0x30, inner.len() as u8];
        out.extend(inner);
        out
    }

    /// `x mod n` for the x-coordinate of `k G`. For the real `G` an `x` from `n` up
    /// has a chance of `2^-128`, so no signature can show the reduction: it is tested alone.
    #[test]
    fn the_x_coordinate_is_reduced_mod_n_once() {
        let two_256_minus_1 = [u64::MAX; 4];
        for x in [
            [0; 4],
            [1, 0, 0, 0],
            limbs_big(&sub_big(&n(), &vec![1])),
            ORDER.m,
            limbs_big(&add_big(&n(), &vec![1])),
            limbs_big(&add_big(&n(), &vec![5])),
            limbs_big(&sub_big(&p(), &vec![1])),
            two_256_minus_1,
        ] {
            let want = limbs_big(&rem(&from_be(&to_be_bytes(&x)), &n()));
            assert_eq!(x_to_scalar(&x), want, "{x:?}");
        }
    }

    /// Cases made by another implementation. Needs a file of lines
    /// `secret message public_key openssl_signature random_signature` in hex (`-` for an empty
    /// message) named by `RATTLE_P256_CASES`: see `stack/crypto/outside.py`. Each public key
    /// and each signature has to be the same as OpenSSL's deterministic ECDSA (RFC 6979),
    /// and our verifier has to accept it and OpenSSL's signature with a random nonce, whose
    /// bytes we did not make. If `RATTLE_P256_SIGNED` names a file, our signatures are
    /// written there as `public_key message der` for `outside.py p256-verify`.
    #[test]
    #[ignore = "needs RATTLE_P256_CASES, see outside.py"]
    fn cases_from_another_implementation() {
        use std::io::Write;
        let text =
            std::fs::read_to_string(std::env::var("RATTLE_P256_CASES").expect("RATTLE_P256_CASES is not set")).unwrap();
        let mut out = std::env::var("RATTLE_P256_SIGNED")
            .ok()
            .map(|p| std::fs::File::create(p).unwrap());
        let (mut keys, mut same, mut theirs) = (0, 0, 0);
        for (n, line) in text.lines().enumerate() {
            let f: Vec<&str> = line.split(' ').collect();
            assert_eq!(f.len(), 5, "line {}", n + 1);
            let unhex_or_empty = |s: &str| if s == "-" { Vec::new() } else { unhex(s) };
            let signer = SigningKey::from_bytes(&arr(f[0])).unwrap();
            let msg = unhex_or_empty(f[1]);
            assert_eq!(signer.public_key().to_vec(), unhex(f[2]), "public key, line {}", n + 1);
            let der = signer.sign(&msg).to_der();
            assert_eq!(der, unhex(f[3]), "signature, line {}", n + 1);
            same += 1;
            assert!(verify(&signer.public_key(), &msg, &der), "line {}", n + 1);
            // Their signature with a random nonce: we read their DER and accept it; one bit of
            // the message changed, and it does not.
            assert!(
                verify(&unhex(f[2]), &msg, &unhex(f[4])),
                "their random signature, line {}",
                n + 1
            );
            let mut changed = msg.clone();
            changed.push(0);
            assert!(!verify(&unhex(f[2]), &changed, &unhex(f[4])), "line {}", n + 1);
            theirs += 1;
            keys += 1;
            if let Some(file) = out.as_mut() {
                writeln!(
                    file,
                    "{} {} {}",
                    f[2],
                    f[1],
                    der.iter().map(|b| format!("{b:02x}")).collect::<String>()
                )
                .unwrap();
            }
        }
        assert!(keys > 0, "RATTLE_P256_CASES has no case");
        println!(
            "outside cases: {keys} keys, {same} signatures equal to OpenSSL's, {theirs} of its random ones verified"
        );
    }

    /// The cut of Wycheproof's `ecdsa_secp256r1_sha256` files in `testdata/wycheproof/ecdsa_p256.txt`
    /// (see `wycheproof.py`): every `valid` case has to verify and every `invalid` one has to fail, in
    /// the DER form and in `r || s`. The cut keeps every case with a flag of the edges of
    /// `u1 * G + u2 * Q`: they reach the tables of the generator and the doubling inside an addition.
    #[test]
    fn wycheproof_p256_cut() {
        let text = include_str!("../testdata/wycheproof/ecdsa_p256.txt");
        let mut key: Option<(Vec<u8>, bool)> = None; // the key as SEC 1 writes it, and whether `r || s`
        let (mut valid, mut invalid, mut edge) = (0, 0, 0);
        for line in text.lines().filter(|l| !l.starts_with('#')) {
            let f: Vec<&str> = line.split(' ').collect();
            if f[0] == "group" {
                assert_eq!((f[1], f[2]), ("ecdsa256", "SHA-256"), "{line}");
                key = Some((unhex(f[3]), f[4] == "p1363"));
                continue;
            }
            let (public, p1363) = key.as_ref().expect("a case before its group");
            let (id, result, flags) = (f[1], f[2], f[3]);
            let hex_or_empty = |s: &str| if s == "-" { Vec::new() } else { unhex(s) };
            let (msg, sig) = (hex_or_empty(f[4]), hex_or_empty(f[5]));
            let accepted = if *p1363 {
                match <[u8; 64]>::try_from(&sig[..]) {
                    Ok(both) => match (VerifyingKey::from_bytes(public), Signature::from_bytes(&both)) {
                        (Ok(k), Ok(s)) => k.verify(&msg, &s).is_ok(),
                        _ => false,
                    },
                    Err(_) => false,
                }
            } else {
                verify(public, &msg, &sig)
            };
            match result {
                "valid" => assert!(accepted, "case {id} {flags} was refused"),
                "invalid" => assert!(!accepted, "case {id} {flags} was accepted"),
                other => panic!("case {id}: {other}"),
            }
            if flags.split(',').any(|x| {
                ["EdgeCaseShamirMultiplication", "PointDuplication", "ModularInverse", "SmallRandS"].contains(&x)
            }) {
                edge += 1;
            }
            if result == "valid" { valid += 1 } else { invalid += 1 }
        }
        assert!(valid >= 100 && invalid >= 50 && edge >= 20, "{valid} valid, {invalid} invalid, {edge} edge");
    }

    /// Wycheproof's `ecdsa_secp256r1_sha256_test.json` (DER) and
    /// `ecdsa_secp256r1_sha256_p1363_test.json` (`r || s`) as lines
    /// `public_key message signature valid|invalid der|p1363` (`-` for empty), named by
    /// `RATTLE_P256_WYCHEPROOF`: our verifier has to agree with every one.
    #[test]
    #[ignore = "needs RATTLE_P256_WYCHEPROOF, see outside.py"]
    fn wycheproof_verification_cases() {
        let text = std::fs::read_to_string(
            std::env::var("RATTLE_P256_WYCHEPROOF").expect("RATTLE_P256_WYCHEPROOF is not set"),
        )
        .unwrap();
        let (mut valid, mut invalid) = ([0, 0], [0, 0]);
        for (n, line) in text.lines().enumerate() {
            let f: Vec<&str> = line.split(' ').collect();
            assert_eq!(f.len(), 5, "line {}", n + 1);
            let unhex_or_empty = |s: &str| if s == "-" { Vec::new() } else { unhex(s) };
            let (public, msg, sig) = (unhex(f[0]), unhex_or_empty(f[1]), unhex_or_empty(f[2]));
            let form = usize::from(f[4] == "p1363");
            let accepted = match f[4] {
                "der" => verify(&public, &msg, &sig),
                "p1363" => match <[u8; 64]>::try_from(&sig[..]) {
                    Ok(both) => match (VerifyingKey::from_bytes(&public), Signature::from_bytes(&both)) {
                        (Ok(key), Ok(sig)) => key.verify(&msg, &sig).is_ok(),
                        _ => false,
                    },
                    Err(_) => false, // a length other than 64 is no signature
                },
                other => panic!("form {other}"),
            };
            assert_eq!(accepted, f[3] == "valid", "line {}: {line}", n + 1);
            if accepted {
                valid[form] += 1
            } else {
                invalid[form] += 1
            }
        }
        assert!(
            valid[0] + valid[1] > 0 && invalid[0] + invalid[1] > 0,
            "RATTLE_P256_WYCHEPROOF has no valid or no invalid case"
        );
        println!(
            "wycheproof: der {} valid {} invalid, p1363 {} valid {} invalid, all agree",
            valid[0], invalid[0], valid[1], invalid[1]
        );
    }
}
