"""2026-12-10: the DEV channel-genie "Responder - LF" (83918693) gets the current integra/responder/responder.py, so its
answers use the styled look too. Only the Python step's code changes: the inputs stay, and direct mode stays off because
the recipe passes no direct_genie_handle.
    python3 -I deploy_responder_styled.py [--apply | --rollback]"""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
RECIPE = 83918693
BACKUP = HERE + "/backup/recipe_83918693_before_styled.json"
TOKEN = os.environ["WORKATO_API_TOKEN"]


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


def main():
    live = api("GET", "/recipes/{}".format(RECIPE))
    if "--rollback" in sys.argv:
        put(json.load(open(BACKUP))["code"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    new = open(SOURCE).read()
    ast.parse(new)
    code = json.loads(live["code"])
    step = python_step(code)
    if step["input"]["code"] == new:
        print("already current: v{} running={}".format(live["version_no"], live["running"]))
        return
    step["input"]["code"] = new
    print("live is v{}, running={}".format(live["version_no"], live["running"]))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    if not os.path.exists(BACKUP):
        json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    assert python_step(json.loads(after["code"]))["input"]["code"] == new, "the new code was not saved"
    print("saved as version", after["version_no"], "running:", after["running"])


main()
