"""Integration checks against an explicitly selected investigation container."""
import os
import subprocess
import sys
import unittest

from tpcdi.common import mariadb


@unittest.skipUnless(os.environ.get('TPCDI_DIAGNOSTIC_CONTAINER'),
                     'set TPCDI_DIAGNOSTIC_CONTAINER for an isolated MariaDB')
class DemographicsDiagnosticTests(unittest.TestCase):
    def test_padding_changes_concatenated_comparison(self):
        ctr = os.environ['TPCDI_DIAGNOSTIC_CONTAINER']
        result = mariadb(ctr, tabs=True, sql="""
          SELECT _utf8mb4'Ada' COLLATE utf8mb4_uca1400_ai_ci =
                 _utf8mb4'Ada ' COLLATE utf8mb4_uca1400_ai_ci,
                 UPPER(CONCAT(_utf8mb4'Ada','Smith')) COLLATE utf8mb4_uca1400_ai_ci =
                 UPPER(CONCAT(_utf8mb4'Ada ','Smith')) COLLATE utf8mb4_uca1400_ai_ci
        """)
        self.assertEqual(result.strip(), '1\t0')

    def test_aggregate_diagnostic_preserves_warehouse(self):
        ctr = os.environ['TPCDI_DIAGNOSTIC_CONTAINER']
        before = mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DimCustomer, DImessages')
        proc = subprocess.run([sys.executable, 'scripts/diagnostics/check_customer_demographics.py', '--container', ctr],
                              text=True, capture_output=True, check=True)
        result = dict(line.split('\t') for line in proc.stdout.strip().splitlines())
        self.assertIn('audit_matching_pairs', result)
        self.assertIn('customers_with_agency', result)
        self.assertEqual(before, mariadb(ctr, tabs=True, sql='CHECKSUM TABLE Prospect, DimCustomer, DImessages'))


if __name__ == '__main__':
    unittest.main()
