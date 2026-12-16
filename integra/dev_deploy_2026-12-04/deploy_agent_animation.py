"""2026-12-14, DEV only: Slack's own agent animation behind a project property. Pushes integra/responder/responder.py to the
DEV direct responder (84276585), adds the step input `agent_animation`, maps it to the project property of the same name and
creates that property (dev project 18280980) with the value given by --value (on by default here, so it can be tried).
    python3 -I deploy_agent_animation.py                  dry run: reads, checks, writes nothing
    python3 -I deploy_agent_animation.py --apply [--value off]
    python3 -I deploy_agent_animation.py --rollback       the recipe code as it was (the property is left; unmapped it does nothing)
To switch it afterwards: change the property `agent_animation` in the dev project (on | off), no push needed."""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
RECIPE, PROJECT, FOLDER = 84276585, 18280980, 36633115
NAME = "agent_animation"
BACKUP = HERE + "/backup/recipe_84276585_before_agent_animation.json"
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
    code_input["data"][NAME] = ("#{_dp('" + json.dumps({"pill_type": "project_property", "property_name": NAME},
                                                       separators=(",", ":")) + "')}")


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
    value = sys.argv[sys.argv.index("--value") + 1] if "--value" in sys.argv else "on"
    assert value in ("on", "off"), value
    ast.parse(open(SOURCE).read())
    code = json.loads(live["code"])
    change(code)
    have = NAME in api("GET", "/properties?prefix={}&project_id={}".format(NAME, PROJECT))
    print("live is v{}, running={}; property {} {}".format(live["version_no"], live["running"], NAME,
                                                           "exists" if have else "will be created = " + value))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    if not have:
        api("POST", "/properties?project_id={}".format(PROJECT), {"properties": {NAME: value}})
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    step = python_step(json.loads(after["code"]))
    print("now v{}, running={}, code matches={}, input mapped={}, property={}".format(
        after["version_no"], after["running"], step["input"]["code"] == open(SOURCE).read(),
        "project_property" in str(step["input"]["code_input"]["data"].get(NAME)),
        api("GET", "/properties?prefix={}&project_id={}".format(NAME, PROJECT))))


main()
