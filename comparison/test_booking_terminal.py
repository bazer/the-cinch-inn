"""Compare TTY messages with the reference using isolated booking lifecycles."""

from contextlib import closing
import errno
import json
import os
from pathlib import Path
import pty
import sqlite3
import subprocess
import tempfile
import unittest

from compare import CINCH, REFERENCE, environment, invoke, require, seed


def tty(root, arguments, code, *, report=False):
    master, slave = pty.openpty()
    try:
        # Keep stderr separate. Stdout alone determines the output mode.
        proc = subprocess.run(arguments, env=environment(root), cwd=root, stdin=subprocess.DEVNULL,
                              stdout=slave, stderr=subprocess.PIPE, timeout=15)
        os.close(slave)
        slave = None
        chunks = []
        try:
            while chunk := os.read(master, 4096):
                chunks.append(chunk)
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
        output = b"".join(chunks).decode().replace("\r\n", "\n")
        require(proc.returncode == code, f"Unexpected exit {proc.returncode}")
        error = code != 0 and not report
        require(not (output if error else proc.stderr), "Unexpected output stream")
        return proc.stderr.decode() if error else output
    finally:
        if slave is not None:
            os.close(slave)
        os.close(master)


def capture(cli, root):
    root.mkdir()
    seed(root)
    pool = root / "pool #?"
    room = pool / "repo-0"
    database = pool / ".repo-pool-bend/pool.db"
    create = invoke(root, cli, "--pool", pool, "pool", "create", root / "server.git", "1", "--sync", "none")
    require(create.returncode == 0, "Failed to make a local pool")
    messages = {}

    def screen(tag, *args, session="PRIVATE-owner", code=0):
        session_args = ["--session", session] if session else []
        data = tty(root, [cli, "--pool", pool, *args, *session_args], code)
        require(data.strip() and "PRIVATE" not in data and "\x1b" not in data, "Bad terminal message")
        messages[tag] = data.replace(str(root), "$ROOT").replace("git inn ", "git cinch ")

    def git(*args):
        require(invoke(root, "git", "-C", room, *args).returncode == 0, "Local Git failed")

    screen("missing", "room", code=3)
    screen("missing_path", "room", "--path", code=3)
    screen("no_session", "room", session=None, code=2)
    screen("wrong_repository", "book", "PRIVATE-task", "--repo", "absent", code=2)
    screen("book", "book", "PRIVATE-task")
    screen("replay", "book", "PRIVATE-task")
    screen("conflict", "book", "other", code=3)
    screen("busy", "book", "other", session="bob", code=3)
    screen("room", "room")
    screen("path", "room", "--path")
    screen("heartbeat", "resume")
    screen("nothing_pending", "retry", code=3)
    git("switch", "-c", "topic")
    screen("topic", "room")
    screen("resume_topic", "resume")
    git("switch", "-c", "feature/\u202eabc")
    screen("direction", "room")
    screen("direction_resume", "resume")
    for tag in ("direction", "direction_resume"):
        require("feature/ abc" in messages[tag] and "\u202e" not in messages[tag],
                "Branch name changed the terminal text direction")
    git("switch", "--detach")
    screen("detached", "room")
    screen("detached_resume", "resume")
    git("switch", "topic")
    for name in ["a", "b"]:
        (room / name).write_text("dirty")
    screen("dirty", "leave", code=4)
    screen("blocked", "room", code=4)
    screen("pending", "resume", code=4)
    screen("still_dirty", "retry", code=4)
    for name in ["a", "b"]:
        (room / name).unlink()
    screen("retry_leave", "retry")
    screen("no_lease", "leave", code=3)
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TRIGGER stop BEFORE INSERT ON events WHEN NEW.kind='claimed' "
                   "BEGIN SELECT RAISE(ABORT,'test'); END")
        screen("interrupted", "book", "private", code=1)
        db.execute("DROP TRIGGER stop")
    screen("retry_book", "retry")
    screen("return", "leave")
    # A retry may finish either a claim or a return. Disconnect only
    # this pool's private local remote, then compare the recovery advice.
    policy = invoke(root, cli, "--pool", pool, "pool", "set-sync", "both")
    require(policy.returncode == 0, "Failed to enable synchronization")
    remote = root / "server.git"
    offline = remote.rename(root / "PRIVATE-offline.git")
    screen("offline_book", "book", "PRIVATE-task", code=4)
    screen("offline_retry", "retry", code=4)
    screen("offline_path", "room", "--path", code=4)
    offline.rename(remote)
    screen("recovered_claim", "retry")
    remote.rename(offline)
    screen("offline_leave", "leave", code=4)
    screen("offline_retry_leave", "retry", code=4)
    offline.rename(remote)
    screen("recovered_leave", "retry")

    # JSON stays machine-readable even on a TTY, and redirection keeps
    # the complete payload for scripts without --json.
    args = [cli, "--pool", pool, "book", "again", "--session", "alice"]
    result = json.loads(tty(root, [*args, "--json"], 0))
    repeated = invoke(root, *args)
    require(not repeated.stderr and not repeated.returncode and json.loads(repeated.stdout) == result,
            "Redirected booking changed")
    failed = tty(root, [cli, "--pool", pool, "room", "--session", "bob", "--json"], 3)
    require(json.loads(failed)["error"]["code"] == "no_session", "Expected JSON error on stderr")
    error = invoke(root, cli, "--pool", pool, "room", "--session", "bob")
    require(error.returncode == 3 and not error.stdout and json.loads(error.stderr) == json.loads(failed),
            "Redirected error changed")
    return messages


class BookingTerminalTest(unittest.TestCase):
    def test_booking_and_recovery(self):
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="terminal ✓ ") as d:
            expected = capture(REFERENCE, Path(d) / "reference")
            actual = capture(CINCH, Path(d) / "cinch")
        self.assertEqual(expected.keys(), actual.keys())
        for tag, text in expected.items():
            with self.subTest(step=tag):
                self.assertEqual(actual[tag], text)


if __name__ == "__main__":
    unittest.main()
