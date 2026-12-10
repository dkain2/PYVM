"""2026-12-10: columns on the DEV Integra data table for a usage dashboard (the user's ask). Every existing column is
sent back WITH its field_id (a PUT without them would give them new ids and lose the data). The schema before the change
is saved in backup/.   python3 -I add_person_columns.py [--apply]"""
import json, os, sys, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = "6d53d2dd-c00d-4130-aa1c-b0cbfdcc484c"
NEW = (("job_title", "string"), ("display_name", "string"), ("slack_handle", "string"), ("timezone", "string"),
       ("account_type", "string"), ("slack_team_id", "string"), ("avatar_url", "string"), ("question_count", "integer"),
       ("first_seen_at", "date_time"), ("last_asked_in", "string"))


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ["WORKATO_API_TOKEN"],
                                              "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:500]))


table = api("GET", "/data_tables/" + TABLE)["data"]
have = {f["name"] for f in table["schema"]}
added = [{"type": kind, "name": name, "optional": True} for name, kind in NEW if name not in have]   # Workato assigns ids
print("existing columns:", len(have), "| to add:", [f["name"] for f in added])
if added and "--apply" in sys.argv:
    backup = HERE + "/backup/integra_table_schema_before_person_columns.json"
    if not os.path.exists(backup):
        json.dump(table, open(backup, "w"), indent=1)
    api("PUT", "/data_tables/" + TABLE, {"schema": table["schema"] + added})
    after = api("GET", "/data_tables/" + TABLE)["data"]["schema"]
    ids = {f["name"]: f["field_id"] for f in after}
    print("existing ids unchanged:", all(ids.get(f["name"]) == f["field_id"] for f in table["schema"]))
    for f in added:
        print('    "{}": "{}",'.format(f["name"], ids.get(f["name"])))
