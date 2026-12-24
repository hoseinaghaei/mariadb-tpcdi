"""Incremental batch safety and audit gate tests, no database required."""
import unittest
from contextlib import nullcontext
from io import StringIO
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from tpcdi.common import Checks, Fail
from tpcdi import phase11_incremental as p11
from tpcdi.phase11_preflight import LAYOUTS
from tpcdi.phase11_stage import FIELDS, stage_table
from tpcdi.phase11_verify_market import evaluate_rows


class IncrementalControlTests(unittest.TestCase):
    def test_market_oracle_detects_incorrect_prior_year_window(self):
        rows = [
            'A\t2020-01-01\t10\t2\t1\t10\t2020-01-01\t2\t2020-01-01\t1\n',
            'A\t2020-06-01\t8\t3\t2\t10\t2020-01-01\t2\t2020-01-01\t1\n',
        ]
        self.assertEqual(evaluate_rows(rows), (1, 0))
        rows[1] = rows[1].replace('\t10\t2020-01-01', '\t8\t2020-06-01')
        self.assertEqual(evaluate_rows(rows), (1, 1))
    def test_stage_field_layout_and_batch_guard(self):
        for filename, names in FIELDS.items():
            expected, _, flags = LAYOUTS[filename]
            self.assertEqual(len(names.split()) + (2 if flags else 0), expected, filename)
        for bad in (0, 1, 4, '2'):
            with self.assertRaises(ValueError):
                stage_table(bad, 'Trade.txt')
        with self.assertRaises(ValueError):
            stage_table(2, '../Trade.txt')

    def test_batch_refuses_wrong_checkpoint_before_staging(self):
        with patch.object(p11, '_checkpoint_state', return_value=['0\t1']), \
             patch.object(p11, 'stage_batch') as stage:
            with self.assertRaisesRegex(Fail, 'exactly one PCR'):
                p11.apply_batch('fixture', 3, 2, None)
            stage.assert_not_called()

    def test_full_audit_rejects_mismatch_and_error(self):
        c = Checks()
        with patch.object(p11, 'run_appendix', return_value=(
                [['DimTrade date check', '1', 'Mismatch', 'fixture']], None)):
            report = p11._audit('fixture', c, 3)
        self.assertEqual(c.failed, 1)
        self.assertEqual(report['status'], 'FAIL')
        self.assertEqual(report['total_checks'], 1)
        self.assertEqual(report['passed_checks'], 0)
        self.assertEqual(report['failed_checks'], 1)
        self.assertEqual(report['checks'][0]['actual'], 'Mismatch')
        with patch.object(p11, 'run_appendix', return_value=([], 'SQL error')):
            with self.assertRaises(Fail):
                p11._audit('fixture', Checks(), 3)

    def test_batch2_audit_does_not_hide_historical_trade_error(self):
        c = Checks()
        with patch.object(p11, 'run_appendix', return_value=(
                [['DimTrade date check', '1', 'Mismatch', 'fixture']], None)):
            report = p11._audit('fixture', c, 2)
        self.assertEqual(c.failed, 1)
        self.assertEqual(report['status'], 'FAIL')
        self.assertTrue(report['checks'][0]['applicable'])

    def test_empty_or_not_run_audit_cannot_pass(self):
        self.assertFalse(p11._audit_report_passes(None))
        self.assertFalse(p11._audit_report_passes({'status': 'NOT RUN',
                                                    'total_checks': 0,
                                                    'passed_checks': 0,
                                                    'failed_checks': 0}))
        self.assertFalse(p11._audit_report_passes({'status': 'PASS',
                                                    'total_checks': 1,
                                                    'passed_checks': 0,
                                                    'failed_checks': 0}))

    def test_visibility_error_is_propagated_by_finish(self):
        visibility = p11.Visibility('fixture')
        visibility.error = Fail('lock timeout')
        visibility.thread = MagicMock()
        with self.assertRaisesRegex(Fail, 'Visibility query failed: lock timeout'):
            visibility.finish()

    def test_run_requires_both_audit_reports_to_pass(self):
        pass_report = {'status': 'PASS', 'total_checks': 235,
                       'passed_checks': 235, 'failed_checks': 0, 'checks': []}
        mismatch_report = {'status': 'FAIL', 'total_checks': 235,
                           'passed_checks': 212, 'failed_checks': 23, 'checks': []}

        def run_result(batch2, batch3):
            visibility = MagicMock()
            visibility.ready = MagicMock()
            visibility.timings = []
            with tempfile.TemporaryDirectory() as folder, \
                 patch.object(p11, 'RESULTS', Path(folder)), \
                 patch.object(p11, 'container', return_value='fixture'), \
                 patch.object(p11, 'container_running', return_value=True), \
                 patch.object(p11, '_run_lock', return_value=nullcontext()), \
                 patch.object(p11, '_checkpoint_state', return_value=['0\t1', '1\t1']), \
                 patch.object(p11, '_indexes'), \
                 patch.object(p11, 'mariadb', return_value='1'), \
                 patch.object(p11, 'Visibility', return_value=visibility), \
                 patch.object(p11, 'apply_batch', side_effect=[{}, {}]) as apply_batch, \
                 patch.object(p11, 'SnapshotAudit'), \
                 patch.object(p11, '_audit',
                              side_effect=lambda ctr, c, batch, reader=None:
                                  {2: batch2, 3: batch3}[batch]):
                result = p11.run(3)
                report = json.loads(next(Path(folder).glob('*.json')).read_text())
                return result, report, apply_batch.call_count

        mismatch_first, mismatch_report_json, batch_calls = run_result(mismatch_report, pass_report)
        self.assertEqual(mismatch_first['status'], 'audit_mismatches')
        self.assertEqual(batch_calls, 2)
        self.assertEqual(mismatch_report_json['status'], 'audit_mismatches')
        mismatch_last, _, _ = run_result(pass_report, mismatch_report)
        self.assertEqual(mismatch_last['status'], 'audit_mismatches')
        success, success_report, _ = run_result(pass_report, pass_report)
        self.assertEqual(success['status'], 'pass')
        self.assertEqual(success_report['status'], 'pass')

    def _snapshot_run(self, batch3_error=None):
        events = []
        report = {'status': 'PASS', 'total_checks': 1, 'passed_checks': 1,
                  'failed_checks': 0, 'checks': []}
        snapshot = MagicMock()
        snapshot.abandon.side_effect = lambda: events.append('abandon')

        def apply(ctr, scale, batch, visibility, counts):
            events.append(f'batch{batch}')
            if batch == 3 and batch3_error:
                raise batch3_error
            return {}

        def audit(ctr, c, batch, reader=None):
            events.append(f'audit{batch}')
            return report

        visibility = MagicMock()
        visibility.timings = []
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(p11, 'RESULTS', Path(folder)), \
             patch.object(p11, 'container', return_value='fixture'), \
             patch.object(p11, 'container_running', return_value=True), \
             patch.object(p11, '_run_lock', return_value=nullcontext()), \
             patch.object(p11, '_checkpoint_state', return_value=['0\t1', '1\t1']), \
             patch.object(p11, '_indexes'), \
             patch.object(p11, 'mariadb', return_value='1'), \
             patch.object(p11, 'Visibility', return_value=visibility), \
             patch.object(p11, 'SnapshotAudit',
                          side_effect=lambda ctr: events.append('snapshot') or snapshot), \
             patch.object(p11, 'apply_batch', side_effect=apply), \
             patch.object(p11, '_audit', side_effect=audit):
            try:
                p11.run(3)
            except Fail:
                pass
        return events

    def test_batch2_audit_snapshot_precedes_batch3(self):
        self.assertEqual(self._snapshot_run(),
                         ['batch2', 'snapshot', 'batch3', 'audit3', 'audit2'])

    def test_batch2_audit_abandoned_when_batch3_fails(self):
        events = self._snapshot_run(batch3_error=Fail('batch3 broke'))
        self.assertEqual(events, ['batch2', 'snapshot', 'batch3', 'abandon'])

    def test_failed_execution_writes_failed_json_report(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(p11, 'RESULTS', Path(folder)), \
             patch.object(p11, 'container', return_value='fixture'), \
             patch.object(p11, 'container_running', return_value=False):
            with self.assertRaisesRegex(Fail, 'not running'):
                p11.run(3)
            report = json.loads(next(Path(folder).glob('*.json')).read_text())
        self.assertEqual(report['status'], 'failed')
        self.assertIn('total_phase11_seconds', report['timings'])

    def test_apply_batch_marker_error_stops_before_commit(self):
        class FakeStdin(StringIO):
            def close(self):
                pass

        class FakeStdout(StringIO):
            pass

        class FakeProc:
            def __init__(self, lines, exitcode=0):
                self.stdin = FakeStdin()
                self.stdout = FakeStdout(lines)
                self.exitcode = exitcode

            def poll(self):
                return self.exitcode

            def wait(self):
                return self.exitcode

        visibility = MagicMock()
        visibility.ready = MagicMock()
        proc = FakeProc('P11_WRONG\n')
        proc.exitcode = 1
        with patch.object(p11, '_checkpoint_state', return_value=['0\t1', '1\t1']), \
             patch.object(p11, 'batch_date', return_value='2017-07-08'), \
             patch.object(p11, 'stage_batch'), \
             patch.object(p11, '_prepare_sql_steps',
                          return_value=[('phase11_prospect.sql', 'SELECT 1')]), \
             patch.object(p11, '_finish_sql_parts',
                          return_value=('validation', 'pcr', 'guard')), \
             patch.object(p11.subprocess, 'Popen', return_value=proc):
            with self.assertRaisesRegex(Fail, 'transformation phase11_prospect.sql failed'):
                p11.apply_batch('fixture', 3, 2, visibility)


if __name__ == '__main__':
    unittest.main()
