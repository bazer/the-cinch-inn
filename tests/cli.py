"""Check Git subcommand lookup independently of the caller's Git configuration."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / ".tools/reference"
GIT = shutil.which("git")


class InstalledClient(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="cinch cli ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bin = self.home / "bin"
        self.env = {"HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_EXEC_PATH": str(self.home), "PATH": os.defpath}
        subprocess.run(["make", "install", f"PREFIX={self.home}"], cwd=ROOT,
                       env=self.env, check=True, stdout=subprocess.DEVNULL)

    def cli(self, paths, *args, code=0):
        env = dict(self.env, PATH=os.pathsep.join(map(str, paths)))
        result = subprocess.run([GIT, *args], env=env, cwd=self.home, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stderr if code == 0 else result.stdout, "")
        return result.stdout if code == 0 else result.stderr


class CliTest(InstalledClient):
    def test_native_boundary(self):
        manifest = json.loads((ROOT / "src/build/main.manifest.json").read_text())
        assumptions = manifest["assumptions"]
        for item in assumptions["declared"]:
            self.assertTrue(item.startswith("prim:prim/"), item)
        self.assertEqual({name for name in assumptions["foreign"] if name.startswith("inn_")}, {
            "inn_open", "inn_prepare", "inn_bind", "inn_execute", "inn_expect", "inn_finalize", "inn_close",
            "inn_realpath", "inn_new_target", "inn_mkdir", "inn_write_new", "inn_publish",
            "inn_random", "inn_preview", "inn_database", "inn_independent", "inn_registration_path", "inn_session_file",
            "inn_prompt_terminal", "inn_rows", "inn_watch_begin", "inn_watch_end", "inn_watch_input",
            "inn_millis", "inn_exists", "inn_legacy_root", "inn_stdout_terminal", "inn_columns", "inn_step", "inn_column", "inn_changes", "inn_current",
        })

    def test_terminal_width_dependencies(self):
        manifest = json.loads((ROOT / "src/build/main.manifest.json").read_text())
        modules = {item["module"] for item in manifest["modules"]}
        self.assertIn("data/unicode/kernel", modules)
        self.assertNotIn("data/unicode/names", modules)

    def test_help_and_identity(self):
        # Git intercepts "git cinch --help" before invoking the subcommand.
        help_text = subprocess.run([self.bin / "git-cinch", "--help"], cwd=self.home,
                                   env=self.env, check=True, capture_output=True,
                                   text=True, timeout=10).stdout
        self.assertIn("git cinch", help_text)
        for args in [[], ["-h"], ["help"]]:
            self.assertEqual(self.cli([self.bin], "cinch", *args), help_text)
        index = self.cli([self.bin], "cinch", "help", "commands")
        self.assertIn("pool create SOURCE [N]", index)
        self.assertIn("git cinch book TASK", self.cli([self.bin], "cinch", "help", "book"))
        self.assertIn("git cinch pool expand to N", self.cli([self.bin], "cinch", "pool", "expand", "-h"))
        details = self.cli([self.bin], "cinch", "--version", "--details")
        revision = next(line.split("=")[1] for line in (ROOT / "scripts/toolchain.sh")
                        .read_text().splitlines() if line.startswith("revision="))
        self.assertEqual(details, f"git-cinch 0.1.0\ncinch seed {revision}\nschema 5\n")

    def test_unsupported_commands_preserve_storage(self):
        for args, code in [(["book", "secret"], "usage"), (["status"], "pool_not_found")]:
            error = self.cli([self.bin], "cinch", *args, code=2)
            self.assertEqual(json.loads(error)["error"]["code"], code)
        error = self.cli([self.bin], "cinch", "help", "boook", code=2)
        self.assertIn("Did you mean git cinch book?", json.loads(error)["error"]["message"])
        rejected = self.cli([self.bin], "cinch", "--pool", "new", "pool", "create", "local", "--sync", "invalid", code=2)
        self.assertEqual(json.loads(rejected)["error"]["code"], "usage")
        self.assertEqual(list(self.home.iterdir()), [self.bin])
        data = self.home / "other" / ".repo-pool-bend"
        data.mkdir(parents=True)
        database = data / "pool.db"
        database.write_bytes(b"untouched")
        self.cli([self.bin], "cinch", "--pool", str(data.parent), "status", code=2)
        self.assertEqual(database.read_bytes(), b"untouched")
        self.assertEqual(list(data.iterdir()), [database])


class CoexistenceTest(InstalledClient):
    def test_coexistence(self):
        self.assertEqual(list(self.bin.iterdir()), [self.bin / "git-cinch"])
        for paths in [[self.bin], [REFERENCE], [self.bin, REFERENCE], [REFERENCE, self.bin]]:
            if self.bin in paths:
                self.assertEqual(self.cli(paths, "cinch", "--version"), "git-cinch 0.1.0\n")
            if REFERENCE in paths:
                self.assertEqual(self.cli(paths, "inn", "--version"), "git-inn 0.8.0\n")


if __name__ == "__main__":
    unittest.main()
