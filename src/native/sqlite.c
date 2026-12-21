#include <stddef.h>
#include <sqlite3.h>
#include <stdint.h>
#include <string.h>

// Handles are only valid inside the synchronous Cinch database adapter.
// Open existing files only. The caller creates fresh files with O_EXCL.
int64_t inn_open(const char *path) {
    sqlite3 *db = NULL;
    int flags = SQLITE_OPEN_READWRITE | SQLITE_OPEN_NOFOLLOW;
    if (sqlite3_open_v2(path, &db, flags, NULL) != SQLITE_OK ||
        sqlite3_db_config(db, SQLITE_DBCONFIG_ENABLE_FKEY, 1, NULL) != SQLITE_OK ||
        sqlite3_db_config(db, SQLITE_DBCONFIG_TRUSTED_SCHEMA, 0, NULL) != SQLITE_OK ||
        sqlite3_busy_timeout(db, 5000) != SQLITE_OK) {
        sqlite3_close(db);
        return 0;
    }
    return (intptr_t)db;
}

int64_t inn_prepare(sqlite3 *db, const char *sql) {
    sqlite3_stmt *stmt = NULL;
    const char *tail;
    if (sqlite3_prepare_v2(db, sql, -1, &stmt, &tail) != SQLITE_OK || *tail) {
        sqlite3_finalize(stmt);
        return 0;
    }
    return (intptr_t)stmt;
}

int64_t inn_bind(sqlite3_stmt *stmt, int64_t index, const char *text) {
    return sqlite3_bind_text(stmt, index, text, -1, SQLITE_TRANSIENT);
}

int64_t inn_execute(sqlite3_stmt *stmt, int64_t bound) {
    if (bound != sqlite3_bind_parameter_count(stmt)) return -1;
    return sqlite3_step(stmt) == SQLITE_DONE ? 0 : -1;
}

int64_t inn_expect(sqlite3_stmt *stmt, const char *expected) {
    if (sqlite3_column_count(stmt) != 1 || sqlite3_step(stmt) != SQLITE_ROW) return -1;
    const unsigned char *text = sqlite3_column_text(stmt, 0);
    if (!text || strcmp((const char *)text, expected)) return -1;
    return sqlite3_step(stmt) == SQLITE_DONE ? 0 : -1;
}

int64_t inn_finalize(sqlite3_stmt *stmt) { return sqlite3_finalize(stmt); }
int64_t inn_close(sqlite3 *db) { return sqlite3_close(db); }
