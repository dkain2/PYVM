"""DEV, or with --prod PRODUCTION. The Integra buttons' click (2026-12-13, the user's ask):
  1. the direct responder (84276585) gets a `payload` input and five outputs (click_run, text, user_id, thread_ts,
     channel_type), and the current responder.py;
  2. a new recipe "Integra Click": Workbot New event block_actions:button on Integra's Slack connection, trigger
     condition action_id starts with integra_click_ -> call the responder (action click, the whole event .to_json)
     -> when it returns text, call the orchestrator (84276596) with it, as the message recipe (84276597) does
     -> catch: post the error to slack_error_alert_id, as the message recipe does.
Step shapes are read live from 84276585 / 84276596 / 84276597, the trigger from ../../workato_patterns/three_recipe.
    python3 -I push_click_dev.py [--prod]            show what would change
    python3 -I push_click_dev.py [--prod] --apply    do it (backs up the responder first)
    python3 -I push_click_dev.py [--prod] --rollback put the responder back as backed up, stop Integra Click
Production (2026-12-13, "push it to prod"): responder 84282524, orchestrator 84282526, message recipe 84282527,
folder 36637517, Slack connection 22548048, token WORKATO_PROD_API_TOKEN.
No token or property value is printed."""
import copy, json, os, secrets, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(os.path.dirname(HERE), "responder", "responder.py")
TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(HERE)), "workato_patterns", "three_recipe", "templates.json")
PROD = "--prod" in sys.argv
if PROD:
    RESPONDER, ORCHESTRATOR, MAIN = 84282524, 84282526, 84282527
    FOLDER, SLACK_ACCOUNT, TOKEN_ENV = 36637517, 22548048, "WORKATO_PROD_API_TOKEN"
else:
    RESPONDER, ORCHESTRATOR, MAIN = 84276585, 84276596, 84276597
    FOLDER, SLACK_ACCOUNT, TOKEN_ENV = 36633115, 22515453, "WORKATO_API_TOKEN"
NAME = "Integra Click"
BACKUP = os.path.join(HERE, "backup", "recipe_{}_before_click.json".format(RESPONDER))
IDS = os.path.join(HERE, "integra_click{}.ids.json".format("_prod" if PROD else ""))
PREFIX = "integra_click_"

PAYLOAD_PARAM = {"control_type": "text-area", "label": "payload", "name": "payload", "optional": True, "type": "string",
                 "details": {"real_name": "payload"},
                 "hint": "click: the whole Workbot block_actions:button event (.to_json), from the recipe Integra Click."}
NEW_OUTPUTS = [
    {"control_type": "checkbox", "label": "Click to run", "name": "click_run", "optional": True, "type": "boolean",
     "render_input": "boolean_conversion", "parse_output": "boolean_conversion", "toggle_hint": "Select from option list",
     "toggle_field": {"label": "Click to run", "control_type": "text", "toggle_hint": "Use custom value",
                      "name": "click_run", "optional": True, "type": "boolean"}},
    {"control_type": "text", "label": "Text", "name": "text", "optional": True, "type": "string"},
    {"control_type": "text", "label": "User ID", "name": "user_id", "optional": True, "type": "string"},
    {"control_type": "text", "label": "Thread ts", "name": "thread_ts", "optional": True, "type": "string"},
    {"control_type": "text", "label": "Channel type", "name": "channel_type", "optional": True, "type": "string"},
]
ORCH_PARAMS = ("text", "channel", "user_id", "message_ts", "thread_ts", "channel_type")


def api(method, path, body=None):
    req = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + os.environ[TOKEN_ENV],
                                          "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]


def get(rid):
    st, body = api("GET", "/recipes/{}".format(rid))
    if st != 200:
        sys.exit("read {} failed: {} {}".format(rid, st, body))
    return body


hexid = lambda: secrets.token_hex(4)                                       # noqa: E731
new_uuid = lambda: str(uuid.uuid4())                                       # noqa: E731


def pill(provider, line, path):
    return "#{_dp('%s')}" % json.dumps({"pill_type": "output", "provider": provider, "line": line, "path": path},
                                      separators=(",", ":"))


def prop(name):
    return "#{_dp('%s')}" % json.dumps({"pill_type": "project_property", "property_name": name}, separators=(",", ":"))


def find(node, test):
    for child in node.get("block") or []:
        if test(child):
            return child
        hit = find(child, test)
        if hit:
            return hit


def add(fields, extra):
    names = {f.get("name") for f in fields}
    return fields + [copy.deepcopy(f) for f in extra if f["name"] not in names]


def responder_tree(code):
    """84276585 with payload in and the five outputs out, and the current responder.py."""
    tree = copy.deepcopy(code)
    trig = tree["input"]
    trig["parameters_schema_json"] = json.dumps(add(json.loads(trig["parameters_schema_json"]), [PAYLOAD_PARAM]))
    trig["result_schema_json"] = json.dumps(add(json.loads(trig["result_schema_json"]), NEW_OUTPUTS))
    for top in tree.get("extended_output_schema") or []:
        if top.get("name") == "parameters":
            top["properties"] = add(top["properties"], [dict(PAYLOAD_PARAM, extends_schema=False)])
    py = find(tree, lambda n: n.get("name") == "invoke_custom_py_code")
    ret = find(tree, lambda n: n.get("name") == "return_result")
    ci = py["input"]["code_input"]
    ci["schema"] = json.dumps(add(json.loads(ci["schema"]), [dict(PAYLOAD_PARAM, parent=["code_input", "data"])]))
    ci["data"]["payload"] = pill("workato_recipe_function", tree["as"], ["parameters", "payload"])
    for top in py.get("extended_input_schema") or []:
        for part in top.get("properties") or []:
            if part.get("name") == "data":
                part["properties"] = add(part.get("properties") or [], [dict(PAYLOAD_PARAM, parent=["code_input", "data"])])
    py["input"]["code_output_schema_json"] = json.dumps(add(json.loads(py["input"]["code_output_schema_json"]),
                                                            NEW_OUTPUTS))
    for top in py.get("extended_output_schema") or []:
        top["properties"] = add(top["properties"], NEW_OUTPUTS)
    for field in NEW_OUTPUTS:
        ret["input"]["result"].setdefault(field["name"], pill("py_eval", py["as"], ["output", field["name"]]))
    for top in ret.get("extended_input_schema") or []:
        if top.get("name") == "result":
            top["properties"] = add(top["properties"], [dict(f, extends_schema=False) for f in NEW_OUTPUTS])
    py["input"]["code"] = open(SOURCE).read()
    return tree


def click_tree(orch_code, main_code, result_fields):
    tpl = json.load(open(TEMPLATES))
    trig = copy.deepcopy(tpl["workbot_click_trigger"])
    for c in trig["filter"]["conditions"]:
        c["rhs"], c["uuid"] = PREFIX, new_uuid()
    trig["uuid"] = new_uuid()
    event = "=_dp('%s').to_json" % json.dumps({"pill_type": "output", "provider": "slack_bot", "line": trig["as"],
                                               "path": ["block_actions:button"]}, separators=(",", ":"))

    ask = copy.deepcopy(find(orch_code, lambda n: n.get("name") == "call_recipe"
                             and (n.get("input") or {}).get("flow_id") == str(RESPONDER)
                             and (n.get("input") or {}).get("parameters", {}).get("action") == "ask"))
    ask.update(number=2, uuid=new_uuid(), mask_data=True, comment="The click read by the responder (Python)")
    ask["as"] = "call_responder_" + hexid()[:4]
    given = ask["input"]["parameters"]
    ask["input"] = {"flow_id": str(RESPONDER), "parameters": {
        "action": "click", "workato_api_token": given.get("workato_api_token") or prop("workato_api_key"),
        "slack_bot_token": given.get("slack_bot_token") or prop("slack_key"), "payload": event}}
    for top in ask.get("extended_input_schema") or []:
        if top.get("name") == "parameters":
            kept = [f for f in top["properties"] if f["name"] in ("action", "workato_api_token", "slack_bot_token")]
            top["properties"] = add(kept, [dict(PAYLOAD_PARAM, extends_schema=False)])
    for top in ask.get("extended_output_schema") or []:
        if top.get("name") == "result":
            top["properties"] = [dict(f, extends_schema=False) for f in result_fields]

    go = copy.deepcopy(find(main_code, lambda n: n.get("name") == "call_recipe_async"
                            and (n.get("input") or {}).get("flow_id") == str(ORCHESTRATOR)))
    go.update(number=4, uuid=new_uuid(), mask_data=True,
              comment="Run it as if the words were typed in the thread")
    go["as"] = "call_orchestrator_" + hexid()[:4]
    go["input"] = {"flow_id": str(ORCHESTRATOR), "parameters": {
        name: pill("workato_recipe_function", ask["as"], ["result", name]) for name in ORCH_PARAMS}}
    for top in go.get("extended_input_schema") or []:
        if top.get("name") == "parameters":
            top["properties"] = [f for f in top["properties"] if f["name"] in ORCH_PARAMS]
    run = {"number": 3, "keyword": "if", "uuid": new_uuid(), "comment": "An Integra button with something to run",
           "input": {"type": "compound", "operand": "and", "conditions": [
               {"operand": "present", "lhs": pill("workato_recipe_function", ask["as"], ["result", "text"]),
                "rhs": "", "uuid": new_uuid()}]},
           "block": [go]}

    catch = copy.deepcopy(find(main_code, lambda n: n.get("keyword") == "catch"))
    old_as = catch["as"]
    catch.update(number=5, uuid=new_uuid())
    catch["as"] = hexid()
    text = json.dumps(catch.get("block") or []).replace(old_as, catch["as"])
    catch["block"] = json.loads(text)
    for number, step in enumerate(catch["block"], 6):
        step.update(number=number, uuid=new_uuid())
        step["as"] = hexid()
    tried = {"number": 1, "keyword": "try", "input": {}, "uuid": new_uuid(), "comment": "Watch for failures",
             "block": [ask, run, catch]}
    return dict(trig, block=[tried])


def config():
    app = lambda name, acc=None: {"keyword": "application", "name": name, "provider": name,  # noqa: E731
                                  "skip_validation": False, "account_id": acc}
    return [app("slack_bot", SLACK_ACCOUNT), app("workato_recipe_function")]


def put(rid, tree):
    st, body = api("GET", "/recipes/{}?exclude_code=true".format(rid))
    running = isinstance(body, dict) and body.get("running")
    if running:
        api("PUT", "/recipes/{}/stop".format(rid))
    try:
        st, resp = api("PUT", "/recipes/{}".format(rid), {"recipe": {"code": json.dumps(tree)}})
    finally:
        if running:
            start(rid)
    if st != 200:
        sys.exit("update {} failed: {} {}".format(rid, st, resp))


def start(rid):
    for wait in (0, 3, 6, 10):
        time.sleep(wait)
        st, resp = api("PUT", "/recipes/{}/start".format(rid))
        if api("GET", "/recipes/{}?exclude_code=true".format(rid))[1].get("running"):
            return True
    print("WARNING: recipe {} did not start: {} {}".format(rid, st, str(resp)[:300]))
    return False


def main():
    live = get(RESPONDER)
    code = json.loads(live["code"])
    if "--rollback" in sys.argv:
        put(RESPONDER, json.loads(json.load(open(BACKUP))["code"]))
        if os.path.exists(IDS):
            api("PUT", "/recipes/{}/stop".format(json.load(open(IDS))["click"]))
        print("rolled back {}; Integra Click stopped".format(RESPONDER))
        return
    tree = responder_tree(code)
    result_fields = json.loads(tree["input"]["result_schema_json"])
    click = click_tree(json.loads(get(ORCHESTRATOR)["code"]), json.loads(get(MAIN)["code"]), result_fields)
    print("{} {} live v{} running={}: + payload in, + {} out".format(
        "PROD" if PROD else "dev", RESPONDER, live.get("version_no"), live.get("running"),
        ", ".join(f["name"] for f in NEW_OUTPUTS)))
    print("Integra Click steps:", [(s.get("number"), s.get("keyword"), s.get("name"), (s.get("input") or {}).get("flow_id"))
                                   for s in [click] + click["block"][0]["block"]])
    if "--apply" not in sys.argv:
        print("(dry run: --apply to do it)")
        return
    if not os.path.exists(BACKUP):
        json.dump({"version_no": live.get("version_no"), "code": live["code"]}, open(BACKUP, "w"))
    put(RESPONDER, tree)
    after = get(RESPONDER)
    py = find(json.loads(after["code"]), lambda n: n.get("name") == "invoke_custom_py_code")
    print("{} saved v{} running={} code matches={}".format(RESPONDER, after.get("version_no"), after.get("running"),
                                                                py["input"]["code"] == open(SOURCE).read()))
    ids = json.load(open(IDS)) if os.path.exists(IDS) else {}
    if ids.get("click"):
        put(ids["click"], click)
        rid = ids["click"]
    else:
        st, body = api("POST", "/recipes", {"recipe": {
            "name": NAME, "folder_id": str(FOLDER), "code": json.dumps(click), "config": json.dumps(config()),
            "description": "Integra's Slack buttons (action_id integra_click_...): the responder reads the click, "
                           "the orchestrator runs it as if it had been typed in the thread."}})
        if st not in (200, 201) or not isinstance(body, dict) or not body.get("id"):
            sys.exit("create failed: {} {}".format(st, body))
        rid = body["id"]
        json.dump({"click": rid}, open(IDS, "w"))
        put(rid, click)                    # a create drops step mappings; the same tree PUT again keeps them
    started = start(rid)
    body = get(rid)
    print("Integra Click {} v{} running={} (started {})".format(rid, body.get("version_no"), body.get("running"), started))


if __name__ == "__main__":
    main()
