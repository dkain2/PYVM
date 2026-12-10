"""DEV, 2026-12-10: (1) project property integra_bot_user_id, read by the direct Main's trigger filter instead of a typed
id; (2) the Orchestrator's call to the thinking animator is taken out (the user is deleting that recipe); (3) the
Responder gets the current responder.py and the quick_answers input.
    python3 -I dev_bot_property.py [--apply | --rollback]"""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
LF, ORCH, MAIN, ANIMATOR, PROJECT = 84276585, 84276596, 84276597, 84281764, 18280980
BOT, NAME = "U0CEWGKA6AE", "integra_bot_user_id"
PILL = "_dp('" + json.dumps({"pill_type": "project_property", "property_name": NAME}, separators=(",", ":")) + "')"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ["WORKATO_API_TOKEN"],
                                              "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        raise RuntimeError("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:400]))


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def named(fields, name):
    return next((f for f in fields if f.get("name") == name), None)


def change_main(code):
    conditions = code["filter"]["conditions"]
    own = next(c for c in conditions if c["operand"] == "not_equals_to" and c["rhs"] in (BOT, "#{" + PILL + "}"))
    own["rhs"] = "#{" + PILL + "}"
    addressed = conditions[-1]
    typed = ".to_s.include?('<@" + BOT + "') ? 'yes' : '')"
    if typed in addressed["lhs"]:
        start = addressed["lhs"].index("+ (", 0) + 3                    # the mention part, after the direct-message part
        text = addressed["lhs"][start:addressed["lhs"].index(typed)]
        old = "(" + text + typed
        # blank or missing property: no mention is matched (an empty id would match every mention)
        new = "(" + PILL + ".to_s.present? ? (" + text + ".to_s.include?('<@' + " + PILL + ".to_s) ? 'yes' : '') : '')"
        assert addressed["lhs"].count(old) == 1
        addressed["lhs"] = addressed["lhs"].replace(old, new)
    assert BOT not in json.dumps(code["filter"])


def change_orchestrator(code):
    for node in list(walk(code)):
        if node.get("block"):
            node["block"] = [c for c in node["block"]
                             if not any(str((s.get("input") or {}).get("flow_id")) == str(ANIMATOR) for s in c.get("block") or [])]
    for number, step in enumerate(walk(code)):
        step["number"] = number
    assert str(ANIMATOR) not in json.dumps(code)


def change_lf(code):
    step = next(s for s in walk(code) if s.get("name") == "invoke_custom_py_code")
    step["input"]["code"] = open(SOURCE).read()
    code_input = step["input"]["code_input"]
    schema = json.loads(code_input["schema"])
    shown = named(named(step["extended_input_schema"], "code_input")["properties"], "data")["properties"]
    wanted = named(json.load(open(SCHEMA)), "quick_answers")
    for fields in (schema, shown):
        if not named(fields, "quick_answers"):
            fields.append(dict(wanted, parent=["code_input", "data"]))
    code_input["schema"] = json.dumps(schema)


def backup(recipe):
    return HERE + "/backup/recipe_{}_before_bot_property.json".format(recipe)


def put(recipe, code_text):
    running = api("GET", "/recipes/{}".format(recipe))["running"]
    if running:
        api("PUT", "/recipes/{}/stop".format(recipe))
    try:
        api("PUT", "/recipes/{}".format(recipe), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(recipe))


if "--rollback" in sys.argv:
    for recipe in (LF, MAIN):
        put(recipe, json.load(open(backup(recipe)))["code"])
        print("rolled back", recipe)
    sys.exit()
ast.parse(open(SOURCE).read())
planned = []
for recipe, change in ((LF, change_lf), (MAIN, change_main)):      # the animator call is wanted again (deploy_rotation.py)
    live = api("GET", "/recipes/{}".format(recipe))
    code = json.loads(live["code"])
    change(code)
    planned.append((recipe, live, code))
    if recipe == MAIN:
        print("filter:", code["filter"]["conditions"][-1]["lhs"][:260])
if "--apply" not in sys.argv:
    sys.exit("dry run: nothing written")
if NAME not in api("GET", "/properties?prefix={}&project_id={}".format(NAME, PROJECT)):
    api("POST", "/properties?project_id={}".format(PROJECT), {"properties": {NAME: BOT}})
    print("created property", NAME)
print("property value ok:", api("GET", "/properties?prefix={}&project_id={}".format(NAME, PROJECT)).get(NAME) == BOT)
for recipe, live, code in planned:
    if not os.path.exists(backup(recipe)):
        json.dump(live, open(backup(recipe), "w"))
    put(recipe, json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(recipe))
    print(recipe, "v{} -> v{} running={} saved={}".format(live["version_no"], after["version_no"], after["running"],
                                                       json.loads(after["code"]) == code))
