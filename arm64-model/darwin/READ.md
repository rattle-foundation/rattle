# Returning reads on Apple silicon macOS

The trusted row is `ssize_t read(int fd, void *buf, size_t nbyte)`, imported as
`_read`. X1 points to the destination and X2 holds its capacity. This contract
describes one call that returns. It gives no progress guarantee and makes no
claim about the file position or which file supplied the bytes.

## What the caller assumes

Assume a single-threaded process with no user signal handlers and no
interposition. The symbol resolves to Apple's libSystem. The processor
model stops at the external call. The caller meets the alignment and
stack obligations in `Requires`, with enough usable space below SP for
the call. The caller supplies a writable buffer of X2 bytes at X1,
disjoint from code, library-private memory and the callee's stack window.
The end of the buffer is at most 2^64 in natural-number arithmetic.

The trusted claim is that, under these assumptions and `ReadRequires`,
a returning call satisfies `ReadReturn` for some reply. The first structure
checks alignment, stack arithmetic, the buffer end, byte presence and
separation from library memory and the stack window. It checks the four
errno addresses too. Write permission, separation from executable code and
lack of backing aliases remain external assumptions.

`ReadReturn` extends `CallContract` with continued presence of the destination
and errno bytes. Presence permits new values. On either return path, changes
to modeled memory are confined to the following regions.

- the requested buffer [X1, X1 + X2),
- the stack window [SP − space, SP),
- the fixed library-private region, including the thread's `errno` cell.

All other modeled bytes retain their values. This requires excluding
backing aliases and external changes that could alter bytes outside those
regions. Disjoint virtual addresses alone cannot guarantee this. See
[CLAIM.md](CLAIM.md) for the separate frame of a write call.

Only the returned prefix of a successful read has specified contents.
The remaining bytes of the request may change even on a short read.
On error X0 is all ones. Assume the four bytes of the thread's `errno`
cell are mapped and readable without wrapping and hold a positive error
number within the chosen bound. The model's default zero for absent bytes
cannot establish that mapping.

## What Lean derives

`read_success` gives a single payload of exactly the returned count, bounded
by the requested capacity and representable as a nonnegative signed 64-bit
result. Each payload byte must be present in the returned memory.
`read_prefix` connects these bytes to A64 byte loads given the arithmetic
bound. `read_bytes` derives that result from the two read-specific structures.
`read_success_example` admits a short read with a changed suffix and
`read_error_example` admits a failure with errno 9 in library memory. A zero return supplies
one empty payload. It can also occur for a zero-size request. The contract
does not infer end of file. The read contract does not impose an INT_MAX bound. The existing
[oversized request](probes/output/p2.txt) returned EINVAL on one Mac.
This observation alone does not require every oversized request to fail.

`read_outside` applies on success and failure. `read_canary` specializes it
to the natural number immediately beyond the request when it is outside
the stack window and library region. Using this as an actual guard byte
also needs a mapped address strictly below 2^64. `short_read` constructs a one-byte
success for a four-byte request. `wrong_length`, `wrong_byte` and
`excess_count` reject inconsistent replies. These are properties of the
contract. They do not verify libSystem itself.

## Reproduce the observations

From this directory on a Mac, run the following in a shell.

```sh
tmp=$(mktemp -d)
cc -arch arm64 -std=c11 -O2 -Wall -Wextra -Werror probes/probe_read.c -o "$tmp/probe"
"$tmp/probe"
```

The six cases on the M5 Pro on 28 December 2026 (macOS 27.0.1, build 26A434, Apple clang 21.0.0) covered an empty nonblocking pipe, a zero-size
request, a three-byte read containing an embedded zero, a full eight-byte
read, end of stream and an invalid descriptor. The guards immediately before
and after the requested range survived. For the empty request the probe
also checked all ten initialized bytes.
These observations concern the supplied pipe and invalid-descriptor cases.

This C probe does not measure raw return registers, preservation of X19
through X29, SP, the stack window or the address of the errno cell. It
does not establish the memory permissions or the absence of backing aliases.
It runs separately from the earlier write probes.

Source SHA-256 `ff06a8e8ba03df84ec1892f4b252f0213b1745f4127df9ba27aa0a353a622740`

```text
requested=8 returned=-1 errno_on_failure=35 guards=ok
requested=0 returned=0 errno_on_failure=0 guards=ok
requested=8 returned=3 errno_on_failure=0 guards=ok
requested=8 returned=8 errno_on_failure=0 guards=ok
requested=8 returned=0 errno_on_failure=0 guards=ok
requested=8 returned=-1 errno_on_failure=9 guards=ok
PASS 6 cases
```

## A linked caller

`Darwin.Write.stage_read` in [Stage.lean](Darwin/Write/Stage.lean) uses the shared
instruction proof with the read import slot. The 220 bytes starting at file
offset `0xa89c10` in [the same compiler](WRITE.md#reproducing-the-fixture)
equal the write fixture with byte 25 changed from 3 to 2. The low offset
instruction then selects the slot at image offset `0x3714010`.

The caller excludes the whole requested output range from the saved frame,
translation table and errno accessor slot. The library is still allowed to
change the requested buffer, even on error. The proof reuses the common return
path by projecting the register and memory facts onto a weaker frame guarantee
that excludes this buffer. The request cap supplies the numeric bound for
that projection. No write call is assumed to occur. The read reply separately
ties the count to the payload, and the four success instructions preserve
the returned memory. The failure path uses the same errno accessor assumptions
as the write proof. The example `demo_read_byte` supplies a synthetic library
reply of one byte for a request of ten and checks the byte at the caller.

For every successful reply meeting `ReadReturn` at an entry meeting
`ReadRequires`, `read_caller` carries the byte loads through the return
instructions. The entire capped destination stays mapped. Only the reported
prefix has specified values. The example supplies both premises, including
the initial mapping of the destination and the private errno cell.
From the same call state, `demo_read_error` changes the first buffer byte
from 0 to 99 on failure and follows errno 60 through the accessor to −110.
The caller must ignore the buffer contents on that path.

`wrong_read_slot` rules out the write fixture as a read image at the same
address by comparing byte 25. It cannot detect a loader that binds the wrong
symbol at the correct address. The binding remains an assumption.

The two stubs share a signed error convention. For table indices 1 through
107 the translated number is in 1 through 131. Above the table the stub
negates the original number. Given a host bound of at most 4095,
`restored_error_band` puts the caller's signed X0 in −4095 through −1,
the range expected by [the library](../../rattle/library/std/src/os/linux.rt).
A synthetic error 4096 falls outside that interval. This bounds the value
without asserting that every translated number has the right meaning.
