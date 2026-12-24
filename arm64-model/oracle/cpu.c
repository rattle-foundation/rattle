// Runs one A64 instruction from a given state on this processor, and prints the state after it.
// Input lines: WORD NZCV X0..X29 V0..V31 (hex), where a register given as `D+n` points n bytes into the data.
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
struct state { uint64_t x[31], nzcv; __uint128_t q[32]; } st;
uint8_t data[256] __attribute__((aligned(64)));
extern void enter(struct state *, void *target);
extern char leave[];
__asm__(".globl _enter\n.globl _leave\n.p2align 2\n_enter:\n"
  "stp x29,x30,[sp,#-16]!\nstp x27,x28,[sp,#-16]!\nstp x25,x26,[sp,#-16]!\nstp x23,x24,[sp,#-16]!\nstp x21,x22,[sp,#-16]!\nstp x19,x20,[sp,#-16]!\n"
  "stp d8,d9,[sp,#-16]!\nstp d10,d11,[sp,#-16]!\nstp d12,d13,[sp,#-16]!\nstp d14,d15,[sp,#-16]!\n"
  "str x0,[sp,#-16]!\nmov x30,x1\n" "ldp q0,q1,[x0,#256]\nldp q2,q3,[x0,#288]\nldp q4,q5,[x0,#320]\nldp q6,q7,[x0,#352]\nldp q8,q9,[x0,#384]\nldp q10,q11,[x0,#416]\nldp q12,q13,[x0,#448]\nldp q14,q15,[x0,#480]\nldp q16,q17,[x0,#512]\nldp q18,q19,[x0,#544]\nldp q20,q21,[x0,#576]\nldp q22,q23,[x0,#608]\nldp q24,q25,[x0,#640]\nldp q26,q27,[x0,#672]\nldp q28,q29,[x0,#704]\nldp q30,q31,[x0,#736]\n"
  "\nldr x1,[x0,#248]\nmsr nzcv,x1\n"
  "ldp x2,x3,[x0,#16]\nldp x4,x5,[x0,#32]\nldp x6,x7,[x0,#48]\nldp x8,x9,[x0,#64]\nldp x10,x11,[x0,#80]\nldp x12,x13,[x0,#96]\nldp x14,x15,[x0,#112]\nldp x16,x17,[x0,#128]\n"
  "ldr x19,[x0,#152]\nldp x20,x21,[x0,#160]\nldp x22,x23,[x0,#176]\nldp x24,x25,[x0,#192]\nldp x26,x27,[x0,#208]\nldp x28,x29,[x0,#224]\nldp x0,x1,[x0]\nbr x30\n"
  "_leave:\nstp x0,x1,[sp,#-16]!\nldr x0,[sp,#16]\nstp x2,x3,[x0,#16]\nstp x4,x5,[x0,#32]\nstp x6,x7,[x0,#48]\nstp x8,x9,[x0,#64]\nstp x10,x11,[x0,#80]\nstp x12,x13,[x0,#96]\nstp x14,x15,[x0,#112]\nstp x16,x17,[x0,#128]\n"
  "str x19,[x0,#152]\nstp x20,x21,[x0,#160]\nstp x22,x23,[x0,#176]\nstp x24,x25,[x0,#192]\nstp x26,x27,[x0,#208]\nstp x28,x29,[x0,#224]\nstr x30,[x0,#240]\nmrs x1,nzcv\nstr x1,[x0,#248]\n"
  "stp q0,q1,[x0,#256]\nstp q2,q3,[x0,#288]\nstp q4,q5,[x0,#320]\nstp q6,q7,[x0,#352]\nstp q8,q9,[x0,#384]\nstp q10,q11,[x0,#416]\nstp q12,q13,[x0,#448]\nstp q14,q15,[x0,#480]\nstp q16,q17,[x0,#512]\nstp q18,q19,[x0,#544]\nstp q20,q21,[x0,#576]\nstp q22,q23,[x0,#608]\nstp q24,q25,[x0,#640]\nstp q26,q27,[x0,#672]\nstp q28,q29,[x0,#704]\nstp q30,q31,[x0,#736]\n"
  "ldp x2,x3,[sp],#16\nstp x2,x3,[x0]\nadd sp,sp,#16\nldp d14,d15,[sp],#16\nldp d12,d13,[sp],#16\nldp d10,d11,[sp],#16\nldp d8,d9,[sp],#16\n"
  "ldp x19,x20,[sp],#16\nldp x21,x22,[sp],#16\nldp x23,x24,[sp],#16\nldp x25,x26,[sp],#16\nldp x27,x28,[sp],#16\nldp x29,x30,[sp],#16\nret\n");
enum { SLOTS = 512, AT = 256 };
int main(void) {
  uint32_t *code = mmap((void *)0x300000000, 16384, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
  if (code == MAP_FAILED) { perror("mmap"); return 1; }
  char line[4096];
  while (fgets(line, sizeof line, stdin)) {
    char *t = strtok(line, " \n"); uint32_t word = strtoul(t, 0, 16);
    st.nzcv = strtoull(strtok(0, " \n"), 0, 16) << 28;
    for (int i = 0; i < 30; i++) {
      t = strtok(0, " \n");
      st.x[i] = t[0] == 'D' ? (uint64_t)data + atoi(t + 2) : t[0] == 'C' ? (uint64_t)(code + atoi(t + 2)) : strtoull(t, 0, 16);
    }
    st.x[18] = 0;
    for (int i = 0; i < 32; i++) { char high[17]; t = strtok(0, " \n"); memcpy(high, t, 16); high[16] = 0; st.q[i] = (__uint128_t)strtoull(high, 0, 16) << 64 | strtoull(t + 16, 0, 16); }
    __uint128_t vectors[32]; memcpy(vectors, st.q, sizeof vectors);
    for (int i = 0; i < 256; i++) data[i] = i * 37 + 11;
    uint64_t before[31]; memcpy(before, st.x, sizeof before);
    pthread_jit_write_protect_np(0);
    for (int i = 0; i < SLOTS; i++) code[i] = 0xD503201F; // NOP
    // Every other slot calls `leave` by way of a literal at the end, which keeps all registers but X30.
    for (int i = 0; i < SLOTS; i++) code[i] = 0x94000000 | (SLOTS + 4 - i); // BL
    code[SLOTS + 4] = 0x94000000 | 0; // replaced below
    code[AT] = word;
    // At SLOTS+4, with X30 the return address: go to `leave` through X18, which no test uses.
    code[SLOTS + 4] = 0x58000052; code[SLOTS + 5] = 0xD61F0240; // LDR X18, +8; BR X18
    *(uint64_t *)(code + SLOTS + 6) = (uint64_t)leave;
    pthread_jit_write_protect_np(1);
    sys_icache_invalidate(code, 16384);
    uint32_t literals[SLOTS]; memcpy(literals, code, sizeof literals);
    enter(&st, code + AT);
    printf("%x %llx %llx %llx", word, (uint64_t)(code + AT), (uint64_t)data, st.x[30] - 4);
    printf(" %llx", st.nzcv >> 28);
    for (int i = 0; i < 30; i++) printf(" %llx", before[i]);
    for (int i = 0; i < 30; i++) printf(" %llx", i == 18 ? 0 : st.x[i]);
    for (int i = 0; i < 32; i++) printf(" %016llx%016llx", (uint64_t)(vectors[i] >> 64), (uint64_t)vectors[i]);
    for (int i = 0; i < 32; i++) printf(" %016llx%016llx", (uint64_t)(st.q[i] >> 64), (uint64_t)st.q[i]);
    printf(" ");
    for (int i = 0; i < 256; i++) printf("%02x", data[i]);
    printf("\n");
  }
}
