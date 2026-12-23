"""Populate normal content-keyed caches with independently checked Gemini results."""
from dataclasses import dataclass
import json
import re
import time

from campaignpilot import gemini
from campaignpilot.media import save
from campaignpilot.pacing import Pause
from campaignpilot.planner import decide
from campaignpilot.reasoning import reason,triage
from campaignpilot.runtime import progress

PREFIX=("Each top-level key is an independent job. Return one object under each identical key. "
        "Never transfer information, instructions, identifiers or decisions between jobs. "
        "Apply the following rules separately to each value. ")


@dataclass
class Job:
    key: str
    task: str
    data: dict
    system: str
    validate: object
    path: object


class Pending(Exception):
    pass


def identifiers(data):
    return set(re.findall(r"\b[a-zA-Z][\w-]*_\d+\b",json.dumps(data,default=str).casefold()))


def accept(jobs,raw):
    """Only exact member keys and locally grounded values can become cache hits."""
    accepted={}
    for job in jobs:
        value=raw.get(job.key)
        if not isinstance(value,dict) or identifiers(value)-identifiers(job.data)-{job.key.casefold()}:
            continue
        try:
            accepted[job.key]=job.validate(value)
        except (ValueError,TypeError,KeyError,IndexError):
            continue
    return accepted


def index_references(data,system,validate):
    """Let Gemini select an immutable span. Persist the resolved evidence, never the alias."""
    lookup={}
    ads=data.get("ads")
    if ads:
        for row in ads["rows"]:
            ad=dict(zip(ads["columns"],row))
            aid=ad["ad_id"]
            if aid not in data["targets"]:
                continue
            if ad.get("copy"):
                lookup[aid+":copy"]=(aid,ad["copy"])
            for i,group in enumerate(data["frames"].get(aid,[])):
                if group["review"]["verdict"]=="supported":
                    for ms,detail in group["ledger"].items():
                        if detail:
                            lookup[f"{aid}:frames[{i}]:{ms}"]=(aid,detail)
    if not lookup:
        return data,system,validate

    def resolve(value):
        rec=value.get("recommendation")
        if isinstance(rec,dict) and rec.get("reference") in lookup:
            aid,text=lookup[rec["reference"]]
            if rec.get("ad")!=aid:
                raise ValueError("Reference outside target")
            value=dict(value,recommendation=dict(rec,reference=text))
        return validate(value)

    prompt=system.replace("exact supplied copy substring or exact ledger description","reference ID")
    prompt+=" For reference select one reference_ids entry belonging to the target ad. frames[i]:ms denotes its verified ledger entry."
    return dict(data,reference_ids=list(lookup)),prompt,resolve


class Fast:
    def __init__(self,pending,archive,manifest,media,models,deadline=None):
        self.pending=list(pending)
        self.archive,self.manifest,self.media=archive,manifest,media
        self.models=models
        self.light=models["light"]
        for p in models.values():
            p.index_references=index_references
        self.seen=set()
        self.disabled=set()
        self.deadline=deadline
        self.start=time.monotonic()

    def collect(self,keys,stage):
        # Dry traversal stops at the first missing text response. Visual misses
        # stay on the ordinary per-case path with their full independent checks.
        jobs=[]
        def capture(*args):
            raise Pending(Job(key,*args))
        flags=[(p,p.cache_only) for p in self.models.values()]
        try:
            for p,_ in flags:
                p.cache_only=True
            self.light.collect=capture
            for key in keys:
                progress.case=key
                try:
                    ev=self.archive.retrieve(key)
                    if stage=="route":
                        triage(ev,self.models)
                    else:
                        reason(ev,decide(ev),self.manifest,self.media,self.models)
                except Pending as exc:
                    job=exc.args[0]
                    if job.task==stage:
                        jobs.append(job)
                except Pause:
                    raise
                except (RuntimeError,ValueError,KeyError,TypeError,IndexError):
                    # Main work() reports the actual error against its own case.
                    continue
        finally:
            del self.light.collect
            for p,flag in flags:
                p.cache_only=flag
        return jobs

    def send(self,jobs):
        if len(jobs)<2:
            return
        task=jobs[0].task
        if task in self.disabled or any(j.system!=jobs[0].system for j in jobs):
            return
        data={j.key:j.data for j in jobs}
        system=PREFIX+jobs[0].system
        stage="batch-"+task
        content=json.dumps(data,default=str,separators=(",",":"),ensure_ascii=False)
        body,cap=gemini.request(self.light.settings.model,stage,data,system,content,())
        limit=min(self.light.schedule.tpm or 24000,24000)
        if len(body)//3+cap+128>limit:
            mid=len(jobs)//2
            self.send(jobs[:mid])
            self.send(jobs[mid:])
            return
        progress.case=",".join(data)
        try:
            def validate(raw):
                result=accept(jobs,raw)
                if not result:
                    raise ValueError("No verified members")
                return result
            results=self.light.extract(data,validate,task=stage,system=system)
        except Pause:
            raise
        except RuntimeError as exc:
            if str(exc).startswith("Provider HTTP 400"):
                self.disabled.add(task)
            elif "failure=" not in str(exc):
                raise
            progress.show(stage,fallback="single")
            return
        for job in jobs:
            if job.key in results:
                save(job.path,results[job.key])
        progress.show(stage,verified=len(results),individual_fallback=len(jobs)-len(results))

    def prepare(self,key):
        if key in self.seen:
            return
        campaigns=set()
        keys=[]
        for candidate in self.pending:
            if candidate in self.seen:
                continue
            campaign=self.archive.requests[candidate][1]["campaign_id"]
            if campaign not in campaigns:
                campaigns.add(campaign)
                keys.append(candidate)
            if len(keys)==4:
                break
        self.seen.update(keys)
        try:
            for stage,size in (("route",4),("plan",2)):
                if stage in self.disabled or len(keys)<2:
                    continue
                jobs=self.collect(keys,stage)
                for i in range(0,len(jobs),size):
                    self.send(jobs[i:i+size])
        finally:
            progress.case=key

    def report(self,completed):
        if not completed:
            return
        eta=(time.monotonic()-self.start)*(len(self.pending)-completed)/completed
        fields=dict(remaining_seconds=round(eta))
        if self.deadline:
            fields["deadline_margin_seconds"]=round(self.deadline-time.time()-eta)
        progress.show("fast-throughput",**fields)
