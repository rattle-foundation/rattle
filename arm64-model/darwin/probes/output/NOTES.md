# Run 4 on the Mac

- Started 2026-12-25 06:01 UTC, on an Apple M5 Pro, macOS 27.0.1 (26A434), Apple clang 21.0.0 (clang-2100.5.3.3). See versions.txt.
- `shasum -a 256 -c SHA256SUMS` in the source folder, before the run: all four files OK.
- `run.sh` was run once, unchanged, from a shell script, in a scratch folder with the sources in its subfolder `probes` and `P=probes`, as in run 3. **Not in a debugger**: no lldb or other debugger started the programs or was attached to them.
- **No interposed libraries**: the environment of the run had no variable whose name starts with `DYLD_`, and none for malloc stack logging or zombies. `otool -L` names only /usr/lib/libSystem.B.dylib for both programs.
- After the recorded run I ran each program once more with `DYLD_PRINT_LIBRARIES=1`, only to list what is loaded. Everything but the program itself comes from /usr/lib (images-extra.txt). The list there leaves out what comes from /usr/lib. I removed the probes' own output of those two runs from it, so p2.txt and p3.txt are from the recorded run alone.
- System Integrity Protection was on. The other programs on the machine were busy (compiler builds).
- Both programs built without a message and ended with 0 (status.txt, build.txt).
- p2.txt and p3.txt are byte for byte the same as in run 3.
- By reading, `probe_syscalls_call.S` is right for Apple's ABI: the frame is kept and the stack stays 16-byte aligned, `mode` lies on the stack where a variadic argument belongs, X0 is returned as it came, and X18 and the callee-saved registers aren't touched except X29, which is restored. I ran no test of that.
