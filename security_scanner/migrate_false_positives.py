"""
migrate_false_positives.py -- carries the old scanner's "False Positive" answers into Workato Ops Records, so the new
scanner does not flag those steps again.

Source: workato_governance_unified (data table 125292), row_type = recipe_security, status = False Positive. Those rows
are the copy recipe 74044687 made of the Google Sheet "Check Results" (last copied 2026-08-16). record_key is
"<recipe id>_security_mask_<step number>" with the code's step number, the same number the new scanner keys on.

    python3 migrate_false_positives.py            # dry run: prints what it would write
    python3 migrate_false_positives.py --apply    # writes security_finding rows with status false_positive

Rerun-safe: a step that already has a finding row is left alone. Token: WORKATO_API_TOKEN (environment or ~/.zshrc).
"""

import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import security_scanner as ss  # noqa: E402

GOVERNANCE = "0b863cb1-4712-416b-a9d5-7bf7f2f9b059"


def token():
    if os.environ.get("WORKATO_API_TOKEN"):
        return os.environ["WORKATO_API_TOKEN"]
    for line in open(os.path.expanduser("~/.zshrc")):
        m = re.match(r'^\s*[Ee]xport\s+WORKATO_API_TOKEN=["\']?([^"\'\s]+)', line)
        if m:
            return m.group(1)
    sys.exit("no WORKATO_API_TOKEN")


def query(table, where):
    rows, tok = [], None
    while True:
        p = {"where": where, "limit": 200}
        if tok:
            p["continuation_token"] = tok
        req = urllib.request.Request("https://data-tables.workato.com/api/v1/tables/{}/query".format(table),
                                     data=json.dumps(p).encode(), method="POST",
                                     headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json"})
        body = json.load(urllib.request.urlopen(req, timeout=60))
        rows += ss.decode_rows(body)
        tok = body.get("continuation_token")
        if not tok or not body.get("data"):
            return rows


def main():
    apply = "--apply" in sys.argv
    old = [r for r in query(GOVERNANCE, {"row_type": {"$eq": "recipe_security"}})
           if str(r.get("status") or "").strip().lower() == "false positive"]
    cfg, _ = ss.settings({"workato_api_token": token()})
    ctx = ss.Ctx(cfg, ss.datetime.now(ss.timezone.utc))
    records = ss.Records(ctx)
    if not records.open():
        sys.exit("records table: " + "; ".join(ctx.warnings))
    have = records.findings()
    wrote = 0
    for r in old:
        m = re.match(r"^(\d+)_security_mask_(\d+)$", str(r.get("record_key") or ""))
        if not m:
            print("skip (odd key):", r.get("record_key"))
            continue
        rid, step = m.groups()
        key = ss.finding_key(rid, step)
        if key in have:
            print("keep (already there, {}): {}".format(have[key]["p"].get("status"), key))
            continue
        p = {"v": 1, "recipe_id": rid, "step": step, "ui_step": int(step) + 1, "name": r.get("name") or "",
             "status": "false_positive", "first_seen": str(r.get("created_at") or "")[:10],
             "owner": {"name": r.get("developer_name") or "", "email": r.get("email") or ""},
             "answer": {"by": {"id": "", "name": "old scanner sheet"}, "at": "", "action": "migrated"},
             "source": "governance table 125292 (sheet Check Results, 2026-08-16)"}
        print(("write " if apply else "would write ") + key, "|", p["name"])
        if apply:
            records.write(ss.FINDING, key, p)
            wrote += 1
    print("{} false positive row(s) in the old data, {} written{}".format(len(old), wrote,
                                                                         "" if apply else " (dry run: add --apply)"))


if __name__ == "__main__":
    main()
