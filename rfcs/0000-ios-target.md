**An ARM64 iOS Simulator library for Rattle**

- Status: Rattle project proposal under discussion. No IETF status or approval.
- Start date: 2026-12-29
- RFC PR: [#1296](https://github.com/rattle-foundation/rattle/pull/1296)
- Tracking issue: [#1160](https://github.com/rattle-foundation/rattle/issues/1160), part of [#34](https://github.com/rattle-foundation/rattle/issues/34)

# Summary

## Abstract

Build an **explicitly unproved static library for the ARM64 iOS Simulator** on an Apple silicon Mac. Swift calls a Rattle function through the C ABI to add two integers. The first test will both compare the result with Swift's sum in a Simulator app and refuse a macOS object with the same architecture and symbol. Device builds, signing and a runtime proof come later.

# Motivation

A Swift developer should be able to try a Rattle function without handing Rattle the app's startup, event loop or linker. Rattle already has [C exports](../rattle/compiler/backend/abi/ffi/README.md#callbacks-and-exports). Its [existing library path](../rattle/compiler/backend/abi/ffi/README.md#a-library) joins Rattle to a host image and runs initialization code. For this test Xcode needs an ordinary library it can link into the app itself.

The sum alone makes a poor platform test. On x86-64 Linux, Clang 21.1.8 compiled a C version of the sum with `-ffreestanding -O2` for `arm64-apple-ios17.0-simulator`, `arm64-apple-ios17.0` and `arm64-apple-macos14.0`. All three objects defined `_rattle_sum` and had the same eight bytes of instructions. Their Mach-O platform fields were 7, 2 and 1 respectively. With a minimum of 26.0 for both, the Simulator and macOS objects differed in one byte, the platform. This experiment checked only the object format, without an Apple SDK, Rattle or a running app.

# Guide-level explanation

For a library rooted at `src/lib.rt`, the proposed command is below. `$LIBRARY` is the folder of Rattle's own library crates. The current compiler has no such target, and `--crate-type` and `--ios-deployment-target` are new.

```sh
rattle build --unproved --target aarch64-apple-ios-sim --crate-type staticlib \
  --ios-deployment-target 17.0 --library-crates core \
  --crate-name rattle_sum --output librattle_sum.a \
  "core=$LIBRARY/core/src/lib.rt" rattle_sum=src/lib.rt,core
```

```rattle
#![targets("aarch64-apple-ios-sim")]

#[unsafe(no_mangle)]
pub extern "C" fn rattle_sum(a: u64, b: u64) -> u64 {
    a.wrapping_add(b)
}
```

Add the resulting `librattle_sum.a` to the app target's link inputs. Include this declaration in the app's [bridging header](https://developer.apple.com/documentation/swift/importing-objective-c-into-swift).

```c
#include <stdint.h>
uint64_t rattle_sum(uint64_t a, uint64_t b);
```

Swift can now call `rattle_sum(a, b)` with two `UInt64` values. [Rattle's `wrapping_add`](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/library/core/src/num/unsigned/arithmetic.rt#L13-L23) and [Swift's `&+`](https://docs.swift.org/swift-book/documentation/the-swift-programming-language/advancedoperators/) both keep the low 64 bits. Adding one to the largest value returns zero.

The build names the archive and effective target and says **built without proof**. A passing test gives evidence for the inputs and Simulator runtime tested. It gives no guarantee for other inputs or for a phone.

# Reference-level explanation

## Conventions and scope

The key words MUST and MUST NOT have their [BCP 14](https://www.rfc-editor.org/info/bcp14) meanings only in uppercase, as defined in RFC 2119 and RFC 8174. Normative text doesn't need them. In "Reference-level explanation" and "Soundness and the trusted base", every instruction, refusal and required test result binds the first milestone. The guide, the measurements and whatever is left for later are informative.

ABI means application binary interface. SDK means software development kit. `V` is the minimum iOS version of a build.

Statements about `main` were checked at `358577b81`, and those about the Mac port at `683d68b92`, the Mac branch on 2026-12-30. Check both again once the port has landed. Links to lines of source code name a commit or a release tag. Apple's web pages have no versions, and were read on 2026-12-30.

## Order of work

1. This RFC can be discussed now. [Alex plans to review it after 0.1.0](https://github.com/rattle-foundation/rattle/issues/1160#issuecomment-8196217389). No iOS release is scheduled.
2. Backend work for iOS MUST NOT start before the Mac port is on `main`. The changes collected in #1134 [are in the Mac branch](https://github.com/rattle-foundation/rattle/pull/1134#issuecomment-8197024188), `test/mac-joined-3`, merged one by one. That branch comes to `main` after 0.1.0.
3. After that merge and RFC acceptance, review target selection, SDK discovery and proof refusals first. Then add relocatable output and the archive together with both halves of the first test below. Keep the target unavailable until both pass.
4. Consider additional signatures and runtime calls separately. A device library needs its own build, app signing and tests on hardware. Packaging variants together and proving a runtime are independent later decisions.

## Which ARM64 ABI?

**The calling convention is the same on all three platforms.** For this fixed signature they use [Apple's ARM64 C convention](https://developer.apple.com/documentation/xcode/writing-arm64-code-for-apple-platforms) over [AAPCS64](https://github.com/ARM-software/abi-aa/blob/2026Q3/aapcs64/aapcs64.rst). Apple's page describes its platforms together and doesn't name the Simulator. What differs is the platform tag, the SDK, the processor that a compiler may assume and who calls the code.

| Destination | Apple tool target | SDK | [Mach-O platform](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/EXTERNAL_HEADERS/mach-o/loader.h#L1275-L1288) | [Clang's default processor](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/clang/lib/Driver/ToolChains/Arch/AArch64.cpp#L48-L67) | Who calls the code |
|---|---|---|---|---|---|
| iOS Simulator | `arm64-apple-ios<V>-simulator` | `iphonesimulator` | `PLATFORM_IOSSIMULATOR` (7) | `apple-m1`, with LSE atomics | Swift app in the selected Simulator runtime |
| iOS device | `arm64-apple-ios<V>` | `iphoneos` | `PLATFORM_IOS` (2) | `apple-a7`, without them | Signed app on the device |
| macOS | `arm64-apple-macos<V>` | `macosx` | `PLATFORM_MACOS` (1) | `apple-m1`, with LSE atomics | Native Mac process |

The platform decides what can be linked: LLD refused the macOS object above in a link for the Simulator. The sum has no atomics, so the processor makes no difference to it. The Mac port [uses LSE atomics by default](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/cli/src/arguments.rt#L143-L144), and a later device build MUST NOT take that default from it or from the Simulator.

The two arguments arrive in `x0` and `x1`, and the result leaves in `x0`. The caller imports a C declaration, so the entry uses no Swift calling convention. The entry MUST keep `sp` 16-byte aligned, leave `x18` alone, and preserve `x19`–`x29` and the low 64 bits of `v8`–`v15`. The [condition flags are undefined on entry](https://github.com/ARM-software/abi-aa/blob/2026Q3/aapcs64/aapcs64.rst?plain=1#L881-L883). A leaf may leave the caller's frame chain intact. Return to the caller on the same thread.

Across these platforms, the caller extends integer arguments narrower than 32 bits. Fixed stack arguments can take less than eight bytes and variadic arguments go on the stack. This pair of full-width scalars exercises none of those cases. Defer those signatures, aggregates, pointers, callbacks and unwinding. Target ordinary `arm64` only. [Testing `arm64e` pointer authentication](https://developer.apple.com/documentation/security/preparing-your-app-to-work-with-pointer-authentication) needs hardware.

## Which system calls may the library make?

The first library MUST NOT issue system calls or call external routines. The app and Swift runtime still use the OS. Apple [aims for binary compatibility at the level of its libraries and frameworks](https://developer.apple.com/library/archive/qa/qa1118/_index.html), not of system calls. On both iOS targets, exclude direct kernel traps, hardcoded syscall numbers and private entry points.

| Destination | Boundary for any later library call |
|---|---|
| Simulator | Use only public APIs available for the simulated iOS version in its SDK and runtime. [Simulator runs iOS user space over the Mac kernel](https://developer.apple.com/videos/play/wwdc2019/418/). A host symbol or a successful host file access grants no permission on a device. |
| Device | Check the device SDK and minimum iOS version separately. Calls run under the [app's sandbox and entitlements](https://support.apple.com/guide/security/security-of-runtime-process-sec15bfe098e/web). A file operation must account for access denial. Exclude child process creation even if it happens to work in Simulator. |
| macOS | The Mac port calls [113 functions of `libSystem`](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/backend/arm64/src/darwin.rt#L8-L122). Neither iOS target inherits that list. |

Four examples from the list show why each call needs its own decision:

- `clock_settime` is [prohibited on iOS](https://github.com/apple-oss-distributions/Libc/blob/Libc-1752.120.2/include/_time.h#L244-L247).
- The four `os_sync_*` calls [need iOS 17.4](https://github.com/apple-oss-distributions/libplatform/blob/libplatform-375.120.2/include/os/os_sync_wait_on_address.h#L38-L39), which is later than the 17.0 in the guide.
- `__getdirentries64` is private. Apple [has rejected a Mac app](https://github.com/golang/go/issues/30933) for using it.
- `fork` and `execve` [carry no mark for iOS](https://github.com/apple-oss-distributions/Libc/blob/Libc-1752.120.2/include/unistd.h#L469-L471), so a check of availability alone would admit them. Yet the [declaration of `system`](https://github.com/apple-oss-distributions/Libc/blob/Libc-1752.120.2/include/_stdlib.h#L227-L230) says that process spawning is unavailable on iOS.

The link can't make this decision. With Xcode 26.2, [each of the 113 names links](https://github.com/rattle-foundation/rattle/pull/1296#pullrequestreview-6563540072) for a minimum of 17.0, with the Simulator's SDK and with the device's. Only the headers say what is refused or is newer than `V`, and a Rattle build doesn't read them.

Before admitting a call on iOS, specify its ABI, availability, memory effects, errors, blocking and permission assumptions for each environment and test them there. The [contract of `_write` on macOS](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/arm64-model/darwin/CLAIM.md) shows how much one call needs.

## How the build finds Xcode and the SDK

1. Use the [active Xcode](https://developer.apple.com/documentation/xcode/configuring-command-line-tools-settings) selected by `xcode-select`, honoring a per-invocation `DEVELOPER_DIR` override. Building the library needs the Simulator SDK. Running the test also needs a compatible Simulator runtime.
2. Ask `xcrun` for `--sdk iphonesimulator` with [`--show-sdk-path` and `--show-sdk-version`](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/compiler-rt/cmake/Modules/CompilerRTDarwinUtils.cmake#L28-L64) in separate queries. Resolve `clang` and Apple's `libtool` with `--find` under the same selection. Run these queries without `TOOLCHAINS`, which can point `--find` at another toolchain (`man xcrun`), and report the paths found. If the caller supplies [`SDKROOT`](https://developer.apple.com/documentation/xcode/build-settings-reference), resolve its name or path and require the same SDK. Pass paths as individual arguments. Never construct an Xcode installation path or search for the newest SDK directory.
3. The build MUST take `V` from `--ios-deployment-target` or, if absent, `IPHONEOS_DEPLOYMENT_TARGET`. Never infer it from the SDK version. Accept one to three decimal numbers with dots between them, and treat a missing one as zero. If both sources are present they MUST agree numerically. The build MUST fail if `V` is missing or malformed, or if it is
   - below 14.0, the first iOS with an ARM64 Simulator, since Clang [raises a lower one to 14.0](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/llvm/lib/TargetParser/Triple.cpp#L2147-L2151) without a warning,
   - above `MaximumDeploymentTarget` of `iphonesimulator` in the SDK's `SDKSettings.plist`, which is 26.2.99 for SDK 26.2 (Clang takes a higher one without a warning), or
   - over 99 in its second or third number, which [Clang refuses](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/clang/lib/Driver/ToolChains/Darwin.cpp#L2511-L2516).
4. `rattle build` writes the SDK version in the object's `sdk` field, apart from `minos`, and archives the object with Apple's `libtool -static -D`. Without [`-D`](https://github.com/apple-oss-distributions/cctools/blob/cctools-1035.1.102/man/libtool.1#L244-L248) the archive's bytes can depend on the time and the user.
5. For the [test action](https://developer.apple.com/library/archive/technotes/tn2339/_index.html), the harness gives the same Xcode's `xcodebuild` the app scheme and a concrete iOS Simulator destination by ID. Its compiler driver selects Apple's linker and system libraries. The harness picks a `V` that this Xcode supports, passes Xcode's effective deployment setting to `rattle build`, and MUST verify that the object's `minos`, the app and the effective architecture and SDK agree with the request.

Test the option alone, the environment alone, equal values (`17`, `17.0` and `17.0.0`), conflicting values, malformed input, both absent, 13.0, 17.100 and a version above the SDK's maximum.

Report the requested platform and the failed lookup or conflicting value if a tool or SDK is missing, the minimum is refused or the selection disagrees. Test a developer directory containing spaces, a missing SDK, the Command Line Tools (where `--find clang` succeeds and `--show-sdk-path` fails), a device `SDKROOT` and a `TOOLCHAINS` that names another toolchain. The missing SDK and the device `SDKROOT` MUST fail without falling back to `macosx` or `iphoneos`. A missing destination leaves the run untested.

## Who checks what

| Component | Its duties |
|---|---|
| `rattle build` | Check the target, its support, the SDK and `V`. Compile the direct entry. Remove an archive that is already at the output path, and write one there only if the validator accepts it. |
| Archive validator | Read only the archive's bytes, the export's name, `V` and the SDK version. Check them in the order given under "The first test". It is a crate that `rattle build` calls, with a small program of its own for archives from elsewhere. |
| Test harness | Run the validator's program before Xcode, then the negative cases, the link, the checks of the linked app and the calls. |
| Xcode | Link the app. No requirement here relies on Xcode to refuse a wrong object. |

## What comes from the Mac port

Reuse the native compiler, ARM64 instruction selection and encoding, Apple C calling convention and Mach-O writing routines where the landed port supports them. The [Mac proposal](0000-macos-target.md) describes an executable. Several things that are right for it would be wrong here, and the Simulator target MUST NOT inherit them.

| Mac port | Simulator target |
|---|---|
| `verdict` [takes ARM64 targets](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/cli/src/arguments.rt#L757-L768) and [writes an executable](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/cli/rattle/src/proved.rt#L43-L62), with a note that no theorem covers its code | Every proof step refuses the target |
| For `#![targets]`, ARM64 [counts as `x86_64-linux`](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/driver/src/outputs.rt#L44-L52) | Has its own name, and a line that lists only `x86_64-linux` doesn't admit it |
| Writes [an executable](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/backend/arm64/src/macho.rt#L579-L585) that is [always tagged macOS 15.0](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/backend/arm64/src/macho.rt#L353-L362), with an empty symbol table | Writes a relocatable `MH_OBJECT` with the requested platform, minimum and SDK, and one external definition |
| Every function [checks `x28` and pushes a frame](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/backend/arm64/src/emit.rt#L3667-L3673), and exports go through a [trampoline](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/backend/arm64/src/runtime.rt#L4054-L4070) that finds thread state | The leaf has its own way of being emitted, with none of these |
| Calls are inlined [only with `-O3`](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/cli/rattle/src/proved.rt#L127-L142), which uses the original code if the optimizer fails | The export's calls are inlined at every level, and a failure is an error |

Leave final layout, startup, loading and any app signing to Xcode and the system. Do not copy the Mac entry point, process runtime or executable signature into the archive.

### Selecting the target

The target is `aarch64-apple-ios-sim`, and the file `NAME.aarch64-apple-ios-sim.rt` takes the place of `NAME.rt`. No other target's file stands in for it. A module that has a file for another ARM64 target and none for this one is an error, which is [the port's rule](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/syntax/expand/src/target.rt#L28-L42). As for the other targets, `cfg` has [the values that `rustc --print cfg` prints](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/syntax/expand/src/conditions.rt#L190-L197). These include `target_os = "ios"`, and `"sim"` for both `target_env` and [`target_abi`](https://github.com/rust-lang/rust/blob/1ed841bfe850a21e08e4daeba6f4d1da9d17f9cc/compiler/rustc_target/src/spec/base/apple/mod.rs#L105-L117), which the port leaves empty for every target. The compiler [doesn't ask for a new target everywhere](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/syntax/expand/src/target.rt#L6-L8), so go through the lists and comparisons named there by hand.

The root crate and its dependencies MUST support the Simulator explicitly. Carry the target through file selection, configuration, the mid-level intermediate representation (MIR), code generation and packaging, and refuse a missing implementation. The new name also extends the [encoding of targets in interfaces](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/compiler/resolve/src/collect/options.rt#L457-L476), which has a specification. Change the two together.

`core` needs another way. It has no `#![targets]` line, so it supports [the two x86-64 targets that its edition fixes](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/compiler/resolve/src/collect/options.rt#L49-L55). Adding a line would [make every goal assume a 64-bit `usize`](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/docs/REFERENCE.md?plain=1#L50), and `core`'s goals hold for a 32-bit one too. So `core` MUST NOT get a `#![targets]` line for this, and the edition's targets stay as they are.

Instead, the compiler has a fixed list of the library crates that support the Simulator, at first only `core`. The list counts wherever support for the Simulator is checked: for [the names on a dependent's line](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/compiler/resolve/src/collect/options.rt#L386-L392) and for [the crate being compiled](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/compiler/driver/src/outputs.rt#L470-L478). The first of these checks every name on the line whichever target is being built. A list that only a Simulator build read would therefore break the Linux build and the proof of a crate that names both targets. Test that

- a crate that lists `x86_64-linux` and the Simulator still builds and proves for Linux,
- a crate that needs `std` is refused for the Simulator, and
- `core`, checked again with the changed compiler, has the same contracts and theorem statements, for both widths of `usize`. Leave the [hash of the compiler's source](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/compiler/cli/src/header.rt#L36-L44) and recorded paths out of that comparison, since any change to the compiler alters the hash.

### Entry without a Rattle runtime

The first library MUST have exactly one exported C function with two unsigned 64-bit arguments and an unsigned 64-bit result. Its name is the crate's choice. The build inlines its calls at every optimization level, so the command in the guide needs no level. After inlining, the compiler MUST reject any remaining call, global access, panic path, thread state or runtime initialization. It MUST lower the eligible body directly with Apple C argument and return locations and MUST NOT enter the normal export trampoline or assume Rattle's internal register assignments. Test the guide's command exactly as printed, and with `--baseline` and `-O3`. Test that an export whose helper can't be inlined is refused.

Check the final machine code as well as MIR. For this milestone the entry MUST be a straight-line sequence of integer register arithmetic and moves ending in a single return through the unchanged link register. Except for the return through the link register, operands MUST come from the arguments, zero register, immediate constants or values already computed in the leaf. That includes implicit operands: refuse an instruction like `adc` if it reads condition flags that no earlier instruction in the leaf has set. Writes MUST be confined to `x0`–`x15`, their 32-bit aliases and condition flags. Reject memory access, stack adjustment, other control transfers and unrecognized instructions. A failed check MUST identify the export and failing operation.

The linker can still change instructions that passed. In an experiment, `add x0, x0, _rattle_sum@PAGEOFF` before the sum gave an object with no undefined symbol, whose bytes said `add x0, x0, #0`. LLD 21.1.8 linked it as `add x0, x0, #0x230`. So the object MUST have no [relocations](https://github.com/apple-oss-distributions/cctools/blob/cctools-1035.1.102/include/mach-o/arm64/reloc.h#L50-L61), and the harness compares the function's bytes again in the linked app.

## The first test has two required results

Both results below MUST pass for the same build. Compile the Rattle function above for Simulator with the guide's command. The validator checks the actual archive in this order and reports the first failure. It checks the bytes even when a file name or build record says Simulator.

1. **Archive.** One member, not counting the archive's own symbol table, and no universal binary.
2. **Header.** A 64-bit `arm64` Mach-O `MH_OBJECT`.
3. **Platform.** Exactly one `LC_BUILD_VERSION`, which names iOS Simulator. Refuse missing, conflicting, legacy-only or unknown platform information and a device or Mac object.
4. **Versions.** `minos` is `V`, and `sdk` is the version of the selected SDK.
5. **Load commands.** Besides that one, only `LC_SEGMENT_64`, `LC_SYMTAB` and `LC_DYSYMTAB`. This refuses `LC_LINKER_OPTION`, which can add an input to the link without an undefined symbol.
6. **Sections.** Only `__TEXT,__text`, a regular section without relocations. This leaves no place for data, thread locals, initializers or other code.
7. **Symbols.** The export's symbol, here `_rattle_sum`, is the only external definition, and is neither weak nor private. It marks the start of the section, which holds this function alone. There are no undefined symbols.
8. **Instructions.** The rules under "Entry without a Rattle runtime". A raw `svc` would leave no undefined symbol, and this step refuses it.

**Reject the wrong object.** Use Apple Clang with the macOS triple, `-O2 -ffreestanding` and a separately resolved `macosx` SDK to make a genuine ARM64 macOS object with the same C declaration and body `return a + b;`. Without optimization Clang keeps the arguments on the stack, which step 8 would refuse too, and without `-ffreestanding` it adds `__LD,__compact_unwind`, which step 6 would. Confirm its symbol and platform independently with `nm` and `otool`. Substitute it under the same member name in a copy of the archive. Run the validator. The test MUST observe failure naming the member, expected iOS Simulator and actual macOS, before invoking the linker. A missing tool, a missing symbol, a warning or a later link failure cannot satisfy this test.

Then give the validator copies of the original archive with one thing wrong in each. Each object, including its `sdk` field, MUST pass every step before the one that refuses it.

| Changed object | Refused at |
|---|---|
| Its platform value is 1, and no other byte differs | Step 3, as macOS |
| It has an `LC_LINKER_OPTION` | Step 5 |
| It has a second section with an `svc` | Step 6 |
| It has the relocation described above | Step 6 |
| Its function ends by writing `x19`, or uses `adc` in place of `add` | Step 8 |

**Run the right object.** Link the original archive into the `SumApp` target, and exclude the C control from this build. An unoptimized Swift app keeps its code in [`SumApp.debug.dylib` by default](https://developer.apple.com/documentation/xcode/understanding-build-product-layout-changes), so set `ENABLE_DEBUG_DYLIB=NO` for `SumApp`. After the link, the harness MUST find that

- the link map takes the symbol from the archive's member,
- `_rattle_sum` is defined once in the app's executable, as a public symbol,
- the test bundle's `_rattle_sum` is undefined and [bound to the executable](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/EXTERNAL_HEADERS/mach-o/nlist.h#L216-L243), which `nm -m` shows as `(from executable)`, since an undefined symbol can also come from another library,
- the function's bytes in the app are those that the validator accepted, and
- the archive's SHA-256 is still the one from before the validator ran.

`SumApp` has a public function `sumFromRattle` that calls `rattle_sum`, so Xcode must resolve the symbol when linking the app. It compiles only for the ARM64 Simulator. The app's hosted XCTest target compares each pair on the selected Simulator:

```swift
let pairs: [(UInt64, UInt64)] = [
    (0, 0), (19, 23), (0xffff_ffff, 1), (0, 1 << 63),
    (1 << 63, 0), (UInt64.max, 1), (UInt64.max, UInt64.max),
    (1 << 32, 1)
]
for (a, b) in pairs {
    XCTAssertEqual(sumFromRattle(a, b), a &+ b)
}
```

The test bundle MUST also call the same symbol through an independent ARM64 assembly harness, with each pair twice: once with the carry flag clear and once with it set. It seeds `x19`–`x28` and the low halves of `v8`–`v15` with distinct values, and compares the sum, those values, `x29` and the stack pointer after the call. It MUST NOT touch `x18`, which is checked statically. Test the harness with three deliberately incorrect leaves, linked only into the test bundle under names of their own.

| Incorrect leaf | What the harness must see |
|---|---|
| Changes `x19` and returns the correct sum | A changed register |
| Changes `d8` and returns the correct sum | A changed register |
| Uses `adc`, which also adds the carry flag | Correct sums for all eight pairs with carry clear, wrong ones with carry set |

A prototype of this harness for ARM64 Linux, run under QEMU 10.2.4, accepted a correct leaf and detected all three. A prototype of the validator accepted the sum from Clang under two names, and refused the macOS object and every changed one at the step given above. The validator hasn't run on an Apple system. With an assembled leaf in place of Rattle's, saadfikri [ran the calls, the harness and the checks after the link](https://github.com/rattle-foundation/rattle/pull/1296#pullrequestreview-6563540072) in an iOS 26.3.1 Simulator with Xcode 26.2, with the same results. That run had the first seven pairs.

**Check the order of the arguments.** A sum hides swapped arguments. In a second build of the same fixture, change only the return expression to `a.wrapping_sub(b)` and the Swift comparison to `a &- b`. Keep the symbol and the ABI, link only this second archive, and compare the same pairs and `(23, 19)`. The assembly harness MUST compare each of these nine pairs with `a &- b` too, once with the carry flag clear and once with it set. A control that returns `b.wrapping_sub(a)` MUST disagree for both `(19, 23)` and `(23, 19)`. A control that uses `sbc`, which also subtracts one when carry is clear, MUST agree for all nine pairs with carry set and disagree for all nine with carry clear.

The test runner MUST require the named test to run, every comparison against the real export to pass and the harness to detect each incorrect leaf. Record the runtime and destination alongside both results. A build alone, zero tests, a skipped test or running the sum as a Mac program leaves this milestone open.

# Soundness and the trusted base

This note changes no checker, axiom or trusted component. The proposed path produces no theorem. The current [prover's `for_the_build`](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/compiler/proving/prover/src/target.rt#L30-L39) selects `x86_64`. A proof for those sources on Linux cannot certify the Simulator selection. Requests for a proof are refused in two places.

- **The command line.** In this milestone only `build` takes the target, only with `--unproved`, and it compiles every crate from source. Every other step MUST refuse the target, which includes `logic`, `contracts`, `theorem`, `typing` and `verdict`. So no interface, bodies or MIR made for the Simulator exist that another step could read. This matters because a verdict [reads bodies made for any target](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/cli/rattle/src/bodies.rt#L334-L343), and a file of MIR [doesn't say which target it was made for](https://github.com/rattle-foundation/rattle/blob/683d68b92709bd86b55e6015ae4c2171564a353d/rattle/compiler/cli/src/header.rt#L49-L56). Before a later milestone writes such files, every step for another target MUST refuse them, whatever `--target` says. Test that each refusal leaves no usable output.
- **Bazel.** `proved` is an attribute of the Bazel rules, which the compiler never sees, and it [defaults to `True`](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rattle/bazel/proofs.bzl#L317). No Bazel rule offers this target in the first milestone. A rule that offers it later MUST fail unless `proved = False` is written out, and needs a test of its own for that.

`rattle build` prints the target, `V`, the SDK, the archive's SHA-256 and that there is no proof. A cached archive or test result MUST NOT satisfy a request for a proof. A later milestone that claims more needs the full record of [RFC 0672](0672-target-identity.md).

The [platform guide](../docs/platforms.md) sets A1 as the goal for iOS libraries, which means a proof about the MIR that iOS selects. The first build makes no such claim. The developer relies on lowering, the C boundary, Apple tools, loader and runtime. Update the [threat model](../rattle/docs/THREAT_MODEL.md) in the implementing changes. Existing proofs keep their present scope.

## Security Considerations

The platform tag identifies a destination and provides no authentication. The harness catches an archive that changes between the validator and the link. An app built without the harness has only the check that `rattle build` made. All these checks assume trusted build tools and a trusted workspace.

The exported function executes with the host app's privileges. A calling convention error can corrupt the caller even when the arithmetic result is correct. The restricted entry and the register tests reduce that risk, and isolate nothing.

## IANA Considerations

This proposal requests no IANA action.

# Drawbacks

The test needs Apple silicon, Xcode and a compatible runtime. Its tiny export cannot catch a broken stack argument, allocator or callback. The list of library crates for the Simulator is one more place to keep current.

# Alternatives

- Start on a device. This would test the real sandbox earlier, but adds signing and hardware to the first diagnosis of a bad object.
- Reuse a Mac archive. Identical instruction bytes leave the platform mismatch intact. Rebuild for each destination.
- Give `core` a `#![targets]` line and prove it again for 64 bits only. This needs no list, but takes the 32-bit case away from every crate that relies on it.
- Require `-O3 --no-fallback` for the export's inlining. This uses the port's optimizer as it is, but a plain build of the example would fail.
- Wait for a proved backend or do nothing. Either leaves Swift developers without a way to exercise this boundary today.

# Prior art

[Rust's iOS targets](https://doc.rust-lang.org/rustc/platform-support/apple-ios.html) distinguish `aarch64-apple-ios-sim` from `aarch64-apple-ios`. The [LLVM proposal](0000-llvm-backend.md) also uses those names and proposes a Swift test. This first library can use the landed Mac backend independently. [Apple's XCFramework guidance](https://developer.apple.com/documentation/xcode/creating-a-multiplatform-binary-framework-bundle) keeps platform variants separate if device support follows.

## References

### Normative references

- [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119), BCP 14, defines requirement levels.
- [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174), BCP 14, limits them to uppercase key words.
- Arm, [Procedure Call Standard for the Arm 64-bit Architecture (AAPCS64)](https://github.com/ARM-software/abi-aa/blob/2026Q3/aapcs64/aapcs64.rst), release 2026Q3, defines the calling convention.
- Apple, [Writing ARM64 code for Apple platforms](https://developer.apple.com/documentation/xcode/writing-arm64-code-for-apple-platforms), read on 2026-12-30, takes precedence over AAPCS64 where they differ.
- Apple, [`mach-o/loader.h`](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/EXTERNAL_HEADERS/mach-o/loader.h) and [`mach-o/nlist.h`](https://github.com/apple-oss-distributions/xnu/blob/xnu-12377.121.6/EXTERNAL_HEADERS/mach-o/nlist.h), xnu-12377.121.6, define object, platform and symbol fields.
- Apple, [`mach-o/arm64/reloc.h`](https://github.com/apple-oss-distributions/cctools/blob/cctools-1035.1.102/include/mach-o/arm64/reloc.h), cctools-1035.1.102, defines ARM64 relocations.
- [Rattle RFC 0672](https://github.com/rattle-foundation/rattle/blob/358577b814c6221969db4e3bbbb386978d425f01/rfcs/0672-target-identity.md) at `358577b81` defines target identity and proof scope.

### Informative references

The other links in the text explain design choices and implementation history.

# Unresolved questions

- Should `build` expose `--crate-type staticlib` or should a separate packaging step consume a checked relocatable object?
- This proposal and the LLVM one use Rust's name, `aarch64-apple-ios-sim`. The Mac port's `arm64-macos` would suggest `arm64-ios-sim`. Which should the option and the file names use?
- At implementation time, which Xcode, deployment minimum and Simulator runtime can the Mac runner keep installed?

# Revisions

- 2026-12-29: First draft for #1160.
- 2026-12-29: Specify direct C entry, deployment selection, ABI controls and validation requirements. Add security considerations and distinguish normative references.
- 2026-12-30: Put the ABI, system calls and SDK first. Keep `core`'s proofs as they are and let a crate list both Linux and the Simulator. Inline the export at every level. Order the validator's checks and allow one section without relocations. Require the test bundle to use the app's copy. List what the target must not inherit from the Mac port, leave the target to `build` alone, bound the deployment minimum and pin references.
- 2026-12-30: From the reviews by oxura and saadfikri: check the order of the arguments with a second build, take the highest minimum from the SDK, say that the link admits every call, and build the macOS object with `-ffreestanding`.
