"""Push integra/responder/thinking_animator.py to the DEV "Integra thinking animator" (84281764): the code only.
    python3 -I push_animator_dev.py [--apply | --rollback]"""
import ast, json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/thinking_animator.py"
RECIPE = 84281764
BACKUP = HERE + "/backup/recipe_84281764_before_last_push.json"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ["WORKATO_API_TOKEN"],
                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


def python_steps(node):
    """Every Python step: the animator runs the same code in three (deploy_animator_parts.py)."""
    found = [node] if node.get("name") == "invoke_custom_py_code" else []
    for child in node.get("block") or []:
        found += python_steps(child)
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
for step in python_steps(code):
    step["input"]["code"] = open(SOURCE).read()
print("live v{} running={}".format(live["version_no"], live["running"]))
if "--apply" in sys.argv:
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    steps = python_steps(json.loads(after["code"]))
    print("saved v{} running={} python steps={} code matches={}".format(
        after["version_no"], after["running"], len(steps), all(s["input"]["code"] == open(SOURCE).read() for s in steps)))
