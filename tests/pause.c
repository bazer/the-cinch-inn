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
    if (!path || !at || !sql || strcmp(sql, "COMMIT")) return step(stmt);
    // Never pause a commit on the marker or session databases.
    const char *filename = sqlite3_db_filename(sqlite3_db_handle(stmt), "main");
    if (!filename || strcmp(filename, path)) return step(stmt);
    if (++commits != strtoul(at, NULL, 10)) return step(stmt);
    if (getenv("CINCH_TEST_BEFORE")) raise(SIGSTOP);
    int rc = step(stmt);
    if (rc == SQLITE_DONE && !getenv("CINCH_TEST_BEFORE")) raise(SIGSTOP);
    return rc;
}
