// SPDX-License-Identifier: Apache-2.0
#ifdef NDEBUG
#error "exit probe requires assertions"
#endif
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

extern void exit_sequence(uint64_t status, uintptr_t base) __attribute__((noreturn));
static int writer;
static void mark(void) {
    char c = 'E';
    if (write(writer, &c, 1) != 1) _exit(113);
}

static void trial(uint64_t status, int immediate) {
    int fds[2];
    assert(pipe(fds) == 0);
    pid_t child = fork();
    assert(child >= 0);
    if (child == 0) {
        close(fds[0]);
        writer = fds[1];
        assert(atexit(mark) == 0);
        if (immediate) _exit((int)status);
        void (*slot)(int) = exit;
        exit_sequence(status, (uintptr_t)&slot - 0x3714000);
    }
    close(fds[1]);
    int result;
    assert(waitpid(child, &result, 0) == child);
    assert(WIFEXITED(result) && WEXITSTATUS(result) == (status & 255));
    char c;
    if (!immediate) assert(read(fds[0], &c, 1) == 1 && c == 'E');
    assert(read(fds[0], &c, 1) == 0);
    close(fds[0]);
}

int main(void) {
    const uint64_t values[] = {0, 1, 42, 127, 128, 255, 256, 257, 0x7fffffff,
        0x80000000, 0xffffffff, UINT64_MAX, UINT64_C(0xdeadbeef0000002a)};
    for (unsigned i=0; i<sizeof values/sizeof values[0]; i++) trial(values[i],0);
    trial(42,1);
    puts("PASS 13 exit status and callback cases, one immediate-exit control");
}
