"""Bulk-stage incremental source files without modifying warehouse tables.

Each batch has its own persistent staging tables. Source records are loaded
directly by MariaDB from the read-only Docker volume; Python holds no rows.
"""
import time

from .common import Fail, mariadb, run_sql_text, staging_dir
from .phase11_preflight import LAYOUTS, inspect_file

FIELDS = {
    'Account.txt': 'CA_ID CA_B_ID CA_C_ID CA_NAME CA_TAX_ST CA_ST_ID',
    'Customer.txt': ('C_ID C_TAX_ID C_ST_ID C_L_NAME C_F_NAME C_M_NAME C_GNDR '
                     'C_TIER C_DOB C_ADLINE1 C_ADLINE2 C_ZIPCODE C_CITY C_STATE_PROV C_CTRY '
                     'C_CTRY_1 C_AREA_1 C_LOCAL_1 C_EXT_1 C_CTRY_2 C_AREA_2 C_LOCAL_2 C_EXT_2 '
                     'C_CTRY_3 C_AREA_3 C_LOCAL_3 C_EXT_3 C_EMAIL_1 C_EMAIL_2 C_LCL_TX_ID C_NAT_TX_ID'),
    'Trade.txt': ('T_ID T_DTS T_ST_ID T_TT_ID T_IS_CASH T_S_SYMB T_QTY T_BID_PRICE '
                  'T_CA_ID T_EXEC_NAME T_TRADE_PRICE T_CHRG T_COMM T_TAX'),
    'CashTransaction.txt': 'CT_CA_ID CT_DTS CT_AMT CT_NAME',
    'HoldingHistory.txt': 'HH_H_T_ID HH_T_ID HH_BEFORE_QTY HH_AFTER_QTY',
    'WatchHistory.txt': 'W_C_ID W_S_SYMB W_DTS W_ACTION',
    'DailyMarket.txt': 'DM_DATE DM_S_SYMB DM_CLOSE DM_HIGH DM_LOW DM_VOL',
    'Prospect.csv': ('AgencyID LastName FirstName MiddleInitial Gender AddressLine1 AddressLine2 '
                     'PostalCode City State Country Phone Income NumberCars NumberChildren '
                     'MaritalStatus Age CreditRating OwnOrRentFlag Employer NumberCreditCards NetWorth'),
}


def stage_table(batch, filename):
    if batch not in (2, 3) or filename not in FIELDS:
        raise ValueError('invalid batch or input file')
    return f"p11_b{batch}_{filename.split('.')[0].lower()}"


def stage_batch(ctr, scale, batch, profile=False):
    """Validate source structure before replacing only Phase 11 staging tables."""
    if batch not in (2, 3):
        raise ValueError('batch must be 2 or 3')
    # Validate all inputs before changing staging state. The warehouse remains
    # untouched if validation or loading fails.
    counts = {}
    for filename in FIELDS:
        started = time.perf_counter()
        counts[filename] = inspect_file(scale, batch, filename)
        if profile:
            print(f'PHASE11_PROFILE batch={batch} stage=source_preflight file={filename} '
                  f'seconds={time.perf_counter() - started:.6f}', flush=True)
    for filename, names in FIELDS.items():
        columns = names.split()
        cdc = LAYOUTS[filename][2] is not None
        if cdc:
            columns = ['CDC_FLAG', 'CDC_DSN'] + columns
        if len(columns) != LAYOUTS[filename][0]:
            raise Fail(f'{filename}: staging field list does not match input layout')
        table = stage_table(batch, filename)
        # Text columns avoid lossy implicit conversion during staging. The
        # actual type and null rules are enforced in the transformations.
        definitions = ', '.join(f'`{name}` VARCHAR(255) NOT NULL' for name in columns)
        key = ', PRIMARY KEY (`CDC_DSN`)' if cdc else ', PRIMARY KEY (`AgencyID`)'
        delimiter = '|' if cdc else ','
        source = f'{staging_dir(scale)}/Batch{batch}/{filename}'
        started = time.perf_counter()
        run_sql_text(ctr, f"""
            CREATE DATABASE IF NOT EXISTS tpcdi_stage;
            DROP TABLE IF EXISTS tpcdi_stage.`{table}`;
            CREATE TABLE tpcdi_stage.`{table}` ({definitions}{key})
                ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            LOAD DATA INFILE '{source}' INTO TABLE tpcdi_stage.`{table}`
                CHARACTER SET utf8mb4 FIELDS TERMINATED BY '{delimiter}'
                LINES TERMINATED BY '\\r\\n'
                ({', '.join('`' + name + '`' for name in columns)});
        """)
        if profile:
            print(f'PHASE11_PROFILE batch={batch} stage=load_data file={filename} '
                  f'seconds={time.perf_counter() - started:.6f}', flush=True)
        started = time.perf_counter()
        actual = mariadb(ctr, tabs=True, sql=f'SELECT COUNT(*) FROM tpcdi_stage.`{table}`').strip()
        if profile:
            print(f'PHASE11_PROFILE batch={batch} stage=verify_count file={filename} '
                  f'seconds={time.perf_counter() - started:.6f}', flush=True)
        if actual != str(counts[filename]):
            raise Fail(f'{filename}: staged {actual} rows, expected {counts[filename]}')
        print(f'  {filename}: {actual} rows staged and verified')
    return counts
