// Copyright 2026 The Rattle contributors
// SPDX-License-Identifier: Apache-2.0
// A guest's signals that confine.c answers: it may not supply the code that confine.c keeps for
// a signal aimed at a thread (AIMED), nor stop a process, and a request without its siginfo is
// refused as the kernel refuses it. Needs no Lean: cc -Wall -Wextra -Werror confine.c confine_signals.c
#define _GNU_SOURCE
#include "confine.h"
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static int failed;

static void expect(const char *what, long got, long wanted) {
  if (got == wanted) return;
  printf("FAIL %s: answered %ld, wanted %ld\n", what, got, wanted);
  failed = 1;
}

// The siginfo of the next pending SIGUSR1, or code 0 if there is none.
static siginfo_t pending(void) {
  sigset_t set;
  sigemptyset(&set), sigaddset(&set, SIGUSR1);
  siginfo_t info = {0};
  if (sigtimedwait(&set, &info, &(struct timespec){0, 0}) < 0) info.si_code = 0;
  return info;
}

int main(void) {
  sigset_t set;
  sigemptyset(&set), sigaddset(&set, SIGUSR1);
  pthread_sigmask(SIG_BLOCK, &set, NULL);
  long me = getpid(), thread = syscall(SYS_gettid);
  siginfo_t forged = {.si_code = AIMED, .si_pid = 1, .si_uid = 0};
  siginfo_t queued = {.si_code = SI_QUEUE, .si_pid = getpid(), .si_uid = getuid()};

  expect("rt_sigqueueinfo with AIMED", answer(SYS_rt_sigqueueinfo, (long[6]){me, SIGUSR1, (long)&forged}), -EPERM);
  expect("nothing arrived from it", pending().si_code, 0);
  expect("rt_tgsigqueueinfo with AIMED",
         answer(SYS_rt_tgsigqueueinfo, (long[6]){me, thread, SIGUSR1, (long)&forged}), -EPERM);
  expect("nothing arrived from it", pending().si_code, 0);
  expect("rt_tgsigqueueinfo to stop", answer(SYS_rt_tgsigqueueinfo, (long[6]){me, thread, SIGSTOP, (long)&queued}), -EPERM);
  expect("rt_tgsigqueueinfo without siginfo", answer(SYS_rt_tgsigqueueinfo, (long[6]){me, thread, SIGUSR1, 0}), -EFAULT);
  expect("nothing arrived from it", pending().si_code, 0);

  // What stays allowed: a queued signal keeps its code, and tkill and tgkill are aimed at the thread.
  expect("rt_tgsigqueueinfo queued", answer(SYS_rt_tgsigqueueinfo, (long[6]){me, thread, SIGUSR1, (long)&queued}), 0);
  expect("a queued signal keeps its code", pending().si_code, SI_QUEUE);
  expect("tgkill", answer(SYS_tgkill, (long[6]){me, thread, SIGUSR1}), 0);
  siginfo_t aimed = pending();
  expect("tgkill is aimed", aimed.si_code, AIMED);
  expect("tgkill names the thread", aimed.si_errno, thread);

  puts(failed ? "confine_signals: FAILED" : "confine_signals: ok");
  return failed;
}
