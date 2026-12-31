// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// Runs x86-64 instructions, one or a few in a row, on this processor, for compare.py. An input line is `CODE LAND
// FLAGS R0 .. R15 M0 .. M9` in hexadecimal: the bytes of the instructions, with a dot between two that is only for the
// model, the address that the last may jump to or 0, RFLAGS, the registers in the order of their numbers, and the 80
// bytes of memory at WINDOW as ten little-endian numbers. MXCSR and the lower 256 bits of 16 vector registers may follow,
// as `X V0 .. V15`, or MXCSR, all 32 vector registers of 512 bits and the 8 masks, as `X V0 .. V31 K0 .. K7`. For MMX the
// x87 state follows V15, as `S P0 .. P7`: S has the status word, above it 16 bits with one for each register in use, and
// above them the control word, and P0 is all 80 bits of the register that has MM0, wherever the top is. The output
// line is `EXCEPTION FLAGS R0 .. M9 RIP` after it, where EXCEPTION is `none` or the vector in decimal, with X V0 .. at the
// end if the input has them. The first line of output names the processor.
// `32:` or `16:` in front of CODE says that it is code of that size, which runs in segments of its own.
// LAND, RSP, RIP and every address in a register are then offsets in these.
// `cpu modes` prints the sizes of code that this system can run, and `cpu vectors` how many vector registers a case can
// have. `cpu cpuid` instead prints what CPUID reports, as `LEAF.SUBLEAF.EAX.EBX.ECX.EDX` with commas between.
//
// If RSP (R4) is 0, the instructions get a stack of the program's own, and RSP is printed as how far it moved.
// Otherwise they get that RSP, and should not fault: Windows puts what it tells a handler on the stack, and the program
// ends if that can't be written. On Linux the handler has a stack of its own, so there a wrong model still shows.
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
#include <asm/ldt.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <ucontext.h>
#include <unistd.h>
#endif

enum { STATUS = 0x8D5 };  // CF, PF, AF, ZF, SF and OF

// The same addresses as in Main.lean and compare.py. The window is 16 bytes at the end of one page and 64 at the
// start of the next, and nothing else in the two pages may change. A jump may land in the AROUND_SIZE bytes from
// AROUND on, which have CODE in the middle, in the page FAR_PAGE, which only an offset of 32 bits reaches, or in
// HIGH_PAGE, which only a full address does. Windows gives out addresses in steps of 0x10000.
enum { CODE = 0x20000000, DATA = 0x20010000, PAGE = 4096, WINDOW = PAGE - 16, WORDS = 10, NUMBERS = 17 + WORDS };
enum { AROUND = CODE - 0x10000, AROUND_SIZE = 0x20000 };
#define FAR_PAGE 0x90000000u
#define HIGH_PAGE 0x345678900000u

// Where the instruction went: 0 if nowhere known, 1 to the next instruction, 2 to LAND. A page of its own, which
// code at any address can name in 32 bits.
enum { NOTES = 0x20020000 };
struct notes { uint32_t landed, unused; char *leave; struct { uint32_t offset; uint16_t selector; } code; };

// 32- and 16-bit code has segments that start at 32 KB before CODE, so that a jump by 16 bits reaches as much in both
// directions, and at DATA. The first is as long as can be, and the second has 64 KB. Such code can't name `leave`, which
// may be anywhere, so it goes by a page of 64-bit code: at SWITCH the way in, and at LANDED + 32 * n the way out
// that notes n.
enum { CODE_BASE = CODE - 0x8000, SWITCH = 0x20030000, LANDED = SWITCH };
// What such code gets in RSP for a stack that nothing may use: nothing is there.
enum { NO_STACK = 0x8000 };
enum { CODE_64 = 0x33 };  // the selector of Linux for 64-bit code
static uint64_t code_base;  // what is added to RIP to give the address of an instruction of the case: 0 or CODE_BASE

struct state {
  uint64_t r[16];
  uint64_t flags;   // at 128
  uint64_t rsp;     // at 136: the stack pointer of `enter`
  uint8_t *target;  // at 144
  uint64_t vectors;  // at 152: how many vector registers the case has: 0, AVX or AVX512
  uint32_t mxcsr, own_mxcsr;  // at 160 and 164
  uint64_t own[20];  // at 168: XMM6 to XMM15, which a function on Windows has to keep
  uint64_t v[32 * 8 + 8];  // at 328: the registers, with 4 or 8 words each, and after 32 of them the masks
  uint64_t mmx;  // at 2440: whether the case has x87 state, which is then the second of `images`
} state __asm__("oracle_state");
enum { AVX = 16, AVX512 = 32, MMX = AVX + 9 };
// The program's own x87 state and that of the case, as FXSAVE stores it.
struct image {
  uint16_t control, status;
  uint8_t in_use, unused;
  uint16_t opcode;
  uint64_t ip, data;
  uint32_t mxcsr, mxcsr_mask;
  uint64_t stack[8][2];  // from the top on, with 80 bits each
  uint64_t others[44];
};
_Alignas(16) struct image images[2] __asm__("oracle_images");
_Static_assert(offsetof(struct state, own) == 168 && offsetof(struct state, v) == 328
               && offsetof(struct state, mmx) == 2440 && sizeof(struct image) == 512, "as in the assembly below");

void enter(void) __asm__("oracle_enter");
extern char leave[] __asm__("oracle_leave");

#define EACH(DO) \
  DO(0, rax) DO(8, rcx) DO(16, rdx) DO(24, rbx) DO(40, rbp) DO(48, rsi) DO(56, rdi) DO(64, r8) DO(72, r9) \
  DO(80, r10) DO(88, r11) DO(96, r12) DO(104, r13) DO(112, r14) DO(120, r15)
#define LOAD(at, reg) "movq oracle_state+" #at "(%rip), %" #reg "\n"
#define SAVE(at, reg) "movq %" #reg ", oracle_state+" #at "(%rip)\n"

// `line` for each number N of a vector register, which it writes as \\n.
#define FOR(numbers, line) ".irp n," numbers "\n" line "\n.endr\n"
#define TO_15 "0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15"
#define TO_31 TO_15 ",16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31"
#define KEPT "6,7,8,9,10,11,12,13,14,15"
#define OWN "oracle_state+168+16*(\\n-6)(%rip)"
#define V256 "oracle_state+328+32*\\n(%rip)"
#define V512 "oracle_state+328+64*\\n(%rip)"
#define MASK "oracle_state+328+2048+8*\\n(%rip)"

// MOV, PUSH and JMP change no flags, so between POPFQ and PUSHFQ only the instruction does. RSP comes last, and
// `leave` uses no stack until it has its own again.
__asm__(
  ".text\n.globl oracle_enter\n.globl oracle_leave\n"
  "oracle_enter:\n"
  "pushq %rbx\npushq %rbp\npushq %rsi\npushq %rdi\npushq %r12\npushq %r13\npushq %r14\npushq %r15\n"
  "movq %rsp, oracle_state+136(%rip)\n"
  "cmpq $0, oracle_state+152(%rip)\nje 1f\n"
  "stmxcsr oracle_state+164(%rip)\n" FOR(KEPT, "vmovups %xmm\\n, " OWN)
  // These have MXCSR and XMM registers too, so the case's own come after.
  "cmpq $0, oracle_state+2440(%rip)\nje 4f\n"
  "fxsave64 oracle_images(%rip)\nfxrstor64 oracle_images+512(%rip)\n"
  "4:\nldmxcsr oracle_state+160(%rip)\n"
  "cmpq $16, oracle_state+152(%rip)\njne 2f\n"
  FOR(TO_15, "vmovups " V256 ", %ymm\\n") "jmp 1f\n"
  "2:\n" FOR(TO_31, "vmovups " V512 ", %zmm\\n") FOR("0,1,2,3,4,5,6,7", "kmovq " MASK ", %k\\n")
  "1:\npushq oracle_state+128(%rip)\npopfq\n"
  EACH(LOAD) LOAD(32, rsp)
  "jmpq *oracle_state+144(%rip)\n"
  "oracle_leave:\n"
  EACH(SAVE) SAVE(32, rsp)
  "movq oracle_state+136(%rip), %rsp\n"
  "pushfq\npopq oracle_state+128(%rip)\n"
  "cmpq $0, oracle_state+152(%rip)\nje 1f\n"
  "stmxcsr oracle_state+160(%rip)\nldmxcsr oracle_state+164(%rip)\n"
  "cmpq $16, oracle_state+152(%rip)\njne 2f\n"
  FOR(TO_15, "vmovups %ymm\\n, " V256)
  "cmpq $0, oracle_state+2440(%rip)\nje 3f\n"
  "fxsave64 oracle_images+512(%rip)\nfxrstor64 oracle_images(%rip)\njmp 3f\n"
  "2:\n" FOR(TO_31, "vmovups %zmm\\n, " V512) FOR("0,1,2,3,4,5,6,7", "kmovq %k\\n, " MASK)
  "3:\nvzeroupper\n" FOR(KEPT, "vmovups " OWN ", %xmm\\n")
  "1:\n"
  "popq %r15\npopq %r14\npopq %r13\npopq %r12\npopq %rdi\npopq %rsi\npopq %rbp\npopq %rbx\n"
  "ret\n");

// The vector of the exception that an instruction raised, or -1, and the address of that instruction.
static volatile int exception;
static volatile uint64_t fault_at;
// The end of the case's code.
static volatile uint64_t code_end;

// Whether the case began with an x87 exception that is unmasked. The next instruction that waits for it raises #MF.
static int waits;

// The system gives a handler the registers as they were at the fault. The program goes on from them at `leave`,
// which saves them like those after any other instruction. A fault of anything else ends the program.
#ifdef _WIN32
static LONG CALLBACK on_fault(EXCEPTION_POINTERS *e) {
  const EXCEPTION_RECORD *r = e->ExceptionRecord;
  int vector;
  switch (r->ExceptionCode) {
    case EXCEPTION_INT_DIVIDE_BY_ZERO: case EXCEPTION_INT_OVERFLOW: vector = 0; break;
    case EXCEPTION_ILLEGAL_INSTRUCTION: vector = 6; break;
    // The address is -1 for #GP. No case has an address there.
    case EXCEPTION_ACCESS_VIOLATION: vector = r->ExceptionInformation[1] == ~(ULONG_PTR)0 ? 13 : 14; break;
    // STATUS_FLOAT_MULTIPLE_FAULTS and _TRAPS, or one for each exception, which x87 has too. A case has an x87 exception
    // that waits only if all of MXCSR are masked.
    case 0xC00002B4: case 0xC00002B5:
    case EXCEPTION_FLT_DENORMAL_OPERAND: case EXCEPTION_FLT_DIVIDE_BY_ZERO: case EXCEPTION_FLT_INEXACT_RESULT:
    case EXCEPTION_FLT_INVALID_OPERATION: case EXCEPTION_FLT_OVERFLOW: case EXCEPTION_FLT_UNDERFLOW:
    case EXCEPTION_FLT_STACK_CHECK: vector = waits ? 16 : 19; break;
    default: return EXCEPTION_CONTINUE_SEARCH;
  }
  fault_at = e->ContextRecord->Rip;
  if (fault_at < CODE || fault_at >= code_end) return EXCEPTION_CONTINUE_SEARCH;
  exception = vector;
  e->ContextRecord->Rip = (uintptr_t)leave;
  return EXCEPTION_CONTINUE_EXECUTION;
}
static void catch_faults(void) { AddVectoredExceptionHandler(1, on_fault); }
#else
static void on_fault(int number, siginfo_t *info, void *context) {
  (void)info;
  greg_t *r = ((ucontext_t *)context)->uc_mcontext.gregs;
  fault_at = r[REG_RIP] + code_base;
  if (fault_at < CODE || fault_at >= code_end) _exit(128 + number);
  exception = r[REG_TRAPNO];
  r[REG_CSGSFS] = (r[REG_CSGSFS] & ~(greg_t)0xFFFF) | CODE_64;
  r[REG_RIP] = (uintptr_t)leave;
}
static void catch_faults(void) {
  static uint8_t room[1 << 16];
  stack_t stack = {.ss_sp = room, .ss_size = sizeof room};
  if (sigaltstack(&stack, 0)) { perror("sigaltstack"); exit(1); }
  struct sigaction a = {.sa_sigaction = on_fault, .sa_flags = SA_SIGINFO | SA_ONSTACK};
  if (sigaction(SIGFPE, &a, 0) || sigaction(SIGSEGV, &a, 0) || sigaction(SIGILL, &a, 0)) { perror("sigaction"); exit(1); }
}
#endif

static void print_cpuid(void) {
  static const uint32_t leaves[][2] = {{0, 0}, {1, 0}, {5, 0}, {6, 0}, {7, 0}, {7, 1}, {7, 2}, {0xD, 1}, {0x12, 0},
    {0x14, 0}, {0x19, 0}, {0x1E, 1}, {0x24, 0}, {0x24, 1}, {0x29, 0}, {0x80000000, 0}, {0x80000001, 0},
    {0x80000008, 0}, {0x8000000A, 0}, {0x8000001F, 0}, {0x80000021, 0}, {0x80000022, 0}};
  for (size_t i = 0; i < sizeof leaves / sizeof *leaves; i++) {
    uint32_t leaf = leaves[i][0], a = 0, b = 0, c = 0, d = 0;
    if (leaf <= __get_cpuid_max(leaf & 0x80000000, 0)) __cpuid_count(leaf, leaves[i][1], a, b, c, d);
    printf("%s%x.%x.%x.%x.%x.%x", i ? "," : "", leaf, leaves[i][1], a, b, c, d);
  }
  printf("\n");
}

// How many vector registers a case can have: AVX512 or AVX, if the processor has it and the system lets programs use
// it, or 0. The masks have 64 bits only with AVX512BW, which all processors have that the model describes.
static int most_vectors(void) {
  uint32_t a, b, c, d, low, high;
  __cpuid(1, a, b, c, d);
  if (!(c >> 27 & 1) || !(c >> 28 & 1)) return 0;
  __asm__("xgetbv" : "=a"(low), "=d"(high) : "c"(0));
  if ((low & 6) != 6) return 0;
  if (__get_cpuid_max(0, 0) < 7 || (low & 0xE0) != 0xE0) return AVX;
  __cpuid_count(7, 0, a, b, c, d);
  return b >> 16 & b >> 30 & 1 ? AVX512 : AVX;
}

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

// The same for code of any size. In 32- and 16-bit code it jumps to the 64-bit code for that: with an offset of 32 bits,
// for which 16-bit code needs the prefix 66.
static void put_end(uint8_t *at, uint32_t landed, int bits) {
  if (bits == 64) { put_pad(at, landed); return; }
  if (bits == 16) *at++ = 0x66;
  const uint32_t way = LANDED + 32 * landed;
  const uint16_t code_64 = CODE_64;
  *at = 0xEA;  // ljmp $CODE_64, $way
  memcpy(at + 1, &way, 4);
  memcpy(at + 5, &code_64, 2);
}

#ifndef _WIN32
// Makes the segments for 32-bit code (0 and 1) or 16-bit code (2 and 3) in the local table, and says whether the system
// lets it. The names are from `struct user_desc`: contents 0 is data, and 2 is code.
static int make_segments(int bits) {
  const unsigned first = bits == 32 ? 0 : 2;
  struct user_desc code = {.entry_number = first, .base_addr = CODE_BASE, .limit = 0xFFFFF, .limit_in_pages = 1,
                           .seg_32bit = bits == 32, .contents = 2};
  struct user_desc data = {.entry_number = first + 1, .base_addr = DATA, .limit = 0xFFFF, .seg_32bit = bits == 32};
  return !syscall(SYS_modify_ldt, 0x11, &code, sizeof code) && !syscall(SYS_modify_ldt, 0x11, &data, sizeof data);
}
static uint16_t selector(int bits, int data) { return ((bits == 32 ? 0 : 2) + data) << 3 | 7; }

// 64-bit code does not look at these, so they may stay different for a while.
static void use_segments(const uint16_t *s) {
  __asm__ volatile("movw %0, %%ds\nmovw %1, %%es\nmovw %2, %%ss" : : "rm"(s[0]), "rm"(s[1]), "rm"(s[2]));
}

// The page that such code goes by.
static void put_ways(void) {
  uint8_t *at = pages(SWITCH, PAGE, 1);
  const uint32_t far = NOTES + offsetof(struct notes, code);
  memcpy(at, "\xFF\x2C\x25", 3);  // ljmpl *code
  memcpy(at + 3, &far, 4);
  for (int n = 1; n <= 2; n++) put_pad(at + 32 * n, n);
}
#endif

// The sizes of code that this system runs. Windows has no segments for 16-bit code, and is left out.
static int can_run(int bits) {
#ifdef _WIN32
  return bits == 64;
#else
  static int known[2];  // 1 if it can, -1 if not
  if (bits == 64) return 1;
  if (bits != 32 && bits != 16) return 0;
  int *k = &known[bits == 32];
  if (!*k) *k = make_segments(bits) ? 1 : -1;
  return *k > 0;
#endif
}

// Whether code from `at` on for PAD bytes is in the memory for it.
static int can_land(uint64_t at) {
  return (at >= AROUND && at <= AROUND + AROUND_SIZE - PAD) || (at >= FAR_PAGE && at <= FAR_PAGE + PAGE - PAD)
      || (at >= HIGH_PAGE && at <= HIGH_PAGE + PAGE - PAD);
}

// Reads a hexadecimal number into `words` words, the lowest first. It cuts off the text.
static void get_number(char *text, uint64_t *to, int words) {
  size_t left = strlen(text);
  for (int i = 0; i < words; i++) {
    const size_t digits = left < 16 ? left : 16;
    left -= digits;
    to[i] = digits ? strtoull(text + left, 0, 16) : 0;
    text[left] = 0;
  }
}

static void put_number(const uint64_t *from, int words) {
  while (words > 1 && !from[words - 1]) words--;
  printf(" %llx", (unsigned long long)from[words - 1]);
  while (--words) printf("%016llx", (unsigned long long)from[words - 1]);
}

// The x87 state of the case. FXRSTOR takes the registers from the top on.
static void put_x87(char **given) {
  const uint64_t words = strtoull(given[0], 0, 16);
  struct image *x = &images[1];
  memset(x, 0, sizeof *x);
  x->status = words;
  x->in_use = words >> 16;
  x->control = words >> 32;
  x->mxcsr = 0x1F80;
  waits = (x->status & ~x->control & 0x3F) != 0;
  for (int i = 0; i < 8; i++) get_number(given[1 + i], x->stack[(i - (x->status >> 11)) & 7], 2);
}

static void print_x87(void) {
  const struct image *x = &images[1];
  printf(" %llx", (unsigned long long)x->control << 32 | (unsigned long long)x->in_use << 16 | x->status);
  for (int i = 0; i < 8; i++) {
    const uint64_t *from = x->stack[(i - (x->status >> 11)) & 7], number[2] = {from[0], from[1] & 0xFFFF};
    put_number(number, 2);
  }
}

int main(int count, char **arguments) {
  if (count > 1 && !strcmp(arguments[1], "cpuid")) { print_cpuid(); return 0; }
  if (count > 1 && !strcmp(arguments[1], "modes")) {
    printf("64%s%s\n", can_run(32) ? " 32" : "", can_run(16) ? " 16" : "");
    return 0;
  }
  if (count > 1 && !strcmp(arguments[1], "vectors")) { printf("%d\n", most_vectors()); return 0; }
  // INT3 wherever no case has put code, so that a jump to a wrong place stops the program.
  memset(pages(AROUND, AROUND_SIZE, 1), 0xCC, AROUND_SIZE);
  memset(pages(FAR_PAGE, PAGE, 1), 0xCC, PAGE);
  memset(pages(HIGH_PAGE, PAGE, 1), 0xCC, PAGE);
  uint8_t *page = (uint8_t *)CODE, *data = pages(DATA, 2 * PAGE, 0);
  struct notes *notes = (struct notes *)pages(NOTES, PAGE, 0);
  notes->leave = leave;
#ifndef _WIN32
  put_ways();
#endif
  // The stack for a case with none. On Windows it has to be a part of the thread's.
  _Alignas(16) volatile uint8_t room[1 << 15];
  const uint64_t own = (uintptr_t)room + sizeof room - 256;
  room[0] = 0;
  static uint8_t before[2 * PAGE];
  name_processor();
  catch_faults();
  const int most = most_vectors();
  static char line[1 << 13];
  while (fgets(line, sizeof line, stdin)) {
    char *code = strtok(line, " \r\n");
    int bits = 64;
    if (code && (!strncmp(code, "32:", 3) || !strncmp(code, "16:", 3))) { bits = atoi(code); code += 3; }
    if (!can_run(bits)) { fprintf(stderr, "this system does not run %d-bit code\n", bits); return 1; }
    code_base = bits == 64 ? 0 : CODE_BASE;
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
    // An offset is only added up to 32 bits.
    const uint64_t next = CODE + length, offset = to ? strtoull(to, 0, 16) : 0;
    const uint64_t land = offset ? (bits == 64 ? offset : (uint32_t)(offset + code_base)) : 0;
    const int jumps = land && land != next;
    if (jumps && (!can_land(land) || (land + PAD > CODE && land < next + PAD))) {
      fprintf(stderr, "no case can land at %#llx\n", (unsigned long long)land);
      return 1;
    }
    put_end(page + length, 1, bits);
    if (jumps) put_end((uint8_t *)(uintptr_t)land, 2, bits);
    uint64_t number[NUMBERS];
    for (int i = 0; i < NUMBERS; i++) {
      char *t = strtok(0, " \r\n");
      if (!t) { fprintf(stderr, "not %d numbers\n", NUMBERS); return 1; }
      number[i] = strtoull(t, 0, 16);
    }
    char *x = strtok(0, " \r\n");
    state.vectors = state.mmx = 0;
    waits = 0;
    if (x) {
      state.mxcsr = strtoull(x, 0, 16);
      char *given[AVX512 + 8];
      int count = 0;
      while ((x = strtok(0, " \r\n")) && count < AVX512 + 8) given[count++] = x;
      if (x || (count != AVX && count != MMX && count != AVX512 + 8)) {
        fprintf(stderr, "not the vectors of AVX, with MMX or not, or of AVX-512\n");
        return 1;
      }
      state.mmx = count == MMX;
      if (state.mmx) count = AVX;
      state.vectors = count == AVX ? AVX : AVX512;
      if (state.mmx) put_x87(given + AVX);
      for (int i = 0; i < count; i++) {
        const int words = count == AVX ? 4 : i < AVX512 ? 8 : 1;
        get_number(given[i], state.v + (i < AVX512 ? i * words : AVX512 * 8 + i - AVX512), words);
      }
      if ((int)state.vectors > most) { fprintf(stderr, "this processor or system has not these vectors\n"); return 1; }
    }
    memcpy(state.r, number + 1, sizeof state.r);
    const int own_stack = !state.r[4];
    const uint64_t stack = bits == 64 ? own : NO_STACK;
    if (own_stack) state.r[4] = stack;
    state.flags = (number[0] & STATUS) | 0x202;
    state.target = bits == 64 ? page : (uint8_t *)SWITCH;
    memset(before, 0xA5, sizeof before);
    memcpy(data, before, sizeof before);
    memcpy(data + WINDOW, number + 17, 8 * WORDS);
    fflush(stdout);  // so that compare.py can tell which case stopped the processor
    exception = -1;
    code_end = next;
    notes->landed = 0;
#ifndef _WIN32
    uint16_t before_it[3];
    if (bits != 64) {
      __asm__("movw %%ds, %0\nmovw %%es, %1\nmovw %%ss, %2" : "=rm"(before_it[0]), "=rm"(before_it[1]), "=rm"(before_it[2]));
      const uint16_t data = selector(bits, 1), of_case[3] = {data, data, data};
      notes->code.offset = CODE - CODE_BASE;
      notes->code.selector = selector(bits, 0);
      use_segments(of_case);
    }
#endif
    enter();
#ifndef _WIN32
    if (bits != 64) use_segments(before_it);
#endif
    // Such code only has ESP. The rest of RSP is what Linux leaves there after an interrupt, which is a part of an address
    // of its own if the stack is a 16-bit one.
    if (bits != 64) state.r[4] = (uint32_t)state.r[4];
    if (own_stack) state.r[4] -= stack;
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
    printf(" %llx", (unsigned long long)(exception >= 0 ? fault_at : notes->landed == 1 ? next : land) - code_base);
    if (state.vectors) {
      printf(" %x", state.mxcsr);
      const int words = state.vectors == AVX ? 4 : 8;
      for (uint64_t i = 0; i < state.vectors; i++) put_number(state.v + i * words, words);
      if (state.mmx) print_x87();
      if (state.vectors == AVX512) for (int i = 0; i < 8; i++) put_number(state.v + AVX512 * 8 + i, 1);
    }
    printf("\n");
  }
  return 0;
}
