/* Copyright 2026 Open Rattle contributors */
/* SPDX-License-Identifier: Apache-2.0 */
/* Stands in for macOS's <libkern/OSCacheControl.h> so that cpu.c, which is
   Mac code, builds unchanged on Linux: `cc -O1 -Ilinux cpu.c`. The program
   names its two assembly labels `_enter` and `_leave`, as Mach-O does; ELF
   has no leading underscore, so the C names are mapped onto the labels here.
   There is no MAP_JIT and no write protection of JIT pages on Linux. */
#ifndef OPEN_RATTLE_OSCACHECONTROL_H
#define OPEN_RATTLE_OSCACHECONTROL_H
#include <stddef.h>
#define MAP_JIT 0
#define enter _enter
#define leave _leave
static inline void sys_icache_invalidate(void *start, size_t len) {
  __builtin___clear_cache((char *)start, (char *)start + len);
}
static inline void pthread_jit_write_protect_np(int enabled) { (void)enabled; }
#endif
