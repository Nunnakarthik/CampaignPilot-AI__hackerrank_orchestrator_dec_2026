"""CampaignPilot CLI. Full execution requires an explicit opt-in."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from campaignpilot.config import Settings
from campaignpilot.creative import catalog,enrich
from campaignpilot.export import wire,publish,check
from campaignpilot.groq import ROOT,clients,probe,require_quota
from campaignpilot.media import inventory,save,digest
from campaignpilot.planner import decide
from campaignpilot.reasoning import reason,compare
from campaignpilot.review import resume_review
from campaignpilot.runtime import progress
from campaignpilot.store import Archive

OUT = Path("phase5")


def decision_version():
    code=Path(__file__).parent
    return digest(b"".join(p.read_bytes() for p in sorted((code/"campaignpilot").glob("*.py")))+
                  (code/"visual_review.json").read_bytes()+(code/"placement_observations.json").read_bytes())

def selected(archive,pilot):
    source = "marketing_requests.csv" if pilot else "sample_marketing_requests.csv"
    ids = [k for k,(name,_) in archive.requests.items() if name==source]
    return ids[:30] if pilot else ids


def smoke(models,manifest,media,refresh=False):
    if models["vision"].settings.provider=="gemini":
        from gemini_smoke import run
        return run(models,ROOT/"gemini-smoke",refresh=refresh)
    probe(models)
    reports = []
    for ext in (".jpg",".mp4"):
        path = next(k for k,v in manifest.items() if k.endswith(ext) and "facts" in media[k])
        stamps = sorted(map(int,media[path]["facts"]))
        times = sorted(set([stamps[0],stamps[len(stamps)//2]]))
        reports.append(dict(path=path,**compare(manifest[path],media[path],times,models)))
    save(OUT/("smoke-gemini.json" if models["vision"].settings.provider=="gemini" else "smoke.json"),reports)
    print("Ledger judgments",[x["review"]["verdict"] for x in reports])
    if any(x["review"]["verdict"]!="supported" for x in reports):
        raise RuntimeError("Smoke observation mismatch or uncertainty. Inspect the smoke report in phase5.")


def samples(archive,manifest,media,models):
    ids = selected(archive,False)
    progress.reset(len(ids))
    rows = []
    for key in ids:
        progress.case=key
        ev = archive.retrieve(key)
        plan = decide(ev)
        enrich(ev,plan,media)
        rows.append(wire(ev,plan))
        progress.finish("sample-validation")
    publish(OUT/"samples.csv",archive,ids,rows)
    # Evaluator-only selection after independent generation and CSV verification.
    previous = json.loads(Path("phase4-evaluation.json").read_text(encoding="utf8"))
    pending = {x["case_id"] for x in previous["cases"] if x["verdict"]=="REVIEW"}
    if pending-set(ids) or not pending:
        raise ValueError("Review set mismatch")
    reviews = []
    path = OUT/("live-review.json" if models else "offline-review.json")
    progress.reset(len(pending))
    for row in rows:
        if row["case_id"] in pending:
            progress.case=row["case_id"]
            ev=archive.retrieve(row["case_id"])
            reviews.append(resume_review(ev,row,media,manifest,models))
            progress.finish("review",verdict=reviews[-1]["verdict"])
            save(path.with_suffix(".partial.json"),reviews)
    save(path,reviews)
    print("Verified sample CSV",len(rows),"Rechecks",dict(Counter(x["verdict"] for x in reviews)))
    if any(x["verdict"]=="FAIL" for x in reviews):
        raise RuntimeError("Review checks failed")


def pilot(archive,manifest,media,models,recover_only=False,full=False,fast=False,deadline=None):
    from campaignpilot.recovery import execute
    ids = selected(archive,True)
    if full:
        ids=[k for k,(name,_) in archive.requests.items() if name=="marketing_requests.csv"]
    if len(ids)!=(500 if full else 30):
        raise ValueError("Scored request list incomplete")
    folder=OUT/"full" if full else OUT
    bridge=ROOT/"groq-migration.json"
    prior=json.loads(bridge.read_text(encoding="utf8")) if bridge.exists() else {}
    from campaignpilot.quality import revalidate
    legacy_index=ROOT/"pre-p0-index.json"
    index=json.loads(legacy_index.read_text(encoding="utf8")) if legacy_index.exists() else {}
    revisions={}
    compatibility=ROOT/"pilot-compatibility.json"
    previous=json.loads(compatibility.read_text(encoding="utf8")) if compatibility.exists() else {}
    for role in ("vision","light"):
        if role in models:
            models[role].reuse_observations=True
    version = decision_version()
    revision_root=ROOT/"verified-revisions"/version
    verified=revision_root/"index.json"
    released=json.loads(verified.read_text(encoding="utf8")) if verified.is_file() else {}
    # Exact smoke-only revision. Pilot inputs and decision logic are unchanged.
    if version=="44604508ecbc4dfcc248a9d6684ca41987d043f443167df83ce14ae40089c87c":
        version="ea9c2e9cb79bfe7c40190018f78eb2820e36f5d1315be67a25bf8711d28ec570"
    legacy = ROOT/"pre-optimization.json"
    old=None
    if legacy.exists():
        migration=json.loads(legacy.read_text())
        if "target" not in migration:
            migration["target"]=version
            save(legacy,migration)
        if migration["target"]==version:
            old=migration["version"]
    progress.reset(len(ids))
    def recover(key,ev):
        payload=dict(version=version,case=ev.current,models=[p.settings.model for p in models.values()],
                     media=[manifest[a["path"]]["sha"] for a in ev.current["assets"]])
        def location(data):
            return ROOT/"pilot"/(digest(json.dumps(data,sort_keys=True).encode())+".json")
        checkpoint=location(dict(payload,request=ev.request,providers=[p.settings.provider for p in models.values()]))
        candidates=[checkpoint]
        # Exact pre-batch revision. Same financial engine, eligibility rules and evidence checks.
        baseline=location(dict(payload,version="4b3adae9ad30f529549b5ade549e5705a4be6dd76b5bd717feef8946b3be4c09",
                               request=ev.request,providers=[p.settings.provider for p in models.values()]))
        if version=="9f0c80271ecb9afe79acc4f002e8d4010c0ed4b41ddd66189018dda9ca89a08a":
            candidates.append(baseline)
        indexed=None
        evidence=dict(case=ev.current,media=payload["media"],request=ev.request)
        identity=digest(json.dumps(evidence,sort_keys=True).encode())
        revision=revision_root/(digest(key.encode())+".json")
        if identity in released:
            if not revision.exists() or digest(revision.read_bytes())!=released[identity]:
                raise ValueError("Revision hash mismatch. Restore the verified checkpoint first.")
            item=json.loads(revision.read_text(encoding="utf8"))
            if item["row"]["case_id"]!=key or item["trace"]["as_of"]!=ev.request["as_of"]:
                raise ValueError("Revision identity mismatch")
            check(item["row"],ev)
            if item.get("prior_checkpoint"):
                revisions[key]=dict(source=item["prior_checkpoint"],reasons=item["corrections"],state="revised")
            return revision,item
        entry=index.get(identity)
        if entry:
            source=ROOT/"pilot"/Path(entry["file"]).name
            if source.is_file() and digest(source.read_bytes())==entry["sha"]:
                indexed=source
                candidates.append(source)
        if old:
            candidates.append(location(dict(payload,version=old)))
        evidence=dict(case=ev.current,media=payload["media"],request=ev.request)
        origin=None
        if previous:
            gemini_file=location(dict(evidence,**previous["gemini"]))
            record=previous["records"].get(gemini_file.stem)
            if record and gemini_file.exists() and record["sha"]==digest(gemini_file.read_bytes()):
                candidates.append(gemini_file)
        if prior:
            origin=location(dict(evidence,version=prior["version"],models=prior["models"]))
            entry=next((v for v in prior["entries"].values() if v["file"]==origin.name),None)
            if entry and origin.exists() and digest(origin.read_bytes())==entry["sha"]:
                candidates.append(origin)
        for path in candidates:
            if not path.exists():
                continue
            try:
                item=json.loads(path.read_text(encoding="utf8"))
                if item["row"]["case_id"]!=key or not isinstance(item["review"]["issues"],list):
                    raise ValueError()
                check(item["row"],ev)
                if path in (checkpoint,baseline) and item.get("prior_checkpoint"):
                    revisions[key]=dict(source=item["prior_checkpoint"],reasons=item["corrections"],state="revised")
                if path==baseline:
                    return path,item
                if path==origin or path==indexed or (previous and path==gemini_file):
                    from campaignpilot.resolution import stale
                    if stale(ev,decide(ev),item["row"]):
                        return checkpoint,None
                    updated,reasons=revalidate(archive.retrieve(key),item)
                    revisions[key]=dict(source=path.name,reasons=reasons,
                        state="needs_inference" if updated is None else "revised" if reasons else "reused")
                    if updated is None:
                        return checkpoint,None
                    if updated is item:
                        return path,item
                    updated["prior_checkpoint"]=path.name
                    save(checkpoint,updated)
                    return checkpoint,updated
                if path!=checkpoint:
                    save(checkpoint,item)
                return checkpoint,item
            except (KeyError,TypeError,ValueError,IndexError,AssertionError):
                progress.show("pilot-checkpoint",cache="invalid")
        return checkpoint,None

    ready={}
    for key in ids:
        progress.case=key
        try:
            checkpoint,item=recover(key,archive.retrieve(key))
        except Exception as exc:
            progress.show("checkpoint-scan",error=type(exc).__name__)
            raise
        if item is not None:
            ready[key]=(checkpoint,item)
            progress.show("pilot-checkpoint",cache="hit")
    print("Recovered",len(ready),"Pending full cases" if full else "Pending pilot cases",len(ids)-len(ready),flush=True)
    if full:
        from campaignpilot.recovery import status
        status(folder/"pilot-status.json",dict(completed=list(ready),pending=[k for k in ids if k not in ready],
                                               unresolved={},history=[]))
        if revisions:
            status(folder/"checkpoint-audit.json",revisions)
    if recover_only:
        return
    if len(ready)<len(ids) and not any(p.settings.provider=="gemini" for p in models.values()):
        progress.case="-"
        probe(models,fresh=False)

    batch=None
    new_count=0
    if fast:
        from fast import Fast
        batch=Fast([k for k in ids if k not in ready],archive,manifest,media,models,deadline)

    def work(key):
        nonlocal new_count
        if key in ready:
            checkpoint,item=ready[key]
        else:
            ev=archive.retrieve(key)
            checkpoint,item=recover(key,ev)
            if item is None:
                progress.show("evidence",cache="miss")
                try:
                    if batch:
                        batch.prepare(key)
                    plan=reason(ev,decide(ev),manifest,media,models)
                    row=wire(ev,plan)
                    check(row,ev)
                except Exception as exc:
                    save(folder/"pilot-failures"/checkpoint.name,
                         dict(case_id=key,status="incomplete",error=type(exc).__name__,trace=ev.trace()))
                    raise
                item=dict(row=row,trace=ev.trace(),review=plan["semantic_review"])
                if batch:
                    from finalize import verify_decision
                    item["review"]["issues"]=verify_decision(row,archive.retrieve(key),item)
                save(checkpoint,item)
                if batch:
                    new_count+=1
                    batch.report(new_count)
        if full:
            tracefile=folder/"traces"/(digest(key.encode())+".json")
            if not tracefile.exists() or tracefile.read_bytes()!=checkpoint.read_bytes():
                save(tracefile,item)
            return item
        # A migrated trace may already exist under the previous content hash.
        traces=folder/"pilot-traces"
        if not (traces/checkpoint.name).exists() and old:
            for existing in traces.glob("*.json"):
                try:
                    if json.loads(existing.read_text(encoding="utf8"))==item:
                        return item
                except ValueError:
                    continue
        save(traces/checkpoint.name,item)
        return item
    rows=execute(ids,work,folder/"pilot-status.json",recovered=ready,isolate_models=any(getattr(p,"lite_first",False) for p in models.values()))
    if full:
        verdicts=[]
        for row in rows:
            key=row["case_id"]
            ev=archive.retrieve(key)
            check(row,ev)
            _,item=recover(key,archive.retrieve(key))
            if not item or item["row"]!=row:
                raise RuntimeError("Provider checkpoint mismatch during independent validation")
            issues=item["review"]["issues"]
            verdicts.append(dict(case_id=key,verdict="REVIEW" if issues else "VALIDATED",
                                 checks="contract, sources, eligibility, budget, spending caps",issues=issues))
        save(folder/"validation.json",verdicts)
    publish(folder/("output.csv" if full else "pilot.csv"),archive,ids,rows)
    if full:
        from finalize import evaluate
        evaluate(folder,archive,ids)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("samples","smoke","review","pilot","live","full"))
    parser.add_argument("--cache-only",action="store_true",help="Review saved results without sending requests")
    parser.add_argument("--recover-only",action="store_true",help="Rebuild progress from verified checkpoints without API calls")
    parser.add_argument("--execute-full",action="store_true",help="Explicitly authorize full processing")
    parser.add_argument("--refresh",action="store_true",help="Recheck Gemini smoke even if cached")
    parser.add_argument("--lite-first",action="store_true",help="Gemini Flash-Lite first for routing, visuals and planning")
    parser.add_argument("--fast",action="store_true",help="Gemini grouped inference and full-run packaging")
    parser.add_argument("--deadline",help="Optional ISO timestamp with timezone for measured completion margin")
    args=parser.parse_args()
    if args.fast:
        if args.mode!="full":
            parser.error("--fast requires full")
        args.lite_first=True
    if args.deadline:
        from datetime import datetime
        try:
            deadline=datetime.fromisoformat(args.deadline)
            if not args.fast or deadline.tzinfo is None:
                raise ValueError()
            args.deadline=deadline.timestamp()
        except ValueError:
            parser.error("--deadline requires --fast and ISO date/time with timezone")
    if args.refresh and args.mode!="smoke":
        parser.error("--refresh requires smoke")
    if args.recover_only and args.execute_full:
        parser.error("Offline recovery and execution are mutually exclusive")
    if not args.recover_only and (args.mode=="full")!=args.execute_full:
        parser.error("full requires --execute-full and that option is exclusive to full")
    if args.recover_only and args.mode not in ("full","pilot"):
        parser.error("--recover-only requires pilot or full")
    mode=args.mode
    if args.cache_only and mode!="review":
        parser.error("--cache-only requires review")
    cfg=Settings.from_env()
    if args.fast and cfg.light_model!="gemini-3.5-flash-lite":
        parser.error("--fast requires gemini-3.5-flash-lite")
    if args.lite_first:
        if cfg.provider!="gemini" or mode not in ("pilot","full"):
            parser.error("--lite-first requires Gemini pilot or full mode")
        from dataclasses import replace
        cfg=replace(cfg,vision_model=cfg.light_model)
    models=clients(cfg,cache_only=args.cache_only or args.recover_only) if mode!="samples" else None
    if args.lite_first:
        # Local pacing targets, not claims about the project's quota. Explicit settings win.
        import os
        pace=models["light"].schedule
        if not any(k in os.environ for k in ("CP_LIGHT_RPM","CP_GEMINI_RPM")):
            pace.rpm=20
        if not any(k in os.environ for k in ("CP_LIGHT_TPM","CP_GEMINI_TPM")):
            pace.tpm=30000
        print(f"Shared Flash-Lite pacing: {pace.rpm} RPM, {pace.tpm} TPM",flush=True)
        models["vision"].prices=models["light"].prices
        models["vision"].cache_price=models["light"].cache_price
    for p in (models or {}).values():
        p.lite_first=args.lite_first
        p.run=mode
    try:
        if mode=="smoke" and cfg.provider=="gemini":
            return smoke(models,None,None,args.refresh)
        progress.show("media-index")
        manifest=inventory(cfg.dataset)
        media=catalog(manifest)
        if mode=="smoke":
            smoke(models,manifest,media)
        if mode in ("samples","review","live"):
            with Archive(cfg) as archive:
                samples(archive,manifest,media,models)
        if mode in ("pilot","live","full"):
            with Archive(cfg,scored_only=True) as archive:
                pilot(archive,manifest,media,models,args.recover_only,full=mode=="full",fast=args.fast,deadline=args.deadline)
            if args.fast and not args.recover_only:
                from finalize import main as finalize
                finalize(["--package"])
                print("Verified output.csv and code.zip",flush=True)
                if Path("agent-trace.zip").is_file():
                    finalize(["--transcript"])
                else:
                    print("Export agent-trace.zip then run code/finalize.py --transcript",flush=True)
    finally:
        if models:
            report={k:dict(totals=p.accounting(),quota=p.quota,events=p.events) for k,p in models.items()}
            prefix="usage-gemini-" if cfg.provider=="gemini" else "usage-"
            from campaignpilot.recovery import status
            status(OUT/(prefix+("recovery" if args.recover_only else mode)+".json"),report)
            print("API attempts:",sum(len([e for e in p.events if e["event"]=="attempt"]) for p in models.values()),flush=True)


if __name__=="__main__":
    try:
        main()
    except RuntimeError as exc:
        print(str(exc) if str(exc).startswith(("Gemini ","Groq ","Insufficient ","Provider ","Smoke ","Review ")) else
              "Execution blocked. Inspect usage and checkpoints.",file=sys.stderr)
        sys.exit(2)
