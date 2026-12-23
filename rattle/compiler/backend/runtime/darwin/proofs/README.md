# ARM64 Formal Model for Rattle

AnTT formal specifications and proofs for the A64 (AArch64) instruction set, as used by
Rattle's baseline code generator on macOS.

## Structure

```
arm64-model/
├── arm64/                         # A64 instruction model
│   ├── antt-project.json
│   └── src/
│       ├── Lib.antt               # Module root
│       ├── Encoding.antt          # Registers, opcodes, condition codes
│       ├── Decode.antt            # 32-bit instruction format, bit extraction
│       ├── Machine.antt           # Machine state, execution semantics
│       ├── Program.antt           # Instruction sequences, well-formedness
│       └── Examples.antt          # Small verified programs
├── arm64-mir/                     # MIR → A64 instruction selection proofs
│   ├── antt-project.json
│   └── src/
│       ├── Lib.antt               # Module root
│       ├── Arithmetic.antt        # add, sub, mul, div, neg, zext, sext
│       ├── Compare.antt           # eq, ne, lt, le, gt, ge (unsigned + signed)
│       ├── Bitwise.antt           # and, or, xor, shl, shr, not
│       └── Expressions.antt       # Compositionality of expression trees
└── README.md
```

## What is Proved

### Instruction Model (arm64/)

- Register encoding matches encode.rt's port mapping (x86 names → A64 numbers)
- Condition code encoding and inversion
- Bit extraction helpers for 32-bit instruction words
- Machine state transitions for all baseline instructions
- Flag computation for ADDS/SUBS/ANDS (the SubLike/AddLike/Logic states of flags.rt)

### MIR Proofs (arm64-mir/)

- **Arithmetic correctness**: For width N ≤ 64, `truncate_N(A64_op(a, b)) = truncate_N(MIR_op(a, b))`
  - ADD, SUB, MUL: nested modular reduction (2^N divides 2^64)
  - UDIV: quotient stays in range
  - NEG: SUB from zero
  - Zero-extension: AND with mask
  - Sign-extension: preserves value modulo 2^from_width

- **Comparison correctness**: A64 condition codes after CMP match MIR comparisons
  - Unsigned: EQ↔Z, NE↔!Z, CC↔!C (inverted carry), CS↔C, etc.
  - Signed: LT↔N≠V, GE↔N=V, LE↔Z|(N≠V), GT↔!Z&(N=V)
  - CFINV involution: needed for BelowOrEqual/Above after ADDS

- **Bitwise correctness**: Truncation commutes with bitwise operations
  - AND, OR, XOR: bit-independence
  - SHL, LSR: shift within width
  - NOT: inversion commutes with truncation
  - ANDS flags match x86 AND flags (C=V=0, N=sign, Z=zero)

- **Compositionality**: If each MIR node's instruction selection is correct, the whole
  expression tree is correct.

## Verification

```bash
# Requires AnTT binary
ANTT=build/cargo-mac/release/antt

# Check arm64 model
cd arm64-model/arm64 && $ANTT check

# Check MIR proofs
cd arm64-model/arm64-mir && $ANTT check
```

## Relationship to x86 Model

The x86 model in `compiler/backend/x86/assembler/specs/` defines the semantics of x86-64
instructions. This ARM64 model is **complementary**: it proves that the A64 instructions
emitted by `encode.rt` compute the same values as the x86 instructions they replace.

The two models share the same MIR layer (bootstrap/proof/src/Arithmetic.antt), so the
chain is: MIR → x86 (proved) → A64 (proved here) → same semantics.

## Comparison with PR #1659 (Windows ARM64)

| Feature | PR #1659 (Drussilla) | This model |
|---------|---------------------|------------|
| Instruction encoding | Yes (A64 decoder) | Yes (Encoding.antt) |
| Machine semantics | Yes (step function) | Yes (Machine.antt) |
| MIR proofs | Yes (arithmetic, compare) | Yes (arithmetic, compare, bitwise) |
| Expression trees | No | Yes (Expressions.antt) |
| Register mapping | Implicit | Explicit (PortReg, verified by refl) |
| Flag translation | No | Yes (SubLike/AddLike/Logic states) |
| Examples | 10 compiled programs | Verified register mapping + instruction examples |
