# Darwin entry tail

At [Foundation 8cc538d14b](https://github.com/rattle-foundation/rattle/tree/8cc538d14bfc59c5025af548e5267cbf1f12fade), the ARM64 entry in `runtime.rt` calls main,
calls IMP_EXIT, then emits BRK 0. In Mach-O the import named `_exit`
denotes C `exit`. The immediate C `_exit` would have two leading underscores.

The post-#833 stage A image used here has SHA-256
`0ed91e370aab1cae09774f27a8dbc8db6ccfc3412e4aacaa99b9107523b0379f`.
At file offset 0x9028c, the six words in Darwin.Exit.linked match the
image. The import slot at image offset 0x3714000 binds to libSystem/_exit.
Recheck both the instructions and the binding for any new image.

Given the loaded code and slot binding, transfer proves five A64 steps
to the supplied destination, preserving X0, SP, code and memory. LR points
at the BRK word. The proof stops before executing library code.
The caller must supply a valid ABI state, the image base in X27 and the
correct library binding. The binding premise compares a word value.
Since the A64 model reads missing bytes as zero, it cannot by itself
establish the presence of all slot bytes. The separate `demo_status`
witness supplies all eight bytes at the preferred image base, reaches a
synthetic target and admits normal status 42 while ruling out 43. We assume the C service takes W0, never returns
and on normal completion supplies the low byte to the waiting parent.
The `outcomes` theorem preserves the service predicate in both directions
for each possible outcome. The status theorem relates a normal completion
to the original X0.
It gives no guarantee of termination, callback behavior or successful I/O.

## Native check on Apple silicon

From this directory run

```sh
cc -arch arm64 -std=c11 -O2 -Wall -Wextra -Werror probes/probe_exit.c probes/probe_exit_call.S -o ./probe_exit
./probe_exit
```

Each child sets a synthetic base for a real C exit pointer and executes
the six-word tail. Its parent checks normal termination, the status byte
and an atexit marker. The immediate-exit control must omit the marker.
This exercises the isolated sequence with the host library. It does not
run the entire stage A image or validate the dynamic loader.

## Returning from main

In the same stage-a image, four words at 0x9027c call the function at
X27 + 0x90000 and put the address of the exit tail in LR. The five
words at 0x90048 keep the low byte of X0, reload X19 and X20, reset SP
from X29, restore the frame pointer and LR, and return. The next five
instructions take that byte to the exit service.

`linked_return` connects those two stretches through the saved link.
It assumes the body reaches the epilogue with unchanged code and X27,
an aligned frame pointer, the original link at X29 + 8 and the resolved
exit slot. It proves neither the execution of the body nor the origin
of the value in X0. The epilogue result and the normal status depend
only on its low byte. An interrupted or diverging exit need not
produce a status. The model's zero default for missing bytes still
applies, so a word equality alone does not establish mapping.

`frame_result` supplies a synthetic frame and status 42. In `bad_frame`,
changing X29 by one makes the load through SP fail.
