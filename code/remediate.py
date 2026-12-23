"""Recheck stored semantic decisions with current campaign evidence. No provider client."""
import argparse
import re
import csv
import json
from pathlib import Path
from zipfile import ZipFile
from campaignpilot.store import Archive
from campaignpilot.planner import decide
from campaignpilot.resolution import stale,resolve
from campaignpilot.export import wire,check,publish
from campaignpilot.media import save,digest
from finalize import evaluate,verify_decision

BASE=Path("phase5/remediation")
STAGE=BASE/"current"

def revise(ev,item,source_hash):
    key=ev.request["case_id"]
    if item["trace"]["case_id"]!=key or item["trace"]["as_of"]!=ev.request["as_of"]:
        raise ValueError("Incompatible source checkpoint")
    plan=decide(ev)
    old=item['row']
    reasons=stale(ev,plan,old)
    if not reasons:
        check(old,ev)
        valid={s["source_id"] for s in ev.audit if s["action"]=="selected"}
        answer=item["review"]["answer"]
        foreign=set(re.findall(r"\b(?:secondary-report|outcome-report|delivery)_\d+\b",answer["rationale"]))-valid
        if not foreign:return item
        review=item['review'].copy()
        review["answer_origin"]="offline evidence check"
        review["answer"]=dict(sources=[s for s in answer["sources"] if s in valid],
            rationale="Unverified model citation excluded. Follow the independently computed decision metrics and their cited sources.",
            recommendation=None,issues=[])
        review["issues"]=["Original model citation requires review. Prior warnings retained in history."]
        return dict(item,review=review,history=dict(superseded_answer=answer,excluded=sorted(foreign),
            prior_issues=item['review']['issues']),prior_checkpoint=source_hash,corrections=["trace citation"])
    review=item['review'].copy()
    sources={s["source_id"] for s in ev.audit if s["action"]=="selected"}
    previous=review['answer']
    supported=[s for s in previous["sources"] if s in sources]
    for s in supported:ev.use(s,"Rechecked source from archived model analysis")
    if not all(x["source"] in sources for x in review["route"]["requirements"]):
        raise ValueError("Route evidence changed")
    # Preserve the original model response as history only. Do not label rule output as inference.
    review["answer_origin"]="offline rule revision"
    review["answer"]=dict(sources=supported,rationale="Prior model recommendation superseded. See the evidence-derived decision in row.",recommendation=None,issues=[])
    review["issues"]=list(dict.fromkeys(review["issues"]+plan['warnings']+["Revised decision requires independent review"]))
    review.pop("served_frame_review",None)
    ev.queries.append(dict(tool="offline_revision",prior_sha256=source_hash,reasons=reasons,
        retained_sources=supported,excluded_sources=sorted(set(previous["sources"])-sources),
        retained_model_fields=["route","visuals"],prior_recommendation_used=False))
    resolve(ev,plan,review,old["comparisons_json"])
    row=wire(ev,plan)
    check(row,ev)
    return dict(row=row,trace=ev.trace(),review=review,corrections=reasons,prior_checkpoint=source_hash,
                history=dict(superseded_answer=previous,previous_corrections=item.get("corrections",[]),
                             previous_parent=item.get("prior_checkpoint")))

def run():
    metadata=json.loads((BASE/"baseline.json").read_text())["sha256"]
    changes=[]
    with ZipFile(BASE/"original.zip") as backup,Archive(scored_only=True) as a:
        keys=list(a.requests)
        if len(keys)!=500:raise ValueError("Expected all scored requests")
        rows=[]
        for key in keys:
            name=digest(key.encode())+".json"
            path="phase5/full/traces/"+name
            raw=backup.read(path)
            if digest(raw)!=metadata[path]:raise ValueError("Original trace hash mismatch")
            old=json.loads(raw)
            updated=revise(a.retrieve(key),old,digest(raw))
            row=updated["row"]
            if updated is not old:
                changes.append(dict(case_id=key,prediction_changed=row!=old["row"],allocation_changed=row["allocations_json"]!=old["row"]["allocations_json"],
                    prior=old["row"]["allocations_json"],current=row["allocations_json"],reasons=updated["corrections"]))
            rows.append(row)
            save(STAGE/"traces"/name,updated)
        publish(STAGE/"output.csv",a,keys,rows)
        evaluate(STAGE,a,keys)
        save(STAGE/"changes.json",changes)
        print("Staged",len(rows),"revised",len(changes),"changed allocations",sum(x["allocation_changed"] for x in changes))

def replay():
    """Validated replay of the scored traces shipped inside the extracted code archive."""
    if Path("output.csv").exists():raise FileExistsError("Run replay in a clean extraction directory")
    with Archive(scored_only=True) as a:
        keys=list(a.requests)
        if len(keys)!=500:raise ValueError("Incomplete release")
        rows=[]
        for key in keys:
            item=json.loads((Path("evaluation/traces")/(digest(key.encode())+".json")).read_text(encoding="utf8"))
            ev=a.retrieve(key)
            row=item["row"]
            if item["review"].get("answer_origin")=="offline rule revision":
                plan=decide(ev)
                for s in item["review"]["answer"]["sources"]:
                    ev.use(s,"Rechecked source from archived model analysis")
                resolve(ev,plan,item["review"],[])
                row=wire(ev,plan)
            verify_decision(row,ev,item)
            rows.append(row)
        publish(Path("output.csv"),a,keys,rows)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--replay",action="store_true")
    if cli.parse_args().replay:replay()
    else:run()
