"""2026-12-11, DEV "Integra thinking animator" (84281764): a waiting line that keeps moving for about four minutes.
    - the Python step runs three times in a row (input part = 1, 2, 3): Workato cuts one step at 90 s
    - every step has thinking_animator.py as its code
    - slack_bot_token moves to the end of the function's parameters: Workato titles a job with its first
      parameters, and the token was showing in every job title
    python3 -I deploy_animator_parts.py [--apply | --rollback]"""
import copy, json, os, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/thinking_animator.py"
RECIPE = 84281764
BACKUP = HERE + "/backup/recipe_84281764_before_parts.json"
ORDER = ("channel", "ts", "thinking_rotate", "slack_bot_token")
PARTS = 3
TOKEN = os.environ["WORKATO_API_TOKEN"]


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:500]))


def put(code_text):
    api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        api("PUT", "/recipes/{}/start".format(RECIPE))


def ordered(fields):
    by_name = {f["name"]: f for f in fields}
    return [by_name[n] for n in ORDER if n in by_name] + [f for f in fields if f["name"] not in ORDER]


def field(name, parent=False):
    f = {"control_type": "text", "label": name, "name": name, "type": "string", "optional": True,
         "details": {"real_name": name}}
    return dict(f, extends_schema=False, parent=["code_input", "data"]) if parent else f


live = api("GET", "/recipes/{}".format(RECIPE))
if "--rollback" in sys.argv:
    put(json.load(open(BACKUP))["code"])
    sys.exit("rolled back")
code = json.loads(live["code"])
steps = [s for s in code["block"] if s.get("name") == "invoke_custom_py_code"]
first = steps[0]

# the function's parameters, token last
params = ordered(json.loads(code["input"]["parameters_schema_json"]))
code["input"]["parameters_schema_json"] = json.dumps(params)
for group in code.get("extended_output_schema") or []:
    if group.get("name") == "parameters":
        group["properties"] = ordered(group["properties"])

# step 1: the code, a `part` input, the same order
schema = [f for f in ordered(json.loads(first["input"]["code_input"]["schema"])) if f["name"] != "part"]
schema.append(field("part", True))
first["input"]["code_input"]["schema"] = json.dumps(schema)
data = {k: first["input"]["code_input"]["data"][k] for k in ORDER if k in first["input"]["code_input"]["data"]}
first["input"]["code_input"]["data"] = dict(data, part="1")
first["input"]["code"] = open(SOURCE).read()
for group in first.get("extended_input_schema") or []:
    for inner in group.get("properties") or []:
        if inner.get("name") == "data":
            inner["properties"] = [f for f in ordered(inner["properties"]) if f["name"] != "part"] + [field("part", True)]
first["comment"] = "part 1 of {}: the waiting line, about 75 seconds".format(PARTS)

# parts 2 and 3: copies of step 1
blocks = [first]
for part in range(2, PARTS + 1):
    copy_step = copy.deepcopy(first)
    copy_step["as"] = "invoke_custom_py_code_{}".format(uuid.uuid4().hex[:4])
    copy_step["uuid"] = str(uuid.uuid4())
    copy_step["input"]["code_input"]["data"]["part"] = str(part)
    copy_step["comment"] = "part {} of {}: carries on if the answer is not there yet".format(part, PARTS)
    blocks.append(copy_step)
code["block"] = blocks + [s for s in code["block"] if s.get("name") != "invoke_custom_py_code"]
for number, node in enumerate([code] + code["block"]):           # 0, 1, 2, ... or Workato refuses to start it
    node["number"] = number

print("live v{} running={}, python steps now {}".format(live["version_no"], live["running"], len(steps)))
print("parameters:", [f["name"] for f in params])
if "--apply" in sys.argv:
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    shown = json.loads(after["code"])
    py = [s for s in shown["block"] if s.get("name") == "invoke_custom_py_code"]
    print("saved v{} running={} steps={} parts={} code matches={}".format(
        after["version_no"], after["running"], len(py), [s["input"]["code_input"]["data"].get("part") for s in py],
        all(s["input"]["code"] == open(SOURCE).read() for s in py)))
