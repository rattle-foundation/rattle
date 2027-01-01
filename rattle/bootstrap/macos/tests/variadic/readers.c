// Functions with a variable number of arguments, which Apple's ARM64 ABI passes on the stack, in slots of 8 bytes.
// Each reads its arguments as C says and adds up what it read, each weighed by its place.

#include <stdarg.h>
#include <stdint.h>

typedef struct { uint8_t bytes[3]; } Small;
typedef struct { float x, y; } Point;
typedef struct { float x, y, z; } Space;
typedef struct { double weight; int32_t count; } Mixed;
typedef struct { double a, b, c, d; } Quad;
typedef struct { uint8_t bytes[21]; } Large;
typedef struct { unsigned __int128 value; } Wide;

// One argument for each letter: `i` int, `l` 64 bits, `d` double, `p` pointer to a double, `s` a slice of doubles,
// and a struct for each of the others.
static double read_all(const char *kinds, va_list all) {
    double sum = 0;
    for (int at = 0; kinds[at]; at++) {
        double value = 0;
        switch (kinds[at]) {
            case 'i': value = va_arg(all, int); break;
            case 'l': value = (double)va_arg(all, int64_t); break;
            case 'd': value = va_arg(all, double); break;
            case 'p': value = *va_arg(all, const double *); break;
            case 's': {
                const double *items = va_arg(all, const double *);
                uint64_t count = va_arg(all, uint64_t);
                for (uint64_t i = 0; i < count; i++) value += items[i];
                break;
            }
            case 'S': {
                Small it = va_arg(all, Small);
                value = it.bytes[0] + 10 * it.bytes[1] + 100 * it.bytes[2];
                break;
            }
            case 'P': { Point it = va_arg(all, Point); value = it.x + 10 * it.y; break; }
            case 'F': { Space it = va_arg(all, Space); value = it.x + 10 * it.y + 100 * it.z; break; }
            case 'M': { Mixed it = va_arg(all, Mixed); value = it.weight + 10 * it.count; break; }
            case 'Q': { Quad it = va_arg(all, Quad); value = it.a + 10 * it.b + 100 * it.c + 1000 * it.d; break; }
            case 'L': {
                Large it = va_arg(all, Large);
                for (int i = 0; i < 21; i++) value += it.bytes[i] * (i + 1);
                break;
            }
            case 'W': { Wide it = va_arg(all, Wide); value = (double)(it.value >> 64) + (double)(uint64_t)it.value; break; }
        }
        sum += value * (at + 1);
    }
    return sum;
}

#define READ_AFTER(last, fixed)          \
    va_list all;                         \
    va_start(all, last);                 \
    double sum = read_all(kinds, all);   \
    va_end(all);                         \
    return sum + (fixed)

double after_one(const char *kinds, ...) { READ_AFTER(kinds, 0); }

// The fixed parameters fill `x0` to `x7`.
double after_eight_words(const char *kinds, int b, int c, int d, int e, int f, int g, int h, ...) {
    READ_AFTER(h, 1000000.0 * (b + 2 * c + 3 * d + 4 * e + 5 * f + 6 * g + 7 * h));
}

// The last one is on the stack, in 4 bytes, so the first argument after it is at 8.
double after_nine_words(const char *kinds, int b, int c, int d, int e, int f, int g, int h, int i, ...) {
    READ_AFTER(i, 1000000.0 * (b + 2 * c + 3 * d + 4 * e + 5 * f + 6 * g + 7 * h + 8 * i));
}

// The last three are on the stack, at 0, 4 and 8, so the first argument after them is at 16 and not at 12.
double after_eleven_words(const char *kinds, int b, int c, int d, int e, int f, int g, int h, int8_t i, int j, int k, ...) {
    READ_AFTER(k, 1000000.0 * (b + 2 * c + 3 * d + 4 * e + 5 * f + 6 * g + 7 * h + 8 * i + 9 * j + 10 * k));
}

// The ninth float is on the stack, in 4 bytes, and general registers are left.
double after_nine_floats(const char *kinds, double a, float b, double c, float d, double e, float f, double g, float h,
                         float i, int j, ...) {
    READ_AFTER(j, 1000000.0 * (a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7 * g + 8 * h + 9 * i + 10 * j));
}

// Its result is written where the caller says, in `x8`.
Quad quad_after(int count, ...) {
    va_list all;
    va_start(all, count);
    Quad it = {0, 0, 0, count};
    if (count > 0) it.a = va_arg(all, double);
    if (count > 1) it.b = va_arg(all, int);
    if (count > 2) it.c = va_arg(all, double);
    va_end(all);
    return it;
}

Large large_after(int count, ...) {
    va_list all;
    va_start(all, count);
    Large it = {{0}};
    for (int i = 0; i < count; i++) it.bytes[i] = (uint8_t)va_arg(all, int);
    va_end(all);
    return it;
}
