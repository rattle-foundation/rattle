// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0
//! ML-KEM-768, the key-encapsulation mechanism of FIPS 203, for the hybrid key exchange of TLS 1.3.
//!
//! One side makes a key pair with [`key_pair`] from 64 fresh random bytes and sends the encapsulation key. The
//! other calls [`encapsulate`] with 32 fresh random bytes, gets a ciphertext and a shared secret, and sends the
//! ciphertext back. The first calls [`decapsulate`] on it and gets the same 32 bytes. The caller supplies the random
//! bytes (`random::array`); **each must be new and secret**, since a repeated or guessed value gives the secret
//! away.
//!
//! # What is here, and what is not
//!
//! * Only the parameter set ML-KEM-768 (table 2): `k = 3`, `eta1 = eta2 = 2`, `du = 10`, `dv = 4`.
//! * The decapsulation key is never read from bytes: it is made from its seed `d || z`, which section 3.3 allows.
//!   So the input checks of a decapsulation key (section 7.3) have nothing to check here. The lengths of the other
//!   inputs are fixed by their types.
//! * [`encapsulate`] makes the check of an encapsulation key of section 7.2 and returns `None` if it fails.
//! * [`decapsulate`] rejects implicitly (section 6.3): a ciphertext that was not made for the key gives 32 bytes
//!   that the sender can't know, and no error. The caller learns nothing from the result; the handshake fails
//!   later, when the two sides' keys differ.
//!
//! # Timing
//!
//! No branch and no memory index depends on a secret, and no secret value is divided or taken `%` of: the
//! reductions mod `q` and the compression of section 4.2.1 multiply by a constant and shift ([`div_q`]), which is
//! what the KyberSlash attacks on divisions call for. The ciphertext is compared with the re-encrypted one by
//! [`crate::ct::eq`], which reads all 1088 bytes, and the choice between the two secrets is made by a mask. The one
//! loop whose number of rounds depends on data, the rejection sampling of the matrix ([`sample_ntt`]), reads only
//! the public seed `rho` and the two indices.
//!
//! **Nothing checks this by machine.** The compiler may turn a mask into a branch or a multiplication into
//! something else, and that a multiplication takes the same time for every value is a property of the processor.
//! Secrets are not wiped from memory. Tested, not proved, and without outside review.

use crate::ct;
use crate::sha3::{sha3_256, sha3_512_parts, Shake128, Shake256};

/// Bytes of an encapsulation key: `384 k + 32`.
pub const ENCAPSULATION_KEY_LEN: usize = 1184;
/// Bytes of a ciphertext: `32 (du k + dv)`.
pub const CIPHERTEXT_LEN: usize = 1088;
/// Bytes of a shared secret.
pub const SHARED_LEN: usize = 32;
/// Bytes of the seed `d || z` of a key pair.
pub const SEED_LEN: usize = 64;

/// The modulus.
const Q: u32 = 3329;
/// The dimension of the module (table 2).
const K: usize = 3;
/// The width of the noise of the secret, of `e` and of `y` (table 2).
const ETA1: usize = 2;
/// The width of the noise `e1` and `e2` (table 2).
const ETA2: usize = 2;
/// The bits kept of a coefficient of `u` (table 2).
const DU: u32 = 10;
/// The bits kept of a coefficient of `v` (table 2).
const DV: u32 = 4;

/// Bytes of the encoding of one polynomial with 12 bits per coefficient.
const POLY_BYTES: usize = 384;
/// Bytes of the encoding of `t` or of `s`.
const VECTOR_BYTES: usize = K * POLY_BYTES;
/// Where `c2` starts in a ciphertext.
const C2_START: usize = 32 * DU as usize * K;

/// A polynomial of 256 coefficients, each in `0..q`, or its NTT representation.
type Poly = [u16; 256];

const ZERO: Poly = [0; 256];

/// `17^BitRev7(i) mod q` (appendix A). The test `the_tables_are_the_powers_of_17` computes them again.
const ZETAS: [u16; 128] = [
    1, 1729, 2580, 3289, 2642, 630, 1897, 848, 1062, 1919, 193, 797, 2786, 3260, 569, 1746,
    296, 2447, 1339, 1476, 3046, 56, 2240, 1333, 1426, 2094, 535, 2882, 2393, 2879, 1974, 821,
    289, 331, 3253, 1756, 1197, 2304, 2277, 2055, 650, 1977, 2513, 632, 2865, 33, 1320, 1915,
    2319, 1435, 807, 452, 1438, 2868, 1534, 2402, 2647, 2617, 1481, 648, 2474, 3110, 1227, 910,
    17, 2761, 583, 2649, 1637, 723, 2288, 1100, 1409, 2662, 3281, 233, 756, 2156, 3015, 3050,
    1703, 1651, 2789, 1789, 1847, 952, 1461, 2687, 939, 2308, 2437, 2388, 733, 2337, 268, 641,
    1584, 2298, 2037, 3220, 375, 2549, 2090, 1645, 1063, 319, 2773, 757, 2099, 561, 2466, 2594,
    2804, 1092, 403, 1026, 1143, 2150, 2775, 886, 1722, 1212, 1874, 1029, 2110, 2935, 885, 2154,
];

/// `17^(2 BitRev7(i) + 1) mod q` (appendix A), the constants of the multiplication of section 4.3.1.
const GAMMAS: [u16; 128] = [
    17, 3312, 2761, 568, 583, 2746, 2649, 680, 1637, 1692, 723, 2606, 2288, 1041, 1100, 2229,
    1409, 1920, 2662, 667, 3281, 48, 233, 3096, 756, 2573, 2156, 1173, 3015, 314, 3050, 279,
    1703, 1626, 1651, 1678, 2789, 540, 1789, 1540, 1847, 1482, 952, 2377, 1461, 1868, 2687, 642,
    939, 2390, 2308, 1021, 2437, 892, 2388, 941, 733, 2596, 2337, 992, 268, 3061, 641, 2688,
    1584, 1745, 2298, 1031, 2037, 1292, 3220, 109, 375, 2954, 2549, 780, 2090, 1239, 1645, 1684,
    1063, 2266, 319, 3010, 2773, 556, 757, 2572, 2099, 1230, 561, 2768, 2466, 863, 2594, 735,
    2804, 525, 1092, 2237, 403, 2926, 1026, 2303, 1143, 2186, 2150, 1179, 2775, 554, 886, 2443,
    1722, 1607, 1212, 2117, 1874, 1455, 1029, 2300, 2110, 1219, 2935, 394, 885, 2444, 2154, 1175,
];

/// `n / q`, rounded down, without a division, for every `n` below 41,000,000: `m = floor(2^36 / q) + 1` is
/// 20,642,679 and `m q - 2^36 = 1655`, so `floor(n m / 2^36)` is the quotient as long as `1655 n < 2^36`. Every
/// caller stays below 2^25. The test `the_division_by_multiplication_is_the_division` tries all of them.
fn div_q(n: u32) -> u32 {
    ((u64::from(n) * 20_642_679) >> 36) as u32
}

/// `n mod q` for every `n` below 41,000,000.
fn reduce(n: u32) -> u16 {
    (n - div_q(n) * Q) as u16
}

/// `a mod q` for `a` below `2q`, by a mask: `a - q`, plus `q` again if that went below 0.
fn reduce_once(a: u16) -> u16 {
    let d = u32::from(a).wrapping_sub(Q);
    let mask = 0u32.wrapping_sub(d >> 31);
    d.wrapping_add(Q & mask) as u16
}

fn add(a: u16, b: u16) -> u16 {
    reduce_once(a + b)
}

fn sub(a: u16, b: u16) -> u16 {
    reduce_once(a + Q as u16 - b)
}

fn mul(a: u16, b: u16) -> u16 {
    reduce(u32::from(a) * u32::from(b))
}

fn add_poly(a: &mut Poly, b: &Poly) {
    for i in 0..256 {
        a[i] = add(a[i], b[i]);
    }
}

/// NTT (algorithm 9), in place.
fn ntt(f: &mut Poly) {
    let mut i = 1;
    let mut len = 128;
    while len >= 2 {
        let mut start = 0;
        while start < 256 {
            let zeta = ZETAS[i];
            i += 1;
            for j in start..start + len {
                let t = mul(zeta, f[j + len]);
                f[j + len] = sub(f[j], t);
                f[j] = add(f[j], t);
            }
            start += 2 * len;
        }
        len /= 2;
    }
}

/// The inverse NTT (algorithm 10), in place.
fn ntt_inverse(f: &mut Poly) {
    let mut i = 127;
    let mut len = 2;
    while len <= 128 {
        let mut start = 0;
        while start < 256 {
            let zeta = ZETAS[i];
            i -= 1;
            for j in start..start + len {
                let t = f[j];
                f[j] = add(t, f[j + len]);
                f[j + len] = mul(zeta, sub(f[j + len], t));
            }
            start += 2 * len;
        }
        len *= 2;
    }
    // 3303 is 128^-1 mod q.
    for j in 0..256 {
        f[j] = mul(f[j], 3303);
    }
}

/// `acc += a * b` in the NTT domain (algorithms 11 and 12).
fn multiply_add(acc: &mut Poly, a: &Poly, b: &Poly) {
    for i in 0..128 {
        let (a0, a1) = (a[2 * i], a[2 * i + 1]);
        let (b0, b1) = (b[2 * i], b[2 * i + 1]);
        let c0 = reduce(u32::from(a0) * u32::from(b0) + u32::from(mul(a1, b1)) * u32::from(GAMMAS[i]));
        let c1 = reduce(u32::from(a0) * u32::from(b1) + u32::from(a1) * u32::from(b0));
        acc[2 * i] = add(acc[2 * i], c0);
        acc[2 * i + 1] = add(acc[2 * i + 1], c1);
    }
}

/// SampleNTT (algorithm 7) of `rho || first || second`: an entry of the public matrix. It branches on the output of
/// SHAKE128, which depends on public values only.
fn sample_ntt(rho: &[u8], first: u8, second: u8) -> Poly {
    let mut xof = Shake128::new();
    xof.update(rho);
    xof.update(&[first, second]);
    let mut output = xof.finalize();
    let mut a = ZERO;
    let mut j = 0;
    while j < 256 {
        let mut c = [0u8; 3];
        output.squeeze(&mut c);
        let d1 = u16::from(c[0]) + 256 * u16::from(c[1] % 16);
        let d2 = u16::from(c[1] / 16) + 16 * u16::from(c[2]);
        if u32::from(d1) < Q {
            a[j] = d1;
            j += 1;
        }
        if u32::from(d2) < Q && j < 256 {
            a[j] = d2;
            j += 1;
        }
    }
    a
}

/// Bit `i` of the bytes, counted from the lowest bit of byte 0 (algorithm 4).
fn bit(bytes: &[u8], i: usize) -> u16 {
    u16::from((bytes[i / 8] >> (i % 8)) & 1)
}

/// SamplePolyCBD of `PRF_eta(seed, n)` (algorithm 8 and equation 4.3), for `eta` of 2 or 3.
fn sample_noise(seed: &[u8], n: u8, eta: usize) -> Poly {
    let mut xof = Shake256::new();
    xof.update(seed);
    xof.update(&[n]);
    let mut buffer = [0u8; 192];
    let bytes = &mut buffer[..64 * eta];
    xof.finalize().squeeze(bytes);
    let mut f = ZERO;
    for i in 0..256 {
        let mut x = 0;
        let mut y = 0;
        for j in 0..eta {
            x += bit(bytes, 2 * i * eta + j);
            y += bit(bytes, 2 * i * eta + eta + j);
        }
        f[i] = sub(x, y);
    }
    f
}

/// Compress_d (equation 4.7): `round(2^d x / q) mod 2^d`, for `x` in `0..q` and `d` at most 12.
fn compress(x: u16, d: u32) -> u16 {
    // Rounding to nearest: q is odd, so there is no tie.
    let n = (u32::from(x) << d) + Q / 2;
    (div_q(n) & ((1 << d) - 1)) as u16
}

/// Decompress_d (equation 4.8): `round(q y / 2^d)`, for `y` below `2^d` and `d` at most 11. Ties round up.
fn decompress(y: u16, d: u32) -> u16 {
    ((u32::from(y) * Q + (1 << (d - 1))) >> d) as u16
}

/// ByteEncode_d (algorithm 5): the low `d` bits of each coefficient, into `32 d` bytes.
fn byte_encode(f: &Poly, d: u32, out: &mut [u8]) {
    let mut buffer = 0u32;
    let mut bits = 0;
    let mut at = 0;
    for i in 0..256 {
        buffer |= u32::from(f[i]) << bits;
        bits += d;
        while bits >= 8 {
            out[at] = buffer as u8;
            at += 1;
            buffer >>= 8;
            bits -= 8;
        }
    }
}

/// ByteDecode_d (algorithm 6) of `32 d` bytes, without the reduction of `d = 12`: each value is below `2^d`.
fn byte_decode(bytes: &[u8], d: u32) -> Poly {
    let mut f = ZERO;
    let mut buffer = 0u32;
    let mut bits = 0;
    let mut at = 0;
    for i in 0..256 {
        while bits < d {
            buffer |= u32::from(bytes[at]) << bits;
            at += 1;
            bits += 8;
        }
        f[i] = (buffer & ((1 << d) - 1)) as u16;
        buffer >>= d;
        bits -= d;
    }
    f
}

/// ByteDecode_12 (algorithm 6): a 12-bit value from `q` to 4095 is reduced mod `q`.
fn byte_decode_12(bytes: &[u8]) -> Poly {
    let mut f = byte_decode(bytes, 12);
    for i in 0..256 {
        f[i] = reduce_once(f[i]);
    }
    f
}

/// ByteEncode_d of Compress_d of each coefficient.
fn encode_compressed(f: &Poly, d: u32, out: &mut [u8]) {
    let mut g = ZERO;
    for i in 0..256 {
        g[i] = compress(f[i], d);
    }
    byte_encode(&g, d, out);
}

/// Decompress_d of each value of ByteDecode_d.
fn decode_compressed(bytes: &[u8], d: u32) -> Poly {
    let mut f = byte_decode(bytes, d);
    for i in 0..256 {
        f[i] = decompress(f[i], d);
    }
    f
}

/// The key of [`decapsulate`]: the parts of the decapsulation key of FIPS 203 (section 6.1), with `s` already
/// decoded. It holds secrets, so it has no `Debug`, and it is not wiped when dropped.
pub struct DecapsulationKey {
    /// The secret vector, in the NTT domain.
    s: [Poly; K],
    /// The encapsulation key.
    ek: [u8; ENCAPSULATION_KEY_LEN],
    /// `H(ek)`.
    h: [u8; 32],
    /// The secret of the implicit rejection.
    z: [u8; 32],
}

/// ML-KEM.KeyGen_internal (algorithm 16, with algorithm 13) for the seed `d || z`: the decapsulation key and the
/// encapsulation key. The seed must be 64 fresh bytes from a secure random source, and as secret as the key.
pub fn key_pair(seed: &[u8; SEED_LEN]) -> (DecapsulationKey, [u8; ENCAPSULATION_KEY_LEN]) {
    let g = sha3_512_parts(&[&seed[..32], &[K as u8]]);
    let (rho, sigma) = g.split_at(32);
    let mut s = [ZERO; K];
    for i in 0..K {
        s[i] = sample_noise(sigma, i as u8, ETA1);
        ntt(&mut s[i]);
    }
    let mut ek = [0u8; ENCAPSULATION_KEY_LEN];
    for i in 0..K {
        // t[i] = sum_j A[i][j] s[j] + e[i], where A[i][j] = SampleNTT(rho || j || i).
        let mut t = sample_noise(sigma, (K + i) as u8, ETA1);
        ntt(&mut t);
        for j in 0..K {
            multiply_add(&mut t, &sample_ntt(rho, j as u8, i as u8), &s[j]);
        }
        byte_encode(&t, 12, &mut ek[POLY_BYTES * i..POLY_BYTES * (i + 1)]);
    }
    ek[VECTOR_BYTES..].copy_from_slice(rho);
    let mut z = [0u8; 32];
    z.copy_from_slice(&seed[32..]);
    let h = sha3_256(&ek);
    (DecapsulationKey { s, ek, h, z }, ek)
}

/// K-PKE.Encrypt (algorithm 14) of the message `m` with the randomness `r`.
fn encrypt(ek: &[u8; ENCAPSULATION_KEY_LEN], m: &[u8], r: &[u8]) -> [u8; CIPHERTEXT_LEN] {
    let rho = &ek[VECTOR_BYTES..];
    let mut y = [ZERO; K];
    for i in 0..K {
        y[i] = sample_noise(r, i as u8, ETA1);
        ntt(&mut y[i]);
    }
    let mut c = [0u8; CIPHERTEXT_LEN];
    let du_bytes = 32 * DU as usize;
    for i in 0..K {
        // u[i] = NTT^-1(sum_j A[j][i] y[j]) + e1[i], where A[j][i] = SampleNTT(rho || i || j).
        let mut u = ZERO;
        for j in 0..K {
            multiply_add(&mut u, &sample_ntt(rho, i as u8, j as u8), &y[j]);
        }
        ntt_inverse(&mut u);
        add_poly(&mut u, &sample_noise(r, (K + i) as u8, ETA2));
        encode_compressed(&u, DU, &mut c[du_bytes * i..du_bytes * (i + 1)]);
    }
    let mut v = ZERO;
    for i in 0..K {
        multiply_add(&mut v, &byte_decode_12(&ek[POLY_BYTES * i..POLY_BYTES * (i + 1)]), &y[i]);
    }
    ntt_inverse(&mut v);
    add_poly(&mut v, &sample_noise(r, (2 * K) as u8, ETA2));
    add_poly(&mut v, &decode_compressed(m, 1));
    encode_compressed(&v, DV, &mut c[C2_START..]);
    c
}

/// K-PKE.Decrypt (algorithm 15).
fn decrypt(s: &[Poly; K], c: &[u8; CIPHERTEXT_LEN]) -> [u8; 32] {
    let du_bytes = 32 * DU as usize;
    let mut product = ZERO;
    for i in 0..K {
        let mut u = decode_compressed(&c[du_bytes * i..du_bytes * (i + 1)], DU);
        ntt(&mut u);
        multiply_add(&mut product, &s[i], &u);
    }
    ntt_inverse(&mut product);
    let mut w = decode_compressed(&c[C2_START..], DV);
    for i in 0..256 {
        w[i] = sub(w[i], product[i]);
    }
    let mut m = [0u8; 32];
    encode_compressed(&w, 1, &mut m);
    m
}

/// The check of an encapsulation key of section 7.2: every coefficient of `t` is below `q`, that is, decoding
/// and encoding again gives the same bytes. The key is public.
fn is_reduced(key: &[u8; ENCAPSULATION_KEY_LEN]) -> bool {
    let mut again = [0u8; VECTOR_BYTES];
    for i in 0..K {
        let range = POLY_BYTES * i..POLY_BYTES * (i + 1);
        byte_encode(&byte_decode_12(&key[range.start..range.end]), 12, &mut again[range]);
    }
    ct::eq(&again, &key[..VECTOR_BYTES])
}

/// ML-KEM.Encaps (algorithms 20 and 17): a ciphertext for the owner of `key`, and the shared secret in it.
/// `random` must be 32 fresh bytes from a secure random source. `None` if `key` fails the check of section 7.2.
pub fn encapsulate(
    key: &[u8; ENCAPSULATION_KEY_LEN],
    random: &[u8; 32],
) -> Option<([u8; CIPHERTEXT_LEN], [u8; SHARED_LEN])> {
    if !is_reduced(key) {
        return None;
    }
    let g = sha3_512_parts(&[random, &sha3_256(key)]);
    let (shared, r) = g.split_at(32);
    let c = encrypt(key, random, r);
    let mut k = [0u8; SHARED_LEN];
    k.copy_from_slice(shared);
    Some((c, k))
}

/// ML-KEM.Decaps (algorithms 21 and 18): the shared secret of `ciphertext`. A ciphertext that
/// [`encapsulate`] did not make for this key gives `SHAKE256(z || ciphertext)`, which looks random to everybody
/// without the key (implicit rejection). There is no error.
pub fn decapsulate(key: &DecapsulationKey, ciphertext: &[u8; CIPHERTEXT_LEN]) -> [u8; SHARED_LEN] {
    let m = decrypt(&key.s, ciphertext);
    let g = sha3_512_parts(&[&m, &key.h]);
    let (shared, r) = g.split_at(32);
    let mut rejected_input = Shake256::new();
    rejected_input.update(&key.z);
    rejected_input.update(ciphertext);
    let mut rejected = [0u8; SHARED_LEN];
    rejected_input.finalize().squeeze(&mut rejected);
    let again = encrypt(&key.ek, &m, r);
    // All ones if the ciphertexts are equal, else zero; `black_box` asks the compiler not to know which.
    let mask = core::hint::black_box(0u8.wrapping_sub(u8::from(ct::eq(ciphertext, &again))));
    let mut out = [0u8; SHARED_LEN];
    for i in 0..SHARED_LEN {
        out[i] = (shared[i] & mask) | (rejected[i] & !mask);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sha3::shake256;

    /// NIST's ACVP cases and Wycheproof's (see `mlkem_vectors.py` for the choice and the lines).
    const ACVP: &str = include_str!("../testdata/mlkem/acvp_768.txt");
    const WYCHEPROOF: &str = include_str!("../testdata/wycheproof/mlkem_768.txt");

    const DK_LEN: usize = 2400;

    fn unhex(s: &str) -> Vec<u8> {
        assert_eq!(s.len() % 2, 0);
        (0..s.len() / 2).map(|i| u8::from_str_radix(&s[2 * i..2 * i + 2], 16).unwrap()).collect()
    }

    fn hex(bytes: &[u8]) -> String {
        bytes.iter().map(|b| format!("{b:02x}")).collect()
    }

    fn array<const N: usize>(s: &str) -> [u8; N] {
        unhex(s).try_into().unwrap()
    }

    /// `N` bytes that depend on the label and the number only.
    fn bytes<const N: usize>(label: &str, number: usize) -> [u8; N] {
        let mut out = [0; N];
        shake256(format!("{label} {number}").as_bytes(), &mut out);
        out
    }

    /// The decapsulation key in the form of FIPS 203, algorithm 16: `dkPKE || ek || H(ek) || z`.
    fn dk_bytes(key: &DecapsulationKey) -> [u8; DK_LEN] {
        let mut out = [0; DK_LEN];
        for i in 0..K {
            byte_encode(&key.s[i], 12, &mut out[POLY_BYTES * i..POLY_BYTES * (i + 1)]);
        }
        out[1152..2336].copy_from_slice(&key.ek);
        out[2336..2368].copy_from_slice(&key.h);
        out[2368..].copy_from_slice(&key.z);
        out
    }

    /// The other direction, for the cases that give a decapsulation key and no seed.
    fn from_dk_bytes(dk: &[u8; DK_LEN]) -> DecapsulationKey {
        let mut s = [ZERO; K];
        for i in 0..K {
            s[i] = byte_decode_12(&dk[POLY_BYTES * i..POLY_BYTES * (i + 1)]);
        }
        DecapsulationKey {
            s,
            ek: dk[1152..2336].try_into().unwrap(),
            h: dk[2336..2368].try_into().unwrap(),
            z: dk[2368..].try_into().unwrap(),
        }
    }

    fn rejection(z: &[u8; 32], c: &[u8]) -> [u8; 32] {
        let mut out = [0; 32];
        shake256(&[&z[..], c].concat(), &mut out);
        out
    }

    /// Runs every line of a vector file; returns how many of each kind there were.
    fn run(file: &str) -> [usize; 5] {
        let mut counts = [0; 5];
        for (number, line) in file.lines().enumerate().filter(|(_, line)| !line.starts_with('#')) {
            let f: Vec<&str> = line.split_whitespace().collect();
            let at = format!("line {}", number + 1);
            match f[0] {
                "keygen" => {
                    let seed: [u8; 64] = [unhex(f[1]), unhex(f[2])].concat().try_into().unwrap();
                    let (key, ek) = key_pair(&seed);
                    assert_eq!(hex(&sha3_256(&ek)), f[3], "encapsulation key, {at}");
                    assert_eq!(hex(&sha3_256(&dk_bytes(&key))), f[4], "decapsulation key, {at}");
                    counts[0] += 1;
                }
                "encaps" => {
                    let (c, k) = encapsulate(&array(f[1]), &array(f[2])).expect(&at);
                    assert_eq!(hex(&sha3_256(&c)), f[3], "ciphertext, {at}");
                    assert_eq!(hex(&k), f[4], "shared secret, {at}");
                    counts[1] += 1;
                }
                "decaps" => {
                    let key = from_dk_bytes(&array(f[1]));
                    assert_eq!(hex(&decapsulate(&key, &array(f[2]))), f[3], "{at}");
                    counts[2] += 1;
                }
                "ekcheck" => {
                    let passes = encapsulate(&array(f[1]), &[7; 32]).is_some();
                    assert_eq!(passes, f[2] == "1", "{at}");
                    counts[3] += 1;
                }
                "seed" => {
                    let (key, ek) = key_pair(&array(f[1]));
                    assert_eq!(hex(&sha3_256(&ek)), f[2], "encapsulation key, {at}");
                    assert_eq!(hex(&decapsulate(&key, &array(f[3]))), f[4], "shared secret, {at}");
                    counts[4] += 1;
                }
                other => panic!("unknown case {other}, {at}"),
            }
        }
        counts
    }

    #[test]
    fn the_acvp_cases_of_nist() {
        assert_eq!(run(ACVP), [25, 8, 10, 10, 0]);
    }

    #[test]
    fn the_wycheproof_cases() {
        assert_eq!(run(WYCHEPROOF), [100, 14, 3, 20, 31]);
    }

    #[test]
    fn the_tables_are_the_powers_of_17() {
        let power = |mut e: u32| {
            let mut out = 1;
            while e > 0 {
                out = out * 17 % Q;
                e -= 1;
            }
            out as u16
        };
        for i in 0..128 {
            let reversed = u32::from((i as u8).reverse_bits() >> 1);
            assert_eq!(ZETAS[i], power(reversed), "zeta {i}");
            assert_eq!(GAMMAS[i], power(2 * reversed + 1), "gamma {i}");
        }
        assert_eq!(3303 * 128 % Q, 1);
    }

    #[test]
    fn the_division_by_multiplication_is_the_division() {
        for n in 0..41_000_000u32 {
            assert_eq!(div_q(n), n / Q, "{n}");
        }
        for a in 0..2 * Q as u16 {
            assert_eq!(u32::from(reduce_once(a)), u32::from(a) % Q, "{a}");
        }
        for a in 0..Q as u16 {
            for b in [0, 1, 2, 1664, 1665, 3327, 3328] {
                let (x, y) = (u32::from(a), u32::from(b));
                assert_eq!(u32::from(add(a, b)), (x + y) % Q);
                assert_eq!(u32::from(sub(a, b)), (x + Q - y) % Q);
                assert_eq!(u32::from(mul(a, b)), x * y % Q);
            }
        }
    }

    #[test]
    fn compression_rounds_to_the_nearest_on_every_input() {
        // round(a / b) with ties up is floor((2a + b) / 2b), in u64.
        let round = |a: u64, b: u64| (2 * a + b) / (2 * b);
        for d in [1, 4, 10, 11] {
            for x in 0..Q as u16 {
                let want = round(u64::from(x) << d, u64::from(Q)) % (1 << d);
                assert_eq!(u64::from(compress(x, d)), want, "compress {d} of {x}");
            }
            for y in 0..1 << d {
                let want = round(u64::from(Q) * u64::from(y), 1 << d);
                assert_eq!(u64::from(decompress(y, d)), want, "decompress {d} of {y}");
                assert_eq!(compress(decompress(y, d), d), y, "there and back, {d}, {y}");
            }
        }
    }

    #[test]
    fn encoding_is_the_bits_of_the_standard() {
        for d in [1, 4, 10, 12] {
            let noise: [u8; 512] = bytes("encode", d as usize);
            let mut f = ZERO;
            for i in 0..256 {
                f[i] = u16::from_le_bytes([noise[2 * i], noise[2 * i + 1]]) % (1 << d);
            }
            let mut out = vec![0; 32 * d as usize];
            byte_encode(&f, d, &mut out);
            for i in 0..256 {
                for j in 0..d as usize {
                    assert_eq!(bit(&out, i * d as usize + j), (f[i] >> j) & 1, "d {d}, coefficient {i}, bit {j}");
                }
            }
            assert_eq!(byte_decode(&out, d), f, "d {d}");
        }
    }

    #[test]
    fn multiplication_through_the_ntt_is_multiplication_mod_x256_plus_1() {
        let noise = |number: usize| {
            let b: [u8; 512] = bytes("ntt", number);
            let mut f = ZERO;
            for i in 0..256 {
                f[i] = u16::from_le_bytes([b[2 * i], b[2 * i + 1]]) % Q as u16;
            }
            f
        };
        for case in 0..20 {
            let (a, b) = (noise(2 * case), noise(2 * case + 1));
            let mut schoolbook = ZERO;
            for i in 0..256 {
                for j in 0..256 {
                    let product = u32::from(a[i]) * u32::from(b[j]) % Q;
                    let k = (i + j) % 256;
                    // X^256 = -1.
                    let term = if i + j < 256 { product } else { Q - product };
                    schoolbook[k] = ((u32::from(schoolbook[k]) + term) % Q) as u16;
                }
            }
            let (mut a_hat, mut b_hat) = (a, b);
            ntt(&mut a_hat);
            ntt(&mut b_hat);
            let mut product = ZERO;
            multiply_add(&mut product, &a_hat, &b_hat);
            ntt_inverse(&mut product);
            assert_eq!(product, schoolbook, "case {case}");
            ntt_inverse(&mut a_hat);
            assert_eq!(a_hat, a, "there and back, case {case}");
        }
    }

    #[test]
    fn noise_is_between_minus_eta_and_eta() {
        for eta in [2, 3] {
            let mut seen = [false; 7];
            for n in 0..40 {
                for c in sample_noise(b"seed", n, eta) {
                    let signed = if c > 1664 { i32::from(c) - Q as i32 } else { i32::from(c) };
                    assert!(signed.unsigned_abs() as usize <= eta, "{signed} for eta {eta}");
                    seen[(signed + 3) as usize] = true;
                }
            }
            assert_eq!(seen.iter().filter(|seen| **seen).count(), 2 * eta + 1);
        }
    }

    #[test]
    fn both_sides_get_the_same_secret_over_many_seeds() {
        for number in 0..300 {
            let (key, ek) = key_pair(&bytes("seed", number));
            let (c, k) = encapsulate(&ek, &bytes("random", number)).unwrap();
            assert_eq!(decapsulate(&key, &c), k, "case {number}");
            let (other, _) = key_pair(&bytes("other seed", number));
            assert_eq!(decapsulate(&other, &c), rejection(&other.z, &c), "case {number}");
        }
    }

    #[test]
    fn a_changed_bit_anywhere_in_the_ciphertext_gives_the_rejection_value() {
        let seed: [u8; 64] = bytes("seed", 0);
        let (key, ek) = key_pair(&seed);
        let (c, k) = encapsulate(&ek, &bytes("random", 0)).unwrap();
        for bit in 0..8 * CIPHERTEXT_LEN {
            let mut changed = c;
            changed[bit / 8] ^= 1 << (bit % 8);
            let got = decapsulate(&key, &changed);
            assert_eq!(got, rejection(&key.z, &changed), "bit {bit}");
            assert_ne!(got, k, "bit {bit}");
        }
        assert_eq!(key.z, seed[32..]);
        for changed in [[0; CIPHERTEXT_LEN], [255; CIPHERTEXT_LEN]] {
            assert_eq!(decapsulate(&key, &changed), rejection(&key.z, &changed));
        }
    }

    #[test]
    fn a_key_with_a_coefficient_of_q_or_more_is_refused() {
        let (_, ek) = key_pair(&bytes("seed", 1));
        // Coefficient i of the 768 is 12 bits from bit 12 i.
        let set = |i: usize, value: u16| {
            let mut key = ek;
            for j in 0..12 {
                let at = 12 * i + j;
                key[at / 8] &= !(1 << (at % 8));
                key[at / 8] |= (((value >> j) & 1) as u8) << (at % 8);
            }
            key
        };
        for i in 0..768 {
            for value in [3329, 3330, 4095] {
                assert!(encapsulate(&set(i, value), &[1; 32]).is_none(), "coefficient {i} = {value}");
            }
            assert!(is_reduced(&set(i, 3328)) && is_reduced(&set(i, 0)), "coefficient {i}");
        }
        // The last 32 bytes are the seed of the matrix: every value of them is a key.
        let mut key = ek;
        key[VECTOR_BYTES..].fill(255);
        assert!(encapsulate(&key, &[1; 32]).is_some());
    }

    /// `outside_mlkem.py make` writes lines `seed ek ciphertext secret` made by OpenSSL, some with a changed
    /// ciphertext (then `secret` is what OpenSSL decapsulates from it). With `RATTLE_MLKEM_OUT` set, this also
    /// encapsulates to each key itself and writes `seed ciphertext secret` for `outside_mlkem.py check`.
    #[test]
    #[ignore = "needs RATTLE_MLKEM_CASES, a file made by outside_mlkem.py"]
    fn cases_from_openssl() {
        let path = std::env::var("RATTLE_MLKEM_CASES").expect("RATTLE_MLKEM_CASES");
        let file = std::fs::read_to_string(path).unwrap();
        let mut ours = String::new();
        let mut count = 0;
        for line in file.lines() {
            let f: Vec<&str> = line.split_whitespace().collect();
            let (key, ek) = key_pair(&array(f[0]));
            assert_eq!(hex(&ek), f[1], "encapsulation key of seed {}", f[0]);
            assert_eq!(hex(&decapsulate(&key, &array(f[2]))), f[3], "seed {}", f[0]);
            let (c, k) = encapsulate(&ek, &bytes("outside", count)).unwrap();
            ours.push_str(&format!("{} {} {}\n", f[0], hex(&c), hex(&k)));
            count += 1;
        }
        assert!(count > 0);
        if let Ok(path) = std::env::var("RATTLE_MLKEM_OUT") {
            std::fs::write(path, ours).unwrap();
        }
        println!("{count} cases of OpenSSL agree");
    }

    /// Time of one call of each function, and of X25519 for comparison. Build with `-C opt-level=3`.
    #[test]
    #[ignore = "a measurement"]
    fn speed() {
        use std::hint::black_box;
        use std::time::Instant;
        fn measure(name: &str, calls: u32, mut call: impl FnMut(u32)) {
            let mut times = [0.0; 7];
            for time in &mut times {
                let start = Instant::now();
                for i in 0..calls {
                    call(i);
                }
                *time = start.elapsed().as_secs_f64() * 1e6 / f64::from(calls);
            }
            times.sort_by(f64::total_cmp);
            println!("{name}: median {:.1} us, {:.1} to {:.1} us over 7 rounds of {calls}", times[3], times[0], times[6]);
        }
        let seed: [u8; 64] = bytes("speed", 0);
        let (key, ek) = key_pair(&seed);
        let random: [u8; 32] = bytes("speed", 1);
        let (c, _) = encapsulate(&ek, &random).unwrap();
        let secret: [u8; 32] = bytes("speed", 2);
        let peer = crate::x25519::public_key(&bytes("speed", 3));
        measure("mlkem768 key_pair", 2000, |_| {
            let _ = black_box(key_pair(black_box(&seed)));
        });
        measure("mlkem768 encapsulate", 2000, |_| {
            let _ = black_box(encapsulate(black_box(&ek), black_box(&random)));
        });
        measure("mlkem768 decapsulate", 2000, |_| {
            let _ = black_box(decapsulate(&key, black_box(&c)));
        });
        measure("x25519 public_key", 2000, |_| {
            let _ = black_box(crate::x25519::public_key(black_box(&secret)));
        });
        measure("x25519 shared_secret", 2000, |_| {
            let _ = black_box(crate::x25519::shared_secret(black_box(&secret), black_box(&peer)));
        });
    }
    /// A file that `wycheproof.py --all` wrote into `WYCHEPROOF_DIR`: the count of its `# total` line and its cases.
    fn whole_file(name: &str) -> (usize, Vec<Vec<String>>) {
        let dir = std::env::var("WYCHEPROOF_DIR").expect("set WYCHEPROOF_DIR to the folder that `wycheproof.py --all` wrote");
        let text = std::fs::read_to_string(format!("{dir}/{name}")).unwrap();
        let total = text.lines().find_map(|line| line.strip_prefix("# total ")).expect("the total").parse().unwrap();
        let cases = text.lines().filter(|line| !line.starts_with('#'))
            .map(|line| line.split(' ').map(|f| if f == "-" { String::new() } else { f.to_owned() }).collect())
            .collect();
        (total, cases)
    }

    /// The four ML-KEM-768 files. The types fix the lengths of seeds, keys and ciphertexts, and no decapsulation key
    /// is read from bytes outside this test, so those cases are named and not run.
    #[test]
    #[ignore]
    fn the_whole_wycheproof_mlkem_files_pass() {
        let (total, cases) = whole_file("mlkem_768.txt");
        let mut run = [0; 4];
        let mut beyond: std::collections::BTreeMap<&str, Vec<String>> = Default::default();
        for f in &cases {
            let (kind, id, result) = (f[0].as_str(), &f[1], f[2].as_str());
            let at = format!("{kind} tc {id}");
            let v: Vec<Vec<u8>> = f[3..].iter().map(|x| unhex(x)).collect();
            let slot = match kind {
                "seed" => {
                    if v[0].len() != SEED_LEN {
                        beyond.entry("a seed that is not 64 bytes").or_default().push(at);
                        continue;
                    }
                    if v[2].len() != CIPHERTEXT_LEN {
                        beyond.entry("a ciphertext that is not 1088 bytes").or_default().push(at);
                        continue;
                    }
                    assert_eq!(result, "valid", "{at}");
                    let (key, ek) = key_pair(v[0][..].try_into().unwrap());
                    assert_eq!(ek[..], v[1][..], "{at}");
                    assert_eq!(decapsulate(&key, v[2][..].try_into().unwrap())[..], v[3][..], "{at}");
                    0
                }
                "encaps" => {
                    if v[0].len() != ENCAPSULATION_KEY_LEN {
                        assert_eq!(result, "invalid", "{at}");
                        beyond.entry("an encapsulation key that is not 1184 bytes").or_default().push(at);
                        continue;
                    }
                    let got = encapsulate(v[0][..].try_into().unwrap(), v[1][..].try_into().unwrap());
                    if result == "valid" {
                        let (c, k) = got.expect(&at);
                        assert_eq!((&c[..], &k[..]), (&v[2][..], &v[3][..]), "{at}");
                    } else {
                        assert!(got.is_none(), "{at} was accepted");
                    }
                    1
                }
                "keygen" => {
                    let (key, ek) = key_pair(v[0][..].try_into().unwrap());
                    assert_eq!(ek[..], v[1][..], "{at}");
                    assert_eq!(dk_bytes(&key)[..], v[2][..], "{at}");
                    2
                }
                "decaps" => {
                    if v[0].len() != DK_LEN || v[1].len() != CIPHERTEXT_LEN {
                        assert_eq!(result, "invalid", "{at}");
                        beyond.entry("a decapsulation key or ciphertext of a wrong length").or_default().push(at);
                        continue;
                    }
                    if result != "valid" {
                        beyond.entry("a damaged decapsulation key: the crate never reads one").or_default().push(at);
                        continue;
                    }
                    let key = from_dk_bytes(v[0][..].try_into().unwrap());
                    assert_eq!(decapsulate(&key, v[1][..].try_into().unwrap())[..], v[2][..], "{at}");
                    3
                }
                other => panic!("unknown case {other}"),
            };
            run[slot] += 1;
        }
        println!("ML-KEM-768 cases run (seed, encaps, keygen, decaps): {run:?}");
        for (why, ids) in &beyond {
            println!("not run, {why}: {ids:?}");
        }
        assert_eq!(run.iter().sum::<usize>() + beyond.values().map(Vec::len).sum::<usize>(), total);
        assert_eq!(run, [161, 245, 100, 3]);
    }
}
