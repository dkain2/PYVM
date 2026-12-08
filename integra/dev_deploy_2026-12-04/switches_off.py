"""Turn the Python logic OFF on the DEV console recipe (builder - LF, 83173222): blank the five switches, so everything
runs the old Integra-only way. The code is not touched. Turn back on with --on (the values dev had).
    python3 -I switches_off.py            dry run
    python3 -I switches_off.py --apply    blank them (stop, update, read back, start)
    python3 -I switches_off.py --on       put python / python / smart / old / on back
    python3 -I switches_off.py --digest   only plan_digest = on, the other four blank (2026-12-08)
    python3 -I switches_off.py --build    python / python / smart / blank / on: Python builds skills and the genie,
                                          unique_names stays blank (2026-12-08)"""
import json, os, sys, time, urllib.error, urllib.request

RECIPE = 83173222
TOKEN = os.environ["WORKATO_API_TOKEN"]
ON = {"skill_builder": "python", "genie_creator": "python", "integra_retry": "smart", "unique_names": "old", "plan_digest": "on"}
WANT = {k: "" for k in ON} if "--on" not in sys.argv else ON
if "--digest" in sys.argv:
    WANT = dict({k: "" for k in ON}, plan_digest="on")
if "--build" in sys.argv:
    WANT = dict(ON, unique_names="")


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = response.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:300]))


def step(node):
    if node.get("provider") == "py_eval" and node.get("name") == "invoke_custom_py_code":
        return node
    for child in node.get("block") or []:
        found = step(child)
        if found:
            return found


live = api("GET", "/recipes/{}".format(RECIPE))
code = json.loads(live["code"])
node = step(code)
data = node["input"]["code_input"]["data"]
print("live is v{}; now:".format(live["version_no"]), {k: data.get(k) for k in ON})
if not {"--apply", "--on", "--digest", "--build"} & set(sys.argv):
    print("dry run: nothing written")
    raise SystemExit
before_code = node["input"]["code"]
data.update(WANT)
api("PUT", "/recipes/{}/stop".format(RECIPE))
error = None
try:
    api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": json.dumps(code)}})
    after = api("GET", "/recipes/{}".format(RECIPE))
    got = step(json.loads(after["code"]))
    assert got["input"]["code"] == before_code, "the code changed"
    assert {k: got["input"]["code_input"]["data"].get(k) for k in ON} == WANT, "the switches did not take"
    print("saved as version", after["version_no"], "switches:", WANT)
except BaseException as exc:                                                    # noqa: BLE001
    error = exc
finally:
    api("PUT", "/recipes/{}/start".format(RECIPE))
time.sleep(2)
print("running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
if error:
    raise SystemExit("FAILED: {!r} (the recipe was started again)".format(error))
