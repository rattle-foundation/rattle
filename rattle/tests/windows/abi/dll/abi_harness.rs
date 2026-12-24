// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `abi_harness.dll`: what the programs of `../src` use to check Microsoft's x64 calling convention
//! (learn.microsoft.com/en-us/cpp/build/x64-calling-convention and .../x64-software-conventions).
//!
//! Three parts, none of which is part of Rattle:
//!
//! 1. `abi_call` calls a function that Windows could call (a Rattle `extern "win64"` function) after it has put a known
//!    value in each register that Windows says the callee must keep (RBX, RBP, RDI, RSI, R12 to R15, XMM6 to XMM15, and
//!    RSP, and the direction flag), with the stack aligned and 32 bytes of shadow space, as Windows would. Afterwards it
//!    compares each of them and reports which one changed.
//! 2. `abi_hook_install` replaces each slot of the program's import table with a thunk that checks the stack's alignment
//!    at the call (RSP is 8 more than a multiple of 16 on entry to the callee), counts the call, and goes on to the real
//!    function. So every call out of the program, to Windows or to this DLL, is watched.
//! 3. The `probe_*` functions are callees that see how they were called, and the `plant_*` functions are the planted
//!    faults: one callee for each way to break the convention, and one caller that skips the shadow space or misaligns the
//!    stack. The programs require that every one of them is found.
//!
//! The file is built with `rustc` for Windows (`../check.cmd`); it uses no library but `kernel32.dll`'s `VirtualProtect`.
#![no_std]
#![allow(static_mut_refs)]

use core::arch::global_asm;
use core::panic::PanicInfo;

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    loop {}
}

#[link(name = "kernel32", kind = "raw-dylib")]
unsafe extern "system" {
    fn VirtualProtect(address: *mut u8, size: usize, new: u32, old: *mut u32) -> i32;
}

/// The slots that can be hooked. The last one is kept for `plant_callout`.
const SLOTS: usize = 256;
const PLANT_SLOT: usize = SLOTS - 1;
const STUB_BYTES: usize = 16;

#[repr(C, align(4096))]
struct Stubs([u8; SLOTS * STUB_BYTES]);

static mut ABI_STUBS: Stubs = Stubs([0; SLOTS * STUB_BYTES]);
/// The function that each stub goes on to.
static mut ABI_ORIGINAL: [u64; SLOTS] = [0; SLOTS];
static mut ABI_CALLS: u64 = 0;
static mut ABI_MISALIGNED: u64 = 0;
static mut ABI_LAST_BAD: u64 = 0;
static mut HOOKED: u64 = 0;
static mut INSTALLED: bool = false;
/// RSP at the call of the function under test (`abi_call` is not re-entrant).
static mut ABI_SAVED_RSP: u64 = 0;


// `core` is linked whole, and it refers to these. Nothing here uses them in a way that matters; they are as small as they can be.
global_asm!(
    r#"
    .globl _fltused
_fltused:
    .long 0

    .globl __CxxFrameHandler3
__CxxFrameHandler3:
    xor eax, eax
    ret

    .globl memcpy
memcpy:
    mov r10, rdi
    mov r11, rsi
    mov rax, rcx
    mov rdi, rcx
    mov rsi, rdx
    mov rcx, r8
    rep movsb
    mov rdi, r10
    mov rsi, r11
    ret

    .globl memset
memset:
    mov r10, rdi
    mov r9, rcx
    mov rdi, rcx
    mov eax, edx
    mov rcx, r8
    rep stosb
    mov rax, r9
    mov rdi, r10
    ret

    .globl memcmp
memcmp:
    xor eax, eax
    test r8, r8
    jz 9f
10:
    movzx eax, byte ptr [rcx]
    movzx r9d, byte ptr [rdx]
    sub eax, r9d
    jnz 9f
    inc rcx
    inc rdx
    dec r8
    jnz 10b
    xor eax, eax
9:
    ret
    "#
);

unsafe extern "C" {
    fn abi_hook_common();
    fn abi_hook_noop();
}

unsafe fn read_u32(at: *const u8) -> u32 {
    unsafe { core::ptr::read_unaligned(at as *const u32) }
}

/// Hooks every slot of the import table of the program that loaded this DLL. Returns how many slots are hooked, or 0 if
/// something is not as expected (the table could not be made writable). A second call does nothing.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn abi_hook_install() -> u64 {
    unsafe {
        if INSTALLED {
            return HOOKED;
        }
        INSTALLED = true;
        let peb: usize;
        core::arch::asm!("mov {}, gs:[0x60]", out(reg) peb);
        let base = *((peb + 0x10) as *const usize) as *const u8;
        let nt = base.add(read_u32(base.add(0x3C)) as usize);
        let import_rva = read_u32(nt.add(0x90)) as usize;
        if import_rva == 0 {
            return 0;
        }
        let mut old = 0u32;
        let stubs = ABI_STUBS.0.as_mut_ptr();
        if VirtualProtect(stubs, SLOTS * STUB_BYTES, 0x40, &mut old) == 0 {
            return 0;
        }
        let mut count = 0usize;
        let mut descriptor = base.add(import_rva);
        while read_u32(descriptor.add(12)) != 0 && count < PLANT_SLOT {
            let table = base.add(read_u32(descriptor.add(16)) as usize) as *mut u64;
            let mut length = 0usize;
            while *table.add(length) != 0 {
                length += 1;
            }
            if length > PLANT_SLOT - count {
                length = PLANT_SLOT - count;
            }
            if VirtualProtect(table as *mut u8, 8 * length, 0x04, &mut old) == 0 {
                return 0;
            }
            for j in 0..length {
                ABI_ORIGINAL[count] = *table.add(j);
                *table.add(j) = make_stub(stubs, count) as u64;
                count += 1;
            }
            let mut again = 0u32;
            VirtualProtect(table as *mut u8, 8 * length, old, &mut again);
            descriptor = descriptor.add(20);
        }
        // The planted call-out goes through the last stub to a function that does nothing.
        ABI_ORIGINAL[PLANT_SLOT] = abi_hook_noop as *const () as usize as u64;
        make_stub(stubs, PLANT_SLOT);
        HOOKED = count as u64;
        HOOKED
    }
}

/// `mov r11d, index; jmp abi_hook_common`.
unsafe fn make_stub(stubs: *mut u8, index: usize) -> *mut u8 {
    unsafe {
        let stub = stubs.add(index * STUB_BYTES);
        *stub = 0x41;
        *stub.add(1) = 0xBB;
        core::ptr::write_unaligned(stub.add(2) as *mut u32, index as u32);
        *stub.add(6) = 0xE9;
        let target = abi_hook_common as *const () as usize as i64;
        let from = stub.add(11) as usize as i64;
        core::ptr::write_unaligned(stub.add(7) as *mut i32, (target - from) as i32);
        stub
    }
}

/// `out[0..4]`: the slots hooked, the calls through them so far, how many of those found RSP not 8 more than a multiple of
/// 16, and the number of the slot of the last such call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn abi_hook_report(out: *mut u64) {
    unsafe {
        *out = HOOKED;
        *out.add(1) = ABI_CALLS;
        *out.add(2) = ABI_MISALIGNED;
        *out.add(3) = ABI_LAST_BAD;
    }
}

// The exports are named in the object itself, so that the build needs no definition file.
global_asm!(
    r#"
    .section .drectve,"yn"
    .ascii " /EXPORT:abi_call /EXPORT:probe_align /EXPORT:probe_seven /EXPORT:probe_float"
    .ascii " /EXPORT:probe_trash /EXPORT:probe_stack5 /EXPORT:probe_eight /EXPORT:probe_nine /EXPORT:probe_regs /EXPORT:plant_clean /EXPORT:plant_df /EXPORT:plant_rsp"
    .ascii " /EXPORT:plant_callout /EXPORT:plant_noshadow /EXPORT:plant_shadow_ok"
    .ascii " /EXPORT:plant_rbx /EXPORT:plant_rbp /EXPORT:plant_rdi /EXPORT:plant_rsi"
    .ascii " /EXPORT:plant_r12 /EXPORT:plant_r13 /EXPORT:plant_r14 /EXPORT:plant_r15"
    .ascii " /EXPORT:plant_xmm6 /EXPORT:plant_xmm7 /EXPORT:plant_xmm8 /EXPORT:plant_xmm9 /EXPORT:plant_xmm10"
    .ascii " /EXPORT:plant_xmm11 /EXPORT:plant_xmm12 /EXPORT:plant_xmm13 /EXPORT:plant_xmm14 /EXPORT:plant_xmm15"
    .ascii " /EXPORT:plant_xmm_high /EXPORT:plant_mxcsr /EXPORT:abi_target"
    .text
    "#
);

// abi_call(target: rcx, args: rdx, report: r8) -> rax
//   args[0..6]: the first four go to rcx, rdx, r8, r9 and (as bits) to xmm0 to xmm3; the last two go on the stack above the
//   shadow space. report[0]: bits 0 to 7 for rbx, rbp, rdi, rsi, r12 to r15, bit 8 for RSP, bit 9 for the direction flag, bit 10 for the parts of MXCSR that are kept (bits 6 to 15).
//   report[1]: bit k for xmm(6+k). report[2]: the bits of xmm0 on return.
// Frame (248 bytes below the 8 pushes): 0 to 31 shadow space, 32 and 40 stack arguments, 48 report, 56 xmm0 of the result,
// 64 to 223 the caller's xmm6 to xmm15, 224 rax of the result, 232 MXCSR before the call and 236 after it.
global_asm!(
    r#"
    .macro FILL reg, value
        movabs rax, \value
        mov \reg, rax
    .endm
    .macro FILLX xr, low, high
        movabs rax, \low
        movq \xr, rax
        movabs rax, \high
        movq xmm5, rax
        punpcklqdq \xr, xmm5
    .endm
    .macro CHK reg, value, bit
        movabs rax, \value
        cmp \reg, rax
        je 2f
        or r10, \bit
    2:
    .endm
    .macro CHKX xr, low, high, bit
        movabs rax, \low
        movq xmm1, rax
        movabs rax, \high
        movq xmm2, rax
        punpcklqdq xmm1, xmm2
        pcmpeqb xmm1, \xr
        pmovmskb eax, xmm1
        cmp eax, 0xFFFF
        je 3f
        or r11, \bit
    3:
    .endm

    .globl abi_call
abi_call:
    push rbx
    push rbp
    push rdi
    push rsi
    push r12
    push r13
    push r14
    push r15
    sub rsp, 248
    movaps xmmword ptr [rsp+64], xmm6
    movaps xmmword ptr [rsp+80], xmm7
    movaps xmmword ptr [rsp+96], xmm8
    movaps xmmword ptr [rsp+112], xmm9
    movaps xmmword ptr [rsp+128], xmm10
    movaps xmmword ptr [rsp+144], xmm11
    movaps xmmword ptr [rsp+160], xmm12
    movaps xmmword ptr [rsp+176], xmm13
    movaps xmmword ptr [rsp+192], xmm14
    movaps xmmword ptr [rsp+208], xmm15
    mov [rsp+48], r8
    mov r10, rdx
    mov r11, rcx
    mov rcx, [r10]
    mov rdx, [r10+8]
    mov r8, [r10+16]
    mov r9, [r10+24]
    mov rax, [r10+32]
    mov [rsp+32], rax
    mov rax, [r10+40]
    mov [rsp+40], rax
    movq xmm0, qword ptr [r10]
    movq xmm1, qword ptr [r10+8]
    movq xmm2, qword ptr [r10+16]
    movq xmm3, qword ptr [r10+24]
    FILL rbx, 0x1111111111111111
    FILL rbp, 0x2222222222222222
    FILL rdi, 0x3333333333333333
    FILL rsi, 0x4444444444444444
    FILL r12, 0x5555555555555555
    FILL r13, 0x6666666666666666
    FILL r14, 0x7777777777777777
    FILL r15, 0x8888888888888888
    FILLX xmm6, 0xA0A0A0A0A0A0A0A6, 0x5F5F5F5F5F5F5F59
    FILLX xmm7, 0xA0A0A0A0A0A0A0A7, 0x5F5F5F5F5F5F5F58
    FILLX xmm8, 0xA0A0A0A0A0A0A0A8, 0x5F5F5F5F5F5F5F57
    FILLX xmm9, 0xA0A0A0A0A0A0A0A9, 0x5F5F5F5F5F5F5F56
    FILLX xmm10, 0xA0A0A0A0A0A0A0AA, 0x5F5F5F5F5F5F5F55
    FILLX xmm11, 0xA0A0A0A0A0A0A0AB, 0x5F5F5F5F5F5F5F54
    FILLX xmm12, 0xA0A0A0A0A0A0A0AC, 0x5F5F5F5F5F5F5F53
    FILLX xmm13, 0xA0A0A0A0A0A0A0AD, 0x5F5F5F5F5F5F5F52
    FILLX xmm14, 0xA0A0A0A0A0A0A0AE, 0x5F5F5F5F5F5F5F51
    FILLX xmm15, 0xA0A0A0A0A0A0A0AF, 0x5F5F5F5F5F5F5F50
    cld
    stmxcsr dword ptr [rsp+232]
    mov [rip+{saved_rsp}], rsp
    call r11
    xor r10d, r10d
    xor r11d, r11d
    mov rcx, [rip+{saved_rsp}]
    cmp rsp, rcx
    je 4f
    or r10, 0x100
    mov rsp, rcx
4:
    mov [rsp+224], rax
    movq qword ptr [rsp+56], xmm0
    stmxcsr dword ptr [rsp+236]
    mov eax, [rsp+232]
    xor eax, [rsp+236]
    test eax, 0xFFC0
    jz 13f
    or r10, 0x400
13:
    ldmxcsr dword ptr [rsp+232]
    pushfq
    pop rax
    test eax, 0x400
    jz 5f
    or r10, 0x200
5:
    cld
    CHK rbx, 0x1111111111111111, 0x01
    CHK rbp, 0x2222222222222222, 0x02
    CHK rdi, 0x3333333333333333, 0x04
    CHK rsi, 0x4444444444444444, 0x08
    CHK r12, 0x5555555555555555, 0x10
    CHK r13, 0x6666666666666666, 0x20
    CHK r14, 0x7777777777777777, 0x40
    CHK r15, 0x8888888888888888, 0x80
    CHKX xmm6, 0xA0A0A0A0A0A0A0A6, 0x5F5F5F5F5F5F5F59, 0x001
    CHKX xmm7, 0xA0A0A0A0A0A0A0A7, 0x5F5F5F5F5F5F5F58, 0x002
    CHKX xmm8, 0xA0A0A0A0A0A0A0A8, 0x5F5F5F5F5F5F5F57, 0x004
    CHKX xmm9, 0xA0A0A0A0A0A0A0A9, 0x5F5F5F5F5F5F5F56, 0x008
    CHKX xmm10, 0xA0A0A0A0A0A0A0AA, 0x5F5F5F5F5F5F5F55, 0x010
    CHKX xmm11, 0xA0A0A0A0A0A0A0AB, 0x5F5F5F5F5F5F5F54, 0x020
    CHKX xmm12, 0xA0A0A0A0A0A0A0AC, 0x5F5F5F5F5F5F5F53, 0x040
    CHKX xmm13, 0xA0A0A0A0A0A0A0AD, 0x5F5F5F5F5F5F5F52, 0x080
    CHKX xmm14, 0xA0A0A0A0A0A0A0AE, 0x5F5F5F5F5F5F5F51, 0x100
    CHKX xmm15, 0xA0A0A0A0A0A0A0AF, 0x5F5F5F5F5F5F5F50, 0x200
    mov rax, [rsp+48]
    mov [rax], r10
    mov [rax+8], r11
    mov rcx, [rsp+56]
    mov [rax+16], rcx
    movaps xmm6, xmmword ptr [rsp+64]
    movaps xmm7, xmmword ptr [rsp+80]
    movaps xmm8, xmmword ptr [rsp+96]
    movaps xmm9, xmmword ptr [rsp+112]
    movaps xmm10, xmmword ptr [rsp+128]
    movaps xmm11, xmmword ptr [rsp+144]
    movaps xmm12, xmmword ptr [rsp+160]
    movaps xmm13, xmmword ptr [rsp+176]
    movaps xmm14, xmmword ptr [rsp+192]
    movaps xmm15, xmmword ptr [rsp+208]
    mov rax, [rsp+224]
    add rsp, 248
    pop r15
    pop r14
    pop r13
    pop r12
    pop rsi
    pop rdi
    pop rbp
    pop rbx
    ret
    "#,
    saved_rsp = sym ABI_SAVED_RSP,
);

// The thunk that each hooked slot of the import table goes to. It is entered by a `jmp` from a stub, so RSP is what the
// caller made it: [rsp] is the return address, and RSP should be 8 more than a multiple of 16. R10 and R11 are free (no
// argument and no kept register), and so is RAX for a function that is not variadic.
global_asm!(
    r#"
    .globl abi_hook_common
abi_hook_common:
    mov r10, rsp
    and r10d, 15
    cmp r10d, 8
    je 6f
    lock inc qword ptr [rip+{misaligned}]
    mov [rip+{last_bad}], r11
6:
    lock inc qword ptr [rip+{calls}]
    lea r10, [rip+{original}]
    jmp qword ptr [r10+r11*8]

    .globl abi_hook_noop
abi_hook_noop:
    xor eax, eax
    ret
    "#,
    misaligned = sym ABI_MISALIGNED,
    last_bad = sym ABI_LAST_BAD,
    calls = sym ABI_CALLS,
    original = sym ABI_ORIGINAL,
);

// Callees that see how they were called.
global_asm!(
    r#"
    .globl probe_align
probe_align:
    mov rax, rsp
    and eax, 15
    ret

    # a + 10 b + 100 c + 1000 d + 10000 e + 100000 f + 1000000 g, the last three from the stack above the shadow space.
    .globl probe_seven
probe_seven:
    lea rax, [rdx + rdx*4]
    lea rax, [rcx + rax*2]
    imul r8, r8, 100
    add rax, r8
    imul r9, r9, 1000
    add rax, r9
    imul r10, qword ptr [rsp+40], 10000
    add rax, r10
    imul r10, qword ptr [rsp+48], 100000
    add rax, r10
    imul r10, qword ptr [rsp+56], 1000000
    add rax, r10
    ret

    # 2 x + y, in xmm0 and xmm1.
    .globl probe_float
probe_float:
    addsd xmm0, xmm0
    addsd xmm0, xmm1
    ret

    # What Windows lets a function change, changed: everything volatile, which a caller may not rely on.
    .globl probe_trash
probe_trash:
    movabs rax, 0xBADBADBADBADBAD0
    mov rcx, rax
    mov rdx, rax
    mov r8, rax
    mov r9, rax
    mov r10, rax
    mov r11, rax
    movq xmm0, rax
    movq xmm1, rax
    movq xmm2, rax
    movq xmm3, rax
    movq xmm4, rax
    movq xmm5, rax
    xor eax, eax
    ret

    # The same with four and with five arguments on the stack: an odd number of them makes the caller pad, to keep RSP aligned.
    .globl probe_eight
probe_eight:
    lea rax, [rdx + rdx*4]
    lea rax, [rcx + rax*2]
    imul r8, r8, 100
    add rax, r8
    imul r9, r9, 1000
    add rax, r9
    imul r10, qword ptr [rsp+40], 10000
    add rax, r10
    imul r10, qword ptr [rsp+48], 100000
    add rax, r10
    imul r10, qword ptr [rsp+56], 1000000
    add rax, r10
    imul r10, qword ptr [rsp+64], 10000000
    add rax, r10
    ret

    .globl probe_nine
probe_nine:
    lea rax, [rdx + rdx*4]
    lea rax, [rcx + rax*2]
    imul r8, r8, 100
    add rax, r8
    imul r9, r9, 1000
    add rax, r9
    imul r10, qword ptr [rsp+40], 10000
    add rax, r10
    imul r10, qword ptr [rsp+48], 100000
    add rax, r10
    imul r10, qword ptr [rsp+56], 1000000
    add rax, r10
    imul r10, qword ptr [rsp+64], 10000000
    add rax, r10
    imul r10, qword ptr [rsp+72], 100000000
    add rax, r10
    ret

    # Shows what the registers that Windows says a function keeps hold at this call: out[0..8] rbx rbp rdi rsi r12 r13 r14 r15,
    # out[8..18] the low half of xmm6 to xmm15. It is how a program sees which of them its own code really used.
    .globl probe_regs
probe_regs:
    mov [rcx], rbx
    mov [rcx+8], rbp
    mov [rcx+16], rdi
    mov [rcx+24], rsi
    mov [rcx+32], r12
    mov [rcx+40], r13
    mov [rcx+48], r14
    mov [rcx+56], r15
    movq qword ptr [rcx+64], xmm6
    movq qword ptr [rcx+72], xmm7
    movq qword ptr [rcx+80], xmm8
    movq qword ptr [rcx+88], xmm9
    movq qword ptr [rcx+96], xmm10
    movq qword ptr [rcx+104], xmm11
    movq qword ptr [rcx+112], xmm12
    movq qword ptr [rcx+120], xmm13
    movq qword ptr [rcx+128], xmm14
    movq qword ptr [rcx+136], xmm15
    ret

    # The fifth argument is at [rsp+40] on entry: the caller owns 32 bytes of shadow space at [rsp+8].
    .globl probe_stack5
probe_stack5:
    mov rax, [rsp+40]
    ret
    "#
);

// Planted faults. Each is a function that Windows could call, or a caller, with exactly one thing wrong.
global_asm!(
    r#"
    .macro PLANT_GPR name, reg
        .globl plant_\name
    plant_\name:
        mov \reg, 0xDEAD
        ret
    .endm
    PLANT_GPR rbx, rbx
    PLANT_GPR rbp, rbp
    PLANT_GPR rdi, rdi
    PLANT_GPR rsi, rsi
    PLANT_GPR r12, r12
    PLANT_GPR r13, r13
    PLANT_GPR r14, r14
    PLANT_GPR r15, r15
    .macro PLANT_XMM idx
        .globl plant_xmm\idx
    plant_xmm\idx:
        xorps xmm\idx, xmm\idx
        ret
    .endm
    PLANT_XMM 6
    PLANT_XMM 7
    PLANT_XMM 8
    PLANT_XMM 9
    PLANT_XMM 10
    PLANT_XMM 11
    PLANT_XMM 12
    PLANT_XMM 13
    PLANT_XMM 14
    PLANT_XMM 15

    # Only the upper half of xmm6 changes: Windows keeps all 128 bits.
    .globl plant_xmm_high
plant_xmm_high:
    movhlps xmm6, xmm6
    ret

    # Returns with the rounding mode in MXCSR changed, which Windows keeps (bits 6 to 15 are not volatile).
    .globl plant_mxcsr
plant_mxcsr:
    sub rsp, 8
    stmxcsr dword ptr [rsp]
    or dword ptr [rsp], 0x6000
    ldmxcsr dword ptr [rsp]
    add rsp, 8
    ret

    # Returns with the direction flag set.
    .globl plant_df
plant_df:
    std
    ret

    # Returns with RSP 16 higher than it was before the call (it took its arguments off the stack, as stdcall does).
    .globl plant_rsp
plant_rsp:
    pop rax
    add rsp, 16
    jmp rax

    # A callee that does everything right: it keeps RBX, RBP, RDI, RSI, R12 to R15 and XMM6 to XMM15 and changes them
    # all in between. No planted fault may be reported for it.
    .globl plant_clean
plant_clean:
    push rbx
    push rbp
    push rdi
    push rsi
    push r12
    push r13
    push r14
    push r15
    sub rsp, 168
    movaps xmmword ptr [rsp], xmm6
    movaps xmmword ptr [rsp+16], xmm7
    movaps xmmword ptr [rsp+32], xmm8
    movaps xmmword ptr [rsp+48], xmm9
    movaps xmmword ptr [rsp+64], xmm10
    movaps xmmword ptr [rsp+80], xmm11
    movaps xmmword ptr [rsp+96], xmm12
    movaps xmmword ptr [rsp+112], xmm13
    movaps xmmword ptr [rsp+128], xmm14
    movaps xmmword ptr [rsp+144], xmm15
    mov rbx, 1
    mov rbp, 1
    mov rdi, 1
    mov rsi, 1
    mov r12, 1
    mov r13, 1
    mov r14, 1
    mov r15, 1
    xorps xmm6, xmm6
    xorps xmm7, xmm7
    xorps xmm8, xmm8
    xorps xmm9, xmm9
    xorps xmm10, xmm10
    xorps xmm11, xmm11
    xorps xmm12, xmm12
    xorps xmm13, xmm13
    xorps xmm14, xmm14
    xorps xmm15, xmm15
    movaps xmm6, xmmword ptr [rsp]
    movaps xmm7, xmmword ptr [rsp+16]
    movaps xmm8, xmmword ptr [rsp+32]
    movaps xmm9, xmmword ptr [rsp+48]
    movaps xmm10, xmmword ptr [rsp+64]
    movaps xmm11, xmmword ptr [rsp+80]
    movaps xmm12, xmmword ptr [rsp+96]
    movaps xmm13, xmmword ptr [rsp+112]
    movaps xmm14, xmmword ptr [rsp+128]
    movaps xmm15, xmmword ptr [rsp+144]
    add rsp, 168
    pop r15
    pop r14
    pop r13
    pop r12
    pop rsi
    pop rdi
    pop rbp
    pop rbx
    mov eax, 7
    ret

    # A caller that calls out through a hooked slot: with the stack aligned (rcx = 0) or 8 off (rcx = 1).
    .globl plant_callout
plant_callout:
    sub rsp, 40
    test ecx, ecx
    jz 7f
    sub rsp, 8
7:
    lea rax, [rip+{stubs}+4080]
    call rax
    test ecx, ecx
    jz 8f
    add rsp, 8
8:
    add rsp, 40
    xor eax, eax
    ret

    # A caller of probe_stack5 with its fifth argument, 0x55, where it belongs (rsp+32, above 32 bytes of shadow space)...
    .globl plant_shadow_ok
plant_shadow_ok:
    sub rsp, 56
    mov qword ptr [rsp+32], 0x55
    mov ecx, 1
    mov edx, 2
    mov r8d, 3
    mov r9d, 4
    call probe_stack5
    add rsp, 56
    ret

    # ...and one that has no shadow space: it puts the argument at rsp+0, so the callee does not find it.
    .globl plant_noshadow
plant_noshadow:
    sub rsp, 24
    mov qword ptr [rsp], 0x55
    mov ecx, 1
    mov edx, 2
    mov r8d, 3
    mov r9d, 4
    call probe_stack5
    add rsp, 24
    ret
    "#,
    stubs = sym ABI_STUBS,
);

// The address of each planted callee, so that a program can hand it to `abi_call` (a program cannot take the address of a function
// that it imports): 0 clean, 1 to 8 rbx rbp rdi rsi r12 to r15, 9 to 18 xmm6 to xmm15, 19 the upper half of xmm6, 20 the direction
// flag, 21 RSP, 22 MXCSR.
global_asm!(
    r#"
    .globl abi_target
abi_target:
    cmp rcx, 23
    jae 12f
    lea rax, [rip+ABI_TARGETS]
    mov rax, [rax+rcx*8]
    ret
12:
    xor eax, eax
    ret
    .section .rdata,"dr"
    .p2align 3
ABI_TARGETS:
    .quad plant_clean
    .quad plant_rbx
    .quad plant_rbp
    .quad plant_rdi
    .quad plant_rsi
    .quad plant_r12
    .quad plant_r13
    .quad plant_r14
    .quad plant_r15
    .quad plant_xmm6
    .quad plant_xmm7
    .quad plant_xmm8
    .quad plant_xmm9
    .quad plant_xmm10
    .quad plant_xmm11
    .quad plant_xmm12
    .quad plant_xmm13
    .quad plant_xmm14
    .quad plant_xmm15
    .quad plant_xmm_high
    .quad plant_df
    .quad plant_rsp
    .quad plant_mxcsr
    .text
    "#
);
