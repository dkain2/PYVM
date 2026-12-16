"""2026-12-14, PRODUCTION Responder - LF (84282524): maps the step inputs open_thread, recent_runs and period_runs to the project
properties of the same names (prod project 18717207, made by hand = on). Only the inputs and their mappings are added; the live
code is kept as it is.
    python3 -I map_prod_switches.py            dry run
    python3 -I map_prod_switches.py --apply
    python3 -I map_prod_switches.py --apply --names ask_workspace      other inputs (their properties made first)
Rollback: deploy_open_thread_prod.py --rollback <version before> (backup in backup/prod_84282524_before_v<version>.json)."""
import json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
RECIPE, PROJECT = 84282524, 18717207
NAMES = tuple(sys.argv[sys.argv.index("--names") + 1].split(",")) if "--names" in sys.argv else ("open_thread", "recent_runs", "period_runs")
TOKEN = os.environ["WORKATO_PROD_API_TOKEN"]


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        raw = response.read().decode()
        return json.loads(raw) if raw else {}


def python_step(node):
    if node.get("name") == "invoke_custom_py_code":
        return node
    for child in node.get("block") or []:
        found = python_step(child)
        if found:
            return found


def named(fields, name):
    return next((f for f in fields if f.get("name") == name), None)


live = api("GET", "/recipes/{}".format(RECIPE))
assert str(live.get("project_id") or PROJECT) == str(PROJECT)
code = json.loads(live["code"])
step = python_step(code)
for name in NAMES:
    assert name in step["input"]["code"], name                  # the live code knows the input
code_input = step["input"]["code_input"]
schema = json.loads(code_input["schema"])
shown = named(named(step["extended_input_schema"], "code_input")["properties"], "data")["properties"]
wanted = json.load(open(SCHEMA))
for name in NAMES:
    for fields in (schema, shown):
        if not named(fields, name):
            fields.append(dict(named(wanted, name), parent=["code_input", "data"]))
    code_input["data"][name] = "#{_dp('" + json.dumps({"pill_type": "project_property", "property_name": name},
                                                      separators=(",", ":")) + "')}"
print("live v{} running={}".format(live["version_no"], live["running"]))
if "--apply" not in sys.argv:
    print("dry run: nothing written")
    raise SystemExit
json.dump(live, open(HERE + "/backup/prod_84282524_before_v{}.json".format(live["version_no"]), "w"))
if live["running"]:
    api("PUT", "/recipes/{}/stop".format(RECIPE))
try:
    api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": json.dumps(code)}})
finally:
    if live["running"]:
        api("PUT", "/recipes/{}/start".format(RECIPE))
time.sleep(2)
after = api("GET", "/recipes/{}".format(RECIPE))
data = python_step(json.loads(after["code"]))["input"]["code_input"]["data"]
print("saved v{} running={} mapped={}".format(after["version_no"], after["running"],
                                              {n: "project_property" in str(data.get(n)) for n in NAMES}))
