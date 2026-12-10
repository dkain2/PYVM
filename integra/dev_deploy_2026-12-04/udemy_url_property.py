"""The Responder - LF's udemy_api_url input reads the project property of the same name (dev and prod). The dev property
is created with the built-in address when missing; production's is created by hand (the token cannot).
    python3 -I udemy_url_property.py dev|prod [--apply | --rollback]"""
import json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = sys.argv[1]
RECIPE, TOKEN = {"dev": (84276585, "WORKATO_API_TOKEN"), "prod": (84282524, "WORKATO_PROD_API_TOKEN")}[ENV]
BACKUP = HERE + "/backup/recipe_{}_before_udemy_url_property.json".format(RECIPE)
NAME, DEV_URL = "udemy_api_url", "https://apim.workato.com/businesss387/integra-v1/integra-api"
PILL = "#{_dp('" + json.dumps({"pill_type": "project_property", "property_name": NAME}, separators=(",", ":")) + "')}"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ[TOKEN], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def python_step(code):
    return next(s for s in walk(code) if s.get("name") == "invoke_custom_py_code")


def named(fields, name):
    return next((f for f in fields if f.get("name") == name), None)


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
    put(json.load(open(BACKUP))["code"], live["running"])
    sys.exit("rolled back")
code = json.loads(live["code"])
step = python_step(code)
code_input = step["input"]["code_input"]
schema = json.loads(code_input["schema"])
shown = named(named(step["extended_input_schema"], "code_input")["properties"], "data")["properties"]
for fields in (schema, shown):
    if not named(fields, NAME):
        fields.append({"control_type": "text", "label": NAME, "type": "string", "name": NAME, "optional": True,
                       "extends_schema": False, "details": {"real_name": NAME}, "parent": ["code_input", "data"]})
code_input["data"][NAME] = PILL
code_input["schema"] = json.dumps(schema)
print(ENV, "v{} running={}".format(live["version_no"], live["running"]))
if "--apply" in sys.argv:
    if ENV == "dev" and NAME not in api("GET", "/properties?prefix={}&project_id=18280980".format(NAME)):
        api("POST", "/properties?project_id=18280980", {"properties": {NAME: DEV_URL}})
        print("created dev property")
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    print("saved v{} running={} reads property: {}".format(
        after["version_no"], after["running"], python_step(json.loads(after["code"]))["input"]["code_input"]["data"][NAME] == PILL))
