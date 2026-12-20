"""Isolation and Linux resource sampling without Docker."""
import csv
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tpcdi import phase13_evidence as evidence
from tpcdi import phase13_trial as trial


class TrialTests(unittest.TestCase):
    def test_trial_names_and_validation(self):
        self.assertEqual(trial.targets(3, None), ("tpcdi-mariadb-sf3", "tpcdi-dw-sf3"))
        self.assertEqual(trial.targets(3, "repeat2"),
                         ("tpcdi-mariadb-sf3-repeat2", "tpcdi-dw-sf3-repeat2"))
        for bad in ("", " ", "a/b", "-x", "a" * 33, "x;exit"):
            with self.assertRaises(ValueError):
                trial.targets(3, bad)

    def test_worker_binding_limited_to_child(self):
        code = """
from tpcdi.phase13_trial import PHASES, db, select_trial
ctr, volume = select_trial(3, 'repeat2')
for phase in PHASES:
    if phase.NUMBER >= 3:
        assert phase.container(3) == ctr
    if phase.NUMBER in (3, 10):
        assert phase.warehouse_volume(3) == volume
    if hasattr(phase, 'staging_volume'):
        assert phase.staging_volume(3) == 'tpcdi-staging-sf3'
assert db.container(3) != ctr
assert db.warehouse_volume(3) != volume
"""
        subprocess.run([sys.executable, "-B", "-c", code], cwd=trial.db.ROOT, check=True)
        self.assertEqual(trial.PHASES[-1].container(3), "tpcdi-mariadb-sf3")

    @patch.object(trial.db, "docker")
    def test_existing_trial_protected(self, docker):
        def inventory(volumes, names):
            docker.side_effect = [subprocess.CompletedProcess([], 0, text) for text in
                                  (volumes, names)]

        inventory("tpcdi-dw-sf3", "tpcdi-mariadb-sf3")
        evidence.protect(3, "repeat2")
        for volume, name in (("tpcdi-dw-sf3-repeat2", ""), ("", "tpcdi-mariadb-sf3-repeat2")):
            inventory(volume, name)
            with self.assertRaises(trial.db.Fail):
                evidence.protect(3, "repeat2")

    @patch("subprocess.run")
    def test_missing_cgroup_fields_stay_missing(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "20\n\n0\n\n1024\n4096\n")
        row = trial.sample("trial-container")
        self.assertNotIn("memory_peak_bytes", row)
        self.assertNotIn("swap_peak_bytes", row)
        self.assertEqual(row["swap_bytes"], 0)
        self.assertEqual(row["warehouse_kib"], 1024)
        self.assertEqual(run.call_args.args[0][:3], ["docker", "exec", "trial-container"])

    def test_monitor_samples_and_closes(self):
        event = threading.Event()
        data = [{"utc": "a", "host_available_kib": 90},
                {"utc": "b", "host_available_kib": 80, "warehouse_kib": 30},
                {"utc": "c", "host_available_kib": 85, "warehouse_kib": 20}]

        def sample(ctr):
            if len(data) == 1:
                event.set()
            return data.pop(0) if data else {"utc": "d"}

        with tempfile.TemporaryDirectory() as tmp, patch.object(trial, "sample", sample):
            folder = Path(tmp)
            metadata = {}
            with trial.monitor(folder, "trial-container", metadata, interval=0.01):
                self.assertTrue(event.wait(2))
            with (folder / "resources.csv").open() as stream:
                records = list(csv.DictReader(stream))
            self.assertEqual(records[0]["warehouse_kib"], "")
            self.assertEqual(metadata["resources"]["min_host_available_kib"], 80)
            self.assertEqual(metadata["resources"]["max_warehouse_kib"], 30)
            self.assertEqual(metadata["resources"]["container_samples"], 2)
