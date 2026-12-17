"""2026-12-16, TEST or PRODUCTION: Udemy by POST + request rows, with the loop in the recipe and the bot filter on the trigger
(the dev recipes' changes of 2026-12-16, see deploy_udemy_post.py and deploy_trigger_filter.py).
What it changes in the environment's direct responder (Agent Responder - LF, Agent Orchestrator Responder - LF, Agent Master
Responder - Main):
  1. Responder - LF: the new responder.py; the step inputs of NAMES (blank = the old behaviour); the output field
     `udemy_pending`; the input `udemy_mode` is mapped to a project property of that name (empty = the old GET endpoint).
  2. Orchestrator: the IF udemy_pending -> REPEAT loop after the `ask` call, and the new output field on its call steps.
  3. Master - Main: the trigger condition leaves out messages of Integra, IntegraTest and IntegraDev themselves.
Nothing changes for people until the property `udemy_mode` = post is made (and Udemy's side of that account is built).
    python3 -I deploy_udemy_post_env.py test|prod             dry run: reads, patches in memory, writes nothing
    python3 -I deploy_udemy_post_env.py test|prod --apply
    python3 -I deploy_udemy_post_env.py test|prod --rollback  the three recipes as they were (from the backups)"""
import ast, copy, json, os, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
ENVS = {"test": dict(token="COURSERA_WORKATO_TEST_API_TOKEN", function=84355799, caller=84355798, trigger=84355797, folder=36698724),
        "prod": dict(token="WORKATO_PROD_API_TOKEN", function=84282524, caller=84282526, trigger=84282527, folder=36637517)}
ENV = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ENVS else sys.exit("usage: deploy_udemy_post_env.py test|prod [--apply|--rollback]")
CFG = ENVS[ENV]
FUNCTION, CALLER, TRIGGER, FOLDER = CFG["function"], CFG["caller"], CFG["trigger"], CFG["folder"]
NAMES = ("udemy_mode", "udemy_post_url", "udemy_table_id", "udemy_post_wait", "udemy_purge")
FIELD, TEMPLATE = "udemy_pending", "call_genie"            # the new output field is made as a copy of this one
BOTS = (("Integra", "U0CL84X3LG3"), ("IntegraTest", "U0CSK54ASQM"), ("IntegraDev", "U0B2MKCLNTW"))
BACKUPS = {r: HERE + "/backup/{}_{}_before_udemy_post.json".format(ENV, r) for r in (FUNCTION, CALLER, TRIGGER)}
TOKEN = os.environ[CFG["token"]]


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


def named(fields, name):
    return next((f for f in fields if isinstance(f, dict) and f.get("name") == name), None)


def python_step(node):
    if node.get("name") == "invoke_custom_py_code":
        return node
    for child in node.get("block") or []:
        found = python_step(child)
        if found:
            return found


def renamed(value):
    """A copy of a schema entry (or a mapping's value) of the template field, made the new field."""
    return json.loads(json.dumps(value).replace(TEMPLATE, FIELD))


def add_field(node, hits):
    """The new output field next to the template one, in every schema and mapping of this recipe that has it."""
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key in ("result_schema_json", "code_output_schema_json") and isinstance(value, str):
                fields = json.loads(value)
                if named(fields, TEMPLATE) and not named(fields, FIELD):
                    fields.insert(fields.index(named(fields, TEMPLATE)) + 1, renamed(named(fields, TEMPLATE)))
                    node[key] = json.dumps(fields)
                    hits.append(key)
            elif key == "properties" and isinstance(value, list) and named(value, TEMPLATE) and not named(value, FIELD):
                value.insert(value.index(named(value, TEMPLATE)) + 1, renamed(named(value, TEMPLATE)))
                hits.append("properties")
            elif key == "result" and isinstance(value, dict) and TEMPLATE in value and FIELD not in value:
                made = {}
                for name, item in value.items():
                    made[name] = item
                    if name == TEMPLATE:
                        made[FIELD] = renamed(item)
                node[key] = made
                hits.append("result mapping")
            elif key == "visible_config_fields" and isinstance(value, list) and "result." + TEMPLATE in value \
                    and "result." + FIELD not in value:
                value.insert(value.index("result." + TEMPLATE) + 1, "result." + FIELD)
                hits.append("visible_config_fields")
            else:
                add_field(value, hits)
    elif isinstance(node, list):
        for item in node:
            add_field(item, hits)


def renumber(code):
    """The steps numbered one after the other, in the order they run (the trigger is 0)."""
    count = [0]

    def walk(node):
        node["number"] = count[0]
        count[0] += 1
        for child in node.get("block") or []:
            walk(child)
    walk(code)
    return count[0]


def tag():
    return uuid.uuid4().hex[:4]


def pill(line):
    return "_dp('{{\"pill_type\":\"output\",\"provider\":\"workato_recipe_function\",\"line\":\"{}\",\"path\":[\"result\",\"{}\"]}}')".format(line, FIELD)


def insert_loop(code):
    """After the `ask` call: IF udemy_pending THEN REPEAT (ask again) WHILE udemy_pending. Returns the loop's step count, 0 if there."""
    parents = []

    def find(node):
        for child in node.get("block") or []:
            if child.get("name") == "call_recipe" and str((child.get("input") or {}).get("parameters", {}).get("action")) == "ask":
                parents.append((node, child))
                return
            find(child)
    find(code)
    assert len(parents) == 1, "the `ask` call was not found exactly once"
    parent, ask = parents[0]
    if any(c.get("keyword") == "if" and FIELD in json.dumps(c.get("input")) for c in parent["block"]):
        return 0                                                       # already there
    again = copy.deepcopy(ask)
    again.update({"as": "call_recipe_" + tag(), "uuid": str(uuid.uuid4()),
                  "comment": "ask (again): Udemy's genie is still working; the responder reads its request again until Udemy has answered"})
    loop_while = {"as": "while_condition_" + tag(), "keyword": "while_condition", "uuid": str(uuid.uuid4()), "skip": False,
                  "input": {"operand": "and", "type": "compound",
                            "conditions": [{"operand": "is_true", "lhs": "#{" + pill(again["as"]) + "}"}]},
                  "extended_input_schema": [], "extended_output_schema": []}
    loop = {"as": "repeat_" + tag(), "keyword": "repeat", "input": {}, "skip": False, "uuid": str(uuid.uuid4()),
            "comment": "Poll Udemy's request again until its genie has answered (at most 15 minutes: the responder gives up)",
            "extended_input_schema": [], "extended_output_schema": [], "block": [again, loop_while]}
    branch = {"keyword": "if", "skip": False, "uuid": str(uuid.uuid4()),
              "comment": "Udemy's genie did not answer within one run of the responder: wait for it here",
              "input": {"operand": "and", "type": "compound",
                        "conditions": [{"operand": "is_true", "lhs": "=" + pill(ask["as"])}]},
              "extended_input_schema": [], "extended_output_schema": [], "block": [loop]}
    parent["block"].insert(parent["block"].index(ask) + 1, branch)
    return 3


def patch_function(code):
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
    # the mode is read from a project property, as the keys are (the property is made below, "get" = the old endpoint)
    code_input["data"].setdefault("udemy_mode",
                                  "#{_dp('{\"pill_type\":\"project_property\",\"property_name\":\"udemy_mode\"}')}")
    hits = []
    add_field(code, hits)
    return hits


def patch_caller(code):
    hits = []
    add_field(code, hits)
    added = insert_loop(code)
    renumber(code)
    return hits, added



def patch_trigger(code):
    """The three bots left out of the trigger condition; returns how many conditions were added."""
    alias = code.get("as") or ""
    pill = "#{_dp('{\"pill_type\":\"output\",\"provider\":\"slack_bot\",\"line\":\"%s\",\"path\":[\"message\",\"user\"]}')}" % alias
    filt = code.get("filter") or {"type": "compound", "operand": "and", "conditions": []}
    conditions = filt["conditions"]
    template = next((c for c in conditions if c.get("operand") == "not_equals_to" and '"path":["message","user"]' in str(c.get("lhs"))), None)
    added = 0
    for _name, user_id in BOTS:
        if any(c.get("operand") == "not_equals_to" and c.get("rhs") == user_id for c in conditions):
            continue
        new = copy.deepcopy(template) if template else {"operand": "not_equals_to", "lhs": pill}
        new.update(rhs=user_id, uuid=str(uuid.uuid4()))
        conditions.insert(conditions.index(template) + 1 if template else len(conditions), new)
        added += 1
    code["filter"] = filt
    return added


def put(recipe, code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(recipe))
    try:
        api("PUT", "/recipes/{}".format(recipe), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(recipe))


def outline(code):
    lines = []

    def walk(node, depth):
        if node.get("keyword") in ("if", "repeat", "while_condition", "try", "catch") or node.get("name") == "call_recipe":
            lines.append("{}{} {} {}".format("  " * depth, node.get("number"), node.get("keyword"), node.get("name") or ""))
        for child in node.get("block") or []:
            walk(child, depth + 1)
    walk(code, 0)
    return lines



def main():
    ids = (FUNCTION, CALLER, TRIGGER)
    live = {recipe: api("GET", "/recipes/{}".format(recipe)) for recipe in ids}
    for recipe, data in live.items():
        assert data["folder_id"] == FOLDER, (recipe, data["folder_id"])      # this environment's direct responder
    if "--rollback" in sys.argv:
        for recipe in (TRIGGER, CALLER, FUNCTION):                           # whoever reads the new field goes first
            put(recipe, json.load(open(BACKUPS[recipe]))["code"], live[recipe]["running"])
            print("rolled back", recipe, "; running:", api("GET", "/recipes/{}".format(recipe))["running"])
        return
    ast.parse(open(SOURCE).read())
    function_code, caller_code, trigger_code = (json.loads(live[r]["code"]) for r in ids)
    function_hits = patch_function(function_code)
    caller_hits, added = patch_caller(caller_code)
    conditions = patch_trigger(trigger_code)
    print("[{}] responder function v{} running={}: patched {}".format(ENV, live[FUNCTION]["version_no"], live[FUNCTION]["running"], function_hits))
    print("[{}] orchestrator v{} running={}: patched {}; loop {}".format(ENV, live[CALLER]["version_no"], live[CALLER]["running"], caller_hits,
                                                                    "added" if added else "already there"))
    print("[{}] master v{} running={}: {} bot conditions added".format(ENV, live[TRIGGER]["version_no"], live[TRIGGER]["running"], conditions))
    print("\n".join(outline(caller_code)))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    for recipe in ids:
        if not os.path.exists(BACKUPS[recipe]):                              # the first run's copy is the original: kept
            json.dump(live[recipe], open(BACKUPS[recipe], "w"))
    put(FUNCTION, json.dumps(function_code), live[FUNCTION]["running"])      # the new field first, then who reads it
    put(CALLER, json.dumps(caller_code), live[CALLER]["running"])
    if conditions:
        put(TRIGGER, json.dumps(trigger_code), live[TRIGGER]["running"])
    time.sleep(2)
    for recipe in ids:
        after = api("GET", "/recipes/{}".format(recipe))
        print(recipe, "now v{}, running={}".format(after["version_no"], after["running"]))
    after = json.loads(api("GET", "/recipes/{}".format(FUNCTION))["code"])
    step = python_step(after)
    inputs = [f["name"] for f in json.loads(step["input"]["code_input"]["schema"])]
    print("function: code matches={}, inputs present={}, output field present={}, udemy_mode mapped={}".format(
        step["input"]["code"] == open(SOURCE).read(), all(n in inputs for n in NAMES),
        bool(named(json.loads(step["input"]["code_output_schema_json"]), FIELD)), "udemy_mode" in step["input"]["code_input"]["data"]))
    print("orchestrator loop present:", FIELD in api("GET", "/recipes/{}".format(CALLER))["code"])
    ids_in = [c.get("rhs") for c in json.loads(api("GET", "/recipes/{}".format(TRIGGER))["code"])["filter"]["conditions"] if c.get("operand") == "not_equals_to"]
    print("master trigger leaves out:", [u for _n, u in BOTS if u in ids_in])


main()
