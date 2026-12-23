from pathlib import Path


def render(cases,plans,summary):
    lines = ["# CampaignPilot AI | Phase 4 sample review","",
             "Offline generation with session-reviewed media. No external inference or audio review.",
             "PASS_LIMITED covers numerical and source checks. REVIEW requires an independent reading of creative meaning.",
             "Coverage measures presence and structural support. Unpriced experiments have no cost verdict.","",
             "| Check | Passed | Applicable |","|---|---:|---:|"]
    for k,v in summary.items():
        lines.append(f'| {k} | {v["passed"]} | {v["applicable"]} |')
    lines.extend(["","| Case | Rollout in USD | Balance in USD | Verdict |","|---|---|---:|---|"])
    for c,p in zip(cases,plans,strict=True):
        buys = ", ".join(f'{x["ad_id"]} / {x["scope_id"]} {x["cents"]/100:.2f}' for x in p["allocations"])
        lines.append(f'| {p["case_id"]} | {buys or "None"} | {p["solution"]["unallocated"]/100:.2f} | {c["verdict"]} |')
    for c,p in zip(cases,plans,strict=True):
        if not c["previously_incomplete"]:
            continue
        lines.extend(["",f'## {c["case_id"]} | {c["verdict"]}',""])
        for rec in p["creative_recommendations_json"]:
            lines.extend([f'**{rec["ad_variant_id"]}** — {rec["reference"]}',"",rec["reason"],"",rec["proposed_change"],""])
        for t in p["comparisons_json"]:
            if t["status"]=="proposed":
                lines.extend([t["decision_rule"],"", "Hold fixed — "+", ".join(t["held_fixed"]), ""])
                if "fits_budget" not in t:
                    lines.append("No quoted test cost. Confirm price and timing before committing funds.")
            else:
                lines.extend([t["finding"],""])
    Path("phase4-report.md").write_text("\n".join(lines)+"\n",encoding="utf8",newline="\n")
