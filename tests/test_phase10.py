"""Phase 10 orchestration and checkpoint failure tests (standard library)."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
import uuid

import benchmark_di
from tpcdi import phase10_historical as p10
from tpcdi.common import (APPENDIX_DIR, Checks, Fail, ROOT, docker, mariadb,
                          run_audit_after_validation, wait_for_server)
from tpcdi.phase03_schema import _record_initial_validation


class OrchestrationTests(unittest.TestCase):
    def test_driver_loads_once(self):
        self.assertEqual([p.NUMBER for p in benchmark_di.execution_phases()], [2, 10, 11])
        self.assertEqual([p.NUMBER for p in benchmark_di.execution_phases(8)], [8])

    def test_keep_never_rebuilds_or_publishes(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            stack.enter_context(patch.object(p10, 'RESULTS', Path(folder)))
            stack.enter_context(patch.object(p10, 'volume_exists', return_value=True))
            init = stack.enter_context(patch.object(p10.phase03_schema, 'run'))
            publish = stack.enter_context(patch.object(p10, 'publish_checkpoint'))
            p10.run(3, keep=True)
            init.assert_not_called()
            publish.assert_not_called()
            self.assertFalse(list(Path(folder).iterdir()))

    def test_loader_failure_has_no_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            stack.enter_context(patch.object(p10, 'RESULTS', Path(folder)))
            stack.enter_context(patch.object(p10, 'volume_exists', return_value=True))
            stack.enter_context(patch.object(p10.phase03_schema, 'run'))
            stack.enter_context(patch.object(p10.phase04_reference, 'run', side_effect=Fail('bad source')))
            later = stack.enter_context(patch.object(p10.phase05_broker, 'run'))
            publish = stack.enter_context(patch.object(p10, 'publish_checkpoint'))
            with self.assertRaisesRegex(Fail, 'bad source'):
                p10.run(3, force=True)
            later.assert_not_called()
            publish.assert_not_called()
            report = json.loads(next(Path(folder).glob('*.json')).read_text())
            self.assertEqual(report['status'], 'failed')
            self.assertFalse(list(Path(folder).glob('*.lock')))

    def assertLoadOrder(self, calls, tail):
        """Schema first, every loader once and after what it reads, then tail."""
        loaders = calls[1:-len(tail)]
        self.assertEqual(calls[0], 3)
        self.assertEqual(calls[-len(tail):], tail)
        self.assertEqual(sorted(loaders), [4, 5, 6, 7, 8, 9])
        for number, needs in p10.DEPENDS.items():
            for need in needs:
                self.assertLess(loaders.index(need), loaders.index(number))

    def test_no_new_phase_starts_after_a_failure(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            calls = []
            stack.enter_context(patch.object(p10, 'RESULTS', Path(folder)))
            stack.enter_context(patch.object(p10, 'volume_exists', return_value=True))
            stack.enter_context(patch.object(p10.phase03_schema, 'run'))
            for mod in p10.LOADERS:
                def fake(*a, n=mod.NUMBER, **k):
                    calls.append(n)
                    if n == 6:
                        raise Fail('bad finwire')
                stack.enter_context(patch.object(mod, 'run', side_effect=fake))
            publish = stack.enter_context(patch.object(p10, 'publish_checkpoint'))
            with self.assertRaisesRegex(Fail, 'Phase 6: bad finwire'):
                p10.run(3, force=True)
            self.assertNotIn(8, calls)
            self.assertNotIn(9, calls)
            publish.assert_not_called()

    def test_order_and_audit_rejection(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            calls = []
            stack.enter_context(patch.object(p10, 'RESULTS', Path(folder)))
            stack.enter_context(patch.object(p10, 'volume_exists', return_value=True))
            stack.enter_context(patch.object(p10.phase03_schema, 'run', side_effect=lambda *a, **k: calls.append(3)))
            for mod in p10.LOADERS:
                stack.enter_context(patch.object(mod, 'run', side_effect=lambda *a, n=mod.NUMBER, **k: calls.append(n)))
            stack.enter_context(patch.object(p10, 'mariadb'))
            stack.enter_context(patch.object(p10, 'publish_checkpoint', side_effect=lambda c: calls.append('PCR1')))
            def reject(ctr, c):
                calls.append('audit')
                c.bad('deliberately failed audit')
                return {'historical_seconds': 10}
            stack.enter_context(patch.object(p10, 'inspect', side_effect=reject))
            with self.assertRaisesRegex(Fail, 'audit rejected'):
                p10.run(3, force=True)
            self.assertLoadOrder(calls, ['PCR1', 'audit'])
            self.assertEqual(json.loads(next(Path(folder).glob('*.json')).read_text())['status'], 'failed')

    def test_combined_run_defers_historical_audit_after_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            calls = []
            stack.enter_context(patch.object(p10, 'RESULTS', Path(folder)))
            stack.enter_context(patch.object(p10, 'volume_exists', return_value=True))
            stack.enter_context(patch.object(p10.phase03_schema, 'run', side_effect=lambda *a, **k: calls.append(3)))
            for mod in p10.LOADERS:
                stack.enter_context(patch.object(mod, 'run', side_effect=lambda *a, n=mod.NUMBER, **k: calls.append(n)))
            stack.enter_context(patch.object(p10, 'mariadb'))
            stack.enter_context(patch.object(p10, 'publish_checkpoint', side_effect=lambda c: calls.append('PCR1')))
            inspect = stack.enter_context(patch.object(p10, 'inspect'))
            p10.run(3, force=True, defer_audit=True)
            self.assertLoadOrder(calls, ['PCR1'])
            inspect.assert_not_called()
            self.assertEqual(json.loads(next(Path(folder).glob('*.json')).read_text())['status'],
                             'historical_loaded_audit_deferred')

    def test_concurrent_local_run_rejected(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(p10, 'RESULTS', Path(folder)):
            with p10._run_lock(3):
                with self.assertRaises(Fail):
                    with p10._run_lock(3):
                        self.fail('second run acquired lock')


class AuditGateTests(unittest.TestCase):
    def rows(self):
        sql = (Path(APPENDIX_DIR) / 'tpcdi_audit.sql').read_text(encoding='utf-8')
        names = {n for n in re.findall(r"(?m)^select '([^']+)'", sql) if not n.endswith(': ')}
        return [[n, 'NULL', 'OK', 'fixture'] for n in sorted(names)]

    def test_corruption_and_missing_test_fail(self):
        rows = self.rows()
        for r in rows:
            if r[0] == 'FactHoldings SK_AccountID':
                r[2] = 'Mismatch'
        c = Checks()
        p10.check_audit(rows, rows, c)
        self.assertEqual(c.failed, 1)
        rows = [r for r in self.rows() if r[0] != 'Audit table batches']
        c = Checks()
        p10.check_audit(rows, rows, c)
        self.assertEqual(c.failed, 1)

    def test_future_failures_retained_and_unknown_global_fails(self):
        rows = self.rows() + [['DimTrade row count', '2', 'Mismatch', 'future']]
        for r in rows:
            if r[0] == 'DImessages Phase complete records':
                r[2] = 'Not 4 Phase Complete Records'
        c = Checks()
        _, deferred = p10.check_audit(rows, rows, c)
        self.assertEqual(c.failed, 0)
        self.assertTrue(any(r[2] != 'OK' for r in deferred))
        rows += [['Unknown global check', 'NULL', 'Mismatch', 'must not be waived']]
        c = Checks()
        p10.check_audit(rows, rows, c)
        self.assertEqual(c.failed, 1)

    def test_variant_disagreement_and_empty_results_fail(self):
        rows = self.rows()
        c = Checks()
        p10.check_audit(rows, rows[:-1], c)
        self.assertEqual(c.failed, 1)
        c = Checks()
        p10.check_audit([], [], c)
        self.assertGreater(c.failed, 0)
        with self.assertRaises(Fail):
            p10.audit_scope([['malformed']])

    def test_missing_validation_derived_row_fails(self):
        rows = self.rows()
        rows.append(['Batch row count: FactHoldings', '1', 'OK', 'fixture'])
        validation = ['FactHoldings\tRow count\t2',
                      'FactHoldings\tRow count joined\t2']
        c = Checks()
        p10.check_audit(rows, rows, c, validation)
        self.assertEqual(c.failed, 1)
        rows.append(['Batch joined row count: FactHoldings', '1', 'OK', 'fixture'])
        c = Checks()
        p10.check_audit(rows, rows, c, validation)
        self.assertEqual(c.failed, 0)


@unittest.skipUnless(os.environ.get('TPCDI_INTEGRATION') == '1', 'requires Docker')
class CheckpointIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctr = 'tpcdi-phase10-test-' + uuid.uuid4().hex[:10]
        try:
            docker('run', '-d', '--name', cls.ctr, '-e', 'MARIADB_ROOT_PASSWORD=tpcdi',
                   '-e', 'MARIADB_DATABASE=tpcdi', 'mariadb:11.4')
            wait_for_server(cls.ctr)
            mariadb(cls.ctr, sql_file=os.path.join(ROOT, 'sql', 'di', '01_schema.sql'))
            _record_initial_validation(cls.ctr)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        docker('stop', '-t', '10', cls.ctr, check=False)
        docker('rm', '-v', cls.ctr, check=False)

    def setUp(self):
        mariadb(self.ctr, sql="DELETE FROM DImessages WHERE BatchID<>0; "
                "INSERT INTO DImessages VALUES (NOW(3),1,'test','loaded','Status',NULL)")

    def checksum(self):
        return mariadb(self.ctr, tabs=True, sql='CHECKSUM TABLE DImessages')

    def test_publish_once_and_existing_audit_helper_does_not_duplicate(self):
        p10.publish_checkpoint(self.ctr)
        saved = self.checksum()
        self.assertEqual(mariadb(self.ctr, tabs=True, sql="SELECT COUNT(*) FROM DImessages WHERE BatchID=1 AND MessageType IN ('Validation','PCR')").strip(), '25')
        with self.assertRaises(Fail):
            p10.publish_checkpoint(self.ctr)
        self.assertEqual(saved, self.checksum())
        rows, error = run_audit_after_validation(self.ctr)
        self.assertIsNone(error)
        self.assertTrue(rows)
        self.assertEqual(saved, self.checksum())

    def test_failed_validation_rolls_back_every_insert(self):
        saved = self.checksum()
        original = p10._validation_sql()
        with patch.object(p10, '_validation_sql', return_value=original + '\nSELECT * FROM missing_phase10_table;'):
            with self.assertRaises(Fail):
                p10.publish_checkpoint(self.ctr)
        self.assertEqual(saved, self.checksum())

    def test_partial_checkpoint_is_rejected_without_repair(self):
        mariadb(self.ctr, sql="INSERT INTO DImessages VALUES (NOW(3),1,'DimTrade','Row count','Validation','0')")
        saved = self.checksum()
        with self.assertRaises(Fail):
            p10.publish_checkpoint(self.ctr)
        self.assertEqual(saved, self.checksum())


if __name__ == '__main__':
    unittest.main()
