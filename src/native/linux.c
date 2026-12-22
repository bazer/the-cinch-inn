#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>
#include <time.h>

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

static int absent(const char *parent, const char *entry) {
    char probe[PATH_MAX];
    struct stat st;
    int n = snprintf(probe, sizeof probe, "%s/%s", parent, entry);
    return n > 0 && n < PATH_MAX && lstat(probe, &st) && errno == ENOENT;
}

// Check the physical chain before touching a new root, registry or
// external clone. The direct parent must belong to this user. An
// administrator can own higher ancestors such as /home. Only a
// root-owned sticky temporary directory may be shared for writing,
// and only above a private workspace.
static int trusted_parent(char *parent, const char *pool) {
    if (*parent != '/' || !parent[1]) return 0;
    int first = 1;
    for (;;) {
        struct stat st;
        if (lstat(parent, &st) || !S_ISDIR(st.st_mode)) return 0;
        if (st.st_uid != geteuid() && (first || st.st_uid != 0)) return 0;
        if (st.st_mode & 0022) {
            if (first || st.st_uid != 0 || !(st.st_mode & S_ISVTX) ||
                (strcmp(parent, "/tmp") && strcmp(parent, "/var/tmp"))) return 0;
        } else {
            if (!strcmp(parent, pool)) return 1;
            if (!absent(parent, ".repo-pool-bend") || !absent(parent, ".git") ||
                (!absent(parent, "HEAD") && !absent(parent, "objects"))) return 0;
        }
        char *slash = strrchr(parent, '/');
        if (slash == parent) {
            return !lstat("/", &st) && S_ISDIR(st.st_mode) && st.st_uid == 0 &&
                   !(st.st_mode & 0022);
        }
        *slash = '\0';
        first = 0;
    }
}

// Reject a final directory symlink even with trailing slashes.
int64_t inn_legacy_root(const char *path, const char *pool) {
    char input[PATH_MAX], resolved[PATH_MAX];
    size_t n = strlen(path);
    if (!n || n >= sizeof input) return 0;
    strcpy(input, path);
    while (n > 1 && input[n - 1] == '/') input[--n] = '\0';
    struct stat st;
    return !lstat(input, &st) && S_ISDIR(st.st_mode) && realpath(input, resolved)
           && trusted_parent(resolved, pool);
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
    if (n < 0 || n >= PATH_MAX || !trusted_parent(parent, "") ||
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

static int private_file(const char *path, int optional) {
    struct stat st;
    if (lstat(path, &st)) return optional && errno == ENOENT;
    return S_ISREG(st.st_mode) && st.st_uid == geteuid() && st.st_nlink == 1 &&
           (st.st_mode & 0777) == 0600;
}

static int private_dir(const char *path) {
    struct stat st;
    return !lstat(path, &st) && S_ISDIR(st.st_mode) && st.st_uid == geteuid() &&
           (st.st_mode & 0777) == 0700;
}

int64_t inn_database(const char *path) {
    const char *suffixes[] = {"-shm", "-wal", "-journal"};
    if (!private_file(path, 0)) return 0;
    for (size_t i = 0; i < sizeof suffixes / sizeof *suffixes; ++i) {
        char file[PATH_MAX];
        int n = snprintf(file, sizeof file, "%s%s", path, suffixes[i]);
        if (n < 0 || n >= PATH_MAX || !private_file(file, 1)) return 0;
    }
    return 1;
}

// Require a canonical private root. Git Inn pools have no Cinch file.
// A missing file returns an empty hint only with a private rooms gate.
// A present file must always hold exactly 16 bytes in lowercase hex.
int64_t inn_preview(const char *root, char *out) {
    char dir[PATH_MAX], file[PATH_MAX], parent[PATH_MAX];
    int n = snprintf(dir, sizeof dir, "%s/.repo-pool-bend", root);
    if (n < 0 || n >= PATH_MAX || !private_dir(root) || !private_dir(dir)) return -1;
    strcpy(parent, root);
    char *slash = strrchr(parent, '/');
    if (!slash) return -1;
    *slash = '\0';
    if (!trusted_parent(parent, "")) return -1;
    if (absent(dir, "cinch-preview")) {
        n = snprintf(file, sizeof file, "%s/rooms.db", dir);
        return n > 0 && n < PATH_MAX && inn_database(file) ? 0 : -1;
    }
    n = snprintf(file, sizeof file, "%s/cinch-preview", dir);
    if (n < 0 || n >= PATH_MAX || !private_file(file, 0)) return -1;
    int fd = open(file, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    char id[33] = {0};
    ssize_t count = read(fd, id, sizeof id);
    close(fd);
    if (count != 32 || strspn(id, "0123456789abcdef") != 32) return -1;
    memcpy(out, id, 32);
    return 32;
}

// Existing clones commonly use 0755. Never change their permissions.
static int owned_directory(const char *path) {
    struct stat st;
    return !lstat(path, &st) && S_ISDIR(st.st_mode) && st.st_uid == geteuid() &&
           !(st.st_mode & 0022);
}

int64_t inn_independent(const char *room) {
    char git[PATH_MAX], objects[PATH_MAX];
    int n = snprintf(git, sizeof git, "%s/.git", room);
    if (n < 0 || n >= PATH_MAX || !owned_directory(room) || !owned_directory(git)) return 0;
    n = snprintf(objects, sizeof objects, "%s/objects", git);
    return n > 0 && n < PATH_MAX && owned_directory(objects) &&
           absent(git, "commondir") && absent(git, "worktrees") &&
           absent(git, "repo-pool.owner.json") &&
           absent(objects, "info/alternates");
}

// Only a canonical clone within a trusted directory may be enrolled.
// The caller has already checked the target pool's identity separately.
int64_t inn_registration_path(const char *room, const char *pool) {
    char parent[PATH_MAX];
    if (!realpath(room, parent) || strcmp(parent, room) || !strcmp(room, pool) ||
        strstr(room, "/.repo-pool-bend/") || strstr(room, "/.git/") ||
        !inn_independent(room) || !absent(room, ".repo-pool-bend")) return 0;
    char *slash = strrchr(parent, '/');
    if (!slash) return 0;
    *slash = '\0';
    return trusted_parent(parent, pool);
}

// Retain a stable inode across invocations, including simultaneous creators.
int64_t inn_session_file(const char *path) {
    int fd = open(path, O_CLOEXEC | O_NOFOLLOW | O_CREAT | O_EXCL | O_RDWR, 0600);
    if (fd < 0 && errno != EEXIST) return 0;
    if (fd >= 0 && close(fd)) return 0;
    return inn_database(path);
}

int64_t inn_columns(void) {
    struct winsize size;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &size) == 0 && size.ws_col)
        return size.ws_col;
    return 120;
}

int64_t inn_stdout_terminal(void) {
    return isatty(STDOUT_FILENO);
}

int64_t inn_millis(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now)) return -1;
    return now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

int64_t inn_exists(const char *path) {
    struct stat st;
    return !lstat(path, &st) || errno != ENOENT;
}
