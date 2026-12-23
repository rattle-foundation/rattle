// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// The C half of the compiler's runtime for arm64 macOS (compiler/backend/runtime/src/macos_arm64.rt):
// the start's setup, pages, waiting and waking, threads, and the panic's report. The runtime's A64
// routines call these with the arguments in x0-x5 as they got them, and take the answer from x0.
// Every argument is a full 64-bit register, and each function narrows its own, since Rattle code
// does not extend narrow values as Apple's C convention asks.
//
// Link it with shim.c into every program: `cc prog.o shim.o threads.o -o prog`.

#ifndef RATTLE_DARWIN_THREADS_H
#define RATTLE_DARWIN_THREADS_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum {
  // The page size of arm64 macOS. Every stack and region is a multiple of it.
  RATTLE_DARWIN_PAGE = 16384,
  // The PROT_NONE pages below each stack. A fault there ends the process (SIGBUS or SIGSEGV).
  RATTLE_DARWIN_GUARD = 16384,
  // The pthread's own stack under a Rattle thread, which only threads.c and `enter` use.
  RATTLE_DARWIN_PTHREAD_STACK = 64 << 10,
  // Room at the top of a spawned thread's stack, as the x86 runtime's ENTRY_BYTES.
  RATTLE_DARWIN_ENTRY_BYTES = 16,
  // Default stack size when no RATTLE_STACK_BYTES is set and rlimit is unavailable: 8 MiB.
  RATTLE_DARWIN_DEFAULT_STACK = 8 << 20,
};

// Offsets into Runtime::Settings, as the x86 runtime has them (thread.rt): the tables' start and
// size, which the A64 start writes, and the default stack size of a thread, which this writes.
#define RATTLE_DARWIN_SETTINGS_STACK_SIZE 16

// MAP_PRIVATE | MAP_ANON on Darwin.
#define RATTLE_DARWIN_MAP_ANON_PRIVATE 0x1002

// The stack that Start moves to, or top = 0 if it could not be made.
struct rattle_darwin_stack {
  uint64_t top;    // where the stack ends, 16 KiB aligned; sp starts here
  uint64_t limit;  // the lowest sp a prologue may set: the stack's lowest byte plus the reserve
};

// Called by Start, which is C's `main`, before Rattle's `main` runs:
//  - copies the arguments and the environment into one fresh mapping and writes the six words of
//    `bounds` (the static `input_bounds`): [0] the first argument string, [1] the first variable
//    (the end of the arguments), [2] the end of all strings, [3] the list `argv... NULL`, [4] the
//    list `envp... NULL`, [5] the end of the lists;
//  - ignores SIGPIPE, so that a write to a closed pipe gives EPIPE;
//  - picks the main stack's size: RATTLE_STACK_BYTES if it is set (decimal, or hex with 0x), else
//    the soft RLIMIT_STACK, and the default if that is unlimited or above the machine's memory;
//  - writes the default size of other threads' stacks to settings[16]: that limit, or the default
//    if the limit was not used;
//  - maps the stack, that size plus `reserve`, with a 16 KiB PROT_NONE guard below it.
// On failure it writes a line to standard error and gives top = 0.
struct rattle_darwin_stack rattle_darwin_start(int argc, char **argv, char **envp, uint64_t *bounds,
                                               uint64_t *settings, uint64_t default_stack,
                                               uint64_t reserve);

// MapPages: `size` bytes of zeros (at least one page), or 0 if mmap refuses.
uint64_t rattle_darwin_map_pages(uint64_t size);

// UnmapPages: unmaps whole pages; a size of 0 does nothing. Answers 0 or minus a Linux errno.
int64_t rattle_darwin_unmap_pages(uint64_t start, uint64_t size);

// Wait: sleeps while the u32 at `word` equals `expected`, until a wake, a signal or the timeout,
// if `has_timeout` (its low byte) is set. A timeout of 0 only yields. It may end early, as a
// futex wait may. Answers 0, or minus a Linux errno (ETIMEDOUT 110, EINTR 4, EFAULT 14).
int64_t rattle_darwin_wait(uint64_t word, uint64_t expected, uint64_t has_timeout,
                           uint64_t nanoseconds);

// Wake: wakes one waiter on `word` if the low 32 bits of `count` are 1, and all of them if they
// are more; 0 wakes none. Answers 0.
int64_t rattle_darwin_wake(uint64_t word, uint64_t count);

// report: writes `size` bytes at `text` to standard error with one write(2), as the x86 routine's
// pwritev2 of one iovec at the cursor does. Answers the bytes written or minus a Linux errno.
int64_t rattle_darwin_report(uint64_t text, uint64_t size);

// The second half of the Spawn routine, called on the new thread's own pthread stack. It moves to
// the region's stack at `top`, with `limit` in x27, calls the entry and returns.
typedef void rattle_darwin_enter(uint64_t top, uint64_t limit, uint64_t entry, uint64_t argument);

// Spawn: maps a region of `size` bytes of stack (the default `default_size` if `size` is 0, at
// most 2^47) plus `locals_size` and `reserve` and RATTLE_DARWIN_ENTRY_BYTES, in whole pages, with a
// 16 KiB guard below it, and starts a detached pthread that calls
//   enter(region + region_size - locals_size, region + reserve, entry, argument)
// and then unmaps the region. Answers 1, or 0 if mmap or pthreads refuse.
uint64_t rattle_darwin_spawn(uint64_t entry, uint64_t argument, uint64_t size,
                             rattle_darwin_enter *enter, uint64_t reserve, uint64_t locals_size,
                             uint64_t default_size);

// The size of a spawned thread's region (without the guard), as rattle_darwin_spawn maps it, or
// 0 if it would not fit in the address space.
uint64_t rattle_darwin_region_bytes(uint64_t size, uint64_t reserve, uint64_t locals_size,
                                    uint64_t default_size);

#ifdef __cplusplus
}
#endif

#endif
