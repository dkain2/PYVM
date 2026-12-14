"""PRODUCTION Agent Responder - LF (84282524): integra/responder/responder.py, the code only (inputs, mappings and the
trigger's mask_data are kept). Each --apply saves the live recipe to backup/prod_84282524_before_<live version>.json.
    python3 -I push_responder_prod.py [--apply | --rollback <version>]"""
import ast, json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
RECIPE = 84282524
TOKEN = os.environ["WORKATO_PROD_API_TOKEN"]


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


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
    version = sys.argv[sys.argv.index("--rollback") + 1]
    put(json.load(open(HERE + "/backup/prod_84282524_before_v{}.json".format(version)))["code"], live["running"])
    sys.exit("rolled back to v" + version)
source = open(SOURCE).read()
ast.parse(source)
code = json.loads(live["code"])
steps = [s for s in walk(code) if s.get("name") == "invoke_custom_py_code"]
assert len(steps) == 1, len(steps)
steps[0]["input"]["code"] = source
print("live v{} running={} mask={} updated {}".format(live["version_no"], live["running"], code.get("mask_data"),
                                                      live["updated_at"]))
if "--apply" in sys.argv:
    json.dump(live, open(HERE + "/backup/prod_84282524_before_v{}.json".format(live["version_no"]), "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    shown = json.loads(after["code"])
    py = [s for s in walk(shown) if s.get("name") == "invoke_custom_py_code"]
    print("saved v{} running={} mask={} code matches={}".format(after["version_no"], after["running"],
                                                                shown.get("mask_data"), py[0]["input"]["code"] == source))
