// SPDX-License-Identifier: Apache-2.0
#include <crt_externs.h>
#include <mach-o/ldsyms.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int inspect_entry(int argc, char **argv, char **envp, uintptr_t sp, char **saved_args,
                  char **saved_env, uintptr_t base, uintptr_t pc) {
    if (sp & 15) return 1;
    if (base + ENTRY_OFFSET != pc) return 8;
    if (saved_args != argv || saved_env != envp) return 9;
    // The driver compares this displacement with LC_MAIN from the linked file.
    uintptr_t header = (uintptr_t)&_mh_execute_header;
    if (pc < header + 16) return 10;
    size_t entry = pc - 16 - header;
    if (argc != *_NSGetArgc() || argv != *_NSGetArgv() || envp != *_NSGetEnviron()) return 2;
    if (!argv || !envp || argv[argc] || !argv[0]) return 3;
    if (argc != 1 && (argc != 4 || strcmp(argv[1],"") || strcmp(argv[2],"two words") ||
                      strcmp(argv[3],"\xcf\x80"))) return 4;
    int n=0;
    while (envp[n]) {
        if (n>=2 || strcmp(envp[n], n ? "SECOND=" : "FIRST=one")) return 5;
        ++n;
    }
    if (n!=0 && n!=2) return 6;
    size_t size=pthread_get_stacksize_np(pthread_self());
    uintptr_t top=(uintptr_t)pthread_get_stackaddr_np(pthread_self());
    if (top<sp || top-sp>=size) return 7;
    printf("argc=%d env=%d aligned=1 vectors=1 entry=%zu stack=%zu available=%zu\n",
           argc,n,entry,size,size-(top-sp));
    return 0;
}
