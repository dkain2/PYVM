"""2026-12-11, PRODUCTION (the user: "push to prod"): the direct responder's day of dev work.
    - Agent Responder - LF 84282524: integra/responder/responder.py (= dev 84276585 v63), trigger mask_data on
    - Integra thinking animator 84282587: thinking_animator.py in three Python steps (part 1, 2, 3; = dev 84281764),
      slack_bot_token last of the parameters (job titles showed it), trigger mask_data on
    Not touched: the Orchestrator 84282526 and the genie gin-AcckatEG-r3JsXT-CD (both already equal dev), Main
    84282527, the thinking_rotate property.
    python3 -I deploy_prod_2026-12-11.py [--apply | --rollback]"""
import ast, copy, json, os, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
RESPONDER_SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
ANIMATOR_SOURCE = os.path.dirname(HERE) + "/responder/thinking_animator.py"
RESPONDER, ANIMATOR = 84282524, 84282587
BACKUPS = {RESPONDER: HERE + "/backup/prod_84282524_before_2026-12-11.json",
           ANIMATOR: HERE + "/backup/prod_84282587_before_2026-12-11.json"}
ORDER = ("channel", "ts", "thinking_rotate", "slack_bot_token")
PARTS = 3
TOKEN = os.environ["WORKATO_PROD_API_TOKEN"]


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:500]))


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def put(recipe, code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(recipe))
    try:
        api("PUT", "/recipes/{}".format(recipe), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(recipe))


def ordered(fields):
    by_name = {f["name"]: f for f in fields}
    return [by_name[n] for n in ORDER if n in by_name] + [f for f in fields if f["name"] not in ORDER]


def field(name, parent=False):
    f = {"control_type": "text", "label": name, "name": name, "type": "string", "optional": True,
         "details": {"real_name": name}}
    return dict(f, extends_schema=False, parent=["code_input", "data"]) if parent else f


def responder_code(live):
    source = open(RESPONDER_SOURCE).read()
    ast.parse(source)
    code = json.loads(live["code"])
    steps = [s for s in walk(code) if s.get("name") == "invoke_custom_py_code"]
    assert len(steps) == 1, len(steps)
    steps[0]["input"]["code"] = source
    code["mask_data"] = True
    return code


def animator_code(live):
    source = open(ANIMATOR_SOURCE).read()
    ast.parse(source)
    code = json.loads(live["code"])
    steps = [s for s in code["block"] if s.get("name") == "invoke_custom_py_code"]
    first = steps[0]
    params = ordered(json.loads(code["input"]["parameters_schema_json"]))
    code["input"]["parameters_schema_json"] = json.dumps(params)
    for group in code.get("extended_output_schema") or []:
        if group.get("name") == "parameters":
            group["properties"] = ordered(group["properties"])
    schema = [f for f in ordered(json.loads(first["input"]["code_input"]["schema"])) if f["name"] != "part"]
    first["input"]["code_input"]["schema"] = json.dumps(schema + [field("part", True)])
    data = first["input"]["code_input"]["data"]
    first["input"]["code_input"]["data"] = dict({k: data[k] for k in ORDER if k in data}, part="1")
    first["input"]["code"] = source
    for group in first.get("extended_input_schema") or []:
        for inner in group.get("properties") or []:
            if inner.get("name") == "data":
                inner["properties"] = [f for f in ordered(inner["properties"]) if f["name"] != "part"] + [field("part", True)]
    first["comment"] = "part 1 of {}: the waiting line, about 75 seconds".format(PARTS)
    blocks = [first]
    for part in range(2, PARTS + 1):
        step = copy.deepcopy(first)
        step["as"] = "invoke_custom_py_code_{}".format(uuid.uuid4().hex[:4])
        step["uuid"] = str(uuid.uuid4())
        step["input"]["code_input"]["data"]["part"] = str(part)
        step["comment"] = "part {} of {}: carries on if the answer is not there yet".format(part, PARTS)
        blocks.append(step)
    code["block"] = blocks + [s for s in code["block"] if s.get("name") != "invoke_custom_py_code"]
    for number, node in enumerate([code] + code["block"]):       # 0, 1, 2, ... or Workato refuses to start it
        node["number"] = number
    code["mask_data"] = True
    return code


for recipe, build in ((RESPONDER, responder_code), (ANIMATOR, animator_code)):
    live = api("GET", "/recipes/{}".format(recipe))
    if "--rollback" in sys.argv:
        put(recipe, json.load(open(BACKUPS[recipe]))["code"], live["running"])
        print(recipe, "rolled back")
        continue
    code = build(live)
    print(recipe, live["name"], "live v{} running={} mask={}".format(
        live["version_no"], live["running"], json.loads(live["code"]).get("mask_data")))
    if recipe == ANIMATOR:
        print("   parameters:", [f["name"] for f in json.loads(code["input"]["parameters_schema_json"])])
    if "--apply" in sys.argv:
        json.dump(live, open(BACKUPS[recipe], "w"))
        put(recipe, json.dumps(code), live["running"])
        time.sleep(2)
        after = api("GET", "/recipes/{}".format(recipe))
        shown = json.loads(after["code"])
        py = [s for s in walk(shown) if s.get("name") == "invoke_custom_py_code"]
        source = open(RESPONDER_SOURCE if recipe == RESPONDER else ANIMATOR_SOURCE).read()
        print("   saved v{} running={} mask={} python steps={} parts={} code matches={}".format(
            after["version_no"], after["running"], shown.get("mask_data"), len(py),
            [s["input"]["code_input"]["data"].get("part") for s in py],
            all(s["input"]["code"] == source for s in py)))
