"""2026-12-10: the rotating waiting line, DEV direct responder. Run deploy_udemy.py afterwards (it pushes responder.py
and maps the property into the Python step). This sets up:
    project property thinking_rotate = on                the one switch (off = the still :loading-2:)
    recipe "Integra thinking animator" in direct responder   thinking_animator.py, copied from the Responder - LF shell
    Orchestrator 84276596: an async call to it when Coursera's genie is about to be asked
    python3 -I deploy_rotation.py [--apply | --rollback]"""
import copy, json, os, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/thinking_animator.py"
FOLDER, LF, ORCH, MAIN, PROJECT = 36633115, 84276585, 84276596, 84276597, 18280980
NAME = "Integra thinking animator"
PARAMS = ("slack_bot_token", "channel", "ts", "thinking_rotate")
BACKUP = HERE + "/backup/recipe_84276596_before_rotation_again.json"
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


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def field(name, kind="string", **extra):
    return dict({"control_type": "number" if kind == "integer" else "text", "label": name, "name": name, "type": kind,
                 "optional": True, "details": {"real_name": name}}, **extra)


def pill(**path):
    return "#{_dp('" + json.dumps(path, separators=(",", ":")) + "')}"


def put(recipe, body, running=True):
    api("PUT", "/recipes/{}/stop".format(recipe))
    try:
        api("PUT", "/recipes/{}".format(recipe), {"recipe": body})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(recipe))


def animator_code(shell):
    code = copy.deepcopy(shell)
    trigger = code["as"]
    code["input"] = {"parameters_schema_json": json.dumps([field(n) for n in PARAMS]), "result_schema_json": "[]"}
    code["extended_output_schema"] = [{"label": "Parameters", "name": "parameters", "type": "object",
                                       "properties": [field(n) for n in PARAMS]}]
    step = next(n for n in walk(code) if n.get("name") == "invoke_custom_py_code")
    fields = [field(n, extends_schema=False, parent=["code_input", "data"]) for n in PARAMS]
    step["input"].update(
        code=open(SOURCE).read(),
        code_output_schema_json=json.dumps([field("frames_shown", "integer")]),
        code_input={"schema": json.dumps(fields),
                    "data": {n: pill(pill_type="output", provider="workato_recipe_function", line=trigger,
                                     path=["parameters", n]) for n in PARAMS}})
    step["extended_input_schema"] = [{"label": "Input fields", "name": "code_input", "type": "object", "properties": [
        {"label": "Fields", "name": "data", "type": "object", "properties": fields}]}]
    step["extended_output_schema"] = [{"label": "Output", "name": "output", "type": "object",
                                       "properties": [field("frames_shown", "integer")]}]
    step["mask_data"] = True
    step["number"] = 1
    code["block"] = [step]
    return code


def with_call(orchestrator, animator):
    """The orchestrator with the async call first inside `if call_genie`, steps renumbered."""
    code = copy.deepcopy(orchestrator)
    trigger = code["as"]
    steps = list(walk(code))
    if any(str(s.get("input", {}).get("flow_id")) == str(animator) for s in steps if isinstance(s.get("input"), dict)):
        return code
    ask = next(s for s in steps if s.get("number") == 2)
    gate = next(s for s in steps if s.get("number") == 3)
    assert gate.get("keyword") == "if" and "call_genie" in json.dumps(gate["input"]), "not the expected recipe"
    values = {
        "slack_bot_token": pill(pill_type="project_property", property_name="slack_key"),
        "channel": pill(pill_type="output", provider="workato_recipe_function", line=trigger, path=["parameters", "channel"]),
        "ts": pill(pill_type="output", provider="workato_recipe_function", line=ask["as"], path=["result", "thinking_ts"]),
        "thinking_rotate": pill(pill_type="project_property", property_name="thinking_rotate")}
    call = {"number": 0, "provider": "workato_recipe_function", "name": "call_recipe_async", "as": "animate_line",
            "keyword": "action", "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "integra/animate")), "skip": False,
            "mask_data": True, "comment": "Rotates the emoji on the waiting line while the genie works",
            "input": {"flow_id": str(animator), "parameters": values},
            "extended_input_schema": [{"label": "Parameters", "name": "parameters", "type": "object",
                                       "properties": [field(n) for n in PARAMS]}]}
    # skipped altogether while the property is off: no job, no Slack calls
    switch = {"number": 0, "keyword": "if", "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "integra/animate-if")),
              "input": {"type": "compound", "operand": "and", "conditions": [{
                  "operand": "not_equals_to", "lhs": pill(pill_type="project_property", property_name="thinking_rotate"),
                  "rhs": "off", "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "integra/animate-on"))}]},
              "block": [call]}
    gate["block"] = [switch] + gate["block"]
    for number, step in enumerate(walk(code)):
        step["number"] = number
    return code


def main():
    live = api("GET", "/recipes/{}".format(ORCH))
    assert live["folder_id"] == FOLDER
    if "--rollback" in sys.argv:
        put(ORCH, {"code": json.load(open(BACKUP))["code"]})
        print("orchestrator rolled back (the animator recipe is left, unused)")
        return
    found = [r for r in api("GET", "/recipes?folder_id={}&per_page=100".format(FOLDER))["items"] if r["name"] == NAME]
    animator = found[0]["id"] if found else None
    print("animator:", animator or "to create", "| orchestrator v{}".format(live["version_no"]))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    if "thinking_rotate" not in api("GET", "/properties?prefix=thinking_rotate&project_id={}".format(PROJECT)):
        api("POST", "/properties?project_id={}".format(PROJECT), {"properties": {"thinking_rotate": "on"}})
        print("created project property thinking_rotate = on")
    if not animator:
        animator = api("POST", "/recipes/{}/copy".format(LF), {"folder_id": str(FOLDER)})["new_flow_id"]
    now = api("GET", "/recipes/{}".format(animator))
    if open(SOURCE).read() not in [(s.get("input") or {}).get("code") for s in walk(json.loads(now["code"]))]:
        shell = json.loads(api("GET", "/recipes/{}".format(LF))["code"])
        put(animator, {"name": NAME, "code": json.dumps(animator_code(shell))})
    elif not now["running"]:
        api("PUT", "/recipes/{}/start".format(animator))
    print("animator", animator, "running:", api("GET", "/recipes/{}".format(animator))["running"])
    if not os.path.exists(BACKUP):
        json.dump(live, open(BACKUP, "w"))
    put(ORCH, {"code": json.dumps(with_call(json.loads(live["code"]), animator))})
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(ORCH))
    print("orchestrator v{} running: {}".format(after["version_no"], after["running"]))


main()
