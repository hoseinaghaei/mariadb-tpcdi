import unittest

from tpcdi.common import Fail
from tpcdi.phase11_preflight import inspect_rows


class PreflightTests(unittest.TestCase):
    def test_valid_sequences_and_csv_quotes(self):
        self.assertEqual(inspect_rows(['I|1|a|b|c|d|e|f\n', 'U|3|a|b|c|d|e|f\n'], 'Account.txt'), 2)
        row = '"last, first",' + ','.join(['x'] * 21) + '\n'
        self.assertEqual(inspect_rows([row], 'Prospect.csv'), 1)

    def test_rejects_bad_width_flag_sequence_and_empty_file(self):
        for rows in (['I|1|a\n'], ['D|1|a|b|c|d|e|f\n'],
                     ['I|2|a|b|c|d|e|f\n', 'U|2|a|b|c|d|e|f\n'], []):
            with self.subTest(rows=rows), self.assertRaises(Fail):
                inspect_rows(rows, 'Account.txt')


if __name__ == '__main__':
    unittest.main()
