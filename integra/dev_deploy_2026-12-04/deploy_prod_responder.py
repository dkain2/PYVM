"""PRODUCTION direct responder: integra/responder/responder.py into 84282524 (plus the quick_answers input) and
integra/workato_direct_assistant.md into the genie gin-AcckatEG-r3JsXT-CD. The trigger recipe is not touched.
    python3 -I deploy_prod_responder.py [--apply | --rollback]"""
import ast, json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
TEXT = os.path.dirname(HERE) + "/workato_direct_assistant.md"
RECIPE, GENIE = 84282524, "gin-AcckatEG-r3JsXT-CD"
BACKUP, SAVED = HERE + "/backup/prod_84282524_before_crisp.json", HERE + "/backup/prod_direct_genie_before_crisp.txt"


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


def named(fields, name):
    return next((f for f in fields if f.get("name") == name), None)


def python_step(code):
    return next(s for s in walk(code) if s.get("name") == "invoke_custom_py_code")


def put(code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(RECIPE))


live = api("GET", "/recipes/{}".format(RECIPE))
genie = api("GET", "/agentic/genies/" + GENIE)["data"]
if "--rollback" in sys.argv:
    put(json.load(open(BACKUP))["code"], live["running"])
    api("PUT", "/agentic/genies/" + GENIE, {"instructions": open(SAVED).read()})
    sys.exit("rolled back")
source, text = open(SOURCE).read(), open(TEXT).read().rstrip("\n")
ast.parse(source)
code = json.loads(live["code"])
step = python_step(code)
step["input"]["code"] = source
code_input = step["input"]["code_input"]
schema = json.loads(code_input["schema"])
shown = named(named(step["extended_input_schema"], "code_input")["properties"], "data")["properties"]
wanted = named(json.load(open(SCHEMA)), "quick_answers")
for fields in (schema, shown):
    if not named(fields, "quick_answers"):
        fields.append(dict(wanted, parent=["code_input", "data"]))
code_input["schema"] = json.dumps(schema)
before_crisp = open(HERE + "/backup/direct_assistant_before_crisp.txt").read().rstrip("\n")
print("recipe v{} running={} | genie {} chars, state {}, unedited since it was copied: {}".format(
    live["version_no"], live["running"], len(genie["instructions"]), genie["state"],
    genie["instructions"].rstrip("\n") == before_crisp))
if "--apply" in sys.argv:
    json.dump(live, open(BACKUP, "w"))
    open(SAVED, "w").write(genie["instructions"])
    put(json.dumps(code), live["running"])
    api("PUT", "/agentic/genies/" + GENIE, {"instructions": text})
    time.sleep(2)
    after, now = api("GET", "/recipes/{}".format(RECIPE)), api("GET", "/agentic/genies/" + GENIE)["data"]
    print("recipe v{} running={} code matches={} | genie text matches={} state {}".format(
        after["version_no"], after["running"], python_step(json.loads(after["code"]))["input"]["code"] == source,
        now["instructions"].rstrip("\n") == text, now["state"]))
