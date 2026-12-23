"""Local guarded promotion after an independent offline audit. No provider calls."""
import sys, tempfile, subprocess, json, csv, os, time, re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from main import decision_version,ROOT
from remediate import BASE, STAGE, Archive, digest, save, verify_decision
from campaignpilot.export import verify

def read(path):
    return json.loads(path.read_text(encoding="utf8"))

def promote(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists() and path.read_bytes()==data:return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    for i in range(7):
        try:
            os.replace(f.name,path)
            return
        except PermissionError:
            if i==6:raise
            time.sleep(.05*2**i)

def findings(folder):
    with (folder/"findings.csv").open(encoding="utf-8-sig") as f:
        return sorted((x["case_id"],x["category"],x["severity"]) for x in csv.DictReader(f))

def release():
    hashes=read(BASE/"baseline.json")["sha256"]
    with ZipFile(BASE/"original.zip") as z:
        if any(digest(z.read(k))!=v for k,v in hashes.items()):raise ValueError("Baseline corrupted")
    if findings(BASE/"baseline-recheck")!=findings(Path("phase5/independent-audit")):raise ValueError("Audit regression")
    audit=read(BASE/"staged-audit"/"summary.json")
    raw=(STAGE/"output.csv").read_bytes()
    if (findings(BASE/"staged-audit") or audit["verdicts"].get("FAIL") or
        sum(audit["verdicts"].values())!=500 or digest(raw)!=audit["output_sha256"]):
        raise ValueError("Staged audit required")
    files={}
    index={}
    validation=[]
    revision_root=ROOT/"verified-revisions"/decision_version()
    code=Path("code")
    manifest=read(Path(".cache/creative/manifest.json"))
    with Archive(scored_only=True) as a:
        verify(STAGE/"output.csv",a,list(a.requests))
        if len(a.requests)!=500:raise ValueError("Invalid scored archive")
        for key in a.requests:
            name=digest(key.encode())+".json"
            path=STAGE/"traces"/name
            ev=a.retrieve(key)
            media=[manifest[x["path"]]["sha"] for x in ev.current["assets"]]
            evidence=dict(case=ev.current,media=media,request=ev.request)
            index[digest(json.dumps(evidence,sort_keys=True).encode())]=digest(path.read_bytes())
            item=read(path)
            issues=verify_decision(item["row"],ev,item)
            validation.append(dict(case_id=key,verdict="REVIEW" if issues else "VALIDATED",issues=issues))
            files["evaluation/traces/"+name]=path
    for path in [*code.glob("*.py"),*(code/"campaignpilot").glob("*.py"),code/"requirements.txt",Path("README.md"),code/"visual_review.json",code/"placement_observations.json"]:
        files[path.as_posix()]=path
    for name in ["usage_report.md","evaluation.md"]:
        files["evaluation/"+name]=STAGE/"evaluation"/name
    planned={Path("phase5/full")/p.relative_to(STAGE):p.read_bytes() for p in files.values() if p.is_relative_to(STAGE)}
    planned[Path("phase5/full/output.csv")]=planned[Path("output.csv")]=raw
    planned[Path("phase5/full/validation.json")]=json.dumps(validation,ensure_ascii=False,indent=2).encode()
    with tempfile.TemporaryDirectory() as tmp:
        temp=Path(tmp)
        archive=temp/"code.zip"
        with ZipFile(archive,"x",ZIP_DEFLATED) as z:
            for name,path in files.items():z.write(path,name)
        with ZipFile(archive) as z:
            if z.testzip() or set(files)!=set(z.namelist()):raise ValueError("ZIP verification failed")
            for name in z.namelist():
                if re.search(rb"(?:(?:AIza|gsk_|sk-proj-)[A-Za-z0-9_-]{25,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)",z.read(name)):
                    raise ValueError("Sensitive content detected")
            z.extractall(temp)
        env=dict(os.environ,CP_DATASET=str(Path("dataset").resolve()))
        subprocess.run([sys.executable,"-B","code/remediate.py","--replay"],cwd=tmp,env=env,check=True)
        if (temp/"output.csv").read_bytes()!=raw:raise ValueError("Replay mismatch")
        planned[Path("code.zip")]=archive.read_bytes()
    for path,data in planned.items():
        if path.exists() and digest(path.read_bytes()) not in (hashes.get(path.as_posix()),digest(data)):
            raise ValueError("Unarchived change in "+str(path))
    for path,data in planned.items():
        promote(path,data)
        if path.parent.name=="traces":promote(revision_root/path.name,data)
    save(revision_root/"index.json",index)
    print("Original hashes checked",len(hashes),"clean replay verified",len(index),"ZIP entries",len(files))
    print("CSV",digest(raw),"ZIP",digest(planned[Path("code.zip")]))

if __name__=="__main__":release()
