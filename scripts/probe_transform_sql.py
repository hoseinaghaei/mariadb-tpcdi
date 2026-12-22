"""Optional local MariaDB probe. Uses only a fresh private datadir and Unix socket."""
import argparse
import getpass
import json
import subprocess
import tempfile
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

from scripts.check_transformations import market_inputs
from tpcdi.phase11_verify_market import RATIO_SQL, evaluate_ratios

SQL = Path(__file__).resolve().parents[1] / "sql/di"


def probe(run, sources):
    run("CREATE DATABASE tpcdi; CREATE DATABASE tpcdi_stage;")
    setup = """USE tpcdi;
    CREATE TEMPORARY TABLE DimDate(SK_DateID INT, DateValue DATE);
    CREATE TEMPORARY TABLE DimSecurity(SK_SecurityID INT, Symbol VARCHAR(15),
      SK_CompanyID INT, IsCurrent INT, Dividend DECIMAL(10,2), EffectiveDate DATE, EndDate DATE);
    """
    watches = setup + """
    CREATE TEMPORARY TABLE DimCustomer(CustomerID INT, SK_CustomerID INT, EffectiveDate DATE, EndDate DATE);
    CREATE TEMPORARY TABLE FactWatches(SK_CustomerID INT, SK_SecurityID INT,
      SK_DateID_DatePlaced INT, SK_DateID_DateRemoved INT, BatchID INT);
    CREATE TEMPORARY TABLE tpcdi_stage.stg_watch_history(W_SEQ INT, W_C_ID INT,
      W_S_SYMB VARCHAR(15), W_DTS DATETIME, W_ACTION CHAR(4));
    INSERT INTO DimCustomer VALUES(1,1,'2010-01-01','2020-01-01');
    INSERT INTO DimSecurity VALUES(1,'A',1,1,0,'2010-01-01','2020-01-01');
    INSERT INTO DimDate VALUES(1,'2017-01-01'),(2,'2017-01-02'),(3,'2017-01-03'),(4,'2017-01-04');
    INSERT INTO tpcdi_stage.stg_watch_history VALUES
      (1,1,'A','2017-01-01','ACTV'),(2,1,'A','2017-01-02','CNCL'),
      (3,1,'A','2017-01-03','ACTV'),(4,1,'A','2017-01-04','CNCL');
    """ + (SQL / "15_factwatches.sql").read_text() + """
    SELECT SK_DateID_DatePlaced,SK_DateID_DateRemoved FROM FactWatches ORDER BY 1,2;"""
    results = {"version": run("SELECT VERSION()").strip(),
               "watch_pairs": run(watches).splitlines()[1:]}
    # Reopen at the cancellation timestamp after a dimension version change.
    # Deliberately put the earliest event last in source order.
    reopened = watches.replace(
        "INSERT INTO tpcdi_stage.stg_watch_history VALUES",
        """UPDATE DimCustomer SET EndDate='2017-01-03';
        INSERT INTO DimCustomer VALUES(1,2,'2017-01-03','2020-01-01');
        INSERT INTO tpcdi_stage.stg_watch_history VALUES""")
    start = reopened.index("(1,1,'A'")
    end = reopened.index(";", start)
    reopened = reopened[:start] + """(1,1,'A','2017-01-03','CNCL'),
        (2,1,'A','2017-01-03','ACTV'),(3,1,'A','2017-01-01','ACTV')""" + reopened[end:]
    reopened = reopened.replace("SELECT SK_DateID_DatePlaced,", "SELECT SK_CustomerID,SK_DateID_DatePlaced,")
    results["reopened"] = run(reopened).splitlines()[1:]
    if results["reopened"] != ["1\t1\t3", "2\t3\tNULL"]:
        raise ValueError("Reopened watch lost its activation keys or open state")
    schema = (SQL / "01_schema.sql").read_text()
    table = schema.split("CREATE TABLE FactMarketHistory ", 1)[1].split(";", 1)[0]
    setup += "CREATE TEMPORARY TABLE FactMarketHistory " + table + """;
    CREATE TEMPORARY TABLE DimCompany(SK_CompanyID INT PRIMARY KEY, CompanyID INT, KEY(CompanyID));
    CREATE TEMPORARY TABLE Financial(SK_CompanyID INT, FI_YEAR INT, FI_QTR INT,
      FI_BASIC_EPS DECIMAL(10,2), KEY(SK_CompanyID));
    CREATE TEMPORARY TABLE DImessages(ts DATETIME, b INT, src TEXT, msg TEXT, typ TEXT, extra TEXT);
    CREATE TEMPORARY TABLE tpcdi_stage.p11_b2_dailymarket(DM_S_SYMB VARCHAR(15),
      DM_DATE DATE, DM_CLOSE DECIMAL(8,2), DM_HIGH DECIMAL(8,2), DM_LOW DECIMAL(8,2), DM_VOL INT);
    """
    transform = (SQL / "phase11_market.sql").read_text().replace("__BATCH__", "2")
    # Independent reference, one sum per company and date, without market point joins.
    compare = """
    SELECT COUNT(*), SUM(PERatio IS NULL), SUM(NOT (PERatio <=> expected))
    FROM (SELECT f.PERatio, CAST(f.ClosePrice / NULLIF((
        SELECT SUM(fi.FI_BASIC_EPS) FROM Financial fi WHERE fi.SK_CompanyID=f.SK_CompanyID
        AND fi.FI_YEAR*4+fi.FI_QTR BETWEEN YEAR(d.DateValue)*4+QUARTER(d.DateValue)-4
        AND YEAR(d.DateValue)*4+QUARTER(d.DateValue)-1),0) AS DECIMAL(10,2)) expected
        FROM FactMarketHistory f JOIN DimDate d USING(SK_DateID)) t;
    """

    def execute(points, issuers, earnings, synthetic=False):
        dates = sorted({day for _, day in points})
        symbols = sorted({sym for sym, _ in points})
        ids = {s: i for i, s in enumerate(symbols, 1)}
        def insert(name, rows):
            return "INSERT INTO " + name + " VALUES " + ",".join(rows) + ";\n"
        sql = setup + insert("DimDate", (f"({i},'{day}')" for i, day in enumerate(dates, 1)))
        sql += insert("DimCompany", (f"({c},{c})" for c in sorted(set(issuers.values()))))
        sql += insert("DimSecurity", (f"({i},'S{i}',{issuers[s]},1,0,NULL,NULL)" for s, i in ids.items()))
        sql += insert("Financial", (f"({c},{(q-1)//4},{(q-1)%4+1},{eps})"
                                    for (c, q), eps in earnings.items()))
        sql += insert("tpcdi_stage.p11_b2_dailymarket",
                      (f"('S{ids[s]}','{day}',{price},{price},{price},1)"
                       for (s, day), price in points.items()))
        extra = "SELECT PERatio FROM FactMarketHistory ORDER BY SK_SecurityID;" if synthetic else ""
        output = run(sql + transform + compare + extra + RATIO_SQL).splitlines()
        total, nulls, mismatches = map(int, output[0].split())
        if total != len(points):
            raise ValueError("Incomplete market output")
        verified, wrong = evaluate_ratios(output[-total:])
        if verified != total or wrong:
            raise ValueError(f'P/E verifier checked {verified}/{total}, {wrong} mismatches')
        return dict(points=total, null_points=nulls, different_at_two_decimals=mismatches,
                    **({"stored_ratios": output[1:-total]} if synthetic else {}))

    day = date(2017, 7, 7)
    results["fixture"] = execute({(s, day): Decimal(100) for s in "ABC"},
                                 {"A": 1, "B": 1, "C": 2},
                                 {(c, 2016*4+q): Decimal(q-2)
                                  for c in (1, 2) for q in range(3, 7)}, True)
    if results["watch_pairs"] != ["1\t2", "3\t4"]:
        raise ValueError("Historical episodes were paired incorrectly")
    if results["fixture"]["stored_ratios"] != ["10.00"] * 3:
        raise ValueError("Shared issuer P/E regression")
    # Two dates in one quarter, equal EPS in separate periods, an issuer
    # spanning versions, and both zero and absent earnings. Exclude Q3 2017.
    boundary = setup + """
    INSERT INTO DimDate VALUES(1,'2017-07-07'),(2,'2017-07-08');
    INSERT INTO DimCompany VALUES(1,10),(2,10),(3,20),(4,30);
    INSERT INTO DimSecurity VALUES (1,'A',2,1,0,NULL,NULL),(2,'B',3,1,0,NULL,NULL),
                                   (3,'C',4,1,0,NULL,NULL);
    INSERT INTO Financial VALUES (1,2016,2,100),(1,2016,3,2),(1,2016,4,2),
      (2,2017,1,2),(2,2017,2,2),(2,2017,3,100),(3,2017,2,0);
    INSERT INTO tpcdi_stage.p11_b2_dailymarket VALUES
      ('A','2017-07-07',1,1,1,1),('A','2017-07-08',80,80,80,1),
      ('B','2017-07-08',80,80,80,1),('C','2017-07-08',80,80,80,1);
    """ + transform + """
    SELECT PERatio FROM FactMarketHistory ORDER BY SK_SecurityID, SK_DateID;
    SELECT COUNT(*) FROM DImessages;""" + RATIO_SQL
    rows = run(boundary).splitlines()
    results["boundary_ratios"] = rows[:4]
    if (rows[:5] != ["0.13", "10.00", "NULL", "NULL", "2"]
            or evaluate_ratios(rows[5:]) != (4, 0)):
        raise ValueError("Quarter boundary, rounding, alert or issuer history regression")
    for root in sources:
        batches, issuers, earnings = market_inputs(root)
        results[root.name] = {b: execute(points, issuers, earnings) for b, points in batches.items()}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="*", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="di-probe-") as directory:
        socket = f"--socket={directory}/probe.sock"
        datadir = f"--datadir={directory}/data"
        subprocess.run(["mariadb-install-db", "--no-defaults", datadir,
                        "--auth-root-authentication-method=socket",
                        "--auth-root-socket-user=" + getpass.getuser()],
                       check=True, stdout=subprocess.DEVNULL)
        with subprocess.Popen(["mariadbd", "--no-defaults", datadir, socket, "--skip-networking",
                               f"--pid-file={directory}/pid", "--innodb-buffer-pool-size=64M"]) as db:
            try:
                for _ in range(200):
                    if db.poll() is not None:
                        raise RuntimeError("Probe database failed to start")
                    if Path(directory, "probe.sock").exists():
                        break
                    time.sleep(.05)
                def run(sql):
                    return subprocess.run(["mariadb", "--no-defaults", "--protocol=socket", socket,
                                           "-BN"], input=sql, text=True, stdout=subprocess.PIPE,
                                          check=True, timeout=120).stdout
                print(json.dumps(probe(run, args.sources), indent=2))
            finally:
                db.terminate()


if __name__ == "__main__":
    main()
