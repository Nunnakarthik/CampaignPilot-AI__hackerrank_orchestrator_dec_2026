"""Evaluation only. Invoked after samples.csv is closed. Never imported by the planner."""
import csv
from decimal import Decimal
import json
from pathlib import Path
import re
from campaignpilot.config import Settings
from campaignpilot.media import save

out = Path("phase5")


def read(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        rows = list(csv.DictReader(f))
        records = {r["case_id"]:r for r in rows}
        if len(records)!=len(rows):
            raise ValueError("Duplicate ID")
        return records


def amounts(row):
    return (sorted((x["ad_variant_id"],x["scope"]["scope_id"],Decimal(str(x["allocation_usd"])))
                   for x in json.loads(row["allocations_json"])),Decimal(row["unallocated_budget_usd"]))


if __name__=="__main__":
    generated=read(out/"samples.csv")
    expected=read(Settings.from_env().dataset/"sample_output.csv")
    if generated.keys()!=expected.keys():
        raise ValueError("Case set mismatch")
    mismatches=[k for k in expected if amounts(generated[k])!=amounts(expected[k])]
    root=Path(__file__).resolve().parent
    files=[root/"main.py",root/"semantic.py",*sorted((root/"campaignpilot").glob("*.py"))]
    hits=[]
    for path in files:
        for n,line in enumerate(path.read_text(encoding="utf8").splitlines(),1):
            if re.search(r"sample_output|\b(?:case|campaign|ad|scope|delivery)_\d+\b",line):
                hits.append(dict(file=path.name,line=n))
    summary=dict(rows=len(generated),exact_allocations_and_balance=len(expected)-len(mismatches),
                 discrepancies=mismatches,static_runtime_id_or_answer_file_matches=hits,
                 caveats=["Lexical inspection does not rule out overfitting.",
                          "Phase 4 copy and framing templates are sample-specific and excluded from the scored planner.",
                          "The Phase 4 verdict file selects review cases after generation only."])
    save(out/"audit.json",summary)
    print(summary)
    if hits or mismatches:
        raise SystemExit(1)
