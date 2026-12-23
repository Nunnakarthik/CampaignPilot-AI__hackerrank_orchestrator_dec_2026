"""Generate preliminary decisions only for the supplied samples."""
import json
from pathlib import Path
from campaignpilot.store import Archive
from campaignpilot.planner import decide

if __name__ == "__main__":
    with Archive() as archive:
        results = [decide(archive.retrieve(k)) for k, (name, _) in archive.requests.items()
                   if name == "sample_marketing_requests.csv"]
    Path("phase3-decisions.json").write_text(json.dumps(results, default=str, indent=2),
                                              encoding="utf8", newline="\n")
