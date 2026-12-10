"""2026-12-10: Udemy's Workato for the DEV direct responder (84276585). Pushes integra/responder/responder.py and maps
the step input udemy_api_key to the project property of the same name. The property is created with a placeholder when
it is missing (never overwritten): until the real api-token is put in it, nothing about Udemy shows.
    python3 -I deploy_udemy.py [--apply | --rollback]"""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
RECIPE = 84276585
PROJECT = 18280980                                    # Integra, dev
PROPERTY = "udemy_api_key"
PROPERTIES = (PROPERTY, "udemy_workato_key", "thinking_rotate")           # the endpoint's api-token, and a Workato token for job lookup
BACKUP = HERE + "/backup/recipe_84276585_before_udemy.json"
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
    for name in PROPERTIES:
        for fields in (schema, shown):
            if not named(fields, name):
                fields.append({"control_type": "text", "label": name, "type": "string", "name": name, "optional": True,
                               "extends_schema": False, "details": {"real_name": name}, "parent": ["code_input", "data"]})
        code_input["data"][name] = ("#{_dp('" + json.dumps({"pill_type": "project_property", "property_name": name},
                                                           separators=(",", ":")) + "')}")
    code_input["schema"] = json.dumps(schema)


def put(code_text):
    api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        api("PUT", "/recipes/{}/start".format(RECIPE))


def main():
    live = api("GET", "/recipes/{}".format(RECIPE))
    assert live["folder_id"] == 36633115, live["folder_id"]
    if "--rollback" in sys.argv:
        put(json.load(open(BACKUP))["code"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    ast.parse(open(SOURCE).read())
    code = json.loads(live["code"])
    change(code)
    exists = PROPERTY in api("GET", "/properties?prefix={}&project_id={}".format(PROPERTY, PROJECT))
    print("live is v{}, running={}, property {}".format(live["version_no"], live["running"],
                                                        "exists" if exists else "missing"))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    for name in PROPERTIES:                  # never overwritten
        if name not in api("GET", "/properties?prefix={}&project_id={}".format(name, PROJECT)):
            api("POST", "/properties?project_id={}".format(PROJECT), {"properties": {name: "paste-token-here"}})
            print("created project property", name)
    if not os.path.exists(BACKUP):
        json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    saved = python_step(json.loads(after["code"]))["input"]
    assert saved["code"] == open(SOURCE).read() and PROPERTY in saved["code_input"]["data"], "not saved"
    print("saved as version", after["version_no"], "running:", after["running"])


main()
