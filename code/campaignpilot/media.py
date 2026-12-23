"""Local media index. Decode native PTS before making any frame selections."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import tempfile
import time
import json
from pathlib import Path
import os
import av

CACHE = Path(".cache/creative")
VERSION = "pts-v1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",newline="\n",dir=path.parent,
                prefix="."+path.name+".",suffix=".tmp",delete=False) as stream:
            tmp=Path(stream.name)
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        for n in range(7):
            try:
                tmp.replace(path)
                return
            except OSError as exc:
                if n==6 or not (isinstance(exc,PermissionError) or getattr(exc,"winerror",0) in (5,32,33)):
                    raise
                time.sleep(.05*2**n)
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def jpeg(frame, width=640):
    w = min(width, frame.width)//2*2
    h = max(2,round(frame.height*w/frame.width/2)*2)
    codec = av.CodecContext.create("mjpeg","w")
    codec.width,codec.height,codec.pix_fmt = w,h,"yuvj420p"
    codec.time_base = __import__("fractions").Fraction(1,25)
    return bytes(codec.encode(frame.reformat(w,h,"yuvj420p"))[0])


def scan(path):
    sha = digest(path.read_bytes())
    folder = CACHE/VERSION/sha
    index = folder/"index.json"
    if index.exists():
        row = json.loads(index.read_text())
        if all((folder/f"{t}.jpg").exists() for t in row["frames"]):
            return row
    folder.mkdir(parents=True,exist_ok=True)
    with av.open(str(path)) as stream:
        video = stream.streams.video[0]
        still = path.suffix.lower()==".jpg"
        length = 0 if still else round(video.duration*video.time_base*1000)
        row = dict(sha=sha, duration_ms=length, audio_track=bool(stream.streams.audio),
                   audio_reviewed=False, frames=[], changes=[], decoded=0)
        prev = None
        for f in stream.decode(video=0):
            t = 0 if still else round(f.pts*f.time_base*1000)
            row["decoded"] += 1
            if not still:
                tiny = f.reformat(32,18,"gray").planes[0]
                pixels = bytes(tiny)
                if prev is not None and sum(abs(a-b) for a,b in zip(pixels,prev))/len(pixels)>32:
                    row["changes"].append(t)
                prev = pixels
            if not row["frames"] or t-row["frames"][-1]>=500 or t in row["changes"]:
                row["frames"].append(t)
                (folder/f"{t}.jpg").write_bytes(jpeg(f))
        if not row["frames"]:
            raise ValueError("No video frames")
    save(index,row)
    return row


def frame(row,t):
    return (CACHE/VERSION/row["sha"]/f"{t}.jpg").read_bytes()


def window(row,start=0,end=None,limit=8):
    ts = [t for t in row["frames"] if t>=start and (end is None or t<end)]
    if len(ts)<=limit:
        return ts
    return [ts[round(j*(len(ts)-1)/(limit-1))] for j in range(limit)]


def inventory(root):
    paths = sorted(p for p in (root/"media").rglob("*") if p.suffix.lower() in (".jpg",".mp4"))
    def inspect(path):
        try:
            return scan(path)
        except Exception as exc:
            return dict(error=type(exc).__name__)
    with ThreadPoolExecutor(max_workers=2) as executor:
        result = {p.relative_to(root).as_posix():r for p,r in zip(paths,executor.map(inspect,paths))}
    save(CACHE/"manifest.json",result)
    return result


if __name__=="__main__":
    from .config import Settings
    rows = inventory(Settings.from_env().dataset)
    print(len(rows),sum(r.get("decoded",0) for r in rows.values()),[v for v in rows.values() if "error" in v])
