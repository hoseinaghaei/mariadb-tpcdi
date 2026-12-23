"""Offline checks for packaging and replay. No Docker or licensed files."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts import build_coursework as package, check_coursework as verify


class CourseworkTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.temp).resolve()
        self.archive = self.root / "coursework.zip"

    def test_final_package_replays_and_keeps_diagnostics(self):
        if (package.ROOT / "SHA256SUMS").exists() and not all(
                (package.ROOT / "results" / "phase13" / run).is_dir() for run in package.FINAL_RUNS):
            self.skipTest("Custom archive does not include the full campaign")
        package.build(self.archive)
        with ZipFile(self.archive) as z:
            self.assertEqual([name for name in z.namelist() if name.endswith(".pdf")],
                             ["reportTPCDI/reportTPCDI.pdf"])
            self.assertEqual(z.read("README.md"), (package.ROOT / "README.md").read_bytes())
            self.assertEqual({name for name in z.namelist() if name.startswith("report/")}, {
                "report/REPRODUCE.md",
                "report/diagnostics/final-campaign-cross-checks.md",
                "report/diagnostics/sf10-opt4-audit.md",
            })
            self.assertIn("reportTPCDI/main.tex", z.namelist())
            self.assertFalse(any(name.startswith("tools/Tools/") or name.endswith(".log")
                                 for name in z.namelist()))
            z.extractall(self.root)
        with patch.object(verify, "ROOT", self.root), redirect_stdout(StringIO()) as output:
            verify.check(final=True)
            self.assertIn("invalid diagnostic 855", output.getvalue())
            self.assertIn("invalid diagnostic 1040", output.getvalue())
            self.assertIn("Reproduced 4 measurements", output.getvalue())
            (self.root / "README.md").write_text("changed")
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                verify.check()
        with self.assertRaises(FileExistsError):
            package.build(self.archive)

    def test_no_empty_or_duplicate_selection(self):
        for runs in ([], [package.FINAL_RUNS[0]] * 2):
            with self.assertRaises(ValueError):
                package.build(self.archive, runs)
        self.assertFalse(self.archive.exists())
