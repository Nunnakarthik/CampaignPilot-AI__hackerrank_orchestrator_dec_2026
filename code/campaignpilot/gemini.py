"""Native Gemini generateContent wire protocol. Never put credentials in URLs."""
import base64
import io
import json
import re
from urllib.error import HTTPError,URLError

import httpx

from .runtime import seconds
from .structured import response_format

BASE="https://generativelanguage.googleapis.com/v1beta/models/"


def endpoint(model):
    if not re.fullmatch(r"gemini-[A-Za-z0-9._-]+",model):
        raise RuntimeError("Gemini invalid model identifier")
    return BASE+model+":generateContent"


def request(model,task,data,system,content,images):
    cap={"probe":1024,"route":2048,"compare":1536,"vision":4096,"plan":4096}.get(task,2048)
    generation=dict(responseMimeType="application/json",maxOutputTokens=cap)
    if model=="gemini-3.5-flash-lite" and task in ("route","plan","compare","vision","second-opinion"):
        generation["thinkingConfig"]={"thinkingLevel":"MINIMAL"}
        cap={"route":768,"plan":1536,"compare":512,"vision":2048,"second-opinion":768}[task]
        generation["maxOutputTokens"]=cap
    if task in ("smoke-json","smoke-reason","smoke-image"):
        cap={"smoke-json":128,"smoke-reason":384,"smoke-image":256}[task]
        generation["maxOutputTokens"]=cap
        kind="string" if task=="smoke-image" else "integer"
        generation["responseJsonSchema"]=dict(type="object",properties={"answer":dict(type=kind)},
                                               required=["answer"],additionalProperties=False)
    if task in ("batch-route","batch-plan"):
        from .structured import obj as object_schema
        stage=task.removeprefix("batch-")
        generation["responseJsonSchema"]=object_schema(**{
            key:response_format(model,stage,row)["json_schema"]["schema"] for key,row in data.items()})
        cap=len(data)*(512 if stage=="route" else 1536)
        generation.update(maxOutputTokens=cap,thinkingConfig={"thinkingLevel":"MINIMAL"})
    fmt=response_format(model,task,data)
    if "json_schema" in fmt:
        generation["responseJsonSchema"]=fmt["json_schema"]["schema"]
    parts=[dict(text=content)]
    for image in images:
        parts.append(dict(inlineData=dict(mimeType="image/jpeg",data=base64.b64encode(image).decode())))
    obj=dict(systemInstruction=dict(parts=[dict(text=system)]),contents=[dict(role="user",parts=parts)],
             generationConfig=generation)
    return json.dumps(obj,sort_keys=True).encode(),cap


def post(provider,body):
    cfg=provider.settings
    url=endpoint(cfg.model)
    if not cfg.api_key:
        raise RuntimeError("Gemini credentials unavailable")
    try:
        r=httpx.post(url,content=body,timeout=cfg.timeout,follow_redirects=False,
                     headers={"x-goog-api-key":cfg.api_key.strip(),"Content-Type":"application/json"})
    except httpx.RequestError:
        raise URLError("Gemini transport failure") from None
    provider.http_status=r.status_code
    if not r.is_success:
        try:
            err=r.json().get("error",{})
            details=err.get("details",[])
            delay=max([seconds(r.headers.get("retry-after",0))]+
                      [seconds(d.get("retryDelay",0)) for d in details])
            daily=bool(re.search(r"per[ _-]?day|daily (?:quota|limit)|\brpd\b|\btpd\b",json.dumps(err),re.I))
            code=err.get("status","UNKNOWN")
            if r.status_code==429:
                # Keep quota identifiers only, never server messages or project identifiers.
                ids=[v.get("quotaId","") for d in details for v in d.get("violations",[])
                     if isinstance(v,dict)]
                provider.quota={"daily":daily,"retry_seconds":delay,"quota_ids":[i for i in ids
                    if isinstance(i,str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{1,120}",i)]}
        except (ValueError,AttributeError,TypeError):
            delay,daily,code=0,False,"UNKNOWN"
        headers=httpx.Headers({"Retry-After":str(delay)})
        if daily:
            headers["x-cp-daily"]="1"
        safe=json.dumps(dict(error=dict(code=code if isinstance(code,str) and re.fullmatch("[A-Z_]+",code) else "UNKNOWN"))).encode()
        raise HTTPError(url,r.status_code,"Gemini HTTP error",headers,io.BytesIO(safe))
    raw=r.json()
    meta=raw.get("usageMetadata",{})
    candidate=(raw.get("candidates") or [{}])[0]
    parts=candidate.get("content",{}).get("parts",[])
    text="".join(p.get("text","") for p in parts if not p.get("thought"))
    finish=candidate.get("finishReason") or raw.get("promptFeedback",{}).get("blockReason","UNKNOWN")
    prompt=meta.get("promptTokenCount")
    total=meta.get("totalTokenCount")
    output=meta.get("candidatesTokenCount")
    if isinstance(output,int):
        output+=meta.get("thoughtsTokenCount",0)
    elif isinstance(prompt,int) and isinstance(total,int):
        output=total-prompt
    usage=dict(prompt_tokens=prompt,completion_tokens=output,total_tokens=total,
               prompt_tokens_details=dict(cached_tokens=meta.get("cachedContentTokenCount",0)))
    return dict(model=raw.get("modelVersion",cfg.model),usage=usage,
                metadata={k:v for k,v in meta.items() if k.endswith("TokenCount") and type(v)==int},
                choices=[dict(message=dict(content=text),finish_reason=finish)])
