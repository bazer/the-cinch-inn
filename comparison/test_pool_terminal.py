"""Verify the public terminal reports using two independent local pools."""

import json
from pathlib import Path
import tempfile
import unittest

from compare import CINCH, REFERENCE, invoke, require, seed
from test_booking_terminal import tty


def capture(cli, root):
    root.mkdir()
    seed(root)
    source = root / "server.git"
    pool = root / """my "pool" ' α"""
    extra = root / "private workspace"
    command = [cli, "--pool", pool, "pool"]
    messages = {}

    def screen(tag, *args, code=0, report=False):
        data = tty(root, [*command, *args], code, report=report)
        require(data.strip() and "\x1b" not in data and "\u202e" not in data, "Unsafe or empty pool message")
        messages[tag] = data.replace(str(root), "$ROOT").replace("git inn ", "git cinch ")

    label = 'Pool "A"\u202e\x1b[31m\nnext'
    screen("create", "create", source, "2", "--sync", "none", "--time-zone", "Europe/Stockholm",
           "--name", label)
    screen("list")
    require(r"\u001b[31m\nnext" in messages["list"], "Missing escaped label controls")
    screen("repeat", "expand", "to", "2")
    require(invoke(root, cli, "--pool", pool, "book", "work", "--session", "worker").returncode == 0,
            "Could not book a local room")
    screen("busy_preview", "set-sync", "on-book", "--dry-run", code=3)
    screen("busy_apply", "set-sync", "on-book", code=3)
    require(invoke(root, cli, "--pool", pool, "leave", "--session", "worker").returncode == 0,
            "Could not return a local room")
    screen("preview", "set-sync", "on-book", "--dry-run")
    screen("saved", "set-sync", "on-book")
    screen("unchanged", "set-sync", "on-book")
    screen("policy")
    screen("another", "create", source, "--repo", "app", "--sync", "both")
    screen("multiple")
    screen("ambiguous", "expand", "to", "2", code=2)
    screen("unknown", "expand", "to", "2", "--repo", "absent", code=2)
    dirty = pool / "repo-0/dirty"
    dirty.write_text("unsaved work")
    screen("unhealthy", "expand", "to", "3", "--repo", "server", code=4, report=True)
    require(dirty.read_text() == "unsaved work", "Pool report changed the checkout")
    args = [*command, "expand", "to", "3", "--repo", "server"]
    unhealthy = json.loads(tty(root, [*args, "--json"], 4, report=True))
    redirected = invoke(root, *args)
    require(redirected.returncode == 4 and not redirected.stderr and
            unhealthy == json.loads(redirected.stdout) and not unhealthy["healthy"],
            "Unhealthy inventory must remain a report on stdout")
    require(invoke(root, "git", "clone", "--no-local", source, extra).returncode == 0,
            "Could not prepare an independent clone")
    for tag in ("register", "replay"):
        screen(tag, "register", extra, "--name", "desk", "--repo", "server")
    screen("registered")
    # Two server rooms, one app room and the added server room occupy
    # repo-0 through repo-3. The next expansion must stop at repo-5.
    occupied = pool / "repo-5"
    occupied.mkdir()
    notes = occupied / "notes"
    notes.write_text("private work")
    grow = ["expand", "to", "3", "--repo", "app"]
    screen("partial", *grow, code=4)
    require((pool / "repo-4/.git").is_dir() and notes.read_text() == "private work",
            "Partial expansion changed the wrong directories")
    problem = json.loads(tty(root, [*command, *grow, "--json"], 4))["error"]
    require(problem["code"] == "path_conflict" and
            problem["details"] == {"total": 2, "path": str(occupied), "added": []},
            "Expansion retry lost the partial result")
    screen("after_partial")
    missing = root / "missing.git"
    create = ["create", missing, "--repo", "other"]
    screen("conflict_before_clone", *create, code=4)
    require(notes.read_text() == "private work", "Creation adopted an occupied path")
    screen("empty_repository")
    occupied.rename(root / "preserved")
    screen("failed", *create, code=4)
    failure = json.loads(tty(root, [*command, *create, "--json"], 4))["error"]
    require(failure["code"] == "clone_failed" and
            failure["details"] == {"total": 0, "path": str(occupied), "added": []},
            "Clone failure reported an incorrect destination")
    require(invoke(root, "git", "clone", "--bare", "--no-local", source, missing).returncode == 0,
            "Could not restore a local source")
    screen("retry_create", *create)
    screen("after_retry")
    output = tty(root, [*command, "--json"], 0)
    redirected = invoke(root, *command)
    require(not redirected.returncode and not redirected.stderr, "Redirected inventory failed")
    require(json.loads(output) == json.loads(redirected.stdout), "Inventory changed with redirection")
    require(json.loads(output)["name"] == label, "JSON must preserve the original label")
    return messages


class PoolTerminalTest(unittest.TestCase):
    def test_inventory_and_changes(self):
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="terminal ✓ ") as d:
            expected = capture(REFERENCE, Path(d) / "reference")
            actual = capture(CINCH, Path(d) / "cinch")
        self.assertEqual(expected.keys(), actual.keys())
        for tag, text in expected.items():
            with self.subTest(step=tag):
                self.assertEqual(actual[tag], text)


if __name__ == "__main__":
    unittest.main()
