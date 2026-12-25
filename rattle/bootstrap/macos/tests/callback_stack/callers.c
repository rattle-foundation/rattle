// What calls the program back, on stacks of each kind, and says what the stack limit has to be there.

#define _XOPEN_SOURCE 600
#define _DARWIN_C_SOURCE
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <ucontext.h>
#include <unistd.h>

typedef uint64_t (*Word)(uint64_t);

static pthread_key_t a_key;

// Before the program makes its thread-specific keys, this takes all but as many as KEYS_LEFT says, if it is set. Those
// that are left are not next to one another. It stops the program if that isn't a number, or more than it can give back.
__attribute__((constructor)) static void take_keys(void) {
  static pthread_key_t taken[4096];
  const char *left = getenv("KEYS_LEFT");
  int count = 0;
  if (pthread_key_create(&a_key, NULL)) abort();
  if (!left) return;
  char *end;
  long wanted = strtol(left, &end, 10);
  if (*left < '0' || *left > '9' || *end) abort();
  while (count < 4096 && !pthread_key_create(&taken[count], NULL)) count++;
  if (count == 4096 || wanted > count / 2) abort();
  for (long i = 0; i < wanted; i++)
    if (pthread_key_delete(taken[count -= 2])) abort();
}

uint64_t call_here(Word function, uint64_t argument) { return function(argument) + 1; }

// Goes to `function` as its first and last act, so SP, x16 and x17 are as the program left them.
__attribute__((naked)) uint64_t jump_to(Word function, uint64_t argument) {
  __asm__("mov x2, x0\n mov x0, x1\n br x2");
}

// C's own pointer to it. The program's leads through code of the program, which changes x16 and x17.
uint64_t (*pointer_to_jump_to(void))(Word, uint64_t) { return jump_to; }

// Calls `function` with another x28, and never returns. So it has nothing to keep, and SP, x16 and x17 are as the
// program left them here too.
__attribute__((naked)) static uint64_t call_and_exit(Word function, uint64_t argument) {
  __asm__("mov x28, #0\n mov x2, x0\n mov x0, x1\n blr x2\n b __exit");
}

// C's own pointer again.
uint64_t (*pointer_to_call_and_exit(void))(Word, uint64_t) { return call_and_exit; }

static uintptr_t stack_end(void) {
  pthread_t self = pthread_self();
  return (uintptr_t)pthread_get_stackaddr_np(self) - pthread_get_stacksize_np(self);
}

// The bytes from here to the end of the thread's stack.
uint64_t stack_left(void) { return (uintptr_t)__builtin_frame_address(0) - stack_end(); }

// x28 has the program's stack limit, and C keeps it.
__attribute__((naked)) uint64_t limit(void) { __asm__("mov x0, x28\n ret"); }

// Whether `limit` is right for a callback that calls this. It is the higher of two: 384 KiB below SP as the callback
// begins, which is a little above here, and, if this is the thread's stack, 128 KiB above its end, or a quarter of a small
// one.
uint64_t is_right(uint64_t limit) {
  uintptr_t here = (uintptr_t)__builtin_frame_address(0), end = stack_end(), below = here - (384 << 10);
  uint64_t size = pthread_get_stacksize_np(pthread_self()), room = size / 4 < 128 << 10 ? size / 4 : 128 << 10;
  int is_inside = here - end < size;
  if (limit < below || (is_inside && limit < end + room)) return 0;
  return limit < below + (8 << 10) || (is_inside && limit == end + room);
}

// They look at the first and the last byte of each struct, which the caller has copied to the stack.
typedef struct { uint8_t bytes[300 << 10]; } Large;
typedef struct { uint8_t bytes[64 << 10]; } Part;
typedef struct { uint8_t bytes[4 << 20]; } Huge;
#define ENDS(it) (it.bytes[0] + it.bytes[sizeof it.bytes - 1])

uint64_t take_one(Large it) { return ENDS(it); }

uint64_t take_part(Part it) { return ENDS(it); }

uint64_t take_huge(Huge it) { return ENDS(it); }

uint64_t take_eight(Part a, Part b, Part c, Part d, Part e, Part f, Part g, Part h) {
  return ENDS(a) + ENDS(b) + ENDS(c) + ENDS(d) + ENDS(e) + ENDS(f) + ENDS(g) + ENDS(h);
}

// Ends the program with 43 if the copy, which the caller has made at `it`, begins below the stack limit in x28.
__attribute__((used)) static uint64_t take_copy(const Large *it, uintptr_t limit) {
  if ((uintptr_t)it < limit) _exit(43);
  return ENDS((*it));
}

// C gets the address of a large struct, and the limit is still in x28 as it is entered.
__attribute__((naked)) uint64_t take_above_limit(Large it) { __asm__("mov x1, x28\n b _take_copy"); }

// The struct's address is on the stack here, after eight arguments in registers.
uint64_t take_last(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f, uint64_t g, uint64_t h,
                   Large it, uint64_t last) {
  return a + b + c + d + e + f + g + h + ENDS(it) + last;
}

// A stack of `size` bytes has 1 MiB of the program's memory below it, and no guard between them. `look` ends the program
// with 43 if code on the stack has changed that memory. It looks after the call, and `stopped` does if the call ends in a
// signal: it is a signal handler with a stack of its own.
enum { BELOW = 1 << 20 };

static const char *volatile watched;

static void look(void) {
  for (const char *at = watched - BELOW; at < watched; at++)
    if (*at != 7) _exit(43);
}

// The program goes on where it stopped, so the signal comes again, and ends it.
static void stopped(int number) {
  look();
  signal(number, SIG_DFL);
}

// Each thread has to say by itself where its signal handlers run.
static void watch(void) {
  static char own[64 << 10];
  stack_t stack = {.ss_sp = own, .ss_size = sizeof own};
  struct sigaction action = {.sa_handler = stopped, .sa_flags = SA_ONSTACK};
  if (sigaltstack(&stack, NULL) || sigaction(SIGTRAP, &action, NULL) || sigaction(SIGSEGV, &action, NULL) ||
      sigaction(SIGBUS, &action, NULL)) abort();
}

static char *new_stack(size_t size) {
  char *all = mmap(NULL, BELOW + size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
  if (all == MAP_FAILED) abort();
  memset(all, 7, BELOW);
  watched = all + BELOW;
  return all + BELOW;
}

typedef struct { Word function; uint64_t argument, result; } Call;

static void *run(void *call) {
  Call *it = call;
  watch();
  it->result = it->function(it->argument);
  return NULL;
}

uint64_t on_thread(uint64_t size, Word function, uint64_t argument) {
  char *stack = new_stack(size);
  Call call = {function, argument, 0};
  pthread_attr_t attributes;
  pthread_t thread;
  if (pthread_attr_init(&attributes) || pthread_attr_setstack(&attributes, stack, size) ||
      pthread_create(&thread, &attributes, run, &call) || pthread_join(thread, NULL)) abort();
  look();
  return call.result;
}

typedef uint64_t (*Eight)(double, double, double, double, double, double, double, double);

static void *run_eight(void *function) {
  Eight eight = *(Eight *)function;
  // The first callback of this thread, and the next.
  return (void *)(eight(1, 2, 3, 4, 5, 6, 7, 8) * 1000000000 + eight(1, 2, 3, 4, 5, 6, 7, 8));
}

// What `function` gives in a new thread's first two callbacks, one after the other as decimal numbers.
uint64_t eight_on_thread(Eight function) {
  pthread_t thread;
  void *result;
  if (pthread_create(&thread, NULL, run_eight, &function) || pthread_join(thread, &result)) abort();
  return (uint64_t)result;
}

static Call the_call;

static void run_the_call(void) { the_call.result = the_call.function(the_call.argument); }

#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static uint64_t in_coroutine_on(char *stack, uint64_t size, Word function, uint64_t argument) {
  static ucontext_t here, there;
  the_call = (Call){function, argument, 0};
  if (getcontext(&there)) abort();
  there.uc_stack.ss_sp = stack;
  there.uc_stack.ss_size = size;
  there.uc_link = &here;
  watch();
  makecontext(&there, run_the_call, 0);
  if (swapcontext(&here, &there)) abort();
  look();
  return the_call.result;
}

uint64_t in_coroutine(uint64_t size, Word function, uint64_t argument) {
  return in_coroutine_on(new_stack(size), size, function, argument);
}

// The coroutine's stack of 1 MiB is a local array here, with the watched memory below it. So it is part of the thread's.
uint64_t in_carved_coroutine(Word function, uint64_t argument) {
  _Alignas(16) char own[BELOW + (1 << 20)];
  memset(own, 7, BELOW);
  watched = own + BELOW;
  return in_coroutine_on(own + BELOW, sizeof own - BELOW, function, argument);
}

// Calls `function(a, b)` with SP at `sp`, and nothing of its own there.
__attribute__((naked)) static uint64_t call_at(char *sp, void *function, uint64_t a, uint64_t b) {
  __asm__("stp x29, x30, [sp, #-32]!\n str x19, [sp, #16]\n mov x19, sp\n mov sp, x0\n mov x9, x1\n mov x0, x2\n"
          "mov x1, x3\n blr x9\n mov sp, x19\n ldr x19, [sp, #16]\n ldp x29, x30, [sp], #32\n ret");
}

// As `RT_MAP_PAGES` calls it.
__attribute__((naked)) static void map_a_page(void) {
  __asm__("mov x0, #0\n mov x1, #1\n mov x2, #3\n mov x3, #0x1002\n mov x4, #-1\n mov x5, #0\n b _mmap");
}

// The stack of a callback here is OVER bytes at `below + UNDER`.
enum { UNDER = 16 << 10, OVER = 48 << 10 };

// How many bytes below SP `function` changes, if SP is `left` bytes above UNDER.
static uint64_t depth_at(char *below, uint64_t left, int fill, void *function, uint64_t a, uint64_t b) {
  char *sp = below + UNDER + left, *at = below;
  memset(below, fill, UNDER + left);
  call_at(sp, function, a, b);
  while (at < sp && *at == (char)fill) at++;
  return sp - at;
}

// A byte that gets the value it had looks unchanged, so there are two.
static const int fills[] = {0x07, 0xe9};

static uint64_t depth(void *function, uint64_t a, uint64_t b) {
  static _Alignas(16) char stack[UNDER + OVER];
  uint64_t most = 0;
  for (int i = 0; i < 2; i++) {
    uint64_t one = depth_at(stack, 0, fills[i], function, a, b);
    if (one > most) most = one;
  }
  return most;
}

typedef struct { Word function; char *below; uint64_t left, first, second; int fill, in_handler; } Border;

static __thread Border *the_border;

static void call_twice(int number) {
  Border *it = the_border;
  it->first = depth_at(it->below, it->left, it->fill, it->function, 1, 0);
  it->second = depth_at(it->below, it->left, it->fill, it->function, 1, 0);
}

static void *run_border(void *border) {
  Border *it = border;
  the_border = it;
  it->below = mmap(NULL, UNDER + OVER, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
  if (it->below == MAP_FAILED) abort();
  if (it->in_handler) {
    stack_t stack = {.ss_sp = it->below + UNDER, .ss_size = OVER};
    struct sigaction action = {.sa_handler = call_twice, .sa_flags = SA_ONSTACK};
    sigset_t signals;
    if (sigemptyset(&signals) || sigaddset(&signals, SIGUSR1) || pthread_sigmask(SIG_UNBLOCK, &signals, NULL) ||
        sigaltstack(&stack, NULL) || sigaction(SIGUSR1, &action, NULL) || pthread_kill(pthread_self(), SIGUSR1)) abort();
  } else {
    call_twice(0);
  }
  munmap(it->below, UNDER + OVER);
  return NULL;
}

// Each callback writes at least the 240 bytes of its caller. With less, it didn't run.
static int is_within(const Border *it, uint64_t first, uint64_t later) {
  if (it->first >= 240 && it->first <= first && it->second >= 240 && it->second <= later) return 1;
  uint64_t self = (uint64_t)pthread_self();
  fprintf(stderr, "with %llu bytes left, it uses %llu and then %llu, not %llu and %llu\n", it->left, it->first, it->second,
          first, later);
  fprintf(stderr, "pthread_self uses %llu, pthread_get_stackaddr_np %llu, pthread_get_stacksize_np %llu, "
          "pthread_getspecific %llu, pthread_setspecific %llu, mmap %llu\n", depth(pthread_self, 0, 0),
          depth(pthread_get_stackaddr_np, self, 0), depth(pthread_get_stacksize_np, self, 0),
          depth(pthread_getspecific, a_key, 0), depth(pthread_setspecific, a_key, 1), depth(map_a_page, 0, 0));
  return 0;
}

// A callback that does nothing must not write lower than the code that calls it needs, as it was before callbacks looked
// at the thread's stack. That is 240 bytes for its caller's registers and arguments and 16 for `RT_ENTER`, and below them
// what pthread_getspecific and pthread_setspecific use. In a thread's first callback of a program with thread locals,
// `RT_MAP_PAGES` saves 16 more and calls mmap. The first numbers are this compiler's. What the system's functions use
// differs between versions of macOS, so this measures it.
//
// Gives 42 if that holds with `left` bytes of the stack left, in steps of 16, on stacks that C made and on a signal
// handler's, in the first callback of each thread and in the next. The thread that calls this is the program's own and
// must not have called back yet. It has its locals already, so its first callback has no reason to use more.
uint64_t border(Word nothing, uint64_t has_locals) {
  uint64_t get = depth(pthread_getspecific, a_key, 0), set = depth(pthread_setspecific, a_key, 1);
  uint64_t later = 256 + get, first = 256 + (get > set ? get : set), map = 272 + depth(map_a_page, 0, 0);
  if (has_locals && map > first) first = map;
  Border own = {.function = nothing, .left = 1024, .fill = fills[0]};
  run_border(&own);
  if (!is_within(&own, later, later)) return 1;
  uint64_t is_below = 0;
  for (uint64_t left = 16; left <= first + 128; left += 16)
    for (int i = 0; i < 4; i++) {
      Border it = {.function = nothing, .left = left, .fill = fills[i & 1], .in_handler = i >> 1};
      pthread_t thread;
      if (pthread_create(&thread, NULL, run_border, &it) || pthread_join(thread, NULL)) abort();
      if (!is_within(&it, first, later)) return 1;
      is_below |= it.first > left && it.second > left;
    }
  return is_below ? 42 : 2;
}
