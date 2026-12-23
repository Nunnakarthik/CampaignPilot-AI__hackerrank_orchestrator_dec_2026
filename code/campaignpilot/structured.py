"""Provider shape constraints complement local verification of actual evidence."""
import json


class EvidenceError(ValueError):
    """Only static, developer-defined reason codes belong here."""


def obj(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def array(item):
    return dict(type="array", items=item)


def string(values=()):
    return dict(type="string", enum=list(values)) if values else dict(type="string")


def response_format(model, task, data):
    fallback = dict(type="json_object")
    if not model.startswith("gemini-") and model not in ("openai/gpt-oss-20b","openai/gpt-oss-120b","qwen/qwen3.8-27b"):
        return fallback
    text=string()
    strings=array(text)
    if task=="plan":
        rec=obj(ad=string(data.get("targets",[])),element=text,change=text,reference=string(data.get("reference_ids",{})),reason=text)
        schema=obj(rationale=text,sources=array(string(data.get("allowed_sources",[]))),issues=strings,
                   recommendation=dict(anyOf=[rec,dict(type="null")]))
    elif task=="route":
        flag=dict(type="boolean")
        source=string(data.get("sources",{}))
        schema=obj(requirements=array(source if data.get("source_ids_only") else obj(source=source,quote=text)),
                   inspect=array(string(data.get("ads",{}))),needs_test=flag,needs_creative=flag,
                   deadline=(string(["none",*data["readout_dates"]]) if "readout_dates" in data
                             else dict(type=["string","null"])))
    elif task=="vision":
        schema=obj(observations=array(obj(ms=dict(type="integer",enum=data["timestamps"]),
                   field=string(data["fields"]),detail=text)),hypotheses=strings,uncertainty=strings)
    elif task in ("compare","second-opinion"):
        schema=obj(verdict=string(["supported","conflict","uncertain"]),reason=text)
    elif task=="probe":
        schema=obj(minimum=dict(type="integer"),decision=string(["fund","defer"]))
    else:
        return fallback
    return dict(type="json_schema",json_schema=dict(name=task.replace("-","_"),strict=True,schema=schema))


def parse(content,event):
    # Only remove a complete enclosing Markdown fence. Never infer missing values.
    text=content.strip()
    if text.startswith(("```json\n","```\n")) and text.endswith("```"):
        text=text.split("\n",1)[1][:-3]
        event["repair"]="removed_fence"
    raw=json.loads(text)
    if not isinstance(raw,dict):
        raise ValueError("Expected object")
    return raw
