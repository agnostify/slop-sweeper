import json
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import CANARY, HomeCase

from slop_sweeper import state

SRC = str(Path(__file__).resolve().parent.parent / "src")


class CliTests(HomeCase):
    def run_cli(self, *args):
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "PYTHONPATH": SRC}
        p = subprocess.run([sys.executable, "-m", "slop_sweeper", *args], env=env,
                           capture_output=True, text=True, timeout=120, check=False)
        self.assertNotIn(CANARY, p.stdout + p.stderr)
        return p

    def test_scan_report_and_agent_view(self):
        dev = self.build_fixture()
        p = self.run_cli("report")
        self.assertEqual(p.returncode, 1)
        self.assertIn("No report yet", p.stderr)

        p = self.run_cli("scan", "--root", str(dev), "--json", "--no-resources")
        self.assertEqual(p.returncode, 0, p.stderr)
        rep = json.loads(p.stdout)
        self.assertFalse(rep["changed_anything"])
        self.assertNotIn("PRIVATE_CANARY", p.stdout)

        p = self.run_cli("report")
        self.assertEqual(p.returncode, 0)
        self.assertIn("What to look at first", p.stdout)
        self.assertIn(str(dev), p.stdout)

        p = self.run_cli("report", "--agent")
        self.assertEqual(p.returncode, 0)
        for bad in (str(self.home), "/Developer/", "PRIVATE_", "oldapp"):
            self.assertNotIn(bad, p.stdout)
        self.assertIn("stale_build", p.stdout)

        sd = state.state_dir(self.home)
        hist = json.loads((sd / "history.json").read_text())
        self.assertEqual(len(hist), 1)
        self.assertNotIn(str(self.home), json.dumps(hist))

    def test_default_command_is_scan(self):
        p = self.run_cli("--no-resources", "--quiet")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, "")
        self.assertTrue((state.state_dir(self.home) / "latest.json").is_file())

    def test_overlapping_scan_is_skipped(self):
        sd = state.ensure_private_dir(state.state_dir(self.home), base=self.home)
        with state.ScanLock(sd):
            p = self.run_cli("scan", "--no-resources")
            self.assertEqual(p.returncode, 3)
            self.assertIn("already running", p.stderr)
            p = self.run_cli("scan", "--no-resources", "--scheduled", "--quiet")
            self.assertEqual(p.returncode, 0)

    def test_skill_and_schedule_errors(self):
        p = self.run_cli("skill", "install", "claude")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = self.run_cli("skill", "install", "claude")
        self.assertIn("Already installed", p.stdout)
        p = self.run_cli("schedule", "5s")
        self.assertEqual(p.returncode, 1)
        self.assertIn("schedule must be", p.stderr)
        self.assertFalse((self.home / "Library" / "LaunchAgents").exists())

    def test_version(self):
        p = self.run_cli("--version")
        self.assertEqual(p.stdout.strip(), "slop-sweeper 0.1.0")


if __name__ == "__main__":
    unittest.main()
