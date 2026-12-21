#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

// One foreground watch per process. Keep signal handlers free of terminal,
// allocation and runtime calls. The main loop restores its own terminal.
static const int signals[] = {SIGINT, SIGTERM, SIGHUP};
static struct sigaction previous[sizeof signals / sizeof *signals];
static size_t installed;
static volatile sig_atomic_t interrupted;
static struct termios saved;
static int pending;

static void stop_watch(int signum) {
    interrupted = signum;
}

static int reset_handlers(void) {
    int result = 0;
    while (installed) {
        size_t i = --installed;
        if (sigaction(signals[i], &previous[i], NULL)) result = -1;
    }
    return result;
}

int64_t inn_prompt_terminal(void) {
    struct termios mode;
    return tcgetattr(STDIN_FILENO, &mode) == 0 && (mode.c_lflag & ICANON);
}

int64_t inn_rows(void) {
    struct winsize size;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &size) == 0 && size.ws_row)
        return size.ws_row;
    return 24;
}

static int apply(const struct termios *mode) {
    int rc;
    do rc = tcsetattr(STDIN_FILENO, TCSANOW, mode); while (rc && errno == EINTR);
    return rc;
}

int64_t inn_watch_begin(void) {
    if (installed || tcgetattr(STDIN_FILENO, &saved)) return 0;
    struct sigaction action = {.sa_handler = stop_watch, .sa_flags = SA_RESTART};
    sigemptyset(&action.sa_mask);
    interrupted = 0;
    pending = -1;
    for (; installed < sizeof signals / sizeof *signals; ++installed) {
        if (sigaction(signals[installed], &action, &previous[installed])) {
            reset_handlers();
            return -1;
        }
    }
    struct termios mode = saved;
    mode.c_lflag &= ~(ECHO | ICANON | ISIG);
    mode.c_cc[VMIN] = 1;
    mode.c_cc[VTIME] = 0;
    if (!apply(&mode)) return 1;
    reset_handlers();
    return -1;
}

int64_t inn_watch_end(void) {
    if (!installed) return -1;
    int rc = apply(&saved);
    return reset_handlers() || rc ? -1 : 0;
}

static int64_t monotonic_ms(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

// Read one key at a time. A terminal may deliver several keys together
// or split one CSI/SS3 sequence across writes. Allow a short inter-byte
// delay after Escape without waiting a whole refresh period for Esc alone.
int64_t inn_watch_input(void *buffer, int64_t capacity, int64_t interval, int64_t width, int64_t height) {
    int64_t start = monotonic_ms();
    if (start < 0 || !installed || capacity < 1 || capacity > 32 ||
        interval < 100 || interval > 3600000) return -1;
    extern int64_t inn_columns(void);
    unsigned char *key = buffer;
    int64_t count = 0, deadline = start + interval;
    struct pollfd input = {.fd = STDIN_FILENO, .events = POLLIN};
    while (!interrupted) {
        int64_t now = monotonic_ms();
        if (now < 0) return -1;
        int64_t remaining = deadline - now;
        if (remaining <= 0 || (!count && (width != inn_columns() || height != inn_rows()))) return count;
        unsigned char byte;
        if (pending >= 0) {
            byte = (unsigned char)pending;
            pending = -1;
        } else {
            // Check signals every 100 ms even if another thread received them.
            int rc = poll(&input, 1, remaining < 100 ? (int)remaining : 100);
            if (!rc || (rc < 0 && errno == EINTR)) continue;
            if (rc < 0 || !(input.revents & POLLIN)) return -1;
            ssize_t n = read(STDIN_FILENO, &byte, 1);
            if (n < 0 && errno == EINTR) continue;
            if (n != 1 || interrupted) return -1;
        }
        if (byte >= 128) continue;  // No non-ASCII bindings.
        if (count && (byte < 32 || (count == 1 && byte != '[' && byte != 'O'))) {
            pending = byte;
            return count;
        }
        key[count++] = byte;
        if (count == capacity || (count == 1 && byte != 27) || (count > 2 && byte >= 64))
            return count;
        now = monotonic_ms();
        if (now < 0) return -1;
        deadline = now + 60;
    }
    return -1;
}
