"""Independent bounded-memory check of incremental market lookback windows and P/E ratios."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from .common import Fail
from .phase09_market_history import RollingPrices, _query_command, _stream

PLAN = "SET SESSION join_cache_level=2;\n"


def evaluate_rows(lines):
    oracle = RollingPrices()
    checked = errors = 0
    previous = None
    for line in lines:
        fields = line.rstrip('\r\n').split('\t')
        if len(fields) != 10:
            raise Fail(f'Unexpected market verification row: {fields!r}')
        symbol, day, high, low, batch, actual_high, high_day, actual_low, low_day, source_ok = fields
        key = (symbol, day)
        if previous is not None and key <= previous:
            raise Fail(f'Market rows are duplicated or out of order: {key!r}')
        previous = key
        expected_high, expected_low = oracle.add(symbol, date.fromisoformat(day),
                                                   Decimal(high), Decimal(low))
        if batch in ('2', '3'):
            checked += 1
            if (Decimal(actual_high) != expected_high[1] or high_day != expected_high[0].isoformat()
                    or Decimal(actual_low) != expected_low[1] or low_day != expected_low[0].isoformat()
                    or source_ok != '1'):
                errors += 1
    return checked, errors


# Compute each denominator independently of other prices and the fact's
# company key. The security identifies the issuer across company versions.
RATIO_SQL = """
    SELECT f.ClosePrice, f.PERatio,
           (SELECT SUM(fi.FI_BASIC_EPS)
              FROM DimCompany prior_version
              JOIN Financial fi ON fi.SK_CompanyID=prior_version.SK_CompanyID
             WHERE prior_version.CompanyID=issuer.CompanyID
               AND (fi.FI_YEAR,fi.FI_QTR) >= (YEAR(d.DateValue)-1,QUARTER(d.DateValue))
               AND (fi.FI_YEAR,fi.FI_QTR) < (YEAR(d.DateValue),QUARTER(d.DateValue)))
    FROM FactMarketHistory f
    JOIN DimSecurity s ON s.SK_SecurityID=f.SK_SecurityID
    JOIN DimCompany issuer ON issuer.SK_CompanyID=s.SK_CompanyID
    JOIN DimDate d ON d.SK_DateID=f.SK_DateID
    WHERE f.BatchID IN (2,3)
"""


def evaluate_ratios(lines):
    checked = errors = 0
    for line in lines:
        price, stored, total = line.rstrip('\r\n').split('\t')
        eps = None if total == 'NULL' else Decimal(total)
        expected = ((Decimal(price) / eps).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    if eps else None)
        actual = None if stored == 'NULL' else Decimal(stored)
        errors += actual != expected
        checked += 1
    return checked, errors


def verify(ctr):
    # Each staged source row must match the fact's raw fields and natural
    # security/date. The window oracle itself is independent Python code.
    sql = """
      SELECT s.Symbol,d.DateValue,f.DayHigh,f.DayLow,f.BatchID,
             f.FiftyTwoWeekHigh,hd.DateValue,f.FiftyTwoWeekLow,ld.DateValue,
             CASE WHEN f.BatchID=1 THEN 1 ELSE EXISTS (
               SELECT 1 FROM (
                 SELECT 2 AS b,DM_S_SYMB,DM_DATE,DM_CLOSE,DM_HIGH,DM_LOW,DM_VOL
                   FROM tpcdi_stage.p11_b2_dailymarket
                 UNION ALL
                 SELECT 3 AS b,DM_S_SYMB,DM_DATE,DM_CLOSE,DM_HIGH,DM_LOW,DM_VOL
                   FROM tpcdi_stage.p11_b3_dailymarket
               ) src WHERE src.b=f.BatchID AND src.DM_S_SYMB=s.Symbol
                 AND CAST(src.DM_DATE AS DATE)=d.DateValue
                 AND CAST(src.DM_CLOSE AS DECIMAL(8,2))=f.ClosePrice
                 AND CAST(src.DM_HIGH AS DECIMAL(8,2))=f.DayHigh
                 AND CAST(src.DM_LOW AS DECIMAL(8,2))=f.DayLow
                 AND CAST(src.DM_VOL AS UNSIGNED)=f.Volume
             ) END
      FROM FactMarketHistory f JOIN DimSecurity s USING(SK_SecurityID)
      JOIN DimDate d ON d.SK_DateID=f.SK_DateID
      JOIN DimDate hd ON hd.SK_DateID=f.SK_FiftyTwoWeekHighDate
      JOIN DimDate ld ON ld.SK_DateID=f.SK_FiftyTwoWeekLowDate
      ORDER BY s.Symbol,d.DateValue
    """
    # The server allows hashed join buffers (join_cache_level=4), which speed
    # up the ETL's unindexed lookups but pick a slower plan for these joins:
    # measured at SF=10, 546 s at level 4 and 183 s at level 2.
    with _stream(_query_command(ctr, PLAN + sql)) as rows:
        checked, errors = evaluate_rows(rows)
    with _stream(_query_command(ctr, PLAN + RATIO_SQL)) as rows:
        ratios, wrong = evaluate_ratios(rows)
    if ratios != checked or wrong:
        raise Fail(f'P/E verification checked {ratios} of {checked} rows, {wrong} mismatches')
    return checked, errors
