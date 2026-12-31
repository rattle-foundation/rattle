# The linked Darwin write stub

[Issue #459](https://github.com/rattle-foundation/rattle/issues/459) asks how a caller can rely on a macOS library call.
Start with `Darwin.Write.stage_write` and `LoadedStage` in [Stage.lean](Darwin/Write/Stage.lean).
Run `lake build` in `arm64-model`. The default build includes the examples and the axiom check.

## What the caller gets

1. [Entry](Darwin/Write/Entry.lean) proves that eleven instructions reach the target in the write slot. The descriptor and buffer pointer arrive unchanged. X2 is the smaller of the requested count and `0x7ffff000`. The stub reserves 16 bytes for X29 and X30.
2. [Success](Darwin/Write/Success.lean) proves that a returning success takes four more instructions. For every permitted success reply, the proof derives that the list of output buffers is empty. X0 contains the count, which can be zero or smaller than requested.
3. [Failure](Darwin/Write/Failure.lean) proves that a returning error takes seven instructions to reach the errno accessor slot. After that call returns, the stub reads four bytes. For Darwin errno 1 through 107 it returns the negative of the corresponding table byte in ten instructions. Above 107 it skips the lookup and returns the original errno negated in six instructions.
4. Both cases restore SP, X29 and X30 and return to the original X30. The counts exclude the library bodies.

[Examples](Darwin/Write/Examples.lean) constructs two executions with synthetic call targets. One returns three bytes for a ten-byte request. The other turns Darwin errno 60 into −110. The example stack allowance of 4096 bytes is a model input. No measurement establishes a sufficient allowance.

## Assumptions

The theorem uses the [write contract](CLAIM.md) for a returning call. It assumes aligned SP and a nonwrapping stack window. The register values are parameters. Lean checks the alignment and arithmetic requirements. Real mapping, permissions and buffer validity are caller obligations.

`LoadedStage` assumes the extracted bytes are present in both instruction and data memory, with clearance below the stack. Library-private memory must exclude the saved pair, the translation table and the accessor slot. The proof derives the preservation it needs across the write. The two branch destinations are slot contents. Identifying them with the right library functions depends on X27 and dynamic linking.

The second call has a separate assumption, `ErrorReturn`. It must return the pointer to the four-byte errno cell, preserve its value, preserve SP, code and the frame, and resume at the saved link address. The caller theorem separately requires that the accessor preserve the translation table. The cell must fit without address wrap. The table specifies a byte translation. Its agreement with every Linux error convention is a separate question.

The stage-a fixture uses `Shape.compact`, with the restore pair at offset
212. The separate [file-sum build](https://github.com/rattle-foundation/rattle/pull/858#issuecomment-8140112243)
uses `Shape.wide` at its two write sites, with the restore pair at offset
332. Only the compact layout is covered by `stage_write`.

## Reproducing the fixture

The [stage-a artifact](https://github.com/rattle-foundation/rattle/actions/runs/52203401828) at commit `8cc538d14bfc59c5025af548e5267cbf1f12fade` contains two copies of the same 220-byte stub. The preferred addresses are `0x1000b46b4` and `0x1000f9f20`. With the extracted executable in the current directory, compare it to the fixture from `arm64-model/darwin` using Python 3.

```python
from hashlib import sha256
from pathlib import Path

image = Path("rattle").read_bytes()
assert sha256(image).hexdigest() == "0ed91e370aab1cae09774f27a8dbc8db6ccfc3412e4aacaa99b9107523b0379f"
source = Path("Darwin/Write/Stage.lean").read_text()
values = source.split("def stageBytes : List (BitVec 8) := [", 1)[1].split("]", 1)[0]
fixture = bytes(int(v) for v in values.split(","))
assert len(fixture) == 220
for offset in (0xb46b4, 0xf9f20):
    assert image[offset:offset + 220] == fixture
```

The independent reference is the `LINUX_ERRORS` literal in [ethaenall's reader](https://github.com/rattle-foundation/rattle/blob/5dcec99d13d120b6e7ddcb4f6737576e8f47418e/arm64-model/oracle/map_errno.py) from #842. Lean compares the fixture with the encoded instructions and the entire reference. Changing just byte 152 from 110 to 109 must fail both `image_match` and `word_match`. The extraction and symbol bindings are external checks. The theorem does not quantify over other compiler builds.

## Returning an error in the wide file-sum example

`Darwin.Write.Wide.file_sum_return` starts 72 bytes into the 340-byte
stub, just after the errno accessor returns. For an errno below 2^31,
the model takes 12 instructions for numbers 0 through 107 and seven
above that. The first path reads a little-endian halfword. The second
adds 1024. Both negate the result and restore SP, FP and LR before
returning to the saved address. The [reference](https://github.com/rattle-foundation/rattle/blob/9c4bdb2a9d4b169de7461d7a6522485fc3a4d9fa/tools/library/test_darwin_numbers.py)
uses a dash for numbers without a Linux counterpart. Those get 1024
plus the number even when they occur inside the table. Zero maps to zero.

To compare the two sites in the [file-sum image](https://github.com/rattle-foundation/rattle/pull/858#issuecomment-8140112243),
run this from `arm64-model/darwin` with the executable as `file-sum`.

```python
from hashlib import sha256
from pathlib import Path

image = Path("file-sum").read_bytes()
assert sha256(image).hexdigest() == "a2418800b6c75c3bc1728bbab0edb35382a0efb817b25e79ba39bd6d7e861081"
source = Path("Darwin/Write/Wide.lean").read_text()
values = source.split("def tailBytes : List (BitVec 8) := [", 1)[1].split("]", 1)[0]
tail = bytes(int(v) for v in values.split(","))
assert len(tail) == 268
for start in (0x18be4, 0x1c6c0):
    assert image[start+72:start+340] == tail
```

This comparison is external. The theorem assumes the packed bytes in
the instruction view and the 216 table bytes in data memory at return.
The two views are separate. Preserving the errno cell and saved frame
alone would let the accessor change a table entry. The caller supplies
the pointer, readable errno value, address bounds and aligned saved
frame. The theorem leaves loading, the preceding calls and other
registers and memory effects open.

## When the imports move

The second placement moves the read, write and errno accessor slots
together by 16 KiB. The two MOVZ instructions change at byte offsets
26 and 54 in each stub. The table and the rest of the instructions stay
the same. The read stub itself has three different file offsets.

| stage-a compiler | Read offset | Read slot from the image base | SHA-256 of the executable |
| --- | --- | --- | --- |
| [#833](https://github.com/rattle-foundation/rattle/actions/runs/52203401828) | 0xa89c10 | 0x3714010 | `0ed91e370aab1cae09774f27a8dbc8db6ccfc3412e4aacaa99b9107523b0379f` |
| [#892](https://github.com/rattle-foundation/rattle/actions/runs/52285486165) | 0xa8a76c | 0x3718010 | `929f5a9d74ca241568fea678241aca9b4d9eb686834f69d07ce5db8f23d6a2c4` |
| [#906](https://github.com/rattle-foundation/rattle/actions/runs/52285648084) | 0xa8b490 | 0x3718010 | `6f6000e364bf01164691884e065a9d0fcd79b599889695402ff9ee1935cb396b` |

The write slot is eight bytes above the read slot and the errno accessor
slot eight below it. Both write offsets stay at 0xb46b4 and 0xf9f20.
Check the executable hashes separately. From `arm64-model`, run

```sh
lake build
lake env lean --run darwin/probes/io_placement.lean /path/833/rattle /path/892/rattle /path/906/rattle
```

For each site the probe compares all 220 bytes. It also requires rejection
of the other operation, the other placement, a truncated slice and a change
to the low bit of each byte in turn.

`matched_sections` assumes that instruction fetch and data memory agree
with the supplied slice. With those assumptions a successful comparison
gives the instruction sections and the data mapping used by the proof.
The slot bindings, stack clearance and library behavior still need their
own justification. The comparison alone says nothing about the rest of
the image or which code runs. The halfword table in #717 is outside these
two byte-table placements.

### From a file slice to a returning call

Given a matching slice, `install` models placing the same bytes in the
instruction and data views at a supplied PC. It packs the 55 instruction
words once. `install_io` establishes the `LoadedIO` premise and preserves the
values read through both import slots. The caller shows that the slots
are disjoint from the slice. `install_read` and `install_write` then apply
the existing success and error contracts.

`entryFits` requires four-byte PC alignment and room for all 220 bytes. For
reads it also checks that the entire requested output range fits and misses
the slice, even if the call will cap the count. An empty range may start
inside the slice. The remaining stack, slot and library exclusions are
premises. Code and memory are separate in the model. The caller still has
to justify the actual mapping and permissions, register values, callee
identity and host behavior. This does not establish a property of dyld.

The placement probe starts with empty code and distinct synthetic import
pointers. At each site it checks six counts, including both sides of the
cap. Each count gets simulated replies for zero and for errors 60, 107
and 108. Counts above one also get a short result of one, with a byte
written for a read. The probe tests the instruction paths. It does not
check the simulated replies against the host contract.
