// SPDX-License-Identifier: Apache-2.0
// Read back the linked instructions, including the displacement of BL.
// Only statically assembled functions in the generated table can run.
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint64_t (*function)(uint64_t, uint64_t);
extern void observe(uint64_t, uint64_t, uint64_t *, function, uint64_t);
struct program {
    const char *ops;
    function start;
    const unsigned char *end;
};
#include "programs.h"

int main(void) {
    size_t index, count;
    int fields;
    while ((fields = scanf("%zu%zu", &index, &count)) == 2) {
        if (index >= sizeof(programs) / sizeof(*programs) || count == 0) return 2;
        const struct program p = programs[index];
        uintptr_t pc = (uintptr_t)p.start;
        uintptr_t end = (uintptr_t)p.end;
        if (pc >= end || end - pc > 4096 || ((pc | end) & 3)) return 2;
        printf("%s %zu %" PRIuPTR, p.ops, count, pc);
        for (uintptr_t addr = pc; addr < end; addr += 4) {
            uint32_t insn;
            memcpy(&insn, (const void *)addr, sizeof insn);
            printf(" %" PRIu32, insn);
        }
        putchar('\n');
        for (size_t i = 0; i < count; ++i) {
            uint64_t x, y, flags, record[9];
            if (scanf("%" SCNu64 "%" SCNu64 "%" SCNu64, &x, &y, &flags) != 3 || flags > 15)
                return 2;
            observe(x, y, record, p.start, flags << 28);
            printf("%" PRIu64 " %" PRIu64 " %" PRIu64, x, y, flags);
            for (size_t j = 0; j < 9; ++j) printf(" %" PRIu64, record[j]);
            putchar('\n');
        }
    }
    if (fields != EOF || !feof(stdin) || ferror(stdin)) return 2;
    return fflush(stdout) == 0 && !ferror(stdout) ? 0 : 2;
}
