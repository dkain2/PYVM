"""2026-12-15, DEV only: system logos in front of the sentence (no strip at the top), :netsuite3: and :s3:.
Pushes integra/responder/responder.py to the DEV direct responder (84276585) and adds the step input `system_icons`
(schema only: blank = line, so no project property is needed; create one named system_icons = top to bring the old row back).
    python3 -I deploy_system_icons.py                  dry run: reads, checks, writes nothing
    python3 -I deploy_system_icons.py --apply
    python3 -I deploy_system_icons.py --rollback       the recipe code as it was (backup/recipe_84276585_before_system_icons.json)"""
import ast, difflib, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
RECIPE, FOLDER = 84276585, 36633115
NAME = "system_icons"
BACKUP = HERE + "/backup/recipe_84276585_before_system_icons.json"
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


def named(fields, name):
    return next((f for f in fields if f.get("name") == name), None)


def change(code):
    step = python_step(code)
    step["input"]["code"] = open(SOURCE).read()
    code_input = step["input"]["code_input"]
    schema = json.loads(code_input["schema"])
    shown = named(named(step["extended_input_schema"], "code_input")["properties"], "data")["properties"]
    wanted = named(json.load(open(SCHEMA)), NAME)
    for fields in (schema, shown):
        if not named(fields, NAME):
            fields.append(dict(wanted, parent=["code_input", "data"]))
    code_input["schema"] = json.dumps(schema)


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
    assert live["folder_id"] == FOLDER, live["folder_id"]            # the DEV direct responder, never prod
    if "--rollback" in sys.argv:
        put(json.load(open(BACKUP))["code"], live["running"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    ast.parse(open(SOURCE).read())
    code = json.loads(live["code"])
    old = python_step(code)["input"]["code"]
    change(code)
    new = python_step(code)["input"]["code"]
    changed = sum(1 for l in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
                  if l[:1] in "+-" and l[:3] not in ("+++", "---"))
    print("live is v{}, running={}; {} changed lines against live code; input {} {}".format(
        live["version_no"], live["running"], changed, NAME,
        "already there" if named(json.loads(python_step(json.loads(live["code"]))["input"]["code_input"]["schema"]), NAME) else "will be added"))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    step = python_step(json.loads(after["code"]))
    print("now v{}, running={}, code matches={}, input in schema={}".format(
        after["version_no"], after["running"], step["input"]["code"] == open(SOURCE).read(),
        bool(named(json.loads(step["input"]["code_input"]["schema"]), NAME))))


main()
