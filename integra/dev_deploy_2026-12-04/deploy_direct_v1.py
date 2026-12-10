"""2026-12-10: the three DEV "direct responder" recipes (folder 36633115, copies of the respond folder) answer a direct
message or an @mention of Integra, through the generic genie "Integra Direct Assistant".
    Main 84276597          trigger: a direct message, a mention, or a reply in a thread it is already answering
    Orchestrator 84276596  takes channel_type; passes direct_genie_handle (and dry_run) to the Responder
    Responder - LF 84276585  integra/responder/responder.py + inputs channel_type, direct_genie_handle
Safe to run again (e.g. to push a newer responder.py). The original respond recipes are not touched.
    python3 -I deploy_direct_v1.py [--apply | --rollback]
BOT is the Slack user of the Integra app in this workspace: production needs its own, and its own genie handle."""
import ast, json, os, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE) + "/responder/responder.py"
SCHEMA = os.path.dirname(HERE) + "/responder/responder_input_schema.py"
TOKEN = os.environ["WORKATO_API_TOKEN"]
LF, ORCH, MAIN = 84276585, 84276596, 84276597
GENIE = "gin-AccXxr3B-hBP9TL-CD"          # Integra Direct Assistant
BOT = "U0CEWGKA6AE"                       # the Integra app's own Slack user, dev
HINTS = {
    "channel_type": "ask: the message's channel_type (im = a direct message).",
    "direct_genie_handle": "ask: handle of the genie that answers direct messages and mentions. Blank = channel genies only.",
}


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = response.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:500]))


def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def named(fields, name):
    return next((f for f in fields if f.get("name") == name), None)


def pill(provider, line, *path):
    return "_dp('{}')".format(json.dumps({"pill_type": "output", "provider": provider, "line": line,
                                          "path": list(path)}, separators=(",", ":")))


def text_pill(provider, line, *path):
    return "#{" + pill(provider, line, *path) + "}"


def field(name, **extra):
    return dict({"control_type": "text", "label": name, "type": "string", "name": name, "optional": True,
                 "extends_schema": False, "details": {"real_name": name}, "hint": HINTS[name]}, **extra)


def add_to(fields, name, **extra):
    if not named(fields, name):
        fields.append(field(name, **extra))


def add_trigger_params(code, names):
    """A recipe function's own parameters: the schema JSON and the datapill tree."""
    schema = json.loads(code["input"]["parameters_schema_json"])
    for name in names:
        if not named(schema, name):
            schema.append({"control_type": "text", "label": name, "name": name, "optional": True, "type": "string",
                           "details": {"real_name": name}, "hint": HINTS[name]})
        add_to(named(code["extended_output_schema"], "parameters")["properties"], name)
    code["input"]["parameters_schema_json"] = json.dumps(schema)


def calls(code):
    return [n for n in walk(code) if n.get("provider") == "workato_recipe_function"
            and str(n.get("name", "")).startswith("call_recipe")]


def set_params(step, values):
    step["input"]["parameters"].update(values)
    schema = named(step["extended_input_schema"], "parameters")["properties"]
    for name in values:
        if name in HINTS:
            add_to(schema, name)
        elif not named(schema, name):
            schema.append({"control_type": "text", "label": name, "type": "string", "name": name, "optional": True})


# --- the three changes ------------------------------------------------------

def change_lf(code):
    trigger = code["as"]
    add_trigger_params(code, ("channel_type", "direct_genie_handle"))
    step = next(n for n in walk(code) if n.get("provider") == "py_eval" and n.get("name") == "invoke_custom_py_code")
    step["input"]["code"] = open(CODE).read()
    code_input = step["input"]["code_input"]
    schema = json.loads(code_input["schema"])
    shown = named(named(step["extended_input_schema"], "code_input")["properties"], "data")["properties"]
    for name in ("channel_type", "direct_genie_handle"):
        add_to(schema, name, parent=["code_input", "data"])
        add_to(shown, name, parent=["code_input", "data"])
        code_input["data"][name] = text_pill("workato_recipe_function", trigger, "parameters", name)
    code_input["schema"] = json.dumps(schema)


def change_orchestrator(code):
    trigger = code["as"]
    add_trigger_params(code, ("channel_type",))
    passed = lambda name: text_pill("workato_recipe_function", trigger, "parameters", name)
    steps = calls(code)
    actions = [s["input"]["parameters"].get("action") for s in steps]
    assert actions == ["ask", "review_prepare", "review_advance", "reply", "reply"], actions
    for step in steps:
        values = {"dry_run": passed("dry_run")}
        if step["input"]["parameters"]["action"] == "ask":
            values.update(channel_type=passed("channel_type"), direct_genie_handle="#{_dp('{\"pill_type\":\"project_property\",\"property_name\":\"direct_genie_handle\"}')}")
        set_params(step, values)


def change_main(code):
    if "integra_bot_user_id" in json.dumps(code.get("filter")):
        return                              # the filter reads the property now (dev_bot_property.py): leave it
    line = code["as"]
    p = lambda name: pill("slack_bot", line, "message", name)
    thread_is_ours = ("data_table_query('Integra','Integra',{{where:{{'record_type'=>'direct_conversation',"
                      "'record_key'=>'direct:' + {c}.to_s + ':' + {t}.to_s}},mode:'all',limit:1}})['records'].present?"
                      ).format(c=p("channel"), t=p("thread_ts"))
    addressed = ("=({kind}.to_s == 'im' ? 'yes' : '') + ({text}.to_s.include?('<@{bot}') ? 'yes' : '') + "
                 "({thread}.present? ? ({ours} ? 'yes' : '') : '')").format(
        kind=p("channel_type"), text=p("text"), bot=BOT, thread=p("thread_ts"), ours=thread_is_ours)
    conditions = [
        ("present", text_pill("slack_bot", line, "message", "user"), ""),
        ("not_equals_to", text_pill("slack_bot", line, "message", "user"), BOT),          # never its own lines
        ("not_contains", "=" + p("text") + ".to_s.upcase", "GENIECONFIG"),                 # the console's word
        ("contains", addressed, "yes"),
    ]
    code["filter"] = {"type": "compound", "operand": "and", "conditions": [
        {"operand": operand, "lhs": lhs, "rhs": rhs, "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, "direct/" + str(n)))}
        for n, (operand, lhs, rhs) in enumerate(conditions)]}
    step, = calls(code)
    set_params(step, {"channel_type": text_pill("slack_bot", line, "message", "channel_type")})


CHANGES = ((LF, change_lf), (ORCH, change_orchestrator), (MAIN, change_main))


def backup_path(recipe):
    return HERE + "/backup/direct_{}_before.json".format(recipe)


def put(recipe, code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(recipe))
    try:
        api("PUT", "/recipes/{}".format(recipe), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(recipe))


def main():
    if "--rollback" in sys.argv:
        for recipe, _change in CHANGES:
            old = json.load(open(backup_path(recipe)))
            put(recipe, old["code"], api("GET", "/recipes/{}".format(recipe))["running"])
            print("rolled back", recipe)
        return
    ast.parse(open(CODE).read())
    planned = []
    for recipe, change in CHANGES:
        live = api("GET", "/recipes/{}".format(recipe))
        assert live["folder_id"] == 36633115, (recipe, live["folder_id"])     # never the originals
        if not os.path.exists(backup_path(recipe)):
            json.dump(live, open(backup_path(recipe), "w"))
        code = json.loads(live["code"])
        change(code)
        changed = json.dumps(code, sort_keys=True) != json.dumps(json.loads(live["code"]), sort_keys=True)
        print("{} {} v{} running={}: {}".format(recipe, live["name"], live["version_no"], live["running"],
                                               "to change" if changed else "already as wanted"))
        if changed:
            planned.append((recipe, code, live))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    for recipe, code, live in planned:
        put(recipe, json.dumps(code), live["running"])
        time.sleep(1)
        after = api("GET", "/recipes/{}".format(recipe))
        assert after["version_no"] > live["version_no"], "no new version for {}".format(recipe)
        assert json.loads(after["code"]).get("filter") == code.get("filter"), "the trigger filter was not kept"
        print("saved", recipe, "as version", after["version_no"], "running", after["running"])


main()
