#!/usr/bin/env python3
"""Tests for probes/run-all.py with fake probes and fake tool binaries (no model is run)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parent.parent / "probes" / "run-all.py"
BINS = {"claude": ".local/bin/claude", "codex": ".local/bin/codex", "opencode": ".opencode/bin/opencode"}


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.probes = self.root / "probes"
        self.probes.mkdir()
        self.state = self.home / ".local/state/nag-probes/last-pass.json"
        self.calls = self.root / "calls.log"

    def tearDown(self):
        self.tmp.cleanup()

    def tool(self, name, version):
        path = self.home / BINS[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\necho '{version}'\necho 'second line'\n")
        path.chmod(0o755)

    def probe(self, filename, codes):
        """A fake probe that exits with codes[n] on its nth run and logs what it was given."""
        counter = self.root / f"{filename}.n"
        path = self.probes / filename
        path.write_text(f"""#!/usr/bin/env python3
import json, os, pathlib, sys
counter = pathlib.Path({str(counter)!r})
n = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(n + 1))
with open({str(self.calls)!r}, "a") as log:
    log.write(json.dumps({{"probe": {filename!r}, "scratch": os.environ.get("PROBE_SCRATCH"),
                          "nag_home": os.environ.get("NAG_HOME"), "config": os.environ.get("NAG_CONFIG"),
                          "moshi": os.environ.get("NAG_MOSHI_BIN"),
                          "herdr": os.environ.get("NAG_HERDR_BIN")}}) + "\\n")
print("probe output", {filename!r})
sys.exit({codes!r}[min(n, len({codes!r}) - 1)])
""")
        path.chmod(0o755)

    def run_all(self, *args):
        env = {**os.environ, "HOME_DIR": str(self.home), "NAG_PROBES_DIR": str(self.probes),
               "NAG_PROBES_MANIFEST": json.dumps(self.manifest)}
        return subprocess.run([sys.executable, str(RUNNER), *args], capture_output=True, text=True, timeout=60,
                              env=env, check=False)

    def logged(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def last_pass(self):
        return json.loads(self.state.read_text())

    def test_all_pass_records_the_installed_versions(self):
        self.tool("claude", "2.1.346 (Claude Code)")
        self.tool("opencode", "opencode v2.5.1")
        self.manifest = {"claude": ["a.py", "b.py"], "opencode": ["c.py"], "codex": ["d.py"]}
        for name in ("a.py", "b.py", "c.py", "d.py"):
            self.probe(name, [0])
        result = self.run_all()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = self.last_pass()
        self.assertEqual(state["claude"]["version"], "2.1.346 (Claude Code)", "first line, as a version check reads it")
        self.assertEqual(state["opencode"]["version"], "opencode v2.5.1")
        self.assertNotIn("codex", state, "a tool that is not installed is skipped")
        self.assertIn("codex: not installed, skipped", result.stdout)
        self.assertEqual(sorted(c["probe"] for c in self.logged()), ["a.py", "b.py", "c.py"])

    def test_probes_run_in_throwaway_state(self):
        self.tool("claude", "1")
        self.manifest = {"claude": ["a.py", "b.py"]}
        self.probe("a.py", [0])
        self.probe("b.py", [0])
        self.run_all()
        calls = self.logged()
        real = str(Path.home() / ".local/state/nag")
        for call in calls:
            self.assertTrue(call["scratch"] and Path(call["scratch"]).is_absolute())
            self.assertTrue(call["nag_home"] and not call["nag_home"].startswith(real), "never your real nag data")
            self.assertTrue(call["config"] and call["config"].startswith(call["scratch"]), "never your real config")
            self.assertEqual((call["moshi"], call["herdr"]), ("/bin/true", "/bin/false"))
        self.assertNotEqual(calls[0]["scratch"], calls[1]["scratch"], "each probe gets its own scratch")

    def test_a_failing_probe_keeps_the_old_record_for_that_tool_only(self):
        self.tool("claude", "new claude")
        self.tool("codex", "new codex")
        self.state.parent.mkdir(parents=True)
        self.state.write_text(json.dumps({"claude": {"version": "old claude", "passed_at": "x"}}))
        self.manifest = {"claude": ["a.py", "b.py"], "codex": ["c.py"]}
        self.probe("a.py", [0])
        self.probe("b.py", [1])
        self.probe("c.py", [0])
        result = self.run_all()
        self.assertEqual(result.returncode, 1)
        state = self.last_pass()
        self.assertEqual(state["claude"]["version"], "old claude")
        self.assertEqual(state["codex"]["version"], "new codex")
        self.assertIn("claude: FAILED", result.stdout)
        self.assertIn("b.py", result.stdout)

    def test_inconclusive_is_rerun_once(self):
        self.tool("codex", "c1")
        self.manifest = {"codex": ["a.py"]}
        self.probe("a.py", [2, 0])
        self.assertEqual(self.run_all().returncode, 0)
        self.assertEqual(len(self.logged()), 2)
        self.assertEqual(self.last_pass()["codex"]["version"], "c1")

    def test_inconclusive_twice_fails(self):
        self.tool("codex", "c1")
        self.manifest = {"codex": ["a.py"]}
        self.probe("a.py", [2, 2, 0])
        self.assertEqual(self.run_all().returncode, 1)
        self.assertEqual(len(self.logged()), 2, "one rerun only")
        self.assertFalse(self.state.exists())

    def test_tool_choice(self):
        self.tool("claude", "1")
        self.tool("codex", "2")
        self.manifest = {"claude": ["a.py"], "codex": ["b.py"]}
        self.probe("a.py", [0])
        self.probe("b.py", [0])
        self.assertEqual(self.run_all("--tool", "codex").returncode, 0)
        self.assertEqual([c["probe"] for c in self.logged()], ["b.py"])
        self.assertEqual(list(self.last_pass()), ["codex"])


if __name__ == "__main__":
    unittest.main()
