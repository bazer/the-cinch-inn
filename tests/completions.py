"""Cross-check the static shell vocabulary against the installed command index."""
# Adapted from the Git Inn 0.8.0 completion tests. See NOTICES.md.
import re
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
helper = root / "completions/candidates.bash"


def candidates(*words):
    data = b"".join(word.encode() + b"\0" for word in words)
    return set(subprocess.check_output(["/bin/bash", "-p", helper], input=data).decode().splitlines())


def positional(*words):
    return {word for word in candidates(*words) if not word.startswith("-")}


def check_catalog():
    # Match the static grammar against the actual executable. Tab completion
    # itself reads only this static file and the arguments on stdin.
    index = Path("catalog").read_text()
    table = helper.read_text()
    switches = {"--version", "--help", "-h"}
    values = {"--pool"}
    expected = []
    for usage, args in re.findall(r"^  (\S[^\n]*)\n    [^\n]*(?:\n    (--[^\n]+))?", index, re.M):
        names = []
        for option, operand in re.findall(r"(--[a-z-]+)(?: ([A-Z_]+))?", args):
            (values if operand else switches).add(option)
            names.append(option)
        expected.append((usage, " ".join(names)))
    actual = re.findall(r"^    offer '([^']+)' '([^']*)'$", table, re.M)
    assert expected and actual == expected, (actual, expected)
    for name, options in [("flags", switches), ("values", values)]:
        row = table.split(f"{name}='", 1)[1].split("'", 1)[0].split()
        assert set(row) == options and len(row) == len(options), (name, row, options)


check_catalog()


def mode(kind, *words):
    data = b"".join(word.encode() + b"\0" for word in words)
    return set(subprocess.check_output(["/bin/bash", "-p", helper, kind], input=data).decode().splitlines())


help_text = Path("help").read_text()
commands = set(re.findall(r"^  ([a-z][-a-z]*)\b", help_text, flags=re.M))
assert positional() == commands, positional() ^ commands
assert mode("empty") == {"book", "room", "resume", "leave", "status", "help"}
assert mode("commands") == commands
assert mode("empty", "book") == set()
assert mode("options", "book") == {"--pool", "--json", "--repo", "--session"}
assert positional("pool") == {"create", "expand", "register", "set-sync", "import"}
assert positional("pool", "expand") == {"to"}
assert positional("help") == commands - {"help"} | {"commands"}
assert positional("help", "pool") == positional("pool")
assert positional("maintenance") == {"remove"}
assert "--legacy-stopped" in candidates("pool", "import", "file")
assert "--dry-run" not in candidates("pool", "import", "file")
selection = ("demo", "refs/heads/topic", "a" * 40)
remove = ("maintenance", "remove")
assert candidates("maintenance") == {"remove", "--repo", "--pool", "--json"}
assert candidates("maintenance", "--repo", "private") == {"--pool", "--json"}
assert not candidates(*remove, "--repo", "private", *selection)
assert positional("--apply") == {"maintenance"}
assert positional("maintenance", "--dry-run") == {"remove"}
assert not candidates(*remove)
for prefix in (remove, (*remove, "other", "refs/heads/test", "b" * 64)):
    for count in (1, 2):
        assert not candidates(*prefix, *selection[:count])
    words = (*prefix, *selection)
    assert candidates(*words) == {"--pool", "--json", "--dry-run", "--apply"}
    for mode in ("--dry-run", "--apply"):
        assert candidates(*words, mode) == {"--pool", "--json"}
        assert candidates(*prefix, mode, *selection, "--json") == {"--pool"}
    assert not candidates(*words, "--dry-run", "--apply")

assert positional("--path") == {"room"}
assert not candidates("--path").intersection({"-h", "--help", "--version"})
assert not candidates("--path", "--version")
assert candidates("room") == {"--pool", "--session", "--json", "--path"}
for mode in ("--path", "--json"):
    assert candidates("room", mode) == {"--pool", "--session"}
assert not candidates("room", "--json", "--path")

policies = {"both", "none", "on-book"}
assert positional("pool", "--pool", "a b", "set-sync") == policies
assert candidates("pool", "register", "demo", "--sync") == policies
assert candidates("pool", "create", "--sync") == policies
assert candidates("history", "--color") == {"auto", "always", "never"}
assert not candidates("recover", "demo", "--action")
assert candidates("--version") == {"--details"}
assert positional("--session", "private") == {"resume", "leave", "book", "retry", "room", "doctor"}
assert "--probe-remote" in candidates("doctor", "--sandbox")
assert "--interval" in candidates("status", "--watch")
assert "--show-tokens" not in candidates("status", "--json")
assert "--prefer" not in candidates("claim", "auto")
assert "--token" not in candidates("claim", "demo")

for line, forbidden in [
    ("status --json", "--json --table --watch --interval"),
    ("history --watch", "--table --json --fast"),
    ("pool expand to 4 --table", "--json"),
    ("status --fast --json", "--show-tokens"),
    ("doctor", "--session --probe-remote"),
    ("instructions", "--json"),
    ("import file --dry-run", "--legacy-stopped"),
    ("claim auto", "--token"),
    ("claim demo", "--prefer"),
    ("--pool demo repo list", "--pool --sync"),
    ("book task --session private", "--session --owner --token"),
]:
    assert not candidates(*line.split()).intersection(forbidden.split()), line
for line in [
    "book --session", "heartbeat demo --token", "book --session=a", "book --token=private",
    "status --json --table", "history --watch --table", "import file --dry-run --legacy-stopped",
    "repo list --sync", "status --json --json", "book task extra", "repo set-sync demo invalid",
    "pool create --sync invalid", "status --color sometimes", "recover demo --action resume",
]:
    assert not candidates(*line.split()), line
assert not candidates("pool", "create", "--sync", "both on-book")

# [ROOM] is one optional argument even in directories with matching names.
before = candidates("status", "repo-0")
for name in "ROM":
    Path(name).touch()
assert before and before == candidates("status", "repo-0")
assert not candidates("status", "repo-0", "extra")
