"""Read-only archive. SQL identifiers come from fixed internal lists."""
import csv
from datetime import date
import re
import sqlite3

from .config import Settings
from .evidence import Evidence, shared_terms, snapshots

REPORTS = {
    "outcome_reports": ("delivery_id", "event"),
    "secondary_reports": ("delivery_id", "metric"),
    "video_segment_metrics": ("delivery_id", "segment_start_ms", "segment_end_ms"),
    "ab_tests": ("comparison_id", "arm_id", "delivery_id"),
}
TABLES = ("ads", "case_scopes", "delivery_report", "ad_limits", *REPORTS)


class Archive:
    def __init__(self, settings=None, *, scored_only=False):
        self.root = (settings or Settings.from_env()).dataset.resolve()
        self.requests = {}
        for name in ("marketing_requests.csv", "sample_marketing_requests.csv"):
            if scored_only and name != "marketing_requests.csv":
                continue
            with (self.root / name).open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    key = row["case_id"]
                    if key in self.requests:
                        raise ValueError("Duplicate request")
                    self.requests[key] = (name, row)
        self.briefs = {}
        for path in sorted((self.root / "campaign_briefs").glob("*.md")):
            text = path.read_text(encoding="utf8")
            key = re.search(r"Campaign ID\*\*\s+\x60([^\x60]+)\x60", text)[1]
            if key in self.briefs:
                raise ValueError("Duplicate campaign brief")
            self.briefs[key] = (path.relative_to(self.root).as_posix(), text)
        self.db = sqlite3.connect(":memory:", uri=True)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA trusted_schema=OFF")
            for table in TABLES:
                uri = (self.root / (table + ".sqlite")).as_uri() + "?mode=ro&immutable=1"
                self.db.execute(f"ATTACH ? AS {table}", (uri,))
            self.db.execute("PRAGMA query_only=ON")
        except Exception:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def asset(self, ref):
        path = (self.root / ref).resolve(strict=True)
        if not path.is_relative_to(self.root / "media") or path.suffix.lower() not in (".jpg", ".mp4"):
            raise ValueError("Invalid creative path")
        return path

    def retrieve(self, case_id):
        filename, source = self.requests[case_id]
        request = source.copy()
        cutoff = date.fromisoformat(request["as_of"])
        if cutoff > date.fromisoformat(request["decision_deadline"]):
            raise ValueError("Cutoff later than decision deadline")
        campaign = request["campaign_id"]
        ev = Evidence(request)
        ev.dataset_root=self.root
        path, text = self.briefs[campaign]
        ev.queries.extend([dict(tool="request", path=filename, case_id=case_id),
                           dict(tool="brief", path=path, campaign_id=campaign)])
        ev.record("request", request, "selected", "decision terms")
        ev.record("brief", dict(campaign_id=campaign, path=path, text=text), "selected", "campaign match")

        def query(table, where, params):
            sql = f"SELECT * FROM {table}.{table} WHERE {where} ORDER BY rowid"
            ev.queries.append(dict(tool=table, sql=sql, params=list(params)))
            return [dict(r) for r in self.db.execute(sql, params)]

        def by(table, column, ids):
            ids = sorted(set(ids))
            return query(table, column + " IN (" + ",".join("?" for _ in ids) + ")", ids) if ids else []

        def resolve(table, rows, keys):
            def record(row, action, reason):
                ev.record(table, row, action, reason)
            if table=="outcome_reports" and re.search(r"latest signed seven-day reconciliation",request["question"],re.I):
                candidates=[]
                for row in rows:
                    if (row["event"]==request["success_event"] and
                            not (row.get("measurement_definition") or "").lower().startswith("signed seven-day reconciliation")):
                        record(row,"excluded","Not a signed seven-day qualification snapshot")
                    else:
                        candidates.append(row)
                rows=candidates
            for row in snapshots(rows, keys, cutoff, record):
                record(row, "selected", "latest applicable revision")

        scopes = query("case_scopes", "case_id=?", [case_id])
        for scope in scopes:
            ev.record("case_scopes", scope, "selected", "eligible" if scope["eligible"] else
                      "historical context only, ineligible")
        scope_ids = [s["scope_id"] for s in scopes]
        deliveries = by("delivery_report", "scope_id", scope_ids)
        # Only an explicitly referenced, unassigned peer may cross the case boundary.
        refs = re.findall(r"\bdelivery_\d+\b", request["question"])
        for d in by("delivery_report", "delivery_id", refs):
            if d["scope_id"] in scope_ids:
                continue
            peer = query("case_scopes", "scope_id=? AND case_id IS NULL", [d["scope_id"]])
            if peer and query("ads", "ad_id=? AND campaign_id=? AND ad_source='peer'",
                              [d["ad_id"], campaign]):
                deliveries.append(d)
                ev.record("case_scopes", peer[0], "selected", "benchmark only")
            else:
                ev.record("delivery_report", d, "excluded", "outside case or unrelated peer")

        visible = []
        for d in deliveries:
            if date.fromisoformat(d["delivery_date"]) > cutoff:
                ev.record("delivery_report", d, "excluded", "future delivery")
            else:
                visible.append(d)
        resolve("ad_limits", by("ad_limits", "scope_id", scope_ids), ("scope_id", "ad_id"))
        ad_ids = [d["ad_id"] for d in visible + ev.current["ad_limits"]]
        for peer in query("ads", "campaign_id=? AND ad_source=?", [campaign, "peer"]):
            if peer["brand"].casefold() in request["question"].casefold():
                ad_ids.append(peer["ad_id"])
        for ad in by("ads", "ad_id", ad_ids):
            if ad["campaign_id"] != campaign:
                raise ValueError("Campaign mismatch")
            ev.record("ads", ad, "selected", ad["ad_source"])
            for index, ref in enumerate(ad["media_path"].splitlines()):
                self.asset(ref)
                ev.queries.append(dict(tool="assets", path=ref, ad_id=ad["ad_id"]))
                ev.record("assets", dict(path=ref, ad_id=ad["ad_id"], index=index),
                          "selected", "local reference only")
        for d in visible:
            ev.record("delivery_report", d, "selected", "delivered by cutoff")
        for table, keys in REPORTS.items():
            resolve(table, by(table, "delivery_id", [d["delivery_id"] for d in visible]), keys)
        ev.queries.append(dict(tool="shared_caps", case_id=case_id, cutoff=cutoff.isoformat()))
        resolve("shared_caps", shared_terms(request["question"], case_id), ("ad_ids",))
        return ev
