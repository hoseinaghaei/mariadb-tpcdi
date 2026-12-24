"""Compare the historical daily SCD grain with Appendix A's DimCustomer minimum."""
import argparse
from collections import Counter
import json
from pathlib import Path
from xml.etree import ElementTree

from scripts.diagnostics.check_source_consistency import audit_values


def count_days(xml):
    days = Counter()
    for _, action in ElementTree.iterparse(xml):
        kind = action.get("ActionType")
        if kind in {"NEW", "INACT", "UPDCUST"}:
            customer = action.find("Customer")
            if customer is None:
                raise ValueError("Missing Customer element")
            days[int(customer.attrib["C_ID"]), action.attrib["ActionTS"][:10]] += 1
        if kind:
            action.clear()
    if not days:
        raise ValueError("No versioned customer actions")
    return days.total(), len(days)


def inspect(root):
    folder = root / "Batch1"
    actions, days = count_days(folder / "CustomerMgmt.xml")
    values = audit_values(folder / "CustomerMgmt_audit.csv", "DimCustomer", 1,
                          ("C_NEW", "C_INACT", "C_UPDCUST", "C_ID_HIST"))
    minimum = values["C_NEW"] + values["C_INACT"] + values["C_UPDCUST"] - values["C_ID_HIST"]
    return dict(actions=actions, distinct_days=days, audit_minimum=minimum,
                meets_minimum=days >= minimum)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    result = inspect(parser.parse_args().source)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["meets_minimum"] else 1)
