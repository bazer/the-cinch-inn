#include <stddef.h>
#include <sqlite3.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>

// Inspect an existing registry without journal recovery or sidecar creation.
// Escape every non-slash byte so a path cannot supply URI options.
static char *immutable_uri(const char *path) {
    const char digits[] = "0123456789ABCDEF";
    char *uri = malloc(strlen(path) * 3 + 32);
    if (!uri) return NULL;
    strcpy(uri, "file:");
    char *out = uri + 5;
    for (const unsigned char *p = (const unsigned char *)path; *p; ++p) {
        if (*p == '/') *out++ = '/';
        else {
            *out++ = '%';
            *out++ = digits[*p >> 4];
            *out++ = digits[*p & 15];
        }
    }
    strcpy(out, "?immutable=1");
    return uri;
}

// SQLITE_OPEN_READONLY applies to the main database. SQLite can still
// request a writable WAL and change its ownership when running as root.
// Reject writes at the VFS boundary too, including creation and deletion.
// unix-none is used only for optimistic preview reads. The Cinch caller
// checks both file identities and change times across the entire action.
static int preview_open(sqlite3_vfs *vfs, const char *path, sqlite3_file *file,
                        int flags, int *out_flags) {
    sqlite3_vfs *base = vfs->pAppData;
    if (!(flags & (SQLITE_OPEN_MAIN_DB | SQLITE_OPEN_WAL))) return SQLITE_READONLY;
    // The Unix WAL opener sets file ownership even on some read-only opens.
    // Use the ordinary read-only file path for both inputs.
    flags &= ~(SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_DELETEONCLOSE | SQLITE_OPEN_WAL);
    flags |= SQLITE_OPEN_MAIN_DB | SQLITE_OPEN_READONLY | SQLITE_OPEN_NOFOLLOW;
    return base->xOpen(base, path, file, flags, out_flags);
}

static int preview_delete(sqlite3_vfs *vfs, const char *path, int sync_dir) {
    (void)vfs;
    (void)path;
    (void)sync_dir;
    return SQLITE_READONLY;
}

static int preview_vfs(void) {
    static sqlite3_vfs preview;
    if (sqlite3_vfs_find("cinch-preview")) return 1;
    sqlite3_vfs *base = sqlite3_vfs_find("unix-none");
    if (!base) return 0;
    preview = *base;
    preview.zName = "cinch-preview";
    preview.pAppData = base;
    preview.xOpen = preview_open;
    preview.xDelete = preview_delete;
    return sqlite3_vfs_register(&preview, 0) == SQLITE_OK;
}

// Handles are only valid inside the synchronous Cinch database adapter.
// Open existing files only. The caller creates fresh files with O_EXCL.
int64_t inn_open(const char *path, int64_t inspect) {
    sqlite3 *db = NULL;
    int flags = (inspect ? SQLITE_OPEN_READONLY | SQLITE_OPEN_URI : SQLITE_OPEN_READWRITE)
                | SQLITE_OPEN_NOFOLLOW;
    char *uri = inspect == 1 ? immutable_uri(path) : NULL;
    if (inspect == 1 && !uri) return 0;
    // For a read-only preview SQLite must see committed WAL frames without
    // opening a shared index or checkpointing another process's journal.
    // The caller rejects any change to the files across this inspection.
    if (inspect == 2 && !preview_vfs()) return 0;
    int result = sqlite3_open_v2(uri ? uri : path, &db, flags, inspect == 2 ? "cinch-preview" : NULL);
    free(uri);
    if (result != SQLITE_OK ||
        sqlite3_db_config(db, SQLITE_DBCONFIG_ENABLE_FKEY, 1, NULL) != SQLITE_OK ||
        sqlite3_db_config(db, SQLITE_DBCONFIG_TRUSTED_SCHEMA, 0, NULL) != SQLITE_OK ||
        sqlite3_busy_timeout(db, 5000) != SQLITE_OK ||
        (inspect == 2 && sqlite3_exec(db, "PRAGMA locking_mode=EXCLUSIVE; PRAGMA temp_store=MEMORY; PRAGMA query_only=ON",
                                     NULL, NULL, NULL) != SQLITE_OK)) {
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

int64_t inn_step(sqlite3_stmt *stmt, int64_t bound) {
    if (bound != sqlite3_bind_parameter_count(stmt)) return -1;
    int rc = sqlite3_step(stmt);
    if (rc == SQLITE_ROW) return sqlite3_column_count(stmt);
    return rc == SQLITE_DONE ? 0 : -1;
}

// The query chooses how to project NULL. Reject invalid or truncated text.
int64_t inn_column(sqlite3_stmt *stmt, int64_t index, void *out, int64_t capacity) {
    const unsigned char *text = sqlite3_column_text(stmt, index);
    int size = sqlite3_column_bytes(stmt, index);
    if (!text || memchr(text, 0, size)) return -1;
    if (size > 0 && capacity >= size) memcpy(out, text, size);
    return size;
}

int64_t inn_changes(sqlite3 *db) { return sqlite3_changes(db); }

int64_t inn_current(sqlite3 *db) {
    int moved = 0;
    return sqlite3_file_control(db, "main", SQLITE_FCNTL_HAS_MOVED, &moved) == SQLITE_OK && !moved;
}
