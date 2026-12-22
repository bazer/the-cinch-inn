// Test-only SQLite boundary. The installed client has no fault-injection flag.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <sqlite3.h>
#include <stdlib.h>
#include <string.h>

int sqlite3_step(sqlite3_stmt *stmt) {
    static unsigned commits;
    int (*step)(sqlite3_stmt *) = dlsym(RTLD_NEXT, "sqlite3_step");
    if (!step) abort();
    const char *path = getenv("CINCH_TEST_REGISTRY");
    const char *at = getenv("CINCH_TEST_COMMIT");
    const char *sql = sqlite3_sql(stmt);
    const char *target = getenv("CINCH_TEST_STATEMENT");
    if (!path || !at || !sql || strcmp(sql, target ? target : "COMMIT")) return step(stmt);
    // Only pause the explicitly selected database, even for shared SQL.
    const char *filename = sqlite3_db_filename(sqlite3_db_handle(stmt), "main");
    if (!filename || strcmp(filename, path)) return step(stmt);
    // A query can step more than once. Count its first step only when
    // pausing a sequence of reads across successive connections.
    unsigned long limit = strtoul(at, NULL, 10);
    if (getenv("CINCH_TEST_REPEAT")) {
        if (sqlite3_stmt_busy(stmt) || ++commits > limit) return step(stmt);
    } else if (++commits != limit) return step(stmt);
    if (getenv("CINCH_TEST_BEFORE")) raise(SIGSTOP);
    int rc = step(stmt);
    if (rc == SQLITE_DONE && !getenv("CINCH_TEST_BEFORE")) raise(SIGSTOP);
    return rc;
}

// The first pool is published by a single no-replace directory rename.
// Filter the destination so Git's internal renames are never interrupted.
int renameat2(int oldfd, const char *from, int newfd, const char *to, unsigned flags) {
    int (*move)(int, const char *, int, const char *, unsigned) = dlsym(RTLD_NEXT, "renameat2");
    if (!move) abort();
    const char *path = getenv("CINCH_TEST_PUBLISH");
    if (!path || strcmp(path, to)) return move(oldfd, from, newfd, to, flags);
    if (getenv("CINCH_TEST_BEFORE")) raise(SIGSTOP);
    int rc = move(oldfd, from, newfd, to, flags);
    if (!rc && !getenv("CINCH_TEST_BEFORE")) raise(SIGSTOP);
    return rc;
}
