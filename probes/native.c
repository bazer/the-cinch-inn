#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <semaphore.h>
#include <signal.h>
#include <sqlite3.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>

// Exercise a genuine second writer while the first holds BEGIN IMMEDIATE.
// The test owns a fresh directory. Never open an existing database.
int64_t probe_transactions(void) {
    int fd = open("probe.db", O_CREAT | O_EXCL | O_RDWR, 0600);
    if (fd < 0) return 1;
    close(fd);
    sqlite3 *a = NULL, *b = NULL;
    int failed = sqlite3_open("probe.db", &a) != SQLITE_OK ||
                 sqlite3_open("probe.db", &b) != SQLITE_OK ||
                 sqlite3_exec(a, "PRAGMA journal_mode=WAL; CREATE TABLE log(n INTEGER);"
                                 "BEGIN IMMEDIATE; INSERT INTO log VALUES(1);",
                              NULL, NULL, NULL) != SQLITE_OK ||
                 sqlite3_exec(b, "BEGIN IMMEDIATE", NULL, NULL, NULL) != SQLITE_BUSY ||
                 sqlite3_exec(a, "ROLLBACK", NULL, NULL, NULL) != SQLITE_OK ||
                 sqlite3_exec(b, "BEGIN IMMEDIATE; INSERT INTO log VALUES(2); COMMIT",
                              NULL, NULL, NULL) != SQLITE_OK;
    int close_b = sqlite3_close(b);
    int close_a = sqlite3_close(a);
    return failed || close_b != SQLITE_OK || close_a != SQLITE_OK;
}

// The handler can run on a different runtime thread. sem_post is signal-safe.
static sem_t received;

static void on_interrupt(int signum) {
    (void)signum;
    int saved = errno;
    sem_post(&received);
    errno = saved;
}

int64_t probe_interrupt(void) {
    struct sigaction action = {.sa_handler = on_interrupt};
    struct timespec deadline;
    sigemptyset(&action.sa_mask);
    if (sem_init(&received, 0, 0) || sigaction(SIGINT, &action, NULL) ||
        clock_gettime(CLOCK_REALTIME, &deadline)) return 1;
    deadline.tv_sec += 10;
    if (write(STDOUT_FILENO, "ready\n", 6) != 6) return 1;
    int rc;
    do {
        rc = sem_timedwait(&received, &deadline);
    } while (rc && errno == EINTR);
    return rc;
}
