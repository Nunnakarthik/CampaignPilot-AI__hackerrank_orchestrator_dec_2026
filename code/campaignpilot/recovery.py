"""Only verified rows enter the pilot. Failures have no allocation row."""
from .runtime import progress
from .media import save
from .pacing import Pause


def status(report,data):
    try:
        save(report,data)
    except OSError as exc:
        print(f"Status update deferred ({type(exc).__name__}). Checkpoints remain authoritative.",flush=True)


def execute(ids, work, report, *, isolate_models=False, recovered=()):
    results={}
    failures={}
    history=[]
    def persist():
        known=set(results).union(recovered)
        status(report,dict(completed=[k for k in ids if k in known],pending=[k for k in ids if k not in known],
                         unresolved=failures,history=history))
    persist()
    for attempt in (1,2):
        for key in ids:
            if key in results:
                continue
            progress.case=key
            progress.show("pilot" if attempt==1 else "final-retry",attempt=attempt)
            try:
                item=work(key)
            except Pause:
                persist()
                raise
            except OSError as exc:
                persist()
                raise RuntimeError("Execution paused after filesystem error. Resume from checkpoints.") from exc
            except Exception as exc:
                # Do not persist arbitrary exception messages, HTTP bodies or evidence text.
                detail=type(exc).__name__
                if isinstance(exc,RuntimeError) and str(exc).startswith(("Provider ","Groq ","Gemini ","Insufficient ")):
                    detail=str(exc).split(" body=")[0][:320]
                failures[key]=dict(case_id=key,attempt=attempt,error=detail)
                history.append(failures[key])
                progress.show("unresolved",error=detail)
                persist()
                if (not isolate_models and detail.startswith(("Gemini daily","Gemini retry window"))) or detail.startswith(("Groq daily","Insufficient Groq","Provider HTTP 401","Provider HTTP 403")):
                    raise
                continue
            results[key]=item
            failures.pop(key,None)
            progress.finish("pilot",verdict="REVIEW" if item["review"]["issues"] else "schema-validated")
            persist()
        if not failures:
            break
    if failures:
        raise RuntimeError(f"Provider pilot incomplete ({len(failures)} unresolved). See {report}")
    return [results[k]["row"] for k in ids]
