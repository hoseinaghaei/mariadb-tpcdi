"""Streaming, read-only validation of TPC-DI incremental source batches.

This is preparation for Phase 11; it does not apply updates or create PCRs.
Run with ``python -m tpcdi.phase11_preflight --scale 3 --batch 2``.
"""
import argparse
import csv
from datetime import date
import subprocess
import tempfile

from .common import ALPINE, Fail, staging_volume

LAYOUTS = {
    'Account.txt': (8, '|', {'I', 'U'}),
    'Customer.txt': (33, '|', {'I', 'U'}),
    'Trade.txt': (16, '|', {'I', 'U'}),
    'CashTransaction.txt': (6, '|', {'I'}),
    'HoldingHistory.txt': (6, '|', {'I'}),
    'WatchHistory.txt': (6, '|', {'I'}),
    'DailyMarket.txt': (8, '|', {'I'}),
    'Prospect.csv': (22, ',', None),
}


def inspect_rows(lines, filename):
    """Validate fields and CDC ordering using constant memory."""
    width, delimiter, flags = LAYOUTS[filename]
    count = 0
    previous = None
    for count, fields in enumerate(csv.reader(lines, delimiter=delimiter, strict=True), 1):
        if len(fields) != width:
            raise Fail(f'{filename}:{count}: expected {width} fields, got {len(fields)}')
        if flags is not None:
            if fields[0] not in flags or not fields[1].isdigit():
                raise Fail(f'{filename}:{count}: invalid CDC flag or sequence')
            sequence = int(fields[1])
            if previous is not None and sequence <= previous:
                raise Fail(f'{filename}:{count}: CDC sequence is not strictly increasing')
            previous = sequence
    if not count:
        raise Fail(f'{filename} is empty')
    return count


def inspect_file(scale, batch, filename):
    command = ['docker', 'run', '--rm', '-v', f'{staging_volume(scale)}:/s:ro',
               ALPINE, 'cat', f'/s/sf{scale}/Batch{batch}/{filename}']
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8') as errors:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors,
                                text=True, encoding='utf-8')
        try:
            count = inspect_rows(proc.stdout, filename)
            proc.stdout.close()
            if proc.wait():
                errors.seek(0)
                raise Fail(f'{filename}: {errors.read(500)}')
            return count
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
            proc.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scale', type=int, required=True)
    parser.add_argument('--batch', type=int, choices=(2, 3), required=True)
    args = parser.parse_args()
    command = ['docker', 'run', '--rm', '-v', f'{staging_volume(args.scale)}:/s:ro',
               ALPINE, 'cat', f'/s/sf{args.scale}/Batch{args.batch}/BatchDate.txt']
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise Fail(f'BatchDate.txt: {result.stderr.strip()}')
    try:
        batch_date = date.fromisoformat(result.stdout.strip())
    except ValueError as exc:
        raise Fail('BatchDate.txt must contain one ISO date') from exc
    print(f'SF={args.scale}, Batch{args.batch}, date={batch_date}')
    for filename in LAYOUTS:
        print(f'  {filename}: {inspect_file(args.scale, args.batch, filename):,} records')


if __name__ == '__main__':
    try:
        main()
    except (Fail, csv.Error) as exc:
        raise SystemExit(str(exc))
