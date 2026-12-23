"""The clock DIGen's Customer_audit.csv uses for incremental DOB counters."""
from datetime import date, timedelta
import math
import re
import unittest

from tpcdi.common import read_sql
from tpcdi.phase11_incremental import SQL_DIR, customer_audit_day

# Customer update IDs printed by DIGen 1.1.0 ('"Customer" update: 2nd/3rd'),
# recorded from generations at these scale factors on 2026-12-23.
LOGGED_UPDATE_IDS = {3: (429, 430), 4: (435, 436), 6: (435, 436), 7: (432, 433),
                     8: (435, 436), 9: (433, 434), 11: (433, 434), 12: (435, 436),
                     13: (434, 435), 14: (435, 436), 16: (435, 436), 17: (434, 435),
                     18: (435, 436), 19: (434, 435), 20: (435, 436)}


def pdgf_last_historical_update(scale):
    """config/tpc-di-schema.xml lines 98-102 evaluated in doubles, as PDGF does."""
    sf = scale * 1000.0
    final_rows = math.floor(5 * sf)
    min_historical = math.floor((1 - 0.7) * 0.01 * sf)
    rows_per_update = math.ceil((1 - 0.7) * 0.005 * sf + 0.01 * sf)
    return (final_rows - min_historical) // rows_per_update


class CustomerAuditDayTests(unittest.TestCase):
    def test_matches_update_ids_digen_logged(self):
        for scale, ids in LOGGED_UPDATE_IDS.items():
            for batch, update_id in zip((2, 3), ids):
                with self.subTest(scale=scale, batch=batch):
                    self.assertEqual(customer_audit_day(scale, batch),
                                     (date(2017, 7, 7) + timedelta(days=update_id)).isoformat())

    def test_integer_arithmetic_agrees_with_pdgf_doubles(self):
        for scale in range(3, 101):
            with self.subTest(scale=scale):
                expected = date(2017, 7, 7) + timedelta(days=pdgf_last_historical_update(scale) + 1)
                self.assertEqual(customer_audit_day(scale, 2), expected.isoformat())

    def test_batch3_is_the_next_day(self):
        for scale in (3, 5, 10, 15):
            with self.subTest(scale=scale):
                self.assertEqual(date.fromisoformat(customer_audit_day(scale, 3)),
                                 date.fromisoformat(customer_audit_day(scale, 2)) + timedelta(days=1))

    def test_alert_uses_the_audit_clock_not_the_batch_date(self):
        sql = read_sql(str(SQL_DIR / 'phase11_customer.sql'), batch='2',
                       batchdate='2017-07-08', dobdate='2018-09-15')
        self.assertEqual(re.findall(r'__[A-Z]+__', sql), [])
        alert = sql[sql.index("'DOB out of range'"):]
        alert = alert[:alert.index(';')]
        self.assertIn("DATE_SUB('2018-09-15',INTERVAL 36525 DAY)", alert)
        self.assertIn(">'2018-09-15'", alert)
        self.assertNotIn('2017-07-08', alert)


if __name__ == '__main__':
    unittest.main()
