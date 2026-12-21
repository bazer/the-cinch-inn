"""Exercise watch on real pseudoterminals in independent preview pools."""

from contextlib import closing
import fcntl
import json
import os
import pty
import select
import signal
import sqlite3
import struct
import subprocess
import termios
import time
import unittest

from compare import REFERENCE, environment, require
from pool_case import PoolCase


class Terminal:
    def __init__(self, case, *args, interval=".15"):
        self.master, self.slave = pty.openpty()
        self.resize(18, 110)
        self.settings = termios.tcgetattr(self.slave)
        self.output = b""
        case.addCleanup(self.close)
        self.process = subprocess.Popen(
            [case.client, "--pool", case.pool, *args, "--watch", "--interval", interval],
            cwd=case.root, env=environment(case.root) | {"NO_COLOR": "", "TERM": "xterm"},
            stdin=self.slave, stdout=self.slave, stderr=self.slave)

    def resize(self, height, width):
        shape = struct.pack("HHHH", height, width, 0, 0)
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, shape)
        self.output = b""

    def close(self):
        if hasattr(self, "process") and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=5)
        os.close(self.master)
        os.close(self.slave)

    def read(self, timeout):
        if select.select([self.master], [], [], timeout)[0]:
            self.output += os.read(self.master, 65536)
            return True
        return False

    def expect(self, *markers):
        deadline = time.monotonic() + 12
        while not all(marker.encode() in self.output for marker in markers):
            if time.monotonic() >= deadline or (not self.read(.1) and self.process.poll() is not None):
                raise AssertionError(f"Missing terminal markers {markers}, exit {self.process.poll()}")
        require(b"\x1b[96m" not in self.output, "NO_COLOR was ignored")

    def ready(self):
        # The reference restores canonical input between reads. In that
        # gap a literal Ctrl+C is consumed by the line discipline.
        deadline = time.monotonic() + 10
        while termios.tcgetattr(self.slave)[3] & (termios.ICANON | termios.ISIG):
            require(self.process.poll() is None and time.monotonic() < deadline,
                    "Watch did not enter interactive input mode")
            time.sleep(.005)

    def send(self, keys, *markers):
        self.ready()
        self.output = b""
        os.write(self.master, keys)
        self.expect(*markers)

    def finish(self, code=0, *, sig=None, key=b"q"):
        if sig is not None or key:
            self.ready()
        if sig is not None:
            self.process.send_signal(sig)
        elif key:
            os.write(self.master, key)
        status = self.process.wait(timeout=12)
        while self.read(0):
            pass
        require(status == code, f"Unexpected watch exit {status}")
        require(termios.tcgetattr(self.slave) == self.settings, "Input mode was not restored")
        for marker in [b"\x1b[?25h", b"\x1b[?7h", b"\x1b[?1049l"]:
            require(marker in self.output, "Terminal was not restored")
        return self.output.split(b"\x1b[?1049l")[-1]


class WatchTest(PoolCase):
    def test_terminal_validation(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        settings = termios.tcgetattr(slave)
        for args, env in [
            (["--interval", ".01"], {}), (["--interval", "3600.001"], {}),
            (["--interval", "1.0123"], {}), (["--interval", "a"], {}),
            (["--interval", "1.2.3"], {}), (["--interval", "1."], {}), (["--width", "20"], {}),
            (["--json"], {}), (["--table"], {}), ([], {"TERM": "dumb"}), ([], {}),
        ]:
            with self.subTest(args=args, env=env):
                proc = subprocess.run(
                    [self.client, "--pool", self.pool, "history", "--watch", *args], cwd=self.root,
                    env=environment(self.root) | env, stdin=subprocess.DEVNULL, stdout=slave,
                    stderr=subprocess.PIPE, timeout=10)
                self.assertEqual(proc.returncode, 2)
                if "--json" in args:
                    self.assertEqual(json.loads(proc.stderr)["error"]["code"], "usage")
                else:
                    self.assertTrue(proc.stderr.strip() and not proc.stderr.startswith(b"{"))
                self.assertFalse(select.select([master], [], [], 0)[0])
                self.assertEqual(termios.tcgetattr(slave), settings)

    def test_status_and_interrupts(self):
        self.sql("UPDATE settings SET time_zone='Europe/Madrid'")
        term = Terminal(self, "status", "--fast")
        term.expect("GIT UNCHECKED", "unreserved", "Europe/Madrid")
        term.send(b"\r", '"readiness": "unchecked"')
        term.send(b"\x1b", "unreserved")
        term.finish()
        self.run_client("book", "Current work")
        term = Terminal(self, "status")
        term.expect("STATUS", "claimed", "RECENT HISTORY", "Current work", "Updated")
        term.finish(130, sig=signal.SIGTERM)
        for sig in [None, signal.SIGINT]:
            term = Terminal(self, "history", interval="3600")
            term.expect("LIVE", "Current work", "Updated")
            term.finish(130, key=b"\x03", sig=sig)

    def test_history_selection_and_live_refresh(self):
        self.run_client("book", "First")
        self.run_client("leave")
        term = Terminal(self, "history")
        term.expect("LIVE", "released", "Updated")
        term.send(b"\x1b[B", "BROWSING")
        self.run_client("book", "New arrival")
        term.expect("New arrival")
        term.send(b"\r", "HISTORY DETAILS", '"sequence": 2', "First")
        term.send(b"\x1b", "BROWSING", "New arrival")
        term.send(b"d", "details on", "release_started")
        term.send(b"\x1b[H", "LIVE")
        term.send(b"\r", "HISTORY DETAILS")
        term.send(b"l", "LIVE", "New arrival")
        term.resize(12, 80)
        term.expect("LIVE", "Updated")
        term.finish()

    def test_resize_while_waiting_and_filter_change(self):
        self.run_client("book", "Active task")
        term = Terminal(self, "history", "--details", interval="3600")
        term.expect("LIVE", "claim_started", "Updated")
        term.send(b"\x1b[B", "BROWSING", "claim_started")
        term.resize(14, 80)
        term.expect("BROWSING", "claim_star…")
        term.send(b"d", "LIVE", "details off")
        term.send(b"\r", '"sequence": 2')
        term.resize(12, 60)
        term.expect("HISTORY DETAILS", "Updated")
        term.send(b"\x1b", "BROWSING", "claimed", "Active task")
        term.send(b"l", "LIVE", "Active task")
        term.finish()

    def test_sparse_sequences_and_bounded_navigation(self):
        base = 2**53
        insert = ("INSERT INTO events(sequence,at,kind,checkout,reservation_id,owner,task,operation) "
                  "VALUES(?,1735689600000,'claimed','repo-0','id','pager',?,'')")
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.executemany(insert, [(base + 3*i, f"item-{i:05}") for i in range(16400)])
        args = ["history", "repo-0", "--owner", "pager"]
        term = Terminal(self, *args)
        term.expect("item-16399")
        term.send(b"\x1b[6~", "BROWSING", "item-16386")
        term.send(b"\x1b[6~", "item-16373")
        term.send(b"\r", f'"sequence": {base + 3*16373}')
        term.send(b"\x1b[F", '"head":')
        self.sql(insert, (base + 3*16400, "new-live-task"))
        term.output = b""
        term.expect('"head":')
        self.assertTrue(b"new-live-task" not in term.output)
        term.send(b"\x1b", "item-16373")
        term.send(b"\x1b[5~", "item-16386")
        term.send(b"\x1b[F", "item-00000")
        term.send(b"\x1b[5~", "item-00013")
        term.send(b"\x1b[H", "new-live-task")
        term.finish()
        term = Terminal(self, *args, "--before", str(base + 3*100), "--limit", "42")
        term.expect("item-00099")
        self.assertTrue(b"item-00100" not in term.output)
        term.send(b"\x1b[F", "item-00058")
        self.assertTrue(b"item-00057" not in term.output)
        term.send(b"\r", f'"sequence": {base + 3*58}')
        term.finish()

    def test_private_events_and_cleanup_on_refresh_failure(self):
        self.run_client("book", "Task")
        self.sql("UPDATE events SET source_id='private-id',source_json='{}'")
        term = Terminal(self, "history")
        term.expect("LIVE")
        term.send(b"\r", "HISTORY DETAILS")
        term.send(b"\x1b[F", "legacy-")
        self.assertTrue(b"private-id" not in term.output)
        term.send(b"l", "LIVE")
        self.sql("ALTER TABLE events RENAME TO unavailable_events")
        diagnostic = term.finish(1, key=None)
        self.assertTrue(b"sqlite" in diagnostic.lower())


class InputFramingTest(PoolCase):
    def test_fragmented_arrow_and_queued_keys(self):
        self.run_client("book", "First")
        self.run_client("leave")
        term = Terminal(self, "history", interval="3600")
        term.expect("LIVE", "Updated")
        term.ready()
        os.write(term.master, b"\x1b")
        time.sleep(.01)
        term.send(b"[B\r", "HISTORY DETAILS", '"sequence": 2')
        term.finish(key=b"\x1blq")


class ReferenceWatchTest(WatchTest):
    client = REFERENCE


if __name__ == "__main__":
    unittest.main()
