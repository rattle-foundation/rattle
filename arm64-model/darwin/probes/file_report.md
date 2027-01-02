# Check one file sum on arm64-macos

Does a particular linked image acknowledge exactly the expected bytes
when the modeled read supplies this pair? Run from `arm64-model` with
Lean 4.33.1, Python 3 and [the two example images](../FILE-SUM.md).

```bash
lake build
printf '\377\377' > pair.bin
printf '510\n' > expected
python3 darwin/probes/file_report.py good.bin pair.bin expected
python3 darwin/probes/file_report_controls.py good.bin mutant.bin
```

The first command after setup checks one case. The second checks both
fixture digests and runs the controls. Neither executes a supplied image.
Use regular files. The driver reads at most one byte past the limits of
1 MiB for the image, two bytes for the input and four for the expectation.
The Python driver refreshes the Lean imports and axiom check. It labels
the result with the image SHA-256, input and expected bytes in hex, using
the same snapshots it passes to Lean. The Lean helper alone is an internal
protocol. Use the Python command to obtain a result.

| Model result | Exit | Meaning for this input |
| --- | --- | --- |
| MATCH | 0 | The validated line is the sum and matches the expectation byte for byte. |
| WRONG EXPECTATION | 1 | The validated line is the sum but differs from the supplied expectation. |
| WRONG SUM | 1 | The validated number differs from the sum, even if the expectation predicts that number. |
| INCONCLUSIVE | 2 | No validated output is available, or the input or tool failed. |

Read the labeled line and exit status together. Require MATCH and exit
zero for success. Require WRONG SUM or WRONG EXPECTATION and exit one
for a mismatch. A failed search alone can never produce WRONG SUM.
Treat crashes, interrupts, missing lines and conflicting results as
inconclusive. A crash can also exit one.

## What the model checks

[FileResult.lean](../Darwin/FileResult.lean) reads up to four requested
bytes at the first write. It treats the parsed decimal as a candidate.
It rechecks the exact decimal format and LF, validates the command walk
and replays all positive splits. `observed_iff` ties this computation to
the existing verifier. `observed_writes` identifies the acknowledged
bytes for every such split, including for a wrong sum. `classify_sound`
separates the four cases. For WRONG SUM, apply
[verify_sound](../Darwin/Commands.lean) to the constant function returning
the validated number to obtain the trace to the exit request.

In the runtime tests, the addition fixture cut to 128 bytes is
inconclusive. For ff ff, the XOR fixture has validated output 30 0a,
so the sum check fails.

In [FileReport.lean](../Darwin/FileReport.lean), `input_order` follows
the two bytes through EOF and close in a successful sum replay.
`report_iff` identifies the accepted pairs and their decimal output.
By `all_splits`, every positive split covering a reported sum reaches
an exit request with argument zero. `full_write` supplies one such split.
If the exit service completes normally the status is zero. `reject_wrong`
rules out a different line for that pair.

The [file-sum assumptions](../FILE-SUM.md#limits) apply, including the
initial state, raw import targets, instruction model and scripted host calls.
The adapter, hashing, file reads and Lean runtime are outside the theorem.
There is no proof of source correspondence, acceptance on other inputs,
native execution, termination or delivery of the output by the OS.

For ff ff the XOR program fails the sum check. For 01 02 it also produces
3 and LF. Agreement there is evidence about one input only. This probe makes
no claim about the compiler verdict.

## Require the actual addition

To check more than output agreement, use the unoptimized FILE-SUM example
and run the probe with the extra option before the paths.

```sh
python3 darwin/probes/file_report.py --require-add good.bin pair.bin expected
```

[FileKernel.lean](../Darwin/FileKernel.lean) checks the arithmetic of
`(a as u16) + (b as u16)` for two unsigned bytes. In the model, `computes`
proves the five fetched instructions return the natural sum in X0 for
all incoming register values, using the low bytes of X0 and X1. In
particular 255 plus 255 gives 510 with no wrap.

The surrounding replay still checks one input. Starting at the buffer
handoff and counting from zero, [FileOperands.lean](../Darwin/FileOperands.lean)
checks the two LDRB instructions at steps 43 and 104. They must address
the file buffer and the next byte, in order. Between loads the first
byte lives in X24. The checker follows both calls and checks each
instruction for writes to X24 or the two input bytes. It derives X0
and X1 at step 115 from these loads and the register copies. Replacing
either load with a constant can give the right sum for 01 02 but
fails this check. The five arithmetic instructions start at step 115.
It continues from that execution to the first write, using the computed
X0 as the number to validate. By `follow_sound` the same image and input
also pass the output checker for that number.

With this option, require the ADD label as well as the result and status.
A missing path gives INCONCLUSIVE, even when the output-only check would
match. For example, the XOR image on 01 02 prints the same modeled line
but lacks this ADD. Other correct code sequences can also be inconclusive.
This checks values on a path. It does not prove that the formatter depends
on X0, that a particular source file generated the bytes, or that the
entire program works for all inputs.

The four standard-library tests run without linked images.

```sh
(cd darwin/probes && python3 -B -m unittest file_report_controls)
```
