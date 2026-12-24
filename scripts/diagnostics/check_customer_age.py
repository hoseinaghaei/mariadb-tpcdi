#!/usr/bin/env python3
"""Compare TPC-DI customer source DOBs with generated audit counters.

Reads Batch2/3 source data only; prints aggregate counts, never records or
customer identifiers. A mismatch is evidence for investigation, not a
reason to alter the audit or the generated source. Standard library only.
"""
import argparse
from contextlib import contextmanager
import csv
from datetime import date
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def compare_customer_rows(lines, batch_date, audit_old, audit_young):
    """Apply the strict calendar-age boundaries from Clause 4.6.4.5."""
    try:
        cutoff = batch_date.replace(year=batch_date.year - 100)
    except ValueError:
        cutoff = batch_date.replace(year=batch_date.year - 100, day=28)
    old = young = count = 0
    for count, fields in enumerate(csv.reader(lines, delimiter='|', strict=True), 1):
        if len(fields) != 33 or fields[0] not in ('I', 'U'):
            raise ValueError(f'Customer row {count} has an invalid layout or CDC flag')
        try:
            dob = date.fromisoformat(fields[10])
        except ValueError as exc:
            raise ValueError(f'Customer row {count} has an invalid DOB') from exc
        old += dob < cutoff
        young += dob > batch_date
    return {'batch_date': batch_date.isoformat(), 'source_rows': count,
            'calendar_too_old': old, 'calendar_too_young': young,
            'audit_too_old': audit_old, 'audit_too_young': audit_young,
            'counts_agree': old == audit_old and young == audit_young}


def read_audit(lines, batch):
    values = {}
    for row in csv.reader(lines):
        if len(row) >= 5 and row[0].strip() == 'DimCustomer' and row[1].strip() == str(batch):
            key = row[3].strip()
            if key in ('C_DOB_TO', 'C_DOB_TY'):
                if key in values:
                    raise ValueError(f'duplicate {key} audit counter')
                values[key] = int(row[4].strip())
    if set(values) != {'C_DOB_TO', 'C_DOB_TY'}:
        raise ValueError(f'Batch{batch} customer age audit counters are missing')
    return values


@contextmanager
def source_file(root, volume, scale, batch, name):
    if root is not None:
        with (root / f'Batch{batch}' / name).open(encoding='utf-8-sig', newline='') as stream:
            yield stream
        return
    path = f'/s/sf{scale}/Batch{batch}/{name}'
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8') as errors:
        proc = subprocess.Popen(['docker', 'run', '--rm', '-v', f'{volume}:/s:ro',
                                 'alpine:3', 'cat', path], stdout=subprocess.PIPE,
                                stderr=errors, text=True, encoding='utf-8-sig')
        try:
            yield proc.stdout
            proc.stdout.close()
            if proc.wait():
                errors.seek(0)
                raise RuntimeError(f'{name} could not be read: {errors.read(500)}')
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
            proc.stdout.close()


def inspect_batch(root, volume, scale, batch):
    with source_file(root, volume, scale, batch, 'BatchDate.txt') as stream:
        batch_date = date.fromisoformat(stream.read().strip())
    with source_file(root, volume, scale, batch, 'Customer_audit.csv') as stream:
        audit = read_audit(stream, batch)
    with source_file(root, volume, scale, batch, 'Customer.txt') as stream:
        return compare_customer_rows(stream, batch_date, audit['C_DOB_TO'], audit['C_DOB_TY'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scale', type=int, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--root', type=Path, help='generated sfN directory')
    group.add_argument('--volume', help='Docker volume containing /sfN')
    args = parser.parse_args(argv)
    if args.scale < 3:
        parser.error('scale must be at least 3')
    try:
        if args.root is not None:
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
            from tpcdi.phase13_evidence import source
            source((args.root / "digen_report.txt").read_text(encoding="utf-8-sig"), args.scale)
        batches = {str(b): inspect_batch(args.root, args.volume, args.scale, b) for b in (2, 3)}
    except (OSError, RuntimeError, ValueError, csv.Error) as exc:
        print(f'Could not inspect customer sources: {exc}', file=sys.stderr)
        return 2
    print(json.dumps({'scale': args.scale, 'batches': batches}, indent=2))
    return 0 if all(value['counts_agree'] for value in batches.values()) else 1


if __name__ == '__main__':
    sys.exit(main())
