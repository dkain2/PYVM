"""Push integra/responder/responder.py to the DEV direct responder (84276585): the code only.
    python3 -I push_responder_dev.py [--apply | --rollback]"""
import ast, json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
RECIPE = 84276585
BACKUP = HERE + "/backup/recipe_84276585_before_last_push.json"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ["WORKATO_API_TOKEN"],
                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


def python_step(node):
    if node.get("name") == "invoke_custom_py_code":
        return node
    for child in node.get("block") or []:
        found = python_step(child)
        if found:
            return found


def put(code_text):
    api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        api("PUT", "/recipes/{}/start".format(RECIPE))


live = api("GET", "/recipes/{}".format(RECIPE))
if "--rollback" in sys.argv:
    put(json.load(open(BACKUP))["code"])
    sys.exit("rolled back")
ast.parse(open(SOURCE).read())
code = json.loads(live["code"])
python_step(code)["input"]["code"] = open(SOURCE).read()
print("live v{} running={}".format(live["version_no"], live["running"]))
if "--apply" in sys.argv:
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    print("saved v{} running={} code matches={}".format(
        after["version_no"], after["running"], python_step(json.loads(after["code"]))["input"]["code"] == open(SOURCE).read()))
