"""Profile SQL against a completed trial. All writes target session temporary tables."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tpcdi.common import mariadb
from tpcdi.phase11_incremental import grouped_market_sql

SQL = ROOT / 'sql/di'


def statements(name):
    text = (SQL / name).read_text()
    text = re.sub(r'(?m)^\s*--.*$', '', text)
    return [s.strip() for s in text.split(';') if s.strip()]


def timed(label, statement):
    return f"""
    SET @started = SYSDATE(6);
    {statement};
    SELECT '{label}', ROW_COUNT(), TIMESTAMPDIFF(MICROSECOND,@started,SYSDATE(6))/1000000;
    """


def trade():
    sql = """CREATE TEMPORARY TABLE profile_trades LIKE DimTrade;
    CREATE TEMPORARY TABLE profile_alerts LIKE DImessages;"""
    steps = statements('12_dimtrade.sql')
    selected = [s for s in steps if s.startswith(('CREATE TEMPORARY', 'ALTER TABLE tmp_trade', 'INSERT INTO'))]
    labels = ['creation', 'creation_index', 'closing', 'closing_index', 'join_insert', 'commission', 'fee']
    for label, step in zip(labels, selected, strict=True):
        step = step.replace('tpcdi.DimTrade', 'profile_trades').replace('tpcdi.DImessages', 'profile_alerts')
        if label == 'join_insert':
            sql += 'EXPLAIN ' + step[step.index('SELECT'):] + ';'
        sql += timed(label, step)
    return sql + """
    SELECT 'source_and_output', (SELECT COUNT(*) FROM tpcdi_stage.stg_trade),
           COUNT(*), COUNT(DISTINCT TradeID) FROM profile_trades;
    SELECT 'missing_trade_ids', COUNT(*) FROM profile_trades p
    LEFT JOIN DimTrade d USING(TradeID) WHERE d.TradeID IS NULL;
    """


def differences(label, left, right):
    # EXCEPT ALL preserves duplicates and compares NULLs as equal.
    return f"""
    SELECT '{label}',
      (SELECT COUNT(*) FROM ({left}) a),
      (SELECT COUNT(*) FROM ({right}) b),
      (SELECT COUNT(*) FROM ({left} EXCEPT ALL {right}) extra_rows),
      (SELECT COUNT(*) FROM ({right} EXCEPT ALL {left}) missing_rows);
    """


def market(batch, baseline=False):
    steps = [s.replace('__BATCH__', str(batch)) for s in statements('phase11_market.sql')]
    symbols, load_symbols, points, history, new, earnings, guard, check, facts, alerts = steps
    # The completed warehouse already includes these updates.
    history = history.replace('WHERE d.DateValue', f'WHERE f.BatchID < {batch} AND d.DateValue')
    facts = facts.replace('INSERT INTO FactMarketHistory', 'INSERT INTO profile_facts')
    alerts = alerts.replace('INSERT INTO DImessages', 'INSERT INTO profile_alerts')
    sql = f"""
    CREATE TEMPORARY TABLE profile_facts LIKE FactMarketHistory;
    CREATE TEMPORARY TABLE profile_alerts LIKE DImessages;
    {symbols};
    {points};
    {guard};
    INSERT INTO p11_market_guard SELECT COUNT(DISTINCT CAST(DM_DATE AS DATE))=1
      FROM tpcdi_stage.p11_b{batch}_dailymarket;

    """
    for label, statement in [('symbols', load_symbols), ('history', history), ('new', new),
                             ('earnings', earnings), ('guard', check)]:
        if label == 'history':
            sql += 'EXPLAIN ' + history[history.index('SELECT'):] + ';'
        sql += timed(label, statement)
    sql += "SHOW SESSION STATUS LIKE 'Created_tmp_disk_tables';"
    variant = 'window' if baseline else 'grouped'
    insert = facts if baseline else grouped_market_sql(facts)
    sql += 'EXPLAIN ' + insert[insert.index('SELECT'):] + ';'
    sql += timed(variant, insert)
    sql += "SHOW SESSION STATUS LIKE 'Created_tmp_disk_tables';"
    sql += timed('alerts', alerts)
    sql += differences('facts', 'SELECT * FROM profile_facts',
                       f'SELECT * FROM FactMarketHistory WHERE BatchID={batch}')
    columns = 'BatchID,MessageSource,MessageText,MessageType,MessageData'
    sql += differences('messages', f'SELECT {columns} FROM profile_alerts',
                       f"SELECT {columns} FROM DImessages WHERE BatchID={batch} "
                       "AND MessageSource='FactMarketHistory' AND MessageType='Alert'")
    return sql


def validate(output, target):
    rows = {r[0]: r[1:] for r in (line.split('\t') for line in output.splitlines())}
    if target == 'trade':
        counts = rows['source_and_output']
        if len(set(counts)) != 1 or int(counts[0]) == 0 or rows['missing_trade_ids'] != ['0']:
            raise ValueError('Historical trade ID or count mismatch')
    else:
        for key in ('facts', 'messages'):
            generated, published, extra, missing = map(int, rows[key])
            if generated != published or extra or missing or (key == 'facts' and generated == 0):
                raise ValueError(f'{key}: output differs from published batch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('target', choices=['trade', 'market'])
    parser.add_argument('--batch', type=int, choices=[2, 3], default=2)
    parser.add_argument('--baseline', action='store_true')
    args = parser.parse_args()
    meta = json.loads((args.run / 'metadata.json').read_text())
    if meta['execution'] != 'completed':
        parser.error('Use a completed trial')
    # A default container name can be reused. Match the trial checkpoints first.
    expected = (args.run / 'pcr.tsv').read_text().splitlines()
    actual = mariadb(meta['container'], tabs=True, sql="""
        SELECT BatchID, MessageDateAndTime FROM DImessages
        WHERE MessageType='PCR' ORDER BY BatchID
    """).splitlines()
    if len(expected) != 4 or expected != actual:
        parser.error('Warehouse checkpoints differ from the saved run')
    sql = trade() if args.target == 'trade' else market(args.batch, args.baseline)
    print(args.run.name, args.target, flush=True)
    print('step\trows\tseconds  (comparison rows: generated, published, extra, missing)')

    output = mariadb(meta['container'], sql=sql, tabs=True, pipes_as_concat=True)
    print(output)
    validate(output, args.target)


if __name__ == '__main__':
    main()
