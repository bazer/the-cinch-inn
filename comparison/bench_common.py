"""Metadata shared by the Linux comparison commands."""

import hashlib
import os
from pathlib import Path
import platform
import sqlite3

BASELINE = "831357f7cad778ad6e586af0617261400cd78b6c"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def host():
    cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    return dict(kernel=platform.release(), arch=platform.machine(), cpu=cpu,
                cpus_available=len(os.sched_getaffinity(0)), os=platform.freedesktop_os_release()["PRETTY_NAME"],
                libc=" ".join(platform.libc_ver()), python=platform.python_version(), sqlite=sqlite3.sqlite_version)
