"""2026-12-16, DEV only: Udemy by POST + request row (udemy_mode = post), with the loop in the recipe.

What it changes, in the DEV direct responder (project 18280980, folder 36633115):
  1. Responder - LF (84276585): the new responder.py; the step inputs `udemy_mode`, `udemy_post_url`, `udemy_table_id`, `udemy_post_wait`, `udemy_purge`
     (blank = the old GET endpoint, so nothing changes until `udemy_mode` = post is mapped to a property); and a new output
     field `udemy_pending` (the Python step's outputs, the function's result schema, its return_result mapping).
  2. Agent Orchestrator Responder - LF (84276596): after the `ask` call, an IF `udemy_pending` is true -> REPEAT (call the
     responder `ask` again, with the same inputs) WHILE `udemy_pending` is true. The responder finds its waiting Udemy
     request by the message and polls it; each run of the step waits at most UDEMY_POLL_HARD seconds. Every step after the loop is
     as before.
    python3 -I deploy_udemy_post.py             dry run: reads, patches in memory, writes nothing
    python3 -I deploy_udemy_post.py --apply
    python3 -I deploy_udemy_post.py --rollback  both recipes as they were (from the backups)"""
import ast, copy, json, os, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
FUNCTION, CALLER, FOLDER, PROJECT = 84276585, 84276596, 36633115, 18280980
NAMES = ("udemy_mode", "udemy_post_url", "udemy_table_id", "udemy_post_wait", "udemy_purge")
FIELD, TEMPLATE = "udemy_pending", "call_genie"            # the new output field is made as a copy of this one
BACKUPS = {FUNCTION: HERE + "/backup/recipe_84276585_before_udemy_post.json",
           CALLER: HERE + "/backup/recipe_84276596_before_udemy_post.json"}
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
    live = {recipe: api("GET", "/recipes/{}".format(recipe)) for recipe in (FUNCTION, CALLER)}
    for recipe, data in live.items():
        assert data["folder_id"] == FOLDER, (recipe, data["folder_id"])      # the DEV direct responder, never prod
    if "--rollback" in sys.argv:
        for recipe in (CALLER, FUNCTION):                                    # the caller first: nothing reads the new field
            put(recipe, json.load(open(BACKUPS[recipe]))["code"], live[recipe]["running"])
            print("rolled back", recipe, "; running:", api("GET", "/recipes/{}".format(recipe))["running"])
        return
    ast.parse(open(SOURCE).read())
    function_code, caller_code = json.loads(live[FUNCTION]["code"]), json.loads(live[CALLER]["code"])
    function_hits = patch_function(function_code)
    caller_hits, added = patch_caller(caller_code)
    print("responder function v{} running={}: patched {}".format(live[FUNCTION]["version_no"], live[FUNCTION]["running"], function_hits))
    print("caller v{} running={}: patched {}; loop {}".format(live[CALLER]["version_no"], live[CALLER]["running"], caller_hits,
                                                             "added" if added else "already there"))
    print("\n".join(outline(caller_code)))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    for recipe in (FUNCTION, CALLER):
        if not os.path.exists(BACKUPS[recipe]):                              # the first run's copy is the original: kept
            json.dump(live[recipe], open(BACKUPS[recipe], "w"))
    if "udemy_mode" not in api("GET", "/properties?project_id={}&prefix=".format(PROJECT)):
        api("POST", "/properties?project_id={}".format(PROJECT), {"properties": {"udemy_mode": "get"}})
        print("project property udemy_mode made, value get")
    put(FUNCTION, json.dumps(function_code), live[FUNCTION]["running"])      # the new field first, then who reads it
    put(CALLER, json.dumps(caller_code), live[CALLER]["running"])
    time.sleep(2)
    for recipe, source in ((FUNCTION, function_code), (CALLER, caller_code)):
        after = api("GET", "/recipes/{}".format(recipe))
        print(recipe, "now v{}, running={}".format(after["version_no"], after["running"]))
    after = json.loads(api("GET", "/recipes/{}".format(FUNCTION))["code"])
    step = python_step(after)
    inputs = [f["name"] for f in json.loads(step["input"]["code_input"]["schema"])]
    print("function: code matches={}, inputs present={}, output field present={}".format(
        step["input"]["code"] == open(SOURCE).read(), all(n in inputs for n in NAMES),
        bool(named(json.loads(step["input"]["code_output_schema_json"]), FIELD))))
    print("caller loop present:", FIELD in api("GET", "/recipes/{}".format(CALLER))["code"])


main()
