"""Verify extracted files and replay every included trial without Docker."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check():
    manifest = ROOT / "SHA256SUMS"
    for line in manifest.read_text(encoding="utf8").splitlines():
        digest, name = line.split("  ", 1)
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Checksum mismatch: {name}")
    from tpcdi.phase13_evidence import replay
    trials = sorted((ROOT / "results" / "phase13").glob("sf*/measurement.json"))
    if not trials:
        raise ValueError("No trials found")
    for path in trials:
        result = replay(path.parent)
        if result != json.loads(path.read_text(encoding="utf8")):
            raise ValueError(f"Replay mismatch: {path.parent.name}")
        print(path.parent.name, result["classification"], result["tpc_di_rps"])
    print(f"Checksums verified and {len(trials)} measurements reproduced.")


if __name__ == "__main__":
    check()
