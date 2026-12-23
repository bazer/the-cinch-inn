"""Git upload-pack fixture for an early alarm on the real fetch supervisor."""

import os
from pathlib import Path
import signal
import sys


def main():
    # GNU timeout creates the process group. Only signal the expected
    # supervisor of this fixture's fetch in its private test room.
    leader = os.getpgrp()
    argv = Path(f"/proc/{leader}/cmdline").read_bytes().split(b"\0")
    prefix = [b"/usr/bin/timeout", b"--kill-after=1s", b"120s", b"/usr/bin/git", b"-C",
              os.fsencode(sys.argv[1])]
    if argv[:len(prefix)] != prefix or b"fetch" not in argv[len(prefix):]:
        sys.exit("Unexpected fetch supervisor")
    received = Path(sys.argv[2])

    def terminated(signum, frame):
        received.touch()
        sys.exit(0)

    signal.signal(signal.SIGTERM, terminated)
    signal.alarm(10)  # Bound the fixture even if timeout stops forwarding signals.
    os.kill(leader, signal.SIGALRM)
    signal.pause()


if __name__ == "__main__":
    main()
