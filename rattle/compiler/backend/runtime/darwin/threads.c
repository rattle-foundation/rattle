// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// The C half of the compiler's runtime for arm64 macOS; see threads.h. The A64 half is
// compiler/backend/runtime/src/macos_arm64/ (start.rt, spawn.rt, routines.rt).
//
// Everything here runs on a Rattle stack, below sp, in the reserve below the stack's limit, except
// rattle_darwin_thread, which runs on a pthread's own stack. Nothing keeps state between calls.

#include "threads.h"

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/sysctl.h>
#include <unistd.h>

#include "shim.h"

_Static_assert((MAP_PRIVATE | MAP_ANON) == RATTLE_DARWIN_MAP_ANON_PRIVATE,
               "MAP_PRIVATE | MAP_ANON is 0x1002 on Darwin");
_Static_assert(RATTLE_DARWIN_GUARD % RATTLE_DARWIN_PAGE == 0, "the guard is whole pages");

// libSystem's private futex (sys/ulock.h in XNU), which libc++ and Rust also use. __ulock_wait2
// takes its timeout in nanoseconds, 0 meaning none; it is there from macOS 11.
extern int __ulock_wait2(uint32_t operation, void *address, uint64_t value, uint64_t timeout,
                         uint64_t value2);
extern int __ulock_wake(uint32_t operation, void *address, uint64_t wake_value);

enum {
  RATTLE_UL_COMPARE_AND_WAIT = 1,  // a u32 of this process
  RATTLE_ULF_WAKE_ALL = 0x100,
  RATTLE_ULF_NO_ERRNO = 0x1000000,  // answer minus the errno
};

// No mapping can be this large, as in the x86 runtime's pages.rt.
// 2^47 = 128 TiB, the user virtual address space on arm64 macOS.
static const uint64_t rattle_address_space = 1ull << 47;

// The most that RATTLE_STACK_BYTES may ask for.
// 2^40 = 1 TiB, a generous upper bound for any single stack.
static const uint64_t rattle_most_stack = 1ull << 40;

static uint64_t rattle_round_up(uint64_t size, uint64_t to) {
  return (size + to - 1) / to * to;
}

static void rattle_complain(const char *why) {
  static const char lead[] = "rattle start: ";
  (void)!write(2, lead, sizeof lead - 1);
  if (why) (void)!write(2, why, strlen(why));
  (void)!write(2, "\n", 1);
}

// The inputs, in one fresh region: the list `argv... NULL envp... NULL`, then the argument strings,
// then the environment strings, each with its NUL. The same layout as the x86 runtime's
// inputs::copy_strings and backend-a64's start.c.
static const char *rattle_inputs(int argc, char *const *argv, char *const *envp,
                                 uint64_t bounds[6]) {
  size_t envc = 0, bytes = 0;
  if (argc < 0) return "a negative argc";
  while (envp && envp[envc]) bytes += strlen(envp[envc++]) + 1;
  for (int i = 0; i < argc; i++) bytes += strlen(argv[i]) + 1;
  size_t list = 8 * ((size_t)argc + 1 + envc + 1);
  void *region = mmap(NULL, list + bytes + 1, PROT_READ | PROT_WRITE,
                      RATTLE_DARWIN_MAP_ANON_PRIVATE, -1, 0);
  if (region == MAP_FAILED) return "no memory for the inputs";
  char **pointers = region;
  char *at = (char *)region + list;
  bounds[0] = (uint64_t)(uintptr_t)at;
  for (int i = 0; i < argc; i++) {
    size_t size = strlen(argv[i]) + 1;
    memcpy(at, argv[i], size);
    *pointers++ = at;
    at += size;
  }
  *pointers++ = NULL;
  bounds[1] = (uint64_t)(uintptr_t)at;
  for (size_t i = 0; i < envc; i++) {
    size_t size = strlen(envp[i]) + 1;
    memcpy(at, envp[i], size);
    *pointers++ = at;
    at += size;
  }
  *pointers = NULL;
  bounds[2] = (uint64_t)(uintptr_t)at;
  bounds[3] = (uint64_t)(uintptr_t)region;
  bounds[4] = bounds[3] + 8 * ((uint64_t)argc + 1);
  bounds[5] = bounds[4] + 8 * ((uint64_t)envc + 1);
  return NULL;
}

static uint64_t rattle_memory_bytes(void) {
  uint64_t memory = 0;
  size_t size = sizeof memory;
  if (sysctlbyname("hw.memsize", &memory, &size, NULL, 0) || !memory) return rattle_most_stack;
  return memory;
}

// The sizes of the main stack and of other threads', as the x86 runtime's launch.rt picks them:
// both are the soft limit, but if that is above the machine's memory (or unlimited), the main
// stack gets the memory and the others the default. RATTLE_STACK_BYTES sets the main one.
static const char *rattle_stack_sizes(uint64_t default_stack, uint64_t *main_bytes,
                                      uint64_t *thread_bytes) {
  struct rlimit limit;
  uint64_t memory = rattle_memory_bytes(), soft = UINT64_MAX;
  if (!getrlimit(RLIMIT_STACK, &limit) && limit.rlim_cur != RLIM_INFINITY) soft = limit.rlim_cur;
  if (default_stack == 0 || default_stack > rattle_most_stack) default_stack = RATTLE_DARWIN_DEFAULT_STACK;
  if (soft <= memory) {
    *main_bytes = *thread_bytes = soft;
  } else {
    *main_bytes = memory < rattle_most_stack ? memory : rattle_most_stack;
    *thread_bytes = default_stack;
  }

  const char *setting = getenv("RATTLE_STACK_BYTES");
  if (setting && *setting) {
    char *end;
    errno = 0;
    unsigned long long value = strtoull(setting, &end, 0);
    if (*end || setting[0] == '-' || errno || value > rattle_most_stack)
      return "RATTLE_STACK_BYTES is not a number of bytes up to 2^40";
    *main_bytes = value;
  }
  if (*main_bytes < RATTLE_DARWIN_PAGE) *main_bytes = RATTLE_DARWIN_PAGE;
  if (*thread_bytes < RATTLE_DARWIN_PAGE) *thread_bytes = RATTLE_DARWIN_PAGE;
  return NULL;
}

// `bytes` of stack, from a fresh mapping whose lowest RATTLE_DARWIN_GUARD bytes are PROT_NONE.
static char *rattle_map_guarded(uint64_t bytes) {
  char *map = mmap(NULL, bytes + RATTLE_DARWIN_GUARD, PROT_READ | PROT_WRITE,
                   RATTLE_DARWIN_MAP_ANON_PRIVATE, -1, 0);
  if (map == MAP_FAILED) return NULL;
  if (mprotect(map, RATTLE_DARWIN_GUARD, PROT_NONE)) {
    munmap(map, bytes + RATTLE_DARWIN_GUARD);
    return NULL;
  }
  return map;
}

struct rattle_darwin_stack rattle_darwin_start(int argc, char **argv, char **envp, uint64_t *bounds,
                                               uint64_t *settings, uint64_t default_stack,
                                               uint64_t reserve) {
  struct rattle_darwin_stack none = {0, 0};
  const char *why;
  if ((why = rattle_inputs(argc, argv, envp, bounds))) {
    rattle_complain(why);
    return none;
  }
  if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) {
    rattle_complain("cannot ignore SIGPIPE");
    return none;
  }
  uint64_t main_bytes, thread_bytes;
  if ((why = rattle_stack_sizes(default_stack, &main_bytes, &thread_bytes))) {
    rattle_complain(why);
    return none;
  }
  settings[RATTLE_DARWIN_SETTINGS_STACK_SIZE / 8] = thread_bytes;

  if (reserve > rattle_most_stack) {
    rattle_complain("the reserve is too large");
    return none;
  }
  if (main_bytes > UINT64_MAX - reserve) {
    rattle_complain("stack size overflow");
    return none;
  }
  uint64_t sum = main_bytes + reserve;
  if (sum > rattle_address_space - RATTLE_DARWIN_PAGE) {
    rattle_complain("stack size exceeds address space");
    return none;
  }
  uint64_t bytes = rattle_round_up(sum, RATTLE_DARWIN_PAGE);
  char *map = rattle_map_guarded(bytes);
  if (!map) {
    rattle_complain("no memory for the main stack");
    return none;
  }
  char *low = map + RATTLE_DARWIN_GUARD;
  struct rattle_darwin_stack stack = {(uint64_t)(uintptr_t)(low + bytes),
                                      (uint64_t)(uintptr_t)(low + reserve)};
  return stack;
}

// A mapping of 2 MiB or more starts on a 2 MiB boundary. The heap's segments are 2 MiB, aligned:
// it maps, and if the start isn't aligned, unmaps and maps `wanted + excess`, which Linux's top-down
// mmap places ending where the first did, so aligned. Darwin maps bottom-up: that second mapping
// starts where the first did, so the heap fell back on mapping twice the size, and its segments
// weren't next to each other (M1PLUS, tests/library/pointers/heap:rebuild). Here such a mapping is
// over-mapped by 2 MiB and trimmed at both ends; the next one then starts at the trimmed tail, which
// is aligned, so the segments are mostly adjacent, as on Linux.
#define RATTLE_DARWIN_LARGE_ALIGN (2ull << 20)

uint64_t rattle_darwin_map_pages(uint64_t size) {
  if (size == 0) size = 1;
  if (size > rattle_address_space) return 0;
  if (size >= RATTLE_DARWIN_LARGE_ALIGN) {
    uint64_t page = (uint64_t)getpagesize();
    uint64_t whole = (size + page - 1) / page * page;
    void *over = mmap(NULL, whole + RATTLE_DARWIN_LARGE_ALIGN, PROT_READ | PROT_WRITE,
                      RATTLE_DARWIN_MAP_ANON_PRIVATE, -1, 0);
    if (over == MAP_FAILED) return 0;
    uint64_t start = (uint64_t)(uintptr_t)over, end = start + whole + RATTLE_DARWIN_LARGE_ALIGN;
    uint64_t aligned = (start + RATTLE_DARWIN_LARGE_ALIGN - 1) & ~(RATTLE_DARWIN_LARGE_ALIGN - 1);
    if (aligned > start) munmap(over, aligned - start);
    if (end > aligned + whole) munmap((void *)(uintptr_t)(aligned + whole), end - aligned - whole);
    return aligned;
  }
  void *pages =
      mmap(NULL, size, PROT_READ | PROT_WRITE, RATTLE_DARWIN_MAP_ANON_PRIVATE, -1, 0);
  return pages == MAP_FAILED ? 0 : (uint64_t)(uintptr_t)pages;
}

int64_t rattle_darwin_unmap_pages(uint64_t start, uint64_t size) {
  if (size == 0) return 0;
  if (munmap((void *)(uintptr_t)start, size)) return -rattle_linux_errno(errno);
  return 0;
}

int64_t rattle_darwin_wait(uint64_t word, uint64_t expected, uint64_t has_timeout,
                           uint64_t nanoseconds) {
  uint64_t timeout = 0;
  if (has_timeout & 0xff) {
    if (nanoseconds == 0) {
      sched_yield();
      return 0;
    }
    timeout = nanoseconds;
  }
  int answer = __ulock_wait2(RATTLE_UL_COMPARE_AND_WAIT | RATTLE_ULF_NO_ERRNO,
                             (void *)(uintptr_t)word, (uint32_t)expected, timeout, 0);
  if (answer >= 0) return 0;
  return -rattle_linux_errno(-answer);
}

int64_t rattle_darwin_wake(uint64_t word, uint64_t count) {
  uint32_t wanted = (uint32_t)count;
  if (wanted == 0) return 0;
  uint32_t operation = RATTLE_UL_COMPARE_AND_WAIT | RATTLE_ULF_NO_ERRNO;
  if (wanted > 1) operation |= RATTLE_ULF_WAKE_ALL;
  // -ENOENT means that none was waiting.
  while (__ulock_wake(operation, (void *)(uintptr_t)word, 0) == -EINTR) {
  }
  return 0;
}

// One write(2) at the cursor, as the x86 routine's pwritev2 of one iovec is (P5.2: no longer through the
// shim). Only the answer's errno is the shim's, in Linux's numbers.
int64_t rattle_darwin_report(uint64_t text, uint64_t size) {
  ssize_t wrote = write(2, (const void *)(uintptr_t)text, (size_t)size);
  return wrote < 0 ? -(int64_t)rattle_linux_errno(errno) : (int64_t)wrote;
}

uint64_t rattle_darwin_region_bytes(uint64_t size, uint64_t reserve, uint64_t locals_size,
                                    uint64_t default_size) {
  if (size == 0) size = default_size;
  if (size > rattle_address_space) size = rattle_address_space;
  if (reserve > rattle_address_space || locals_size > rattle_address_space) return 0;
  // Below 2^49, so nothing wraps.
  uint64_t bytes = size + locals_size + reserve + RATTLE_DARWIN_ENTRY_BYTES;
  return rattle_round_up(bytes, RATTLE_DARWIN_PAGE);
}

// What a new thread needs; it frees this first.
struct rattle_darwin_thread_start {
  rattle_darwin_enter *enter;
  uint64_t entry, argument, top, limit;
  char *map;
  uint64_t map_bytes;
};

static void *rattle_darwin_thread(void *record) {
  struct rattle_darwin_thread_start start = *(struct rattle_darwin_thread_start *)record;
  free(record);
  start.enter(start.top, start.limit, start.entry, start.argument);
  // Back on the pthread's stack: nothing runs on the region any more.
  munmap(start.map, start.map_bytes);
  return NULL;
}

uint64_t rattle_darwin_spawn(uint64_t entry, uint64_t argument, uint64_t size,
                             rattle_darwin_enter *enter, uint64_t reserve, uint64_t locals_size,
                             uint64_t default_size) {
  uint64_t bytes = rattle_darwin_region_bytes(size, reserve, locals_size, default_size);
  if (!bytes) return 0;
  char *map = rattle_map_guarded(bytes);
  if (!map) return 0;
  struct rattle_darwin_thread_start *start = malloc(sizeof *start);
  if (!start) {
    munmap(map, bytes + RATTLE_DARWIN_GUARD);
    return 0;
  }
  char *low = map + RATTLE_DARWIN_GUARD;
  start->enter = enter;
  start->entry = entry;
  start->argument = argument;
  start->top = (uint64_t)(uintptr_t)(low + bytes - locals_size);
  start->limit = (uint64_t)(uintptr_t)(low + reserve);
  start->map = map;
  start->map_bytes = bytes + RATTLE_DARWIN_GUARD;

  pthread_attr_t attributes;
  pthread_t thread;
  int refused = pthread_attr_init(&attributes);
  if (!refused) {
    pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    pthread_attr_setstacksize(&attributes, RATTLE_DARWIN_PTHREAD_STACK);
    refused = pthread_create(&thread, &attributes, rattle_darwin_thread, start);
    pthread_attr_destroy(&attributes);
  }
  if (refused) {
    free(start);
    munmap(map, bytes + RATTLE_DARWIN_GUARD);
    return 0;
  }
  return 1;
}
