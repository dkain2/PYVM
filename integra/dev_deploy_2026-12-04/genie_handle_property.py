"""The Orchestrator's ask call reads direct_genie_handle from the project property of the same name (dev and prod).
    python3 -I genie_handle_property.py dev|prod [--apply | --rollback]"""
import json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = sys.argv[1]
RECIPE, TOKEN = {"dev": (84276596, "WORKATO_API_TOKEN"), "prod": (84282526, "WORKATO_PROD_API_TOKEN")}[ENV]
BACKUP = HERE + "/backup/recipe_{}_before_genie_property.json".format(RECIPE)
PILL = "#{_dp('" + json.dumps({"pill_type": "project_property", "property_name": "direct_genie_handle"},
                              separators=(",", ":")) + "')}"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ[TOKEN], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def asks(code):
    return [s["input"]["parameters"] for s in walk(code)
            if "direct_genie_handle" in ((s.get("input") or {}).get("parameters") or {})]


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
code = json.loads(live["code"])
found = asks(code)
assert len(found) == 1, len(found)
print(ENV, "v{} running={} now: {}".format(live["version_no"], live["running"], found[0]["direct_genie_handle"][:90]))
found[0]["direct_genie_handle"] = PILL
if "--apply" in sys.argv:
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    print("saved v{} running={} reads property: {}".format(after["version_no"], after["running"],
                                                          asks(json.loads(after["code"]))[0]["direct_genie_handle"] == PILL))
