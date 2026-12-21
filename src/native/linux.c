#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>

// Every path buffer passed by the caller has PATH_MAX bytes.
_Static_assert(PATH_MAX == 4096, "unexpected Linux path limit");

int64_t inn_random(void *out, int64_t size) {
    ssize_t n;
    do n = getrandom(out, size, 0); while (n < 0 && errno == EINTR);
    return n == size ? 0 : -1;
}

int64_t inn_realpath(const char *path, char *out) {
    return realpath(path, out) ? (int64_t)strlen(out) : -1;
}

// Stage 3 accepts only a new directory below a private temporary workspace.
// Check every resolved ancestor down from /tmp. No existing registry is opened.
static int absent(const char *parent, const char *entry) {
    char probe[PATH_MAX];
    struct stat st;
    int n = snprintf(probe, sizeof probe, "%s/%s", parent, entry);
    return n > 0 && n < PATH_MAX && lstat(probe, &st) && errno == ENOENT;
}

static int trusted_parent(char *parent) {
    struct stat st;
    if (strncmp(parent, "/tmp/", 5) != 0) return 0;
    for (;;) {
        if (lstat(parent, &st) || !S_ISDIR(st.st_mode) ||
            st.st_uid != geteuid() || (st.st_mode & 0022)) return 0;
        if (!absent(parent, ".repo-pool-bend") || !absent(parent, ".git") ||
            (!absent(parent, "HEAD") && !absent(parent, "objects"))) return 0;
        char *slash = strrchr(parent, '/');
        if (slash == parent + 4) return 1;
        *slash = '\0';
    }
}

int64_t inn_new_target(const char *path, char *out) {
    char input[PATH_MAX], parent[PATH_MAX];
    if (strlen(path) >= sizeof input) return -1;
    strcpy(input, path);
    char *slash = strrchr(input, '/');
    char *leaf = slash ? slash + 1 : input;
    if (!*leaf || !strcmp(leaf, ".") || !strcmp(leaf, "..")) return -1;
    if (slash) *slash = '\0';
    if (!realpath(slash ? input : ".", parent)) return -1;
    int n = snprintf(out, PATH_MAX, "%s/%s", parent, leaf);
    struct stat st;
    if (n < 0 || n >= PATH_MAX || !trusted_parent(parent) ||
        !lstat(out, &st) || errno != ENOENT) return -1;
    return n;
}

int64_t inn_mkdir(const char *path) {
    struct stat st;
    if (mkdir(path, 0700) || lstat(path, &st)) return -1;
    return S_ISDIR(st.st_mode) && st.st_uid == geteuid() &&
           (st.st_mode & 0777) == 0700 ? 0 : -1;
}

int64_t inn_write_new(const char *path, const char *content) {
    int fd = open(path, O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return -1;
    struct stat st;
    size_t size = strlen(content);
    int ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == geteuid() &&
             (st.st_mode & 0777) == 0600 &&
             write(fd, content, size) == (ssize_t)size && !fsync(fd);
    return !close(fd) && ok ? 0 : -1;
}

int64_t inn_publish(const char *from, const char *to) {
    return renameat2(AT_FDCWD, from, AT_FDCWD, to, RENAME_NOREPLACE);
}
