"""Compare static terminal output using fresh, independent local pools."""

from contextlib import closing
from datetime import datetime
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import sqlite3
import struct
import subprocess
import tempfile
import termios
import unittest

from compare import CINCH, REFERENCE, environment, invoke, require, seed
from pool_case import PoolCase


def terminal(root, cli, pool, columns, settings, *args):
    master, slave = pty.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 23, columns, 0, 0))
        result = subprocess.run([cli, "--pool", pool, *args], env=environment(root) | settings,
                                cwd=root, stdout=slave, stderr=subprocess.PIPE, timeout=15)
        require(not result.returncode and not result.stderr, "Terminal command failed")
        os.close(slave)
        slave = None
        chunks = []
        try:
            while chunk := os.read(master, 4096):
                chunks.append(chunk)
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
        return b"".join(chunks).decode().replace("\r\n", "\n")
    finally:
        if slave is not None:
            os.close(slave)
        os.close(master)


def capture(cli, root):
    root.mkdir()
    seed(root)
    pool = root / "pool"
    registry = pool / ".repo-pool-bend/pool.db"
    steps = {}
    session = ["--session", "alice"]
    winter = int(datetime.fromisoformat("2024-03-31T00:59:59+00:00").timestamp()) * 1000
    summer = winter + 1000

    def command(*args, code=0):
        proc = invoke(root, cli, "--pool", pool, *args)
        require(proc.returncode == code and not (proc.stdout if code else proc.stderr),
                f"{args[0]} returned {proc.returncode} or unexpected output")
        return proc.stdout

    def screen(tag, *args):
        data = command(*args)
        normalized = data.replace(str(root) + "/", "$ROOT/").replace("git inn ", "git cinch ")
        steps[tag] = re.sub(r'("reservation_id": ")[0-9a-f]{32}"', r'\1ID"', normalized)
        return data

    def sql(statement, args=()):
        with closing(sqlite3.connect(registry)) as db, db:
            db.execute(statement, args)

    command("pool", "create", root / "server.git", "--time-zone", "Europe/Stockholm")
    screen("empty", "history", "--table")
    screen("free", "status", "--table", "--color", "always")
    screen("single_free", "status", "repo-0", "--table")
    screen("single_fast", "status", "repo-0", "--fast", "--table")
    for columns, settings in [(0, {}), (35, {}), (71, {"TERM": "dumb"}), (131, {"TERM": "xterm"}),
                              (131, {"NO_COLOR": ""}), (80, {"NO_COLOR": "1"})]:
        steps[f"tty_{columns}_{settings}"] = terminal(root, cli, pool, columns, settings, "status", "--fast")
    steps["tty_override"] = terminal(root, cli, pool, 99, {"NO_COLOR": "1"}, "history",
                                     "--width", "45", "--color", "always")
    data = terminal(root, cli, pool, 60, {}, "history", "--color", "always", "--json")
    require(json.loads(data) == [], "Explicit JSON should win on a terminal")

    command("book", "First ✓ 👩‍💻 test\x1b\n task", *session)
    sql("UPDATE events SET at=CASE sequence WHEN 1 THEN ? ELSE ? END", (winter, summer))
    sql("UPDATE leases SET claimed_at=?, updated_at=?, pulled_at=?", (winter, summer, summer))
    screen("single", "status", "repo-0", "--table", "--details")
    screen("claimed", "status", "--color", "always")
    screen("one_details", "status", "--fast", "--details", "--table")
    history = screen("history", "history", "--table", "--details")
    require("03-31 01:59:59" in history and "03-31 03:00:00" in history, "DST boundary")
    require("\x1b" not in history, "Unescaped control in terminal output")
    for width in [40, 51, 52, 69, 70, 99, 100, 101, 120, 4096]:
        screen(f"history_{width}", "history", "--width", str(width))
    # Exercise truncation just before a wide symbol, then padding
    # after clusters absent from the pinned Cinch width table.
    sql("UPDATE events SET task=?", ("界👩‍💻e\u0301 a longer ÅÄÖ line with symbols ⭐" * 4,))
    for width in [94, 96, 98, 99]:
        screen(f"wide_{width}", "history", "--width", str(width))
    sql("UPDATE events SET task=?", ("⬛⬜⭐⭕🀄🃏🆎🆑🈀🈛🉀🉐🉠🟠🟰",))
    screen("symbols", "history", "--width", "120")
    sql("UPDATE settings SET time_zone='UTC'")
    screen("utc", "history", "--color", "never")
    command("pool", "create", root / "server.git", "--repo", "app")
    for width in [40, 51, 52, 64, 79, 80, 99, 100, 115, 116, 120]:
        screen(f"multi_{width}", "status", "--fast", "--width", str(width))
    screen("filtered", "status", "--repo", "app", "--table")
    (pool / "repo-0/unsaved").touch()
    screen("dirty", "status", "repo-0", "--table")
    command("leave", *session, code=4)
    screen("blocked", "status", "repo-0", "--table")
    sql("DELETE FROM sessions")
    screen("unverified", "status", "repo-0", "--table")
    screen("missing", "status", "--table", "--width", "90")
    return steps


class CompareTableTest(unittest.TestCase):
    def test_tables_against_reference(self):
        with tempfile.TemporaryDirectory(prefix="cinch terminal ", dir="/tmp") as work:
            expected = capture(REFERENCE, Path(work) / "baseline")
            actual = capture(CINCH, Path(work) / "candidate")
            self.assertEqual(list(expected), list(actual))
            for step in expected:
                with self.subTest(step=step):
                    self.assertTrue(expected[step] == actual[step], "Terminal output differs")


class TableTest(PoolCase):
    def test_terminal_errors_use_text_unless_json_requested(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        for args in [["history", "--width", "20"], ["status", "missing", "--fast"],
                     ["status", "missing", "--fast", "--json"]]:
            proc = subprocess.run([CINCH, "--pool", self.pool, *args], cwd=self.root,
                                  env=environment(self.root), stdout=slave, stderr=subprocess.PIPE,
                                  timeout=15, text=True)
            self.assertEqual(proc.returncode, 2)
            if "--json" in args:
                self.assertEqual(json.loads(proc.stderr)["error"]["code"], "checkout_not_found")
            elif args[0] == "history":
                self.assertEqual(proc.stderr, "Expected width 40 to 4096.\n")
            else:
                self.assertEqual(proc.stderr, "Unknown checkout in the selected repository.\n")

    def test_unicode_and_terminal_controls(self):
        self.run_client("book", "e\u0301\u202e\x9b界👩‍💻" + "漢字" * 20)
        proc = invoke(self.root, CINCH, "--pool", self.pool, "status", "--fast", "--width", "40")
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("\u202e", proc.stdout)
        self.assertNotIn("\x9b", proc.stdout)
        self.assertTrue(proc.stdout.endswith("e\u0301  界👩‍💻漢字…\n"))

    def test_bad_zone_fails_before_printing_table_but_preserves_json(self):
        for zone in ["../UTC", "right/UTC", "/etc/localtime", "Bogus/Zone", "Europe//Stockholm"]:
            with self.subTest(zone=zone):
                self.sql("UPDATE settings SET time_zone=?", (zone,))
                result = invoke(self.root, CINCH, "--pool", self.pool, "history", "--table")
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertEqual(json.loads(result.stderr)["error"]["code"], "invalid_time_zone")
                self.assertEqual(self.run_client("history", "--json", session=None), [])

    def test_multiple_time_batches_keep_sequence_and_precision(self):
        maximum = 2**63 - 1
        self.sql("UPDATE settings SET time_zone='Asia/Kathmandu'")
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.executemany("INSERT INTO events(sequence,at,kind,checkout,reservation_id,owner,task,operation) "
                           "VALUES(?,?,'released','repo-0','id','alice',?,'release')",
                           [(maximum - n, 1704067200000 + n * 1000, f'task {n}') for n in range(260)])
        proc = invoke(self.root, CINCH, "--pool", self.pool, "history", "--limit", "0", "--table")
        self.assertEqual(proc.returncode, 0)
        lines = proc.stdout.splitlines()
        self.assertEqual(len(lines), 262)
        for i, line in enumerate(lines[2:]):
            self.assertIn(f"task {i} ", line)
            self.assertTrue(line.endswith(f"01-01 05:{45 + i // 60:02}:{i % 60:02}"))
        proc = invoke(self.root, CINCH, "--pool", self.pool, "history", "--limit", "1", "--details", "--table")
        self.assertEqual(proc.returncode, 0)
        self.assertIn(f'"sequence": {maximum},', proc.stdout)


if __name__ == "__main__":
    unittest.main()
