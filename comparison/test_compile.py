"""Check the compiler measurement protocol without timing CI runners."""

import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from bench_compile import benchmark
from compile_report import STAGES, break_even, summarize
from compile_trace import parse_trace
from compare import ROOT, environment


sys.path.insert(0, str(ROOT / "scripts"))
import ci_seed


class PrebuiltSeed(unittest.TestCase):
    def test_seed_recipe_and_install_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("first", "second"):
                (root / name / "scripts").mkdir(parents=True)
                (root / name / "scripts/toolchain.sh").write_text("revision=one")
            first = root / "first"
            original = ci_seed.seed_name(first)
            self.assertNotEqual(original, ci_seed.seed_name(root / "second"))
            (first / "scripts/reference.sh").write_text("another client")
            self.assertEqual(original, ci_seed.seed_name(first))
            (first / "scripts/toolchain.sh").write_text("revision=two")
            self.assertNotEqual(original, ci_seed.seed_name(first))

    def test_only_successful_main_builds_can_supply_the_seed(self):
        ref = dict(id=17, head_sha="abc", head_branch="main", repository_id=1, head_repository_id=1)
        item = dict(name="seed", expired=False, workflow_run=ref)
        run = dict(event="push", path=".github/workflows/linux.yml", conclusion="success",
                   head_branch="main", head_sha="abc")
        for bad in (dict(expired=True), dict(name="old"), dict(workflow_run=None),
                    dict(workflow_run=dict(ref, head_repository_id=2)),
                    dict(workflow_run=dict(ref, head_branch="topic"))):
            with patch.object(ci_seed, "metadata", return_value={"artifacts": [item | bad]}):
                self.assertIsNone(ci_seed.find_seed("seed", 1))
        for bad in (dict(event="pull_request"), dict(path="other"), dict(head_branch="topic"),
                    dict(head_sha="other"), dict(conclusion="failure"), dict(conclusion=None), {}):
            with patch.object(ci_seed, "metadata", side_effect=[{"artifacts": [item]}, run | bad]):
                self.assertEqual(ci_seed.find_seed("seed", 1), None if bad else item)

    def test_verify_before_writing_seed(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("cinch-seed.tar", b"seed")
        item = dict(id=42, digest="sha256:" + hashlib.sha256(data.getvalue()).hexdigest())

        def download(command, *, stdout, **kwargs):
            stdout.write(data.getvalue())

        with tempfile.TemporaryDirectory() as tmp, patch.object(ci_seed, "api", return_value=[]), \
                patch.object(subprocess, "run", side_effect=download):
            tar = Path(tmp) / "cinch-seed.tar"
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                ci_seed.restore(dict(item, digest="wrong"), tar)
            self.assertFalse(tar.exists())
            ci_seed.restore(item, tar)
            self.assertEqual(tar.read_bytes(), b"seed")


class CompilerStudy(unittest.TestCase):
    def test_ci_client_key_tracks_build_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = environment(root) | {"PATH": tmp + os.pathsep + os.defpath, "CINCH_CLANG": "cc"}

            def git(*args):
                subprocess.run(["git", *args], cwd=root, env=env, check=True)

            def key():
                result = subprocess.check_output(["bash", ROOT / "scripts/ci-client-key.sh"],
                                                 cwd=root, env=env, text=True, stderr=subprocess.PIPE)
                return dict(line.split("=", 1) for line in result.splitlines())

            git("init", "-q", "--template=")
            inputs = ["src/main.cinch", "Makefile", "scripts/toolchain.sh", ".github/workflows/linux.yml",
                      ".tools/seed/cinch", ".tools/seed/seed/runtime/target/release/libcinchruntime.a",
                      "src/build/width.cinch", "bin/linux.o", "libsqlite3.so"]
            for name in inputs:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            (root / ".tools/cinch").symlink_to("seed/cinch")
            (root / "cc").write_text("#!/bin/sh\necho libsqlite3.so\n")
            (root / "cc").chmod(0o700)
            git("add", *inputs[:4])
            original = key()
            self.assertEqual(set(original), {"objects", "client"})
            for value in original.values():
                self.assertRegex(value, r"^[0-9a-f]{64}$")
            (root / "README.md").write_text("new instructions")
            git("add", "README.md")
            for name in inputs:
                path = root / name
                path.write_text("changed")
                changed = key()
                self.assertNotEqual(changed, original, name)
                self.assertEqual(changed["objects"] != original["objects"], name.startswith(".tools/"), name)
                path.write_text("")
            self.assertEqual(key(), original)
            env["ImageVersion"] = "new-image"
            self.assertNotEqual(key()["objects"], original["objects"])
            del env["ImageVersion"]
            git("mv", "src/main.cinch", "src/other.cinch")
            self.assertNotEqual(key(), original)
            (root / "src/other.cinch").unlink()
            with self.assertRaises(subprocess.CalledProcessError):
                key()
            git("rm", "-qf", "src/other.cinch")
            self.assertNotEqual(key(), original)

    def test_partial_client_hit_rebuilds_and_drops_unused_objects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = environment(root) | {"RUNNER_TEMP": tmp}
            objects = root / ".tools/shared/instantiation"
            used, stale = (objects / (letter * 64) for letter in "ab")
            client = root / "bin/git-cinch"
            manifest = root / "src/build/main.manifest.json"
            for folder in (client.parent, manifest.parent, root / "scripts"):
                folder.mkdir(parents=True)
            (root / "Makefile").write_text("all: bin/git-cinch\n")
            # A build must see the compiler objects, never the old client.
            (root / "scripts/ci-make.sh").write_text("""set -eu
test ! -e bin/git-cinch
test ! -e src/build/main.manifest.json
test -s "$USED/instantiation.o"
test -s "$USED/build/package.cpk"
echo rebuilt > bin/git-cinch
chmod +x bin/git-cinch
echo fresh > src/build/main.manifest.json
echo "$USED/instantiation.o" > bin/git-cinch.ll.query-cache.json.instantiations
""")

            def build(reuse):
                subprocess.run(["bash", ROOT / "scripts/ci-client.sh"], cwd=root, check=True,
                               env=env | {"REUSE_CLIENT": reuse, "USED": str(used)})

            for folder in (used, stale):
                (folder / "build").mkdir(parents=True)
                for file in ("instantiation.ll", "instantiation.o", "build/package.cpk"):
                    (folder / file).write_text("compiler output")
            client.write_text("old")
            manifest.write_text("old")
            with tarfile.open(root / "cinch-client.tar", "w") as archive:
                for path in (client, manifest, objects):
                    archive.add(path, path.relative_to(root))
            shutil.rmtree(objects)
            client.unlink()
            manifest.unlink()
            build("false")
            with tarfile.open(root / "cinch-client.tar") as archive:
                files = {entry.name for entry in archive if entry.isfile()}
                self.assertEqual(files, {str(path.relative_to(root)) for path in
                                         (client, manifest, used / "instantiation.o", used / "build/package.cpk")})
            shutil.rmtree(objects)
            client.unlink()
            manifest.unlink()
            build("true")
            self.assertEqual(client.read_text(), "rebuilt\n")
            self.assertEqual(manifest.read_text(), "fresh\n")
            self.assertFalse(objects.exists())

    def test_removed_imports_invalidate_local_builds(self):
        # Set up an up-to-date build without running the compiler or downloading tools.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copy(ROOT / "Makefile", root)
            shutil.copytree(ROOT / "src", root / "src", ignore=shutil.ignore_patterns("build"))
            for name in ["scripts", ".tools", "bin", "src/build", "tests"]:
                (root / name).mkdir()
            (root / "scripts/toolchain.sh").touch()
            (root / "tests/pause.c").touch()
            compiler = root / ".tools/cinch"
            compiler.write_text("#!/bin/sh\necho 'compile failed' >&2\nexit 1\n")
            compiler.chmod(0o700)

            def make(*args):
                return subprocess.run(["make", "-s", *args], cwd=root, env=environment(root),
                                      capture_output=True, text=True)

            client, domain = "bin/git-cinch", "bin/domain-tests"
            make("-t", client, domain, "bin/pause.so").check_returncode()
            # Use explicit timestamps so the removals work on coarse filesystems.
            for path in root.rglob("*"):
                os.utime(path, (100, 100))
            self.assertEqual(make("-q", client, domain).returncode, 0)
            warm = make("-n", "test-fast")
            warm.check_returncode()
            self.assertNotIn(".tools/", warm.stdout)
            self.assertIn("tests/cli.py CliTest", warm.stdout)

            (root / "src/cli/catalog.cinch").unlink()
            failed = make("test-fast")
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("compile failed", failed.stderr)
            self.assertEqual(make("-q", client).returncode, 1, "Must retry after failure")
            self.assertEqual(make("-q", domain).returncode, 0)
            (root / "src/domain/reservation.cinch").unlink()
            self.assertEqual(make("-q", domain).returncode, 1)

    def test_profile_selection_and_failure(self):
        # Exercise the actual Make targets without downloads or Rust compilation.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / ".tools").mkdir()
            shutil.copy(ROOT / "Makefile", root)
            script = Path(shutil.copy(ROOT / "scripts/toolchain.sh", root / "scripts"))
            revision = next(line.split("=")[1] for line in script.read_text().splitlines()
                            if line.startswith("revision="))
            seed = root / ".tools" / ("cinch-" + revision)
            seed.mkdir()
            for name in ("cargo", "curl"):
                exe = root / name
                exe.write_text("#!/bin/sh\nexit 1\n")
                exe.chmod(0o700)
            env = environment(root) | {"PATH": tmp + os.pathsep + os.defpath}
            parser = root / ".tools/tree-sitter-0.25.10"
            parser.touch(mode=0o700)
            prepared = subprocess.check_output([script, "--prepare"], cwd=root, env=env, text=True)
            self.assertEqual(prepared.splitlines(), [str(seed.relative_to(root)), str(parser)])
            cargo = root / "cargo"
            cargo.write_text("""#!/bin/sh
case "$*" in
    *runtime*) exit "${FAIL_RUNTIME:-0}" ;;
    *'--profile dev '*) dir=debug ;;
    *'--profile release '*) dir=release ;;
    *) exit 1 ;;
esac
mkdir -p seed/target/$dir
touch -t 200001010000 seed/target/$dir/cinch
chmod +x seed/target/$dir/cinch
""")
            link = root / ".tools/cinch"
            for target, profile in [("toolchain", "debug"), ("toolchain-release", "release"),
                                    ("toolchain-dev", "debug")]:
                subprocess.run(["make", "-s", target], cwd=root, env=env, check=True)
                self.assertEqual(link.resolve(), seed / "seed/target" / profile / "cinch")
                self.assertGreaterEqual(link.stat().st_mtime_ns, script.stat().st_mtime_ns)
            failed = subprocess.run(["make", "-s", "toolchain-release"], cwd=root,
                                    env=env | {"FAIL_RUNTIME": "1"}, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(link.resolve(), seed / "seed/target/debug/cinch")

    def test_trace_uses_separate_clocks_and_nested_declarations(self):
        log = """cinch.driver.phase driver.begin elapsed_seconds=0.000001 rss_mib=1.0 hwm_mib=1.0
cinch.checker.phase scope=prepare phase=source_body.begin module=cli elapsed_seconds=0.300000
cinch.checker.phase scope=declaration phase=body.begin module=cli.outer elapsed_seconds=0.100000
cinch.checker.phase scope=declaration phase=body.begin module=cli.inner elapsed_seconds=0.101000
cinch.checker.phase scope=declaration phase=body.end module=cli.inner elapsed_seconds=0.101200
cinch.checker.phase scope=declaration phase=body.end module=cli.outer elapsed_seconds=0.102000
cinch.checker.phase scope=prepare phase=source_body.end module=cli elapsed_seconds=0.303000
cinch.driver.phase codegen.end elapsed_seconds=1.000000 rss_mib=1.5 hwm_mib=2.0
"""
        report = parse_trace(log)
        self.assertEqual(report["declarations"]["top_us"], {"cli.outer": 2000, "cli.inner": 200})
        self.assertEqual(report["modules"]["top_us"], {"cli": 3000})
        self.assertEqual(report["driver"]["codegen.end"]["hwm_mib"], 2.0)
        for bad in (log + log, log.replace("phase=body.end", "phase=other.end"),
                    log.replace("phase=body.begin", "phase=other.begin"),
                    log.replace("0.303000", "0.203000")):
            with self.assertRaises(AssertionError):
                parse_trace(bad)

    def test_reject_incomplete_or_stale_observations(self):
        with self.assertRaisesRegex(AssertionError, "Invalid run count"):
            benchmark({}, "HEAD", 0)
        sample = dict(ns=100, size_bytes=20, max_rss_kib=40)
        data = dict(count=1, compilers=dict(dev=sample, release=sample), samples=[
            dict(sample, run=1, profile=profile, stage=stage, base=base, details=["version"],
                 sha256="edited" if stage == "edit" else "original")
            for profile in ("release", "dev") for stage, base in STAGES])
        summarize(data)
        for key, value in (("sha256", "original"), ("base", "miss"), ("run", 2), ("ns", 0)):
            with self.subTest(key=key), self.assertRaises(AssertionError):
                summarize(dict(data, samples=data["samples"][:-1] + [dict(data["samples"][-1], **{key: value})]))
        data["samples"].pop()
        with self.assertRaisesRegex(AssertionError, "Incomplete"):
            summarize(data)

    def test_recover_seed_cost_after_cold_build_and_edits(self):
        groups = {(profile, label): [dict(ns=ns)] for profile, times in
                  (("dev", [100, 150, 80]), ("release", [300, 30, 20]))
                  for label, ns in zip(("Seed", "Clean, cold", "Edit, warm"), times, strict=True)}
        self.assertEqual(break_even(groups), 2)
        groups["release", "Edit, warm"] = [dict(ns=80)]
        self.assertIsNone(break_even(groups))
        groups["release", "Seed"] = [dict(ns=220)]
        self.assertEqual(break_even(groups), 0)


if __name__ == "__main__":
    unittest.main()
