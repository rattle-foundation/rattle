# bech32

Formally verified BIP-173 (Bech32) and BIP-350 (Bech32m) checksum, charset, bit-conversion, and encoder/decoder building blocks for Bitcoin and SegWit addresses. GF(2^5) BCH polymod, HRP expansion, and validation. Zero `unsafe`, zero axioms, zero proof holes.

| | |
|---|---|
| Version | `0.1.0` |
| Verification | **8/8 `full_spec`** — every public function proved equal to the exact BIP-173/350 spec in `specs/Lib.antt` (`maraca audit`, PASSED ✓) |
| Axioms / proof holes | **0 / 0** |
| AnTT proof-level mutation kill rate | **100%** (10/10, `maraca audit --mutate`) |
| Tests | 4/4 passing (`maraca verify`) |
| Runtime | zero `unsafe`; every function `#[total]` |

## Install

```sh
maraca add bech32
```

```toml
[dependencies]
bech32 = "0.1.0"
```

## Proven API (`specs/Lib.antt`)

Charset `qpzry9x8gf2tvdw0s3jn54khce6mua7l` — excludes ambiguous `b`, `i`, `o`, `1`. Constants: Bech32 `1`, Bech32m `0x2bc830a3`.

| Function | Proven property |
|---|---|
| `charset_encode(v) -> Option<u8>` | equals `charset_encode_spec`: 5-bit value → Bech32 ASCII byte (`None` for `v ≥ 32`) |
| `charset_decode(b) -> Option<u8>` | equals `charset_decode_spec`: case-insensitive inverse map (`None` for `b`, `i`, `o`, `1`, …) |
| `polymod_step(chk, v) -> u32` | equals `polymod_step_spec`: exact GF(2^5) BCH polynomial modulus step |
| `polymod(values) -> u32` | equals `polymod_spec`: official polymod fold from initial state `1` |
| `hrp_expand(hrp) -> Vec<u8>` | equals `hrp_expand_spec`: exact BIP-173 expansion `[c >> 5] ++ [0] ++ [c & 31]` |
| `verify_checksum(hrp, payload, bech32m) -> bool` | equals `verify_checksum_spec`: Bech32/Bech32m polymod validation |
| `create_checksum(hrp, payload, bech32m) -> [u8; 6]` | equals `create_checksum_spec`: exact 6 five-bit checksum symbols |
| `is_valid_hrp(hrp) -> bool` | equals `is_valid_hrp_spec`: `1 ≤ len ≤ 83`, all bytes in `33..=126` |

## Usage

Official BIP-173 & BIP-350 vectors (in-crate `#[test]`):

```rust
use bech32::{charset_encode, create_checksum, verify_checksum, is_valid_hrp};

// BIP-173: hrp "a" with empty payload → checksum "2uel5l"
let chk_a = create_checksum(b"a", &[], false);
assert_eq!(charset_encode(chk_a[0]), Some(b'2'));
assert!(verify_checksum(b"a", &chk_a, false));
assert!(!verify_checksum(b"a", &chk_a, true)); // wrong constant

// BIP-350: hrp "a" with empty payload → checksum "lqfn3a"
let chk_m = create_checksum(b"a", &[], true);
assert_eq!(charset_encode(chk_m[0]), Some(b'l'));
assert!(verify_checksum(b"a", &chk_m, true));

assert!(is_valid_hrp(b"bc"));
assert!(!is_valid_hrp(b""));           // empty HRP
assert!(!is_valid_hrp(b"bc 1"));       // space excluded
```

## Verify

```sh
maraca audit --mutate               # 100% proof-level mutation kill rate (10/10)
maraca audit                        # 8/8 full_spec, 0 axioms, 0 proof holes, PASSED ✓
maraca verify                       # VERIFIED ✔, 4/4 test passing
```