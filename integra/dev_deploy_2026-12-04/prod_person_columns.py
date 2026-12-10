"""2026-12-10: the 10 person columns on the PRODUCTION Integra table, Production assigns its own field_ids
(responder.py keeps them in PROD_COLUMNS). Existing columns are sent back with their own ids.   python3 -I prod_person_columns.py [--apply]"""
import json, os, sys, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
DEV, PROD = "6d53d2dd-c00d-4130-aa1c-b0cbfdcc484c", "0f600474-b13e-46d8-b9c2-6429483ea212"


def api(token, method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ[token], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:500]))


dev = api("WORKATO_API_TOKEN", "GET", "/data_tables/" + DEV)["data"]["schema"]
table = api("WORKATO_PROD_API_TOKEN", "GET", "/data_tables/" + PROD)["data"]
have = {f["name"] for f in table["schema"]}
added = [{k: f[k] for k in ("type", "name", "optional")} for f in dev if f["name"] not in have]
print("existing:", len(have), "| to add:", [f["name"] for f in added])
if added and "--apply" in sys.argv:
    backup = HERE + "/backup/prod_integra_table_schema_before_person_columns.json"
    if not os.path.exists(backup):
        json.dump(table, open(backup, "w"), indent=1)
    api("WORKATO_PROD_API_TOKEN", "PUT", "/data_tables/" + PROD, {"schema": table["schema"] + added})
    ids = {f["name"]: f["field_id"] for f in api("WORKATO_PROD_API_TOKEN", "GET", "/data_tables/" + PROD)["data"]["schema"]}
    print("existing ids unchanged:", all(ids.get(f["name"]) == f["field_id"] for f in table["schema"]))
    for f in added:
        print('    "{}": "{}",'.format(f["name"], ids.get(f["name"])))
