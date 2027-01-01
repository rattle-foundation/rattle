// Calls back on several kinds of thread, with each kind of value that AAPCS64 passes in its own way.

#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>

typedef uint64_t (*Callback)(uint64_t);

static _Atomic uint64_t dropped;

uint64_t add_to_dropped(uint64_t amount) { return dropped += amount; }

// It has values of its own in the registers that a callee must keep, which are Rattle's x26 to x28 too.
uint64_t call_here(Callback callback, uint64_t argument) {
    register uint64_t a __asm__("x19") = 1, b __asm__("x25") = 2, c __asm__("x26") = 3;
    register uint64_t d __asm__("x27") = 4, e __asm__("x28") = 5;

    __asm__ volatile("" : "+r"(a), "+r"(b), "+r"(c), "+r"(d), "+r"(e));
    uint64_t result = callback(argument);
    __asm__ volatile("" : "+r"(a), "+r"(b), "+r"(c), "+r"(d), "+r"(e));

    if (a != 1 || b != 2 || c != 3 || d != 4 || e != 5) abort();
    return result;
}

static void *call_twice(void *callback) {
    call_here((Callback)callback, 1);
    return (void *)call_here((Callback)callback, 2);
}

uint64_t call_twice_on_new_thread(Callback callback) {
    pthread_t thread;
    void *result;
    if (pthread_create(&thread, NULL, call_twice, (void *)callback) || pthread_join(thread, &result)) abort();
    return (uint64_t)result;
}

static void call_one_time(void *callback) { call_here((Callback)callback, 1); }

void call_as_this_thread_ends(Callback callback) {
    pthread_key_t key;
    if (pthread_key_create(&key, call_one_time) || pthread_setspecific(key, (void *)callback)) abort();
}

typedef struct { float x, y; } Point;
typedef struct { double weight; int32_t count; } Mixed;
typedef struct { uint64_t low, high; } Pair;
typedef struct { uint8_t bytes[21]; } Large;

bool points(Point (*add)(Point, Point)) {
    Point sum = add((Point){1.5, 2}, (Point){0.25, -4});
    return sum.x == 1.75 && sum.y == -2;
}

bool mixed(Mixed (*scale)(Mixed, int32_t)) {
    Mixed scaled = scale((Mixed){0.5, -3}, 4);
    return scaled.weight == 2 && scaled.count == -12;
}

bool pair_after_seven(uint64_t (*after)(int, int, int, int, int, int, int, Pair, uint64_t)) {
    return after(1, 2, 3, 4, 5, 0, 0, (Pair){6, 7}, 8) == 8775;
}

bool large(Large (*reversed)(Large)) {
    Large it;
    for (int index = 0; index < 21; index++) it.bytes[index] = index;
    it = reversed(it);
    return it.bytes[0] == 20 && it.bytes[20] == 0;
}

bool nine_floats(double (*ninth)(double, double, double, double, double, double, double, float, double, int)) {
    return ninth(1, 2, 3, 4, 5, 6, 7, 0.5, 9, 3) == 27.5;
}
