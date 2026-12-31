# From the entry prefix to main

`Darwin.EntryPath.sound` proves what follows when `enter` accepts a
starting state. It joins the first six instructions to the rest of the
run up to the first library request. On these two images that span includes relocation and
the two vector walks. The theorem checks endpoints and requests. It
does not count loop visits or rule out an earlier visit to main. The checker requires a request for a 44-byte anonymous
mapping. After a scripted success it runs 69 instructions to the request
to ignore SIGPIPE. With a second scripted success, eight more steps reach
the first word of main. The checker stops before executing that word.

| Image | Entry offset | Steps to mmap | Main offset | Link at main |
| --- | --- | --- | --- | --- |
| stage-a | 0x9005c | 22534 | 0x90000 | base + 0x9028c |
| file sum | 0xc314 | 124 | 0xc000 | base + 0xc544 |

The two layouts have 2496 and 6 relocation rows respectively. Each
additional row costs nine model steps. These counts are specific to this
example with argv containing only "sum" and an empty environment.

The checker requires the main PC, first instruction word, link, recovered
image base in X27, zero X26 and X29, and unchanged aligned SP with room
for the 30 MiB subtraction in X28. This last condition is arithmetic.
It does not establish that the stack memory is mapped. All 28 bytes
of the expected pointer and string data and all 48 bytes of the six
bounds must be present and equal to their expected values. A missing
zero byte fails these checks. They describe final memory, without a
claim that every byte was stored during the trace or that all other
memory was preserved.

`Darwin.EntryPath.replay_sound` ties that trace to the supplied byte array.
It starts the model from that array and requires all four little-endian
bytes of the first instruction of main at the selected file offset.
This check uses fixed offsets and assumes the mapping described below.

For the file sum, `from_main` joins this result to the startup path
in `Darwin.Stream.Evidence` for the same bytes. The first eight of the
3038 steps after the signal reply reach main. The remaining 3030 start
from that exact state and reach the next mapping request. The rest of
the path reaches the same read request. This requires both results.
Reaching main alone gives no guarantee that the read will happen.

## Reproduce

Use the [stage-a compiler](https://github.com/rattle-foundation/rattle/actions/runs/52203401828)
from the entry probe and the addition image from [the file sum](FILE-SUM.md).
From `arm64-model`, with Lean 4.33.1, run

```sh
python3 darwin/probes/entry/probe.py --match stage833.bin good.bin
lake build
lake env lean --run darwin/probes/entry_path.lean stage833.bin good.bin
```

The Python command checks the hashes and entry words. The Lean probe
checks sizes and reads both files as data. It checks the endpoint and
removes each of the 76 output bytes separately to test the byte checker.
For each image the probe checks four truncations of the destination
word with the byte checker and flips a bit in each byte separately
through the replay interface. It also alters six instruction words in
separate copies of the file sum
and requires each replay to fail.

## When the bounds table moves

The compiler from [#892](https://github.com/rattle-foundation/rattle/actions/runs/52285486165)
still starts at 0x9005c. Its six bounds words moved from offset 0x3725090 to
0x3729090. Reusing the first compiler’s address would check the wrong bytes.

`Darwin.EntryLayout.layoutReplay` reads the file offset and size of
`__DATA`. Their sum gives the start of zero-filled storage for these images.
The [backend](https://github.com/rattle-foundation/rattle/blob/19046324b0737ab402b1e46af5ccc1bef3a8b581/rattle/compiler/backend/arm64/src/lib.rt#L699-L704)
places 4208 bytes of settings and 32 bytes of signal data before the table.
The check compares the resulting offset with the two immediate fields in
the instructions that form X14. It checks the following ADD too.

If replay succeeds, `checked_sound` gives the entry trace and the first
word of main. `bounds_agree` places all 48 bytes in the declared zero-fill
range and ties their contents in the final modeled memory to the same
offset as the instruction fields. The checks use fixed command positions
and instruction offsets. They assume the preferred base and the same two
host replies as before. They do not validate arbitrary Mach-O files or
establish that the loader maps these ranges.

Keep `stage833.bin` and `good.bin` from the preceding example. Use the
`rattle` file in the second run’s stage-a artifact as `stage892.bin`.
To rebuild either compiler after the artifact expires, follow the
[Linux build recipe](https://github.com/rattle-foundation/rattle/pull/871#issuecomment-8143029942)
in separate fresh source trees. For the second build use
`19046324b0737ab402b1e46af5ccc1bef3a8b581` for both the checkout and
`COMMIT`. Check the original two images as above, then run

```sh
echo '929f5a9d74ca241568fea678241aca9b4d9eb686834f69d07ce5db8f23d6a2c4  stage892.bin' | shasum -a 256 -c -
lake env lean --run darwin/probes/entry_layout.lean good.bin stage833.bin stage892.bin
```

## Which instructions wrote the table?

An endpoint check alone can succeed when a slot already contains the
expected bytes. The optional `Darwin.EntryStores.fused` replay checks
six stores on the path from the mapping reply to the signal request.
It uses the same entry steps for the store checks and the endpoint.
`fused_eq` relates the result to checking the stores separately and
then running the layout replay.

For an accepted replay, `all_slots` gives a step for each of the six
slots. At that step the fetched instruction decodes as a 64-bit store
through X14. The model writes the expected word to the slot and
preserves all bytes outside that slot for that step. This makes no
claim about other instructions' writes or how often a slot is written.

Using the images above, run

```sh
lake env lean --run darwin/probes/entry_stores.lean good.bin stage833.bin stage892.bin
```

For each store in the file sum, the probe substitutes a NOP and pads
the input through the table. With zero padding the endpoint check
fails. With the missing word prefilled it passes, while the store
check still fails. These are synthetic inputs to the raw memory model.
The probe never executes the modified images on the host.

## Scope

The probe uses a synthetic initial state, a fixed image base of
0x100000000 and fixed fetch windows. The compiler window runs
from main through the exit tail. The file sum reuses the full window
from `Darwin.Stream.init` (offsets 0xc000 through 0x2bfff). Data
memory is separate. Imported addresses are raw file tokens. The
checker assumes the mappings, permissions and simulated register
effects. The model can read absent bytes as zero outside explicit
presence checks. It does not prove that every relocation is correct,
that the loader or libSystem implements the model, or that other
arguments, layouts, library replies or startup failures are covered.
Acceptance of these images is tested by evaluation. The theorem is a
conditional statement about accepted runs, with no source-level claim.

## When the relocation count changes

A larger relocation table can move the mapping call beyond the fixed
step count even when the entry point and the stores stay the same.
Run the optional probe with the file sum first and any compiler images
after it, from the model directory.

```sh
lake env lean --run darwin/probes/entry_search.lean pair_sum rattle
```

After the six prefix instructions, the probe uses the bounded search
from Darwin.StartupSearch. The first missing instruction must match
the mapping request. A search limit of n allows fewer than n steps
because observing the boundary takes one unit. The file sum therefore
needs 119 units for 118 steps. The probe allows 32768 for the compiler.

Darwin.EntrySearch.sound gives a modeled trace with a witness for the
number of steps. The six stores still have to execute. The all_slots
theorem gives their values and preservation outside each slot.
The preserves theorem keeps every successful fixed replay with its
exact final state given enough search fuel. All other layout checks,
the initial mapping and the scripted host replies stay in place.
Failure can mean the budget ran out. Success makes no claim about the
loader or the behavior of main.
