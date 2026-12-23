"""Three independent one-shot Gemini checks. No campaign data is sent."""
import json
from dataclasses import replace

import av

from campaignpilot.gemini import request
from campaignpilot.media import digest, jpeg, save


def checks():
    frame=av.VideoFrame(96,96,"rgb24")
    plane=frame.planes[0]
    plane.update((b"\x00\x00\xff"*96 + bytes(plane.line_size-288))*96)
    yield "light","smoke-json",{"count":17},"Return count as integer answer in JSON.",(),17
    yield "reasoning","smoke-reason",{"budget":45,"unit_cost":8},(
        "How many whole units fit the budget? Return integer answer in JSON."),(),5
    yield "vision","smoke-image",{},(
        "Name the dominant image color in English. Return one lowercase word as JSON answer."),(jpeg(frame,96),),"blue"


def run(models,folder,*,refresh=False):
    for role,task,data,system,images,expected in checks():
        client=models[role]
        cfg=client.settings
        content=json.dumps(data,sort_keys=True,separators=(",",":"))
        body,_=request(cfg.model,task,data,system,content,images)
        key=digest(cfg.model.encode()+body)
        path=folder/(key+".json")
        client.stage=task
        def validate(result):
            if result!={"answer":expected} or type(result["answer"]) is not type(expected):
                raise ValueError("Smoke verification mismatch")
            return result
        if not refresh and path.is_file():
            try:
                record=json.loads(path.read_text(encoding="utf8"))
                if record["key"]==key and record["model"]==cfg.model:
                    validate(record["result"])
                    client.hit(key)
                    continue
            except (TypeError,KeyError,ValueError):
                pass
        client.settings=replace(cfg,retries=0)
        try:
            result=client.extract(data,validate,images=images,system=system,task=task)
        finally:
            client.settings=cfg
        save(path,dict(key=key,model=cfg.model,task=task,result=result))
        print(task,cfg.model,"verified",flush=True)
    print("Gemini smoke checks passed (3/3)",flush=True)
