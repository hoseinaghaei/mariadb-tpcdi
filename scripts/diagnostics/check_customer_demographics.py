#!/usr/bin/env python3
"""Run the aggregate DimCustomer/prospect diagnostic against a Docker DB.

The SQL creates only a session-local temporary table and prints aggregate
counts. It does not change warehouse rows or output customer identifiers.
"""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--container', required=True, help='running MariaDB container name')
    parser.add_argument('--user', default='root')
    parser.add_argument('--password', default='tpcdi', help='local MariaDB password')
    parser.add_argument('--database', default='tpcdi')
    args = parser.parse_args(argv)
    sql = (ROOT / 'sql/diagnostics/dimcustomer_demographics.sql').read_text(encoding='utf-8')
    try:
        proc = subprocess.run(['docker', 'exec', '-i', args.container, 'mariadb',
                               '-u', args.user, '-p' + args.password, args.database, '-N', '-B'],
                              input=sql, text=True, capture_output=True, check=False)
    except OSError as exc:
        print(f'Could not start database client: {exc}', file=sys.stderr)
        return 2
    if proc.returncode:
        print('Database diagnostic failed: ' + proc.stderr.strip(), file=sys.stderr)
        return 2
    print(proc.stdout, end='')
    return 0


if __name__ == '__main__':
    sys.exit(main())
