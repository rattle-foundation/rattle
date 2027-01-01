// What a program calls through `extern "C" fn` pointers, and what calls the pointers that the program passes on.

#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct { float x, y; } Point;
typedef struct { double a, b, c, d; } Four;
typedef struct { double weight; int32_t count; } Mixed;
typedef struct { int32_t a, b, c; } Three;
typedef struct { uint8_t bytes[21]; } Large;

// A direct call loads this address from the image's table of imports.
uint64_t twice(uint64_t it) { return 2 * it; }

int64_t many(int8_t a, uint8_t b, int16_t c, uint16_t d, int32_t e, uint32_t f, int64_t g, uint64_t h, int8_t i,
             uint8_t j, int16_t k, bool l, uint16_t m, int32_t n, int8_t o, int64_t p) {
  int64_t all[] = {a, b, c, d, e, f, g, h, i, j, k, l, m, n, o, p}, sum = 0;
  for (int at = 0; at < 16; at++) sum += (at + 1) * all[at];
  return sum;
}

double floats(float a, double b, float c, double d, float e, double f, float g, double h, float i, double j, float k,
              int8_t last) {
  return a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7 * g + 8 * h + 9 * i + 10 * j + 11 * k + 12 * last;
}

Point turned(Point it) { return (Point){-it.y, it.x}; }

Four shifted(Four it, double by) { return (Four){it.a + by, it.b + by, it.c + by, it.d + by}; }

Mixed scaled(Mixed it, int32_t by) { return (Mixed){it.weight * by, it.count * by}; }

Three rotated(int a, int b, int c, int d, int e, int f, int g, Three it, int32_t last) {
  return (Three){it.b + a + b + c + d + e + f + g, it.c, it.a + last};
}

Large reversed(Large it) {
  Large result;
  for (int at = 0; at < 21; at++) result.bytes[at] = it.bytes[20 - at];
  return result;
}

__int128 negated(int a, __int128 it) { return a - it; }

int64_t signs(int8_t a, int16_t b) { return (int64_t)a * 1000000 + b; }

int8_t low_byte(int64_t it) { return (int8_t)it; }

uint16_t low_half(int64_t it) { return (uint16_t)it; }

// Apple's ABI leaves the high half of the register undefined for a 32-bit result.
__attribute__((naked)) int32_t minus_five(void) { __asm__("mov x0, #0xfffb\n movk x0, #0xffff, lsl #16\n movk x0, #0x1234, lsl #32\n ret"); }

uint32_t total(const uint32_t *start, uintptr_t length) {
  uint32_t sum = 0;
  for (uintptr_t at = 0; at < length; at++) sum += start[at];
  return sum;
}

typedef uint64_t (*Word)(uint64_t);

typedef struct { uint64_t before; Word function; uint64_t after; } Entry;

Word choose(bool ours, Word other) { return ours ? twice : other; }

uint64_t call_entry(Entry it) { return it.function(it.before) + it.after; }

void fill_entry(Entry *it) { it->function = twice; }

Word pass_through(Word it) { return it; }

// It has values of its own in the registers that a callee must keep, which are the program's x26 to x28 too. As a stack
// limit, the last one would stop any function: the comparison is signed, so it is the highest there is.
uint64_t call_here(Word function, uint64_t argument) {
  register uint64_t a __asm__("x26") = 3, b __asm__("x27") = 4, c __asm__("x28") = INT64_MAX;
  __asm__ volatile("" : "+r"(a), "+r"(b), "+r"(c));
  uint64_t result = function(argument);
  __asm__ volatile("" : "+r"(a), "+r"(b), "+r"(c));
  if (a != 3 || b != 4 || c != INT64_MAX) abort();
  return result;
}

typedef uint64_t (*Caller)(Word, uint64_t);

// C's own address of it. The program's pointer to an import goes through code that changes x16 and x17, and this one
// doesn't.
Caller its_address(void) { return call_here; }

// Calls `first`, and then `second` with SP lower by `below` and with a value of its own in x28. In between it leaves
// x16 and x17 as they are.
__attribute__((naked)) uint64_t call_lower(Word first, Word second, uint64_t below) {
  __asm__("stp x29, x30, [sp, #-48]!\n stp x19, x20, [sp, #16]\n str x28, [sp, #32]\n mov x29, sp\n"
          "mov x19, x1\n mov x20, x2\n mov x8, x0\n mov x0, #20\n blr x8\n"
          "sub sp, sp, x20\n mov x28, #0x7fffffffffffffff\n mov x0, #41\n blr x19\n"
          "mov sp, x29\n ldr x28, [sp, #32]\n ldp x19, x20, [sp, #16]\n ldp x29, x30, [sp], #48\n ret");
}

static void *call_with_five(void *function) { return (void *)call_here((Word)function, 5); }

uint64_t call_on_new_thread(Word function) {
  pthread_t thread;
  void *result;
  if (pthread_create(&thread, NULL, call_with_five, (void *)function) || pthread_join(thread, &result)) abort();
  return (uint64_t)result;
}

// Nothing after the call may run if it panics.
uint64_t call_and_tell(Word function) {
  uint64_t result = function(0);
  puts("returned");
  fflush(stdout);
  return result;
}
