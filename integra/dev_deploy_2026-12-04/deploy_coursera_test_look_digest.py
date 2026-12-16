"""2026-12-15, Coursera TEST workspace only: pushes integra/responder/responder.py (env = test -> data table
116c07f7-e871-423f-9b79-d0e43ef0072e) into Agent Responder - LF (84355799), folder 36698724.
    COURSERA_WORKATO_TEST_API_TOKEN=... python3 -I deploy_coursera_test_table.py            dry run
    COURSERA_WORKATO_TEST_API_TOKEN=... python3 -I deploy_coursera_test_table.py --apply
    COURSERA_WORKATO_TEST_API_TOKEN=... python3 -I deploy_coursera_test_table.py --rollback
Nothing else in the recipe changes (inputs, mappings, schema)."""
import ast, difflib, json, os, sys, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
RECIPE, FOLDER = 84355799, 36698724
BACKUP = HERE + "/backup/coursera_test_recipe_84355799_before_analysis_scope.json"
TOKEN = os.environ["COURSERA_WORKATO_TEST_API_TOKEN"]


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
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


def put(code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(RECIPE))


def main():
    live = api("GET", "/recipes/{}".format(RECIPE))
    assert live["folder_id"] == FOLDER, live["folder_id"]
    if "--rollback" in sys.argv:
        put(json.load(open(BACKUP))["code"], live["running"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    new = open(SOURCE).read()
    ast.parse(new)
    code = json.loads(live["code"])
    step = python_step(code)
    old = step["input"]["code"]
    changed = [l for l in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
               if l[:1] in "+-" and l[:3] not in ("+++", "---")]
    print("lines changed in the Python source: {}".format(len(changed)))
    print("\n".join(changed[:40]))
    if "--apply" not in sys.argv:
        print("dry run; recipe running:", live["running"])
        return
    json.dump({"id": RECIPE, "code": live["code"]}, open(BACKUP, "w"))
    step["input"]["code"] = new
    put(json.dumps(code), live["running"])
    after = api("GET", "/recipes/{}".format(RECIPE))
    check = python_step(json.loads(after["code"]))["input"]["code"] == new
    print("applied; running: {}; code matches local: {}".format(after["running"], check))


main()
