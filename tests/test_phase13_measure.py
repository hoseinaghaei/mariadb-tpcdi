import unittest
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from tpcdi.phase13_measure import calculate_performance, measure_run, parse_digen_report


START = datetime(2026, 12, 6)
COUNTS = {1: 1_000_000, 2: 18_000, 3: 36_000}
REPORT = """Start Time: 2026-12-06T00:00:00+0000
End Time: 2026-12-06T00:01:00+0000
DIGen Version: 1.1.0
Scale Factor: 5
  TotalRecords for Batch3: 36000
  TotalRecords for Batch1: 1000000
  TotalRecords for Batch2: 18000
  TotalRecords all Batches: 1054000
"""
EXPECTED_AUDIT = (("Example total", None), ("Example batch check", 3))
AUDIT_ROWS = (("Example batch check", 3, "OK"), ("Example total", None, "OK"))


def pcrs_from_offsets(*offsets, start=START):
    return [(batch, start + timedelta(seconds=seconds))
            for batch, seconds in enumerate(offsets)]


class PerformanceTests(unittest.TestCase):
    def test_reference_score_316(self):
        result = calculate_performance(COUNTS, reversed(pcrs_from_offsets(0, 100, 110, 130)))
        self.assertEqual([batch.batch_id for batch in result.batches], [1, 2, 3])
        self.assertEqual([batch.source_rows for batch in result.batches], list(COUNTS.values()))
        self.assertEqual([batch.raw_elapsed_seconds for batch in result.batches], [100, 10, 20])
        self.assertEqual([batch.elapsed_seconds for batch in result.batches], [100, 10, 20])
        self.assertEqual([batch.throughput for batch in result.batches], [10_000, 10, 20])
        self.assertEqual(result.tpc_di_rps, 316)

    def test_second_update_is_the_slower_one(self):
        counts = {1: 1_000_000, 2: 36_000, 3: 9_000}
        result = calculate_performance(counts, pcrs_from_offsets(0, 100, 110, 130))
        self.assertEqual([batch.throughput for batch in result.batches], [10_000, 20, 5])
        self.assertEqual(result.tpc_di_rps, 223)

    def test_update_floor_and_limit(self):
        for duration in (1799, 1800, 1801, 3600):
            with self.subTest(duration=duration):
                result = calculate_performance(
                    COUNTS, pcrs_from_offsets(0, 100, 100 + duration, 110 + duration),
                )
                self.assertEqual(result.batches[1].raw_elapsed_seconds, duration)
                self.assertEqual(result.batches[1].throughput,
                                 Fraction(18_000, max(duration, 1800)))
                self.assertEqual(result.batches[2].throughput, 20)
        with self.assertRaisesRegex(ValueError, "Batch 3 exceeds the 3600-second"):
            calculate_performance(COUNTS, pcrs_from_offsets(0, 100, 110, 3710.001))

    def test_rounding_applies_after_timestamp_subtraction(self):
        # Two timestamps inside the same tenth still delimit a positive duration.
        pcrs = pcrs_from_offsets(0, 0.02, 1800.021, 1810.021,
                                start=START.replace(microsecond=10_000))
        result = calculate_performance(COUNTS, pcrs)
        historical, update1, _ = result.batches
        self.assertEqual(historical.raw_elapsed_seconds, Fraction(2, 100))
        self.assertEqual(historical.elapsed_seconds, Fraction(1, 10))
        self.assertEqual(historical.throughput, 10_000_000)
        self.assertEqual(update1.raw_elapsed_seconds, Fraction(1_800_001, 1000))
        self.assertEqual(update1.elapsed_seconds, Fraction(18_001, 10))
        self.assertEqual(update1.throughput, Fraction(180_000, 18_001))

    def test_invalid_pcrs_are_rejected(self):
        valid = pcrs_from_offsets(0, 100, 110, 130)
        cases = (
            (valid[:2] + valid[3:], "Missing PCR for Batch 2"),
            (valid + [valid[1]], "Duplicate PCR for Batch 1"),
            (valid + [(4, START)], "Unexpected PCR for Batch 4"),
            (pcrs_from_offsets(0, 100, 100, 130), "Batch 2 must be later"),
            (pcrs_from_offsets(0, 100, 110, 109), "Batch 3 must be later"),
            ([(0, START.replace(tzinfo=timezone.utc)), *valid[1:]], "common time basis"),
        )
        for pcrs, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                calculate_performance(COUNTS, pcrs)

    def test_missing_source_count_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "positive source count for Batch 2"):
            calculate_performance({1: 1, 3: 3}, pcrs_from_offsets(0, 100, 110, 130))

    def test_non_integer_source_count_batch_ids_are_rejected(self):
        pcrs = pcrs_from_offsets(0, 100, 110, 130)
        for batch_id in (False, True, 1.0):
            counts = {batch_id: 1_000_000, 2: 18_000, 3: 36_000}
            with self.subTest(batch_id=batch_id):
                with self.assertRaisesRegex(ValueError, "Source count batch ID must be an integer"):
                    calculate_performance(counts, pcrs)

    def test_non_integer_pcr_batch_ids_are_rejected(self):
        valid = pcrs_from_offsets(0, 100, 110, 130)
        for batch_id in (False, True, 1.0):
            pcrs = [(batch_id if batch == int(batch_id) else batch, time)
                    for batch, time in valid]
            with self.subTest(batch_id=batch_id):
                with self.assertRaisesRegex(ValueError, "PCR batch ID must be an integer"):
                    calculate_performance(COUNTS, pcrs)

    def test_exact_truncation_just_below_a_perfect_square(self):
        pcrs = pcrs_from_offsets(0, 1, 2, 3)
        # The geometric mean is just below 100,000,000.
        result = calculate_performance({1: 10**16 - 1, 2: 1800, 3: 1800}, pcrs)
        self.assertEqual(result.tpc_di_rps, 99_999_999)
        result = calculate_performance({1: 10**16, 2: 1800, 3: 1800}, pcrs)
        self.assertEqual(result.tpc_di_rps, 100_000_000)


class SavedEvidenceTests(unittest.TestCase):
    def test_parse_digen_counts_by_batch_label(self):
        self.assertEqual(parse_digen_report(REPORT.replace("\n", "\r\n")), COUNTS)
        displayed = REPORT.replace("  TotalRecords ", "... TotalRecords ")
        self.assertEqual(parse_digen_report(displayed), COUNTS)

    def test_reject_incomplete_or_invalid_digen_report(self):
        cases = (
            (REPORT.replace("End Time:", "Other Time:"), "missing its End Time"),
            (REPORT.replace("TotalRecords for Batch2: 18000", ""), "positive source count for Batch 2"),
            (REPORT + "TotalRecords for Batch1: 1\n", "Duplicate DIGen count for Batch 1"),
            (REPORT.replace("Batch3: 36000", "Batch3: 0"), "positive source count for Batch 3"),
            (REPORT.replace("Batch3: 36000", "Batch3: 36,000"), "Malformed DIGen source count"),
            (REPORT.replace("all Batches: 1054000", "all Batches: unknown"),
             "Malformed DIGen aggregate count"),
            (REPORT + "TotalRecords all Batches: 1054000\n", "Duplicate DIGen aggregate count"),
        )
        for report, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                parse_digen_report(report)

    def test_measure_complete_synthetic_run(self):
        without_total = REPORT.replace("  TotalRecords all Batches: 1054000\n", "")
        for report in (REPORT, without_total):
            with self.subTest(has_total=report == REPORT):
                result = measure_run(
                    report, pcrs_from_offsets(0, 100, 110, 130),
                    audit_exit_code=0, audit_rows=AUDIT_ROWS,
                    expected_audit_checks=EXPECTED_AUDIT,
                )
                self.assertEqual(result.tpc_di_rps, 316)

    def test_measure_rejects_inconsistent_digen_aggregate(self):
        report = REPORT.replace("Batch1: 1000000", "Batch1: 10000000")
        with self.assertRaisesRegex(ValueError, "declared 1,054,000, sum of Batches 1–3 is 10,054,000"):
            measure_run(
                report, pcrs_from_offsets(0, 100, 110, 130),
                audit_exit_code=0, audit_rows=AUDIT_ROWS,
                expected_audit_checks=EXPECTED_AUDIT,
            )

    def test_reject_failed_or_incomplete_audit(self):
        cases = (
            (1, AUDIT_ROWS, EXPECTED_AUDIT, "did not execute successfully"),
            (None, AUDIT_ROWS, EXPECTED_AUDIT, "did not execute successfully"),
            (0, (), EXPECTED_AUDIT, "returned no results"),
            (0, AUDIT_ROWS, (), "coverage is required"),
            (0, AUDIT_ROWS[:1], EXPECTED_AUDIT, "coverage mismatch"),
            (0, AUDIT_ROWS[:1] * 2, EXPECTED_AUDIT, "coverage mismatch"),
            (0, (("Example batch check", 3, "Mismatch"), *AUDIT_ROWS[1:]),
             EXPECTED_AUDIT, "audit failed for 'Example batch check'"),
        )
        for code, rows, expected, message in cases:
            with self.subTest(code=code, rows=rows), self.assertRaisesRegex(ValueError, message):
                measure_run(
                    REPORT, pcrs_from_offsets(0, 100, 110, 130),
                    audit_exit_code=code, audit_rows=rows, expected_audit_checks=expected,
                )
