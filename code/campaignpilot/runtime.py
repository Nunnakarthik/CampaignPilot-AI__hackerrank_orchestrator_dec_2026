"""Sequential run telemetry and independent token buckets for each model."""
import json
import math
import os
import re
import time


def seconds(value):
    text = str(value).strip().lower()
    try:
        return max(0,float(text))
    except ValueError:
        return sum(float(n)*{"ms":.001,"s":1,"m":60,"h":3600}[u]
                   for n,u in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h)",text))


def wait_seconds(headers, needed, elapsed=0, tpm=8000):
    """Wait for the deficit only. RPD reset time is never a token delay."""
    if int(headers.get("x-ratelimit-remaining-requests",1)) <= 0:
        raise RuntimeError("Groq daily request allowance exhausted. Resume after reset.")
    capacity = min(tpm,int(headers.get("x-ratelimit-limit-tokens",tpm)))
    if needed > capacity:
        raise RuntimeError("Groq request exceeds per-model token budget. Reduce context.")
    remaining = int(headers.get("x-ratelimit-remaining-tokens",capacity))
    deficit = needed-remaining
    if deficit<=0:
        return 0
    rate = capacity/60
    reset = seconds(headers.get("x-ratelimit-reset-tokens",0))
    if reset and remaining < capacity:
        rate = (capacity-remaining)/reset
    return max(0,deficit/rate-elapsed)


def limits(model,task,content,system,images):
    role = "VISION" if images or "qwen" in model else "LIGHT" if model.split("-")[-1]=="20b" else "REASONING"
    tpm = int(os.getenv("CP_"+role+"_TPM","8000"))
    default = {"VISION":1400,"LIGHT":900,"REASONING":1600}[role]
    limit = int(os.getenv("CP_"+role+"_MAX_OUTPUT",str(default)))
    output = min(limit,{"probe":192,"compare":512,"second-opinion":768}.get(task,limit))
    # Estimate, not billing. Groq's maximum image charge is reserved per frame.
    estimate = math.ceil((len(content.encode())+len(system.encode()))/3.2)+32+2048*images
    output = min(output,tpm-estimate)
    if output < 128:
        raise RuntimeError("Groq context exceeds configured per-model budget. No evidence truncated.")
    return estimate,output,tpm


class Progress:
    def __init__(self):
        self.reset(0)

    def reset(self,total):
        self.total,self.done,self.case = total,0,"-"
        self.start = time.monotonic()

    def show(self,stage,model="-",**fields):
        elapsed=time.monotonic()-self.start
        eta=f"{elapsed*(self.total-self.done)/self.done:.1f}s" if self.done else "estimating"
        info=" ".join(f"{k}={v}" for k,v in fields.items())
        print(f"[{self.done}/{self.total}] case={self.case} stage={stage} model={model} {info} ETA={eta}",flush=True)

    def finish(self,stage,**fields):
        self.done+=1
        self.show(stage,**fields)


progress=Progress()


def compact_data(rows):
    """Encode repeated field names once without dropping observations."""
    if not rows:
        return []
    keys = list(dict.fromkeys(k for row in rows for k in row))
    return dict(columns=keys, rows=[[row.get(k) for k in keys] for row in rows])


def context_size(obj):
    return len(json.dumps(obj,default=str,ensure_ascii=False,separators=(",",":")).encode())
