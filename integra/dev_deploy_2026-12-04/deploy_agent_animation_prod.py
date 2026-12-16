"""2026-12-14, PRODUCTION Agent Responder - LF (84282524): the code with Slack's agent animation, switched OFF. Pushes
integra/responder/responder.py, adds the step input `agent_animation` and maps it to the project property of the same name
(prod project 18717207), which is created with the value off when it is missing. If the token cannot create it, the code is
pushed alone (a blank input is off) and nothing is mapped until the property exists: run this again afterwards.
    python3 -I deploy_agent_animation_prod.py               dry run: reads, checks, writes nothing
    python3 -I deploy_agent_animation_prod.py --apply
    python3 -I deploy_agent_animation_prod.py --apply --property-exists    after the property was made by hand: maps it
    python3 -I deploy_agent_animation_prod.py --apply --property-exists --map-only   the input + mapping only, live code kept
    python3 -I deploy_agent_animation_prod.py --rollback <version>     the backed-up code of that live version (the property is left)
Switching it later: change the property `agent_animation` in the prod project (on | off), no push."""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
RECIPE, PROJECT = 84282524, 18717207
NAME = "agent_animation"
TOKEN = os.environ["WORKATO_PROD_API_TOKEN"]
PILL = "#{_dp('" + json.dumps({"pill_type": "project_property", "property_name": NAME}, separators=(",", ":")) + "')}"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        raw = response.read().decode()
        return json.loads(raw) if raw else {}


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def python_step(code):
    steps = [s for s in walk(code) if s.get("name") == "invoke_custom_py_code"]
    assert len(steps) == 1, len(steps)
    return steps[0]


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


def property_value():
    """The property's value, None when it is missing or this token may not read properties (the deploy token cannot:
    401). Then --property-exists says it was checked another way (the production MCP server's property_list)."""
    try:
        found = api("GET", "/properties?prefix={}&project_id={}".format(NAME, PROJECT)).get(NAME)
    except urllib.error.HTTPError:
        found = None
    if found is None and "--property-exists" in sys.argv:
        return "off"
    return found


def main():
    live = api("GET", "/recipes/{}".format(RECIPE))
    assert str(live.get("project_id") or PROJECT) == str(PROJECT), live.get("project_id")     # the prod project, never dev
    if "--rollback" in sys.argv:
        version = sys.argv[sys.argv.index("--rollback") + 1]
        put(json.load(open(HERE + "/backup/prod_84282524_before_v{}.json".format(version)))["code"], live["running"])
        print("rolled back to the code of v" + version)
        return
    code = json.loads(live["code"])
    step = python_step(code)
    if "--map-only" in sys.argv:                 # 2026-12-14: only the input and its mapping; the live code stays as it is
        source = step["input"]["code"]
    else:
        source = open(SOURCE).read()
        ast.parse(source)
        step["input"]["code"] = source
    have = property_value()
    print("live v{} running={} mask={}; property {}".format(live["version_no"], live["running"], code.get("mask_data"),
                                                            "= " + repr(have) if have is not None else "missing"))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    created = ""
    if have is None:
        try:
            api("POST", "/properties?project_id={}".format(PROJECT), {"properties": {NAME: "off"}})
        except urllib.error.HTTPError as error:
            created = "HTTP {}: {}".format(error.code, error.read().decode()[:200])
        have = property_value()
    if have is not None:
        code_input = step["input"]["code_input"]
        schema = json.loads(code_input["schema"])
        shown = named(named(step["extended_input_schema"], "code_input")["properties"], "data")["properties"]
        wanted = named(json.load(open(SCHEMA)), NAME)
        for fields in (schema, shown):
            if not named(fields, NAME):
                fields.append(dict(wanted, parent=["code_input", "data"]))
        code_input["schema"] = json.dumps(schema)
        code_input["data"][NAME] = PILL
    else:
        print("the property does not exist and could not be created ({}): the code is pushed, the input is not mapped".format(
            created or "no reason given"))
    json.dump(live, open(HERE + "/backup/prod_84282524_before_v{}.json".format(live["version_no"]), "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    shown_code = json.loads(after["code"])
    now = python_step(shown_code)
    print("saved v{} running={} mask={} code matches={} mapped={} property={!r}".format(
        after["version_no"], after["running"], shown_code.get("mask_data"), now["input"]["code"] == source,
        now["input"]["code_input"]["data"].get(NAME) == PILL, property_value()))


main()
