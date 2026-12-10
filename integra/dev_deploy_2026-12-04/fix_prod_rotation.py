"""PRODUCTION Orchestrator (84282526): the thinking animator is called unless thinking_rotate is off (it was: only when
exactly on, so a missing property meant no rotation). Only that condition changes.
    python3 -I fix_prod_rotation.py [--apply | --rollback]"""
import json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPE, ANIMATOR = 84282526, 84282587
BACKUP = HERE + "/backup/recipe_84282526_before_rotation_condition.json"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ["WORKATO_PROD_API_TOKEN"],
                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def condition(code):
    """The one condition guarding the animator call."""
    gate = next(s for s in walk(code) if s.get("keyword") == "if" and any(
        str((c.get("input") or {}).get("flow_id")) == str(ANIMATOR) for c in s.get("block") or []))
    found, = gate["input"]["conditions"]
    assert "thinking_rotate" in found["lhs"]
    return found


def put(code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(RECIPE))


live = api("GET", "/recipes/{}".format(RECIPE))
if "--rollback" in sys.argv:
    put(json.load(open(BACKUP))["code"], live["running"])
    sys.exit("rolled back")
assert api("GET", "/recipes/{}".format(ANIMATOR))["running"], "the animator must be running: the call would fail"
code = json.loads(live["code"])
found = condition(code)
print("live v{} running={} now: {} {!r}".format(live["version_no"], live["running"], found["operand"], found["rhs"]))
found.update(operand="not_equals_to", rhs="off")
if "--apply" in sys.argv:
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    now = condition(json.loads(after["code"]))
    print("saved v{} running={} now: {} {!r}".format(after["version_no"], after["running"], now["operand"], now["rhs"]))
