"""Sample-only workflow. No worked answers or prior evaluation are inputs."""
import json
from pathlib import Path
from campaignpilot.media import inventory,save,CACHE,digest
from campaignpilot.creative import catalog, enrich, cards, REVIEW
from campaignpilot.store import Archive
from campaignpilot.planner import decide


def run():
    with Archive() as archive:
        manifest = inventory(archive.root)
        media = catalog(manifest)
        carousels = {}
        for ad in archive.db.execute("select * from ads order by ad_id"):
            refs = cards(ad)
            if len(refs)>1:
                carousels[ad["ad_id"]] = [dict(card=i+1,path=k,detail=media[k].get("facts",{}).get("0"))
                                         for i,k in enumerate(refs)]
        for ad_id, sequence in carousels.items():
            carousels[ad_id] = dict(cards=sequence,sequence=" then ".join(
                x["detail"].strip() if x["detail"] else "unreviewed" for x in sequence))
        save(Path("phase4-media.json"),dict(assets=media,carousels=carousels,
            origin="Codex GPT-6 contact-sheet review. No live API calls or audio analysis."))
        out = []
        version = digest(REVIEW.read_bytes()+b"".join(p.read_bytes() for p in sorted(REVIEW.parent.glob("campaignpilot/*.py"))))
        for key,(file,request) in archive.requests.items():
            if file!="sample_marketing_requests.csv":
                continue
            ev = archive.retrieve(key)
            inputs = dict(rows=ev.current,media={x["path"]:media[x["path"]] for x in ev.current["assets"]})
            checkpoint = CACHE/"samples"/(digest((version+json.dumps(inputs,sort_keys=True)).encode())+".json")
            if checkpoint.exists():
                plan = json.loads(checkpoint.read_text(encoding="utf8"))
            else:
                plan = decide(ev)
                try:
                    enrich(ev,plan,media)
                except (KeyError,ValueError,IndexError,StopIteration,TypeError) as err:
                    plan["creative_status"]="unresolved "+type(err).__name__
                plan["live_status"]="offline, no API call"
                plan = json.loads(json.dumps(plan,default=str))
                if not plan["creative_status"].startswith("unresolved"):
                    save(checkpoint,plan)
            out.append(plan)
        save(Path("phase4-decisions.json"),out)
        save(Path("phase4-usage.json"),dict(mode="offline sample only",api_calls=0,input_api_tokens=0,
            output_api_tokens=0,api_cost_usd=0,external_model=None,full_run_estimate=None,
            reason="Offline path only. No measured external inference. Codex session usage unavailable."))
        print(len(out),[(x["case_id"],x["creative_status"]) for x in out if x["creative_status"]!="no reviewed design"])


if __name__=="__main__":
    run()
