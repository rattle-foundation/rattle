// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// The entry point of a program that links C or Rust objects, in place of `_main` (`ld -e`).
//
// Their constructors run before `main` and may change the environment. dyld passes `main` the list
// that the kernel gave, and setenv, or an assignment to environ, can put another one in its place.
// So this passes the current one. A program with no foreign object starts at `_main` itself.

#include <crt_externs.h>

extern int main(int argc, char **argv, char **envp, char **apple);

int rattle_darwin_main(int argc, char **argv, char **envp, char **apple) {
  (void)envp;
  return main(argc, argv, *_NSGetEnviron(), apple);
}
