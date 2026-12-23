"""Check the real transition graph and replay regressions on throwaway copies."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path("src/concurrency.cinch")
RESERVATION = Path("src/domain/reservation.cinch")
TRACES = Path("tests/counterexamples.json")


class Concurrency(unittest.TestCase):
    def inspect(self, source, *machines, expected_status=0):
        result = subprocess.run(
            [".tools/cinch", "model", "inspect", str(source), *machines,
             "--json", "--model-fail-on-capped"],
            stdout=subprocess.PIPE, text=True,
        )
        self.assertEqual(result.returncode, expected_status, result.stdout)
        reports = json.loads(result.stdout)
        self.assertTrue(reports)
        for report in reports:
            self.assertFalse(report["capped"])
            self.assertEqual(report["max_states"], 4096)
        return {r["name"]: r for r in reports}

    def check_graph(self, model, states, edges, contracts):
        self.assertEqual(model["state_count"], states)
        self.assertEqual(model["edge_count"], edges)
        self.assertEqual(model["deadlocks"], [])
        self.assertEqual({c["name"] for c in model["contracts"]}, contracts)
        for contract in model["contracts"]:
            self.assertTrue(contract["passed"], contract["detail"])
            self.assertEqual(contract["assumptions"], [])

    def test_graphs(self):
        graphs = self.inspect(SOURCE)
        rooms = graphs["TwoRooms"]
        self.check_graph(rooms, 31, 62, {"one-room-per-session", "registered-bindings"})
        self.assertEqual(rooms["fair"], [])
        self.assertEqual(rooms["strong_fair"], [])

        race = graphs["RoomRace"]
        self.check_graph(race, 305, 1106, {
            "exclusive", "consistent", "only-owner-returns", "late-result-ignored",
            "valid-replay", "not-stuck", "claim-progress", "return-progress",
            "reply-progress",
        })
        self.assertEqual(set(race["fair"]), {"child-exits", "retry-owner", "repeat-request"})
        self.assertEqual(race["strong_fair"], ["succeed"])

    def test_retry_assumption(self):
        # Without scheduling an owner retry, a competing worker can keep
        # asking for a room whose previous client has crashed.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree("src/domain", root / "domain")
            entry = root / SOURCE.name
            source = SOURCE.read_text()
            fairness = "fair = [child-exits, retry-owner, repeat-request]"
            self.assertEqual(source.count(fairness), 1)
            entry.write_text(source.replace(fairness, "fair = [child-exits, repeat-request]"))
            race = self.inspect(entry, "RoomRace", expected_status=1)["RoomRace"]
            self.assertNotIn("retry-owner", race["fair"])
            failures = {c["name"] for c in race["contracts"] if not c["passed"]}
            self.assertEqual(failures, {"claim-progress", "return-progress"})

    def test_evidence(self):
        manifest = json.loads(Path("src/build/concurrency.manifest.json").read_text())
        modules = {item["module"] for item in manifest["modules"]}
        self.assertTrue({"domain/reservation", "domain/session"} <= modules)
        for assumption in manifest["assumptions"]["declared"]:
            self.assertTrue(assumption.startswith("prim:prim/"), assumption)
        cases = json.loads(TRACES.read_text())
        self.assertCountEqual(
            [(case["check"], case["invariant"]) for case in cases],
            [("same-owner", "only-owner-returns"), ("same-id", "late-result-ignored")],
        )

    def test_owner_counterexample(self):
        self.check_counterexample("same-owner")

    def test_id_counterexample(self):
        self.check_counterexample("same-id")

    def check_counterexample(self, name):
        case, = [item for item in json.loads(TRACES.read_text()) if item["check"] == name]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / SOURCE.name
            shutil.copyfile(SOURCE, entry)
            shutil.copytree("src/domain", root / "domain")
            original = RESERVATION.read_text()
            guard = case["check"] + " lease key = "
            target = guard + case["comparison"]
            self.assertEqual(original.count(target), 1)
            mutant = original.replace(target, guard + case["mutant"])
            (root / "domain/reservation.cinch").write_text(mutant)

            # A compilation error or a cap hit must never count as a witness.
            race = self.inspect(entry, "RoomRace", expected_status=1)["RoomRace"]
            failure, = [c for c in race["contracts"] if not c["passed"]]
            self.assertEqual(failure["name"], case["invariant"])
            self.assertEqual(failure["kind"], "Invariant")
            steps = re.findall(r"--\[([^]]+)\]-->", failure["detail"])
            self.assertEqual(steps, case["steps"])


if __name__ == "__main__":
    unittest.main()
