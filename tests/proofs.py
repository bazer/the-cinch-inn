"""Check the evidence index against the compiled modules and the phase model."""

import json
from pathlib import Path
import re
import subprocess
import unittest


class Evidence(unittest.TestCase):
    def test_domain_manifest(self):
        manifest = json.loads(Path("src/build/domain-tests.manifest.json").read_text())
        modules = {item["module"] for item in manifest["modules"]}
        for name in ("reservation", "readiness", "session"):
            self.assertIn(f"domain/{name}", modules)
        # Review any change beyond the pinned standard library primitives.
        for assumption in manifest["assumptions"]["declared"]:
            self.assertTrue(assumption.startswith("prim:prim/"), assumption)

    def test_proof_index(self):
        # The compiler checks the proof bodies. This catches a stale table
        # if a declaration is renamed or removed from the imported modules.
        table = Path("docs/proofs.md").read_text()
        rows = re.findall(r"^\| `([a-z_]+)` \| (proved|model-checked) \|", table, re.M)
        self.assertEqual(len(rows), len(dict(rows)))
        self.assertEqual([name for name, kind in rows if kind == "model-checked"],
                         ["phase_roundtrip"])
        self.assertEqual(len(rows), 24 + 12 + 7)
        proofs = set()
        for module in ("reservation", "session", "readiness"):
            source = Path(f"src/domain/{module}.cinch").read_text()
            proofs.update(re.findall(r"^proof ([a-z-]+):", source, re.M))
        for law, kind in rows:
            if kind == "proved":
                self.assertIn(law.replace("_", "-"), proofs)

    def test_phase_roundtrip(self):
        result = subprocess.run(
            [".tools/cinch", "model", "inspect", "src/phase-codec.cinch",
             "PhaseCodec", "--json", "--model-fail-on-capped"],
            stdout=subprocess.PIPE, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        model, = json.loads(result.stdout)
        self.assertFalse(model["capped"])
        self.assertEqual(model["state_count"], 5)
        self.assertEqual(model["edge_count"], 20)
        contract, = model["contracts"]
        self.assertEqual(contract["name"], "phase-roundtrip")
        self.assertEqual(contract["assumptions"], [])
        self.assertTrue(contract["passed"], contract["detail"])


if __name__ == "__main__":
    unittest.main()
