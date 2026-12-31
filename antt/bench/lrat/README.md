# Checking bit equations by reflection

[The checker](../../lib/src/Lrat.antt) takes a clause database and a decoded
LRAT proof. It supports ordered reverse unit propagation (RUP) and deletion.
A solver may be untrusted. AnTT checks this implication for every input.

```antt
sound : (db : Formula) (p : Proof) → verify db p ≡ true → (v : Valuation) → Sat v db → ⊥
```

A literal is a binary variable number paired with its required Boolean value.
To justify an addition, put the proposed clause on a trail of literals assumed
false. Each hint names a database clause. Remove the literals on the trail.
A single remaining literal must be unassigned. Put its opposite on the trail.
The last hint must leave nothing. The proof shows that a model of the database
cannot deny the whole trail at that point. Thus it must satisfy the addition.
Deletion only weakens the database. `finish` checks the addition of the empty
clause and `stop` fails.

This is a proof language for the positive hints of LRAT. There is no file
parser, RAT pivot check or test for increasing line numbers. Supply distinct
identifiers and clauses without duplicate literals. Of several clauses with one
identifier, the first of the formula counts, an addition replaces it, and a
deletion leaves none. Repeated literals count separately. Soundness holds even
without those input conventions.
[Examples](../../lib/src/Lrat/Examples.antt) include a chain of ten clauses,
learning and deletion, and failures proved by reduction.

`verify` first puts the clauses into a binary tree. The digits of an identifier
lead to its clause, so a lookup costs the length of the numeral and not the size
of the database.

## Two ways to use the checker

[BitEq](../../lib/native/src/BitEq.antt) reads equations on words joined by AND,
OR and XOR. The call `by_bits (reify atom) refl` reduces the goal to equality at
an arbitrary digit. For each row of inputs where both sides agree,
[Decide](../../lib/src/Lrat/Decide.antt) emits a clause excluding that row. The
identifier of a clause spells the inputs that it excludes, so the clause that
drops the last of them follows from the two whose identifiers are one digit
longer. These resolutions end in the empty clause. Any disagreement would give a
model, as proved in AnTT. This works at every digit without enumerating a word,
but `n` distinct words need `2 ^ n` rows.

`by_bits_below w (reify atom) omega refl` also reads the complement
`2 ^ w - 1 - x`, given that each word is below `2 ^ w`. `omega` proves that from
the hypotheses. SHA-2's Ch is an example in the same file, and so is Maj, which
needs no width.

The [ChaCha20 proof](../../../stack/crypto/chacha20/specs/Lib.antt) uses the
tactic for XOR cancellation in `xor_xor`, and the
[AES-GCM proof](../../../stack/crypto/gcm/proofs/Mul.antt) for regrouping four,
five and six words. The bridge uses the existing native natural numbers. The
checker and the Boolean proof need no extension.

[The benchmark](benchmark.py) also expands an entire word to measure larger
certificates. Each bit has three four-clause XOR gates computing `x ^ y`,
`y ^ x` and their difference. A final disjunction demands at least one
difference. For each bit, four RUP steps rule out a difference for the four
input pairs. Three more resolve away the inputs. The last step refutes the
disjunction. The generated theorem proves unsatisfiability of the supplied CNF.
The Python encoding is tested separately and plays no part in the tactic.

## Reproduce

From this directory, with a release build of AnTT, run

```sh
python3 -B -m unittest -v
python3 -B benchmark.py --antt ../../target/release/antt --control
```

Each case uses a fresh temporary project. Wall time covers one
`antt check --no-cache` including imports. The last two columns cost only the
last theorem in a separate `antt report --no-cache` run. The script checks the
verdict and kernel admission, and clean trust for the CNF cases. The word
equations rest on the `nat` extension. Times vary. One Linux x86-64 run used
Preview 4 (`9e57822798fe`), Python 3.13.18, four CPUs and 16 GB. Steps count
additions including the last.

| Case | Clauses | Steps | Hints | Check (s) | Kernel steps | Kernel (µs) |
|---|---:|---:|---:|---:|---:|---:|
| Chain | 10 | 1 | 10 | 0.816407 | 521 | 225 |
| 8 bits | 97 | 57 | 153 | 0.816570 | 6,689 | 1,037 |
| 16 bits | 193 | 113 | 305 | 0.816695 | 13,913 | 1,782 |
| 32 bits | 385 | 225 | 609 | 0.820923 | 29,771 | 3,780 |
| 64 bits | 769 | 449 | 1,217 | 0.870248 | 76,875 | 9,060 |
| 128 bits | 1,537 | 897 | 2,433 | 1.020632 | 213,305 | 24,120 |
| 256 bits | 3,073 | 1,793 | 4,865 | 1.269906 | 531,241 | 55,422 |
| 64, extra clauses last | 1,537 | 449 | 1,217 | 0.967171 | 78,967 | 10,659 |
| 64, extra clauses first | 1,537 | 449 | 1,217 | 0.968645 | 81,124 | 11,900 |

The first version kept the clauses in a list and searched it from its head. With
the same `antt` on the same machine it took these kernel steps for the same
theorems:

| Case | List | Tree |
|---|---:|---:|
| 8 bits | 18,701 | 6,689 |
| 16 bits | 64,301 | 13,913 |
| 32 bits | 237,350 | 29,771 |
| 64 bits | 907,615 | 76,875 |
| 64, extra clauses last | 907,615 | 78,967 |
| 64, extra clauses first | 1,950,402 | 81,124 |

Doubling the width nearly quadrupled the steps of the list. The tree takes 2.1
to 2.8 times as many. The 768 unused tautologies of the two controls more than
doubled the steps of the list when they came first. They add at most 6% to the
tree's. Part of the growth that is left lies in the last addition: it has a hint
for each bit, and the literals known false are still a list that is searched for
each literal.

The tactic, on the XOR of distinct words against their XOR in the other order:

| Words | Rows | Check (s) | Kernel steps | Kernel (µs) |
|---:|---:|---:|---:|---:|
| 2 | 4 | 0.923107 | 285 | 216 |
| 3 | 8 | 0.917163 | 750 | 464 |
| 4 | 16 | 0.872430 | 1,741 | 507 |
| 6 | 64 | 0.920342 | 8,678 | 1,159 |
| 8 | 256 | 0.919752 | 45,793 | 4,582 |
| 10 | 1,024 | 0.872171 | 220,768 | 24,240 |

All cases fit the default limits. The results support bitwise proofs on whole
words. They give no bound for carry chains, rotations or full ciphers.
