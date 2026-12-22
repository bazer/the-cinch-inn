"""Compare the public commands through Git, one client and one fresh pool at a time."""

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

from compare import CINCH, REFERENCE, ROOT, compare, environment, invoke, normalize, require, seed
from test_help import TOPICS
from test_import import clones


def walk(cli, root):
    root.mkdir()
    seed(root)
    pool = root / "team"
    room = pool / "repo-0"
    source = root / "server.git"
    command = cli.name.removeprefix("git-")
    env = environment(root) | {"GIT_EXEC_PATH": str(cli.parent), "PATH": f"{cli.parent}:{os.defpath}"}
    trace = {}
    covered = set()

    def run(*words, code=0, cwd=root, **extra):
        result = subprocess.run(["git", command, *words], env=env | extra, cwd=cwd,
                                text=True, capture_output=True, timeout=30)
        require(result.returncode == code, f"{command} {words[0]} returned {result.returncode}, expected {code}")
        require(not (result.stdout if code else result.stderr), "wrong output stream")
        output = result.stderr if code else result.stdout
        require("SECRET" not in output, "private data in command output")
        if code == 0:
            args = words[2:] if words[0] == "--pool" else words
            # A successful subcommand does not count as a standalone
            # inventory or maintenance report.
            if args[0] in ("pool", "maintenance") and len(args) > 1 and not args[1].startswith("-"):
                covered.add(" ".join(args[:2]))
            elif args[0] in TOPICS:
                covered.add(args[0])
        return output

    def step(tag, *words, code=0, **extra):
        args = [] if "REPO_POOL" in extra or "cwd" in extra else ["--pool", pool]
        result = json.loads(run(*args, *words, "--json", code=code, **extra))
        trace[tag] = dict(exit=code, stdout="" if code else result, stderr=result if code else "")
        return result

    require(run("--version").startswith(cli.name + " "), "wrong command")
    require("schema 5" in run("--version", "--details"), "unexpected schema")
    require("pool create SOURCE" in run("help", "commands"), "missing create")
    require(f"git {command} book TASK" in run("help", "book"), "wrong help spelling")
    require(json.loads(run("help", "missing", code=2))["error"]["code"] == "usage", "unexpected help error")

    for index, flags in enumerate([["--bad"], ["--details", "--details"], ["--json"], ["--details", "extra"]]):
        usage = json.loads(run("--version", *flags, code=2))
        require(usage["error"]["code"] == "usage", "incorrect version error")
        trace[f"version-{index}"] = dict(exit=2, stdout="", stderr=usage)

    app = ["--repo", "app"]
    branch = ["--base-branch", "main", "--remote", "origin"]
    session = ["--session", "worker"]
    step("create", "pool", "create", source, "1", "--name", "Team", "--time-zone", "UTC", *app,
         *branch, "--sync", "none")
    step("expand", "pool", "expand", "to", "2", *app, "--source", source)
    checkout = root / "external"
    require(invoke(root, "git", "clone", "-q", "--no-local", source, checkout).returncode == 0,
            "fixture clone failed")
    step("register", "pool", "register", checkout, "--name", "workspace", *app, *branch, "--sync", "none")
    step("inventory", "pool", REPO_POOL=str(pool))
    step("preview", "pool", "set-sync", "on-book", *app, "--dry-run")
    step("policy", "pool", "set-sync", "on-book", *app)
    step("health", "doctor")
    step("probe", "doctor", "--sandbox", "--probe-remote", *session)
    guide = run("--pool", pool, "instructions", *app)
    require(f"git {command} " in guide and ("git inn " if cli == CINCH else "git cinch ") not in guide,
            "wrong spelling in agent guide")
    booked = step("claim", "book", "Example", *app, *session)
    require(booked["path"] == str(room), "unexpected room")
    require(run("room", "--path", cwd=room, CODEX_THREAD_ID="worker") == f"{room}\n", "wrong path")
    step("lookup", "room", cwd=checkout, GIT_INN_SESSION="worker")
    step("heartbeat", "resume", *session)
    step("active", "status", "repo-0", *app, "--fast", "--details", "--stale-minutes", "90")
    draft = room / "draft"
    draft.write_text("unfinished")
    step("blocked", "leave", *session, code=4)
    require(draft.read_text() == "unfinished", "lost work")
    draft.unlink()
    step("recover", "retry", *session)
    step("events", "history", "repo-0", "--owner", "worker", "--before", "100", "--limit", "3",
         "--include-heartbeats", "--details", *app)
    second = step("rebook", "book", "After recovery", *app, *session)
    require(second["reservation_id"] != booked["reservation_id"], "reservation reused")
    require(step("return", "leave", *session)["status"] == "free", "clean return failed")
    require(invoke(root, "git", "-C", room, "branch", "reviewed").returncode == 0, "branch missing")
    tip = invoke(root, "git", "-C", room, "rev-parse", "HEAD").stdout.strip()
    step("branches", "maintenance", *app)
    removal = ["maintenance", "remove", "repo-0", "refs/heads/reviewed", tip]
    step("plan", *removal, "--dry-run")
    step("apply", *removal, "--apply")
    old, doc = clones(root)
    archive = ["pool", "import", doc, "--root", old, "--repo", "archive", *branch, "--sync", "none"]
    step("legacy", *archive)
    step("cutover", *archive, "--legacy-stopped")
    step("final", "pool")

    # Run every command printed by the guide, just as a new worker would.
    # Parse shell words as data without running a generated shell program.
    examples = [shlex.split(line) for line in re.findall(r"\x60(git [^\x60]*)\x60", guide)]
    verbs = ["book", "room", "resume", "leave", "retry"]
    require(len(examples) == len(verbs), "unexpected guide length")
    for args, verb in zip(examples, verbs, strict=True):
        require(args[:5] == ["git", command, "--pool", str(pool), verb], "incorrect agent command")
        if verb == "book":
            require(args[-2:] == app, "wrong repository in agent guide")
        if verb == "leave":
            draft.write_text("pending")
        elif verb == "retry":
            require(draft.read_text() == "pending", "lost work during guide")
            draft.unlink()
        code = 4 if verb == "leave" else 0
        data = json.loads(run(*args[2:], CODEX_THREAD_ID="guide", code=code))
        trace[f"guide-{verb}"] = dict(exit=code, stdout="" if code else data, stderr=data if code else "")
    require(data["status"] == "free", "guide recovery failed")
    require(covered == set(TOPICS), f"missing commands: {sorted(set(TOPICS) - covered)}")
    return normalize(trace, root, command)


class PublicTest(unittest.TestCase):
    def test_shell_assets_use_the_new_command(self):
        files = [path for path in (ROOT / "completions").rglob("*") if path.is_file()]
        self.assertTrue(files)
        for path in files:
            with self.subTest(asset=path.name):
                self.assertNotRegex(path.read_text(), r"\bgit[ -]inn\b|_git_inn")

    def test_commands_through_git(self):
        with tempfile.TemporaryDirectory(prefix="cinch commands ", dir="/tmp") as work:
            expected = walk(REFERENCE, Path(work) / "baseline")
            actual = walk(CINCH, Path(work) / "candidate")
            compare(expected, actual)


if __name__ == "__main__":
    unittest.main()
