// An enum with no fields is an integer to C. Apple's rules for a short one are not those of the standard ABI: who
// passes or returns it extends it to 32 bits, and on the stack it takes no more than its size.

#include <stdarg.h>
#include <stdint.h>

int64_t widened(int8_t sign) { return sign; }

int64_t widened_16(int16_t sign) { return sign; }

int64_t after_eight(int a, int b, int c, int d, int e, int f, int g, int h, int8_t first, int8_t second, int16_t third,
                    int32_t fourth) {
  return first + 10 * second + 100 * third + 1000 * fourth;
}

int8_t minus(void) { return -1; }

int64_t widen_result(int8_t (*same)(int8_t)) { return same(-1); }

int64_t widen_result_16(int16_t (*same)(int16_t)) { return same(-1); }

int64_t call_after_eight(int64_t (*callee)(int, int, int, int, int, int, int, int, int8_t, int8_t, int16_t, int32_t)) {
  return callee(0, 0, 0, 0, 0, 0, 0, 0, -1, 1, -1, 4);
}

// For `...`, C passes a short enum as an `int`, which is how this reads each one.
int64_t variadic(int count, ...) {
  va_list all;
  va_start(all, count);
  int64_t sum = 0, weight = 1;
  for (int at = 0; at < count; at++, weight *= 10) sum += weight * va_arg(all, int);
  va_end(all);
  return sum;
}
