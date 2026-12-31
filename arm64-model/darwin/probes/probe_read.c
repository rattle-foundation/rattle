// SPDX-License-Identifier: Apache-2.0
#ifdef NDEBUG
#error This probe requires assertions
#endif
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static unsigned char buf[10];
static int cases;
static void check(int fd, size_t count, ssize_t expected, int err, const char *payload) {
    assert(count <= sizeof(buf) - 2);
    memset(buf, 0xa5, sizeof(buf));
    errno=0;
    ssize_t got=read(fd, buf+1, count);
    int observed=errno;
    assert(got==expected);
    if(got<0) assert(observed==err);
    else if(got>0) assert(!memcmp(payload,buf+1,(size_t)got));
    assert(buf[0]==0xa5 && buf[1 + count]==0xa5);
    if (count == 0) {
        for (size_t i = 0; i < sizeof(buf); ++i) assert(buf[i] == 0xa5);
    }
    printf("requested=%zu returned=%zd errno_on_failure=%d guards=ok\n",count,got,got<0?observed:0);
    cases++;
}
int main(void){
    int p[2];
    assert(pipe(p)==0);
    assert(fcntl(p[0],F_SETFL,O_NONBLOCK)==0);
    check(p[0],8,-1,EAGAIN,NULL);
    assert(write(p[1],"A\0B",3)==3);
    check(p[0],0,0,0,NULL);
    check(p[0],8,3,0,"A\0B");
    assert(write(p[1],"abcdefgh",8)==8);
    check(p[0],8,8,0,"abcdefgh");
    assert(close(p[1])==0);
    check(p[0],8,0,0,NULL);
    assert(close(p[0])==0);
    check(-1,8,-1,EBADF,NULL);
    printf("PASS %d cases\n",cases);
}
