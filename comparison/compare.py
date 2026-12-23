"""Run each client in a fresh pool and compare its public observations."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / ".tools/reference/git-inn"
CINCH = ROOT / "bin/git-cinch"
CAPTURES = ROOT / "comparison/reference"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def environment(home):
    # No inherited session, pool, Git settings, credential helpers or aliases.
    return {
        "HOME": str(home), "PATH": os.defpath, "LANG": "C.UTF-8", "TZ": "UTC",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "file",
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
    }


def invoke(root, cli, *args):
    return subprocess.run([cli, *args], cwd=root, env=environment(root),
                          capture_output=True, timeout=30, encoding="utf-8")


def verify_reference():
    with tempfile.TemporaryDirectory() as home:
        for name, args in [("version", ["--version", "--details"]), ("commands", ["help", "commands"])]:
            proc = invoke(home, REFERENCE, *args)
            expected = (CAPTURES / f"{name}.txt").read_text()
            require((proc.returncode, proc.stdout, proc.stderr) == (0, expected, ""),
                    f"Git Inn 0.8.0 {name} differs from its capture")


def seed(root):
    def git(*args):
        require(invoke(root, "git", *args).returncode == 0, "could not create local Git fixture")

    git("init", "-q", "--template=", "-b", "main", "seed")
    git("-C", "seed", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
        "commit", "-qm", "Initial", "--allow-empty")
    # Copy the new repository's objects directly, with no shared inodes or
    # alternates. The clients still clone and fetch through their real transports.
    git("clone", "-q", "--bare", "--no-hardlinks", "--template=", "seed", "server.git")


def normalize(trace, root, command):
    ids = {}
    times = {}

    def visit(value, key=None):
        if isinstance(value, dict):
            require("token" not in value, "credential field in public response")
            # Assign labels in a stable order even if clients serialize keys differently.
            return {k: visit(value[k], k) for k in sorted(value)}
        if isinstance(value, list):
            return [visit(v) for v in value]
        if key == "reservation_id":
            require(isinstance(value, str) and value, "invalid reservation identity")
            return ids.setdefault(value, f"reservation-{len(ids)}")
        if key in {"claimed_at", "updated_at", "pulled_at", "at"} and value is not None:
            require(isinstance(value, str) and
                    re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", value),
                    "invalid UTC timestamp")
            datetime.fromisoformat(value)
            return times.setdefault(value, f"time-{len(times)}")
        if isinstance(value, str):
            if key in {"message", "next"}:
                value = value.replace(f"git {command} ", "git CLIENT ")
            if key == "next":
                # Suggested commands quote paths for the shell, including apostrophes.
                shell_root = str(root).replace("'", "'\\''")
                value = value.replace(shell_root + "/", "$ROOT/")
            return value.replace(str(root) + "/", "$ROOT/")
        return value

    # Keep command order while sorting only JSON object keys inside each step.
    return {key: visit(value) for key, value in trace.items()}


def compare(expected, actual):
    # Keep arbitrary client output out of logs even on failure.
    require(list(expected) == list(actual), "different command sequence")
    for step in expected:
        for field in ("exit", "stdout", "stderr"):
            left = json.dumps(expected[step][field], sort_keys=True)
            right = json.dumps(actual[step][field], sort_keys=True)
            require(left == right, f"{step} differs on {field}")


def lifecycle(cli, command, *, history=False):
    with tempfile.TemporaryDirectory(prefix="cinch test ") as directory:
        root = Path(directory)
        seed(root)
        pool = root / "pool"
        room = pool / "repo-0"
        trace = {}
        secrets = []
        raw = []

        def step(name, *args, error=None, code=0, path=False):
            args = [*args, "--path" if path else "--json"]
            proc = invoke(root, cli, "--pool", str(pool), *args)
            require(proc.returncode == code, f"{name} expected exit {code}, got {proc.returncode}")
            require(not (proc.stdout if code else proc.stderr), f"{name} used wrong stream")
            text = proc.stderr if code else proc.stdout
            raw.append(text)
            data = text if path else json.loads(text)
            if error:
                require(data["error"]["code"] == error, f"{name} returned wrong error")
            trace[name] = {"exit": proc.returncode, "stdout": "" if code else data,
                           "stderr": data if code else ""}
            return data

        def credential():
            db = pool / ".repo-pool-bend/pool.db"
            connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
            try:
                [(token,)] = connection.execute("SELECT token FROM leases")
                require(token, "missing private credential")
                secrets.append(token)
            finally:
                connection.close()

        alice = ["--session", "alice"]
        bob = ["--session", "bob"]
        request = ["book", "Fix login ✓", *alice]
        step("create", "pool", "create", str(root / "server.git"), "1", "--sync", "none")
        first = step("book", *request)
        credential()
        require(first["state"] == "claimed" and first["path"] == str(room), "wrong room")
        require(step("repeat", *request) == first, "lost reply changed the booking")
        require(step("path", "room", *alice, path=True) == f"{room}\n", "wrong path")
        step("room", "room", *alice)
        step("conflict", "book", "Other", *alice, error="session_conflict", code=3)
        step("occupied", "book", "Other", *bob, error="no_checkout", code=3)
        step("foreign", "leave", *bob, error="no_session", code=3)
        resumed = step("resume", "resume", *alice)
        require(resumed["reservation_id"] == first["reservation_id"] and
                resumed["updated_at"] > first["updated_at"], "invalid heartbeat")

        dirty = room / "dirty"
        dirty.write_text("unsaved")
        step("blocked", "leave", *alice, error="release_blocked", code=4)
        require(dirty.read_text() == "unsaved", "return lost local work")
        dirty.unlink()
        require(step("retry", "retry", *alice)["status"] == "free", "retry failed")
        second = step("rebook", "book", "Other", *bob)
        credential()
        require(second["reservation_id"] != first["reservation_id"], "reservation ID reused")
        require(step("leave", "leave", *bob)["status"] == "free", "return failed")

        if history:
            events = step("history", "history", "--details", "--include-heartbeats")
            require([e["sequence"] for e in events] == list(range(11, 0, -1)), "event sequence")
            require([e["event"] for e in reversed(events)] == [
                "claim_started", "claimed", "heartbeat", "release_started", "blocked",
                "release_started", "released", "claim_started", "claimed", "release_started",
                "released"], "event order")
            stamps = [e["at"] for e in events]
            require(stamps == sorted(stamps, reverse=True), "event timestamps out of order")
            for event in events:
                booking = first if event["sequence"] <= 7 else second
                require(event["reservation_id"] == booking["reservation_id"], "event identity")
        require(not any(secret in output for output in raw for secret in secrets),
                "credential in public output")
        return normalize(trace, root, command)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--history", action="store_true")
    options = parser.parse_args()
    candidate = options.candidate.resolve()
    name = "inn" if candidate.name == "git-inn" else "cinch"
    try:
        verify_reference()
        compare(lifecycle(REFERENCE, "inn", history=options.history),
                lifecycle(candidate, name, history=options.history))
    except AssertionError as error:
        sys.exit(f"Compatibility failure: {error}")
    print("Booking lifecycle agrees with Git Inn 0.8.0")
