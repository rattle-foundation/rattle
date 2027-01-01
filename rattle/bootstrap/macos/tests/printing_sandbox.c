// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

// Report each operation separately so a failed launch cannot look like a sandbox denial.
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdio.h>
#include <sys/socket.h>
#include <unistd.h>

static int create_file(const char *path) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return errno;
    return close(fd) < 0 ? errno : 0;
}

static int bind_loopback(void) {
    // Ask for a local port, then close it without listening or sending anything.
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return errno;
    struct sockaddr_in addr = {0};
    addr.sin_len = sizeof(addr);
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int result = bind(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0 ? errno : 0;
    close(fd);
    return result;
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    for (int i = 1; i < argc; i++) printf("%d ", create_file(argv[i]));
    printf("%d\n", bind_loopback());
    return 0;
}
