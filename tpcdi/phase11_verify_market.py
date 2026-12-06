"""Independent bounded-memory check of incremental market lookback windows."""
from datetime import date
from decimal import Decimal

from .common import Fail
from .phase09_market_history import RollingPrices, _query_command, _stream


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
    with _stream(_query_command(ctr, sql)) as rows:
        return evaluate_rows(rows)
