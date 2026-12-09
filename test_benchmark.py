"""Verify the documented local entry point and the saved evidence."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

KIT = Path(__file__).resolve().parent


class BenchmarkTest(unittest.TestCase):
    def run_cli(self, *args, succeeds=True):
        result = subprocess.run(
            [sys.executable, str(KIT / "benchmark.py"), *map(str, args)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode == 0, succeeds, result.stderr)
        return result

    def test_replay_is_reproducible_and_captures_every_dashboard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("first", "second"):
                self.run_cli("generate", root / name, "--rows", 2400, "--seed", 7)
            first = (root / "first/manifest.json").read_bytes()
            self.assertEqual(first, (root / "second/manifest.json").read_bytes())
            self.assertEqual(json.loads(first)["tables"]["sales"]["rows"], 2400)
            self.run_cli("run", root / "first", root / "result", "--users", 5,
                         "--rounds", 6, "--think-ms", 0)
            summary = json.loads((root / "result/summary.json").read_text())
            self.assertEqual(summary["attempted"], 30)
            self.assertEqual(summary["passed"], 30)
            self.assertGreaterEqual(summary["p95_ms"], summary["p50_ms"])
            events = [json.loads(line) for line in (root / "result/events.jsonl").read_text().splitlines()]
            self.assertEqual({e["dashboard"] for e in events}, {"overview", "products", "pipeline"})
            self.assertEqual(len(events), len({(e["user"], e["round"]) for e in events}))
            self.assertTrue(all(e["result_hashes"] for e in events))

    def test_modified_data_is_rejected_before_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.run_cli("generate", root / "data", "--rows", 10)
            with (root / "data/sales.csv").open("a") as file:
                file.write("corruption\n")
            result = self.run_cli("run", root / "data", root / "result", succeeds=False)
            self.assertIn("checksum", result.stderr)
            self.assertFalse((root / "result/summary.json").exists())

    def test_remote_execution_requires_explicit_opt_in(self):
        result = self.run_cli("run", "missing", "unused", "--engine", "snowflake", succeeds=False)
        self.assertIn("--allow-remote", result.stderr)
