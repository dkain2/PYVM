"""2026-12-16, PRODUCTION Agent Responder - LF (84282524): the look fixes and the Udemy failure digest. Pushes integra/responder/responder.py to
production and adds the step inputs `heading_marks` and `udemy_digest` (blank = on, so no property or mapping is
needed; `inline_code` is an existing input, blank = names now). To switch one off later: make a dev property of that name
and map it, as the other switches.
    python3 -I deploy_look_digest_prod.py             dry run: reads, checks, writes nothing
    python3 -I deploy_look_digest_prod.py --apply
    python3 -I deploy_look_digest_prod.py --rollback  the recipe code as it was"""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
RECIPE, PROJECT = 84282524, 18717207
NAMES = ("heading_marks", "udemy_digest", "analysis_scope")
BACKUP = HERE + "/backup/prod_84282524_before_look_digest_v{}.json"
TOKEN = os.environ["WORKATO_PROD_API_TOKEN"]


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
    for name in NAMES:
        wanted = named(json.load(open(SCHEMA)), name)
        for fields in (schema, shown):
            if not named(fields, name):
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
    assert str(live.get("project_id") or PROJECT) == str(PROJECT), live.get("project_id")     # the prod project, never dev
    if "--rollback" in sys.argv:
        version = sys.argv[sys.argv.index("--rollback") + 1]
        put(json.load(open(BACKUP.format(version)))["code"], live["running"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    ast.parse(open(SOURCE).read())
    code = json.loads(live["code"])
    change(code)
    old = python_step(json.loads(live["code"]))["input"]["code"]
    import difflib
    changed = [l for l in difflib.unified_diff(old.splitlines(), open(SOURCE).read().splitlines(), lineterm="", n=0)
               if l[:1] in "+-" and l[:3] not in ("+++", "---")]
    print("live is v{}, running={}, python lines changed: {}".format(live["version_no"], live["running"], len(changed)))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    json.dump(live, open(BACKUP.format(live["version_no"]), "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    step = python_step(json.loads(after["code"]))
    inputs = [f["name"] for f in json.loads(step["input"]["code_input"]["schema"])]
    print("now v{}, running={}, code matches={}, inputs present={}".format(
        after["version_no"], after["running"], step["input"]["code"] == open(SOURCE).read(),
        all(n in inputs for n in NAMES)))


main()
