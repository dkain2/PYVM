"""
migrate_sheet.py -- copies the old Bulk Recipe Stopper sheet ("Workato Monitor - dev-active-recipe") into Workato Ops
Records, in the records recipe_stopper.py reads.

    python3 migrate_sheet.py                       # dry run: counts and a sample, nothing written
    python3 migrate_sheet.py --apply               # write (insert new, update existing by record_id)
    python3 migrate_sheet.py --csv other.csv --apply

Token: WORKATO_API_TOKEN from the environment, else the WORKATO_API_TOKEN line of ~/.zshrc (never printed). Dev only.

EACH SHEET ROW (one per recipe, 11 columns) BECOMES
    When to Stop = never   -> recipe_stop_rule  record_id recipe_stop_rule:dev:<id>  rule never, reason = Comments
    When to Stop = a date  -> recipe_stop_rule  record_id recipe_stop_rule:dev:<id>  rule until <date>
    Operation status = stopped (or already_stopped)
                           -> recipe_stop       record_id recipe_stop:dev:<id>:<Operation datetime date>
    A row can give both (a past keep-until date, then stopped). Every payload also carries the whole sheet row under
    "sheet", with the sheet's own column names, so nothing is lost. Sheet times are Pacific (the old step wrote them in
    America/Los_Angeles without an offset); they are stored as they were and also as UTC ISO times.
Existing rows with the same record_id are updated in place, so running it twice changes nothing.
"""

import argparse
import concurrent.futures
import csv
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
    PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # noqa: BLE001
    from datetime import timedelta
    PACIFIC = timezone(timedelta(hours=-8))

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = "5645ddef-70bc-47d4-8405-f8abcbf4afe0"           # Workato Ops Records (194515, dev)
BASE = "https://data-tables.workato.com/api/v1/tables/" + TABLE
SOURCE = "sheet Workato Monitor - dev-active-recipe (Bulk Recipe Stopper 73183348)"
STOP_STATUSES = ("stopped", "already_stopped")


def token():
    if os.environ.get("WORKATO_API_TOKEN"):
        return os.environ["WORKATO_API_TOKEN"]
    for line in open(os.path.expanduser("~/.zshrc")):
        m = re.match(r'^\s*[Ee]xport\s+WORKATO_API_TOKEN=["\']?([^"\'\s]+)', line)
        if m:
            return m.group(1)
    sys.exit("no WORKATO_API_TOKEN in the environment or ~/.zshrc")


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300]


def pacific_to_utc(text):
    """'2026-07-20T03:47:10' (Pacific, no offset) -> UTC ISO, or '' when it is not a time."""
    text = (text or "").strip()
    if not text:
        return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=PACIFIC)
    return dt.astimezone(timezone.utc).isoformat()


def to_int(text):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def records_from_sheet(path):
    """[(kind, record_id, snapshot_date, taken_at, payload)] for every sheet row."""
    rows = list(csv.reader(open(path, newline="", encoding="utf-8-sig")))
    head = [h.strip() for h in rows[0]]
    out = []
    for raw in rows[1:]:
        if not any(c.strip() for c in raw):
            continue
        row = {h: (raw[i].strip() if i < len(raw) else "") for i, h in enumerate(head)}
        m = re.search(r"recipes/(\d+)", row["Recipe Id"]) or re.match(r"^(\d+)$", row["Recipe Id"])
        if not m:
            print("skipped, no recipe id:", row["Recipe Id"][:60])
            continue
        rid = m.group(1)
        op_utc = pacific_to_utc(row["Operation datetime"])
        op_day = op_utc[:10] or datetime.now(timezone.utc).date().isoformat()
        author = row["Version author email"]
        email = author if "@" in author and not author.lower().endswith("@workato.localhost") else ""
        when = row["When to Stop"]
        if when:
            rule = {"v": 1, "recipe_id": rid, "name": row["Recipe Name"], "source": SOURCE, "set_at": op_utc,
                    "by": {"email": email}, "sheet": row}
            if when.lower() == "never":
                rule.update(rule="never", reason=row["Comments"])
            else:
                day = when[:10]
                rule.update(rule="until", until=day, reason=row["Comments"])
            out.append(("recipe_stop_rule", "recipe_stop_rule:dev:" + rid, op_day, op_utc, rule))
        if row["Operation status"].lower() in STOP_STATUSES:
            last = pacific_to_utc(row["Last run at"])
            stop = {"v": 1, "recipe_id": rid, "name": row["Recipe Name"], "owner": "", "owner_email": email,
                    "idle_days": to_int(row["Running days"]), "last_activity": last[:10], "succeeded": None,
                    "tasks": None, "stopped_at": op_utc, "status": row["Operation status"].lower(),
                    "last_job_started_at": pacific_to_utc(row["Last job started at"]),
                    "slack": {"channel": "", "ts": ""}, "source": SOURCE, "sheet": row}
            out.append(("recipe_stop", "recipe_stop:dev:{}:{}".format(rid, op_day), op_day, op_utc, stop))
    return head, out


def existing_keys(kind):
    """{record_id: $record_id} of the table's rows of this kind."""
    found, tok = {}, ""
    while True:
        body = {"where": {"kind": {"$eq": kind}}, "limit": 200}
        if tok:
            body["continuation_token"] = tok
        st, b = call("POST", "/query", body)
        if st != 200:
            sys.exit("query failed: {} {}".format(st, b))
        cols = [f.get("name") for g in b["schema"] for f in (g if isinstance(g, list) else [g])]
        for row in b["data"]:
            vals = dict(zip(cols, [v for g in row for v in (g if isinstance(g, list) else [g])]))
            if vals.get("record_id"):
                found.setdefault(vals["record_id"], vals["$record_id"])
        tok = b.get("continuation_token")
        if not tok:
            return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=os.path.join(HERE, "Workato Monitor - dev-active-recipe.csv"))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    head, recs = records_from_sheet(args.csv)
    rules = [r for r in recs if r[0] == "recipe_stop_rule"]
    stops = [r for r in recs if r[0] == "recipe_stop"]
    print("sheet columns:", head)
    print("records: {} rules ({} never, {} until a date), {} stops".format(
        len(rules), sum(1 for r in rules if r[4]["rule"] == "never"), sum(1 for r in rules if r[4]["rule"] == "until"),
        len(stops)))
    keys = [r[1] for r in recs]
    dupes = {k for k in keys if keys.count(k) > 1}
    if dupes:
        sys.exit("duplicate record ids: {}".format(sorted(dupes)[:5]))
    have = {}
    for kind in ("recipe_stop_rule", "recipe_stop"):
        have.update(existing_keys(kind))
    print("already in the table: {} of them (will be updated), new: {}".format(
        sum(1 for k in keys if k in have), sum(1 for k in keys if k not in have)))
    sample = next(r for r in recs if r[0] == "recipe_stop")
    print("sample:", sample[1], json.dumps(sample[4])[:400])
    if not args.apply:
        print("dry run: nothing written (add --apply)")
        return

    def write(rec):
        kind, key, day, taken, payload = rec
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
        if len(text) > 9500:
            return "too long: " + key
        doc = {"record_type": kind, "kind": kind, "record_id": key, "env": "dev", "snapshot_date": day,
               "part": 1, "parts": 1, "taken_at": taken or datetime.now(timezone.utc).isoformat(), "payload": text}
        if key in have:
            st, b = call("PUT", "/records/" + have[key], {"document": doc})
            return "updated" if st == 200 else "update {}: {}".format(st, b)
        st, b = call("POST", "/records", {"document": doc})
        return "inserted" if st in (200, 201) else "insert {}: {}".format(st, b)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(write, recs))
    tally = {}
    for r in results:
        tally[r if r in ("inserted", "updated") else "failed"] = tally.get(r if r in ("inserted", "updated") else "failed", 0) + 1
    print("written:", tally)
    for r in results:
        if r not in ("inserted", "updated"):
            print("  ", r)
    after = {}
    for kind in ("recipe_stop_rule", "recipe_stop"):
        after[kind] = len(existing_keys(kind))
    print("rows now in the table by record_id:", after)


if __name__ == "__main__":
    main()
