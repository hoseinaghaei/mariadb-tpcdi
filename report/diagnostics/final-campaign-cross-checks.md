# Final campaign cross-checks

The four run IDs are listed in the report's evidence index. The following
summarizes aggregate diagnostic observations. No source records or customer
identifiers are included.

| Scale | Independent market records checked | Discrepancies |
|---|---:|---:|
| 3 | 3,576 | 0 |
| 5 | 6,760 | 0 |
| 10 | 14,720 | 0 |
| 15 | 22,680 | 0 |
| Total | 47,736 | 0 |

Counts come from the independent verifier's archived execution log messages.
The verification exit status is also recorded in each run's metadata.

## Customer checks

Subsequent checks of the original Batch 2 inputs, staging, alerts and
counters found 50 SF10 rows and 75 SF15 rows. The batch date was 8 July
2017. Neither scale contained a birth date before 8 July 1917, and each
had one birth date after the batch date. Each warehouse recorded one alert.
DIGen expected one too-old and one too-young row per scale. The internal
mechanism that produced the counter disagreement remains unconfirmed.

The SF10 final warehouse contained 12,060 current customers with an
assigned agency identifier and 12,057 demographic matches under Appendix A.
The three affected customer versions were all from Batch 1. The original XML
and prospect CSV agreed, including trailing spaces in first names. The
historical XML parser strips these spaces, while prospect loading preserves
them. The field-by-field comparison can still match the fields under the
MariaDB collation. The concatenated comparison sees the embedded spaces.

A subsequent source-level comparison used the actual historical SF10 data
and changed only the first-name whitespace behavior in memory.

| Historical comparison | Current parser | Preserve first-name whitespace |
|---|---:|---:|
| Candidate pairs | 12,010 | 12,010 |
| Concatenated-key matches | 12,007 | 12,010 |
| Mismatches | 3 | 0 |
| Changed current first names | 0 | 3 |

The parser in the checkout still uses strip in its cleaning function. The
comparison left the warehouse and original audit evidence intact. The
historical baseline differs from the final warehouse after both updates.
The original final audit remains 256/258 at SF10 and 257/258 at SF15.

## Audit comparison space

The candidate products are 15,350 current customers × 50,059 prospects
at SF10 and 23,146 × 75,089 at SF15. These population counts come from
the warehouse diagnostics. They represent the size of the candidate space.
The SF10 branch timing estimates are described in [the SF10 audit
investigation](sf10-opt4-audit.md). The SF15 audit durations cover the full
audit and provide no isolated duration for the demographic branch.
