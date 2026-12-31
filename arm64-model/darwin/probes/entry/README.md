# What arrives at a Mac program's entry point?

On Apple silicon, run `python3 probe.py` in this directory with native Python
and the Xcode command line tools installed. It builds four temporary programs
and checks the signature and six instructions in each before running it.

[Apple's ARM64 ABI](https://developer.apple.com/documentation/xcode/writing-arm64-code-for-apple-platforms)
requires 16-byte stack alignment and reserves X18. The ordinary path in
[Apple's published dyld](https://github.com/apple-oss-distributions/dyld/blob/fd8d0c4d52320ebf64db34f3cb280310d905c5ae/dyld/dyldMain.cpp#L1461-L1464)
passes the argument count, argument vector, environment and Apple vector to
the program. The probe checks the first three arguments. It leaves X18 alone.

Before creating a frame, the assembly saves SP in X3 and preserves the
incoming X19, X20 and X27 in temporary registers. It then executes the six
instructions under test. X19 and X20 must receive X1 and X2. Adding the
entry offset to X27 must give the address of the first of the six instructions.
The four leading instructions move this block by 16 bytes, so X27 in this
probe is relative to the block, not the probe's own Mach-O base.

For a separate check against the loader, the C helper subtracts the address
of `_mh_execute_header` and the 16 bytes of register saves from the address of
the first instruction under test. The driver requires the result to match
the entry offset read from the probe's on-disk LC_MAIN. This checks where
the loader entered the probe. The recovered X27 still refers to the relocated
block, so it need not equal the probe's image header.

The C helper compares the incoming vectors with the process APIs and checks
the argument and environment contents, null terminators, SP alignment and
stack bounds. The driver checks the counts against the requested launch.
Each block runs with the default stack and a request for 32 MiB, with one
or four arguments and zero or two environment entries. This gives 16 launches.

## Observations

On 28 December 2026 all 16 launches passed on one Apple silicon Mac with
macOS 27.0.1 (26A434) and Apple clang 21.0.0 (clang-2100.5.3.3). Each of the
four executables reported a measured entry offset of 0x460. The driver prints
the OS build, architecture, compiler version and SHA-256 of each source.

For each executable, the driver also checked that a wrong stack request, a
four-byte shift in the expected entry and a modified copy of the signed file
were rejected. Only codesign reads that copy. A fifth probe reported SP
minus eight without changing SP itself and the helper returned the expected
alignment error. These 13 controls passed.

The six words matched
the instructions at the following offsets from the start of two images.

| Image | LC_MAIN offset | SHA-256 |
| --- | --- | --- |
| [Stage-a compiler](https://github.com/rattle-foundation/rattle/actions/runs/52203401828) | 0x9005c | `0ed91e370aab1cae09774f27a8dbc8db6ccfc3412e4aacaa99b9107523b0379f` |
| Two-byte file sum built for [#459](https://github.com/rattle-foundation/rattle/issues/459) | 0xc314 | `a2418800b6c75c3bc1728bbab0edb35382a0efb817b25e79ba39bd6d7e861081` |

To repeat the comparison on any host with both original files, run
`python3 probe.py --match STAGE_A FILE_SUM` with their paths. This verifies
the recorded hashes, reads LC_MAIN, checks the offset and prints all six
words. For each image it flips each of the 192 instruction bits separately
in memory and requires the comparison to fail each time. This exercises the
word comparison only. It does not test execution of changed instructions.

Neither image is required to run the probes. The driver compares its own
linked instructions with the recorded words. It does not run either full
image or check the subsequent relocation and vector walks. The observations
support an entry assumption on this machine. They cannot establish it for
every OS version or give a minimum amount of available stack.
