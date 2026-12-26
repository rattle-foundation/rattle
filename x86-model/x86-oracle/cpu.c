// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// Runs x86-64 instructions, one or a few in a row, on this processor, for compare.py. An input line is `CODE LAND
// FLAGS R0 .. R15 M0 .. M3` in hexadecimal: the bytes of the instructions, with a dot between two that is only for the
// model, the address that the last may jump to or 0, RFLAGS, the registers in the order of their numbers, and the 32
// bytes of memory at WINDOW as four little-endian numbers. The output line is `EXCEPTION FLAGS R0 .. M3 RIP` after it,
// where EXCEPTION is `none` or the vector in decimal. The first line of output names the processor.
//
// If RSP (R4) is 0, the instructions get a stack of the program's own, and RSP is printed as how far it moved.
// Otherwise they get that RSP, and may not fault: Windows, and Linux too, puts what it tells a handler on the stack.
#define _GNU_SOURCE  // for the registers in ucontext_t
#include <cpuid.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <signal.h>
#include <sys/mman.h>
#include <ucontext.h>
#include <unistd.h>
#endif

enum { STATUS = 0x8D5 };  // CF, PF, AF, ZF, SF and OF

// The same addresses as in Main.lean and compare.py. The window is 16 bytes at the end of one page and 16 at the
// start of the next, and nothing else in the two pages may change. A jump may land in the AROUND_SIZE bytes from
// AROUND on, which have CODE in the middle, in the page FAR_PAGE, which only an offset of 32 bits reaches, or in
// HIGH_PAGE, which only a full address does. Windows gives out addresses in steps of 0x10000.
enum { CODE = 0x20000000, DATA = 0x20010000, PAGE = 4096, WINDOW = PAGE - 16, WORDS = 4, NUMBERS = 17 + WORDS };
enum { AROUND = CODE - 0x10000, AROUND_SIZE = 0x20000 };
#define FAR_PAGE 0x90000000u
#define HIGH_PAGE 0x345678900000u

// Where the instruction went: 0 if nowhere known, 1 to the next instruction, 2 to LAND. A page of its own, which
// code at any address can name in 32 bits.
enum { NOTES = 0x20020000 };
struct notes { uint32_t landed, unused; char *leave; };

struct state {
  uint64_t r[16];
  uint64_t flags;   // at 128
  uint64_t rsp;     // at 136: the stack pointer of `enter`
  uint8_t *target;  // at 144
} state __asm__("oracle_state");

void enter(void) __asm__("oracle_enter");
extern char leave[] __asm__("oracle_leave");

#define EACH(DO) \
  DO(0, rax) DO(8, rcx) DO(16, rdx) DO(24, rbx) DO(40, rbp) DO(48, rsi) DO(56, rdi) DO(64, r8) DO(72, r9) \
  DO(80, r10) DO(88, r11) DO(96, r12) DO(104, r13) DO(112, r14) DO(120, r15)
#define LOAD(at, reg) "movq oracle_state+" #at "(%rip), %" #reg "\n"
#define SAVE(at, reg) "movq %" #reg ", oracle_state+" #at "(%rip)\n"

// MOV, PUSH and JMP change no flags, so between POPFQ and PUSHFQ only the instruction does. RSP comes last, and
// `leave` uses no stack until it has its own again.
__asm__(
  ".text\n.globl oracle_enter\n.globl oracle_leave\n"
  "oracle_enter:\n"
  "pushq %rbx\npushq %rbp\npushq %rsi\npushq %rdi\npushq %r12\npushq %r13\npushq %r14\npushq %r15\n"
  "movq %rsp, oracle_state+136(%rip)\n"
  "pushq oracle_state+128(%rip)\npopfq\n"
  EACH(LOAD) LOAD(32, rsp)
  "jmpq *oracle_state+144(%rip)\n"
  "oracle_leave:\n"
  EACH(SAVE) SAVE(32, rsp)
  "movq oracle_state+136(%rip), %rsp\n"
  "pushfq\npopq oracle_state+128(%rip)\n"
  "popq %r15\npopq %r14\npopq %r13\npopq %r12\npopq %rdi\npopq %rsi\npopq %rbp\npopq %rbx\n"
  "ret\n");

// The vector of the exception that an instruction raised, or -1, and the address of that instruction.
static volatile int exception;
static volatile uint64_t fault_at;
// The end of the case's code.
static volatile uint64_t code_end;

// The system gives a handler the registers as they were at the fault. The program goes on from them at `leave`,
// which saves them like those after any other instruction. A fault of anything else ends the program.
#ifdef _WIN32
static LONG CALLBACK on_fault(EXCEPTION_POINTERS *e) {
  DWORD code = e->ExceptionRecord->ExceptionCode;  // Windows has two codes for vector 0
  if (code != EXCEPTION_INT_DIVIDE_BY_ZERO && code != EXCEPTION_INT_OVERFLOW) return EXCEPTION_CONTINUE_SEARCH;
  fault_at = e->ContextRecord->Rip;
  if (fault_at < CODE || fault_at >= code_end) return EXCEPTION_CONTINUE_SEARCH;
  exception = 0;
  e->ContextRecord->Rip = (uintptr_t)leave;
  return EXCEPTION_CONTINUE_EXECUTION;
}
static void catch_faults(void) { AddVectoredExceptionHandler(1, on_fault); }
#else
static void on_fault(int number, siginfo_t *info, void *context) {
  (void)info;
  greg_t *r = ((ucontext_t *)context)->uc_mcontext.gregs;
  fault_at = r[REG_RIP];
  if (fault_at < CODE || fault_at >= code_end) _exit(128 + number);
  exception = r[REG_TRAPNO];
  r[REG_RIP] = (uintptr_t)leave;
}
static void catch_faults(void) {
  struct sigaction a = {.sa_sigaction = on_fault, .sa_flags = SA_SIGINFO};
  if (sigaction(SIGFPE, &a, 0)) { perror("sigaction"); exit(1); }
}
#endif

static void name_processor(void) {
  uint32_t a, b, c, d, brand[13] = {0};
  char vendor[13] = {0};
  __cpuid(0, a, b, c, d);
  memcpy(vendor, &b, 4);
  memcpy(vendor + 4, &d, 4);
  memcpy(vendor + 8, &c, 4);
  __cpuid(0x80000000, a, b, c, d);
  if (a >= 0x80000004)
    for (uint32_t i = 0; i < 3; i++)
      __cpuid(0x80000002 + i, brand[4 * i], brand[4 * i + 1], brand[4 * i + 2], brand[4 * i + 3]);
  __cpuid(1, a, b, c, d);
  printf("%s, %s, signature %x%s\n", vendor, (char *)brand, a, c >> 31 ? ", under a hypervisor" : "");
}

// Memory at exactly this address, or the end of the program.
static uint8_t *pages(uintptr_t address, size_t size, int executable) {
  void *want = (void *)address;
#ifdef _WIN32
  void *got = VirtualAlloc(want, size, MEM_COMMIT | MEM_RESERVE, executable ? PAGE_EXECUTE_READWRITE : PAGE_READWRITE);
#else
  void *got = mmap(want, size, PROT_READ | PROT_WRITE | (executable ? PROT_EXEC : 0), MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
#endif
  if (got != want) { fprintf(stderr, "no memory at %#llx\n", (unsigned long long)address); exit(1); }
  return got;
}

// Code that says where the instruction went and jumps to `leave`. It changes no register, flag or stack.
enum { PAD = 18, MOST = 120 };  // the most bytes of code that a case has
static void put_pad(uint8_t *at, uint32_t landed) {
  const uint32_t notes = NOTES, leave_at = NOTES + offsetof(struct notes, leave);
  memcpy(at, "\xC7\x04\x25", 3);  // movl $landed, NOTES
  memcpy(at + 3, &notes, 4);
  memcpy(at + 7, &landed, 4);
  memcpy(at + 11, "\xFF\x24\x25", 3);  // jmpq *leave_at
  memcpy(at + 14, &leave_at, 4);
}

// Whether code from `at` on for PAD bytes is in the memory for it.
static int can_land(uint64_t at) {
  return (at >= AROUND && at <= AROUND + AROUND_SIZE - PAD) || (at >= FAR_PAGE && at <= FAR_PAGE + PAGE - PAD)
      || (at >= HIGH_PAGE && at <= HIGH_PAGE + PAGE - PAD);
}

int main(void) {
  // INT3 wherever no case has put code, so that a jump to a wrong place stops the program.
  memset(pages(AROUND, AROUND_SIZE, 1), 0xCC, AROUND_SIZE);
  memset(pages(FAR_PAGE, PAGE, 1), 0xCC, PAGE);
  memset(pages(HIGH_PAGE, PAGE, 1), 0xCC, PAGE);
  uint8_t *page = (uint8_t *)CODE, *data = pages(DATA, 2 * PAGE, 0);
  struct notes *notes = (struct notes *)pages(NOTES, PAGE, 0);
  notes->leave = leave;
  // The stack for a case with none. On Windows it has to be a part of the thread's.
  _Alignas(16) volatile uint8_t room[1 << 15];
  const uint64_t own = (uintptr_t)room + sizeof room - 256;
  room[0] = 0;
  static uint8_t before[2 * PAGE];
  name_processor();
  catch_faults();
  char line[1024];
  while (fgets(line, sizeof line, stdin)) {
    char *code = strtok(line, " \r\n");
    size_t digits = 0;
    for (char *c = code; c && *c; c++) if (*c != '.') code[digits++] = *c;
    size_t length = digits / 2;
    if (length < 1 || length > MOST) { fprintf(stderr, "not 1 to %d bytes of code\n", MOST); return 1; }
    for (size_t i = 0; i < length; i++) {
      unsigned byte;
      if (sscanf(code + 2 * i, "%2x", &byte) != 1) { fprintf(stderr, "not hexadecimal\n"); return 1; }
      page[i] = byte;
    }
    char *to = strtok(0, " \r\n");
    const uint64_t next = CODE + length, land = to ? strtoull(to, 0, 16) : 0;
    const int jumps = land && land != next;
    if (jumps && (!can_land(land) || (land + PAD > CODE && land < next + PAD))) {
      fprintf(stderr, "no case can land at %#llx\n", (unsigned long long)land);
      return 1;
    }
    put_pad(page + length, 1);
    if (jumps) put_pad((uint8_t *)(uintptr_t)land, 2);
    uint64_t number[NUMBERS];
    for (int i = 0; i < NUMBERS; i++) {
      char *t = strtok(0, " \r\n");
      if (!t) { fprintf(stderr, "not %d numbers\n", NUMBERS); return 1; }
      number[i] = strtoull(t, 0, 16);
    }
    memcpy(state.r, number + 1, sizeof state.r);
    const int own_stack = !state.r[4];
    if (own_stack) state.r[4] = own;
    state.flags = (number[0] & STATUS) | 0x202;
    state.target = page;
    memset(before, 0xA5, sizeof before);
    memcpy(data, before, sizeof before);
    memcpy(data + WINDOW, number + 17, 8 * WORDS);
    fflush(stdout);  // so that compare.py can tell which case stopped the processor
    exception = -1;
    code_end = next;
    notes->landed = 0;
    enter();
    if (own_stack) state.r[4] -= own;
    memset(page, 0xCC, length + PAD);
    if (jumps) memset((void *)(uintptr_t)land, 0xCC, PAD);
    if ((exception < 0) != (notes->landed != 0)) { fprintf(stderr, "it is not known where it went\n"); return 1; }
    uint64_t words[WORDS];
    memcpy(words, data + WINDOW, sizeof words);
    memcpy(data + WINDOW, before + WINDOW, sizeof words);
    if (memcmp(data, before, sizeof before)) { fprintf(stderr, "it wrote outside the window\n"); return 1; }
    if (exception < 0) printf("none"); else printf("%d", exception);
    printf(" %llx", (unsigned long long)(state.flags & STATUS));
    for (int i = 0; i < 16; i++) printf(" %llx", (unsigned long long)state.r[i]);
    for (int i = 0; i < WORDS; i++) printf(" %llx", (unsigned long long)words[i]);
    printf(" %llx\n", (unsigned long long)(exception >= 0 ? fault_at : notes->landed == 1 ? next : land));
  }
  return 0;
}
