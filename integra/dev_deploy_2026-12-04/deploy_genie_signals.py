"""2026-12-17, the user: "use the genie's structured output for the answer and its reading of the message, then decide on that".
  1. the direct responder gets three text inputs (genie_kind, genie_ticket, genie_asks), the switch genie_signals (a project
     property pill, on | off, blank = off) and the current responder.py;
  2. the orchestrator's genie step (Assign task to genie, the one with a conversation id) gets a structured output: four plain
     text fields (answer, topic_kind, needs_ticket, asks_back). Whatever read the genie's `response` now reads
     structured_output.answer, so the review loop and the Slack card see the same plain text as before; the reply call to the
     responder is handed topic_kind, needs_ticket and asks_back.
    python3 -I deploy_genie_signals.py [--env dev]             show what would change (nothing is written)
    python3 -I deploy_genie_signals.py [--env dev] --apply     do it (backs up both recipes first, in backup/)
    python3 -I deploy_genie_signals.py [--env dev] --rollback  put both recipes back
Dev first (the user's order); test and prod take the same script with --env once dev has been seen working: their property
`genie_signals` is made by hand. Tokens as in deploy_create_jira.py; no token or property value is printed."""
import copy, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import deploy_create_jira as dj                                      # noqa: E402  (api, get, put, pill, prop, add, find, ENVS)

CFG, RESPONDER, ORCHESTRATOR, ENV = dj.CFG, dj.RESPONDER, dj.ORCHESTRATOR, dj.ENV
PROPERTY = "genie_signals"
DEV_PROJECT = 18280980
BACKUP = os.path.join(HERE, "backup", ("" if ENV == "dev" else ENV + "_") + "{}_before_genie_signals.json")

HINT_ANSWER = ("Your reply to the person, exactly as you would have written it without this field. Plain text for Slack, never "
               "JSON. Keep any markers your instructions call for, such as [[NEEDS_HUMAN]] or [[CLARIFY]]. Never put the other "
               "fields' values in it.")
HINT_KIND = ("One lowercase word: the kind of message the person sent. issue = something failed, errored, is stuck, was not created "
             "or synced, shows wrong data, or the person pasted an alert or a job. explain = how a recipe, flow or integration "
             "works, or what it does. howto = how to build, change or do something. lookup = find a recipe, owner, property, table "
             "or run. chat = a greeting, thanks, or anything else. Return only the one word.")
HINT_TICKET = ("yes or no. yes only when the person reports, or asks about, something that is broken, failing, stuck or wrong and a "
               "person has to fix it: an error, a failed job, a missing or wrong record, a pasted alert. no for everything else: how "
               "a flow works (even when they say 'in detail', 'step by step', 'why does it work this way' or 'problem statement'), "
               "what a recipe does, who owns it, a greeting, thanks. Return only yes or no.")
HINT_ASKS = ("yes if your reply is a question back to the person because you need an answer before you can help (which recipe, "
             "which project, which record), otherwise no. Return only yes or no.")
SCHEMA = [{"control_type": "text", "label": name, "name": name, "type": "string", "optional": False, "hint": hint}
          for name, hint in (("answer", HINT_ANSWER), ("topic_kind", HINT_KIND), ("needs_ticket", HINT_TICKET),
                             ("asks_back", HINT_ASKS))]

PARAMS = [{"control_type": "text", "label": name, "name": name, "optional": True, "type": "string",
           "details": {"real_name": name}, "hint": hint} for name, hint in (
    ("genie_kind", "reply: the genie's topic_kind (structured output): issue, explain, howto, lookup or chat."),
    ("genie_ticket", "reply: the genie's needs_ticket (structured output): yes or no. yes = the Create Jira button is offered."),
    ("genie_asks", "reply: the genie's asks_back (structured output): yes = the answer is a question back to the person."))]
SWITCH = {"control_type": "text", "label": PROPERTY, "name": PROPERTY, "optional": True, "type": "string",
          "details": {"real_name": PROPERTY},
          "hint": "on = use the genie's own reading of the message (genie_kind, genie_ticket, genie_asks); blank or off = the word rules decide."}
FROM = {"genie_kind": "topic_kind", "genie_ticket": "needs_ticket", "genie_asks": "asks_back"}


def responder_tree(code):
    tree = copy.deepcopy(code)
    trig = tree["input"]
    trig["parameters_schema_json"] = json.dumps(dj.add(json.loads(trig["parameters_schema_json"]), PARAMS))
    for top in tree.get("extended_output_schema") or []:
        if top.get("name") == "parameters":
            top["properties"] = dj.add(top["properties"], [dict(f, extends_schema=False) for f in PARAMS])
    py = dj.find(tree, lambda n: n.get("name") == "invoke_custom_py_code")
    ci = py["input"]["code_input"]
    ins = PARAMS + [SWITCH]
    ci["schema"] = json.dumps(dj.add(json.loads(ci["schema"]), [dict(f, parent=["code_input", "data"]) for f in ins]))
    for field in PARAMS:
        ci["data"][field["name"]] = dj.pill("workato_recipe_function", tree["as"], ["parameters", field["name"]])
    ci["data"][PROPERTY] = dj.prop(PROPERTY)
    for top in py.get("extended_input_schema") or []:
        for part in top.get("properties") or []:
            if part.get("name") == "data":
                part["properties"] = dj.add(part.get("properties") or [], [dict(f, parent=["code_input", "data"]) for f in ins])
    py["input"]["code"] = open(dj.SOURCE).read()
    return tree


def walk_strings(node, fix):
    """Apply fix to every string in the tree, in place."""
    if isinstance(node, dict):
        for key, value in node.items():
            node[key] = fix(value) if isinstance(value, str) else walk_strings(value, fix)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            node[i] = fix(value) if isinstance(value, str) else walk_strings(value, fix)
    return node


def orchestrator_tree(code):
    tree = copy.deepcopy(code)
    genie = dj.find(tree, lambda n: n.get("name") == "assign_task_to_genie" and "conversation_id" in (n.get("input") or {}))
    if genie is None:
        sys.exit("the orchestrator has no Assign task to genie step with a conversation id")
    line = genie["as"]
    genie["input"]["structured_output"] = json.dumps(SCHEMA, separators=(",", ":"))
    visible = genie.get("visible_config_fields")
    if isinstance(visible, list) and "structured_output" not in visible:
        visible.append("structured_output")
    genie["extended_output_schema"] = [{"label": "Structured output", "name": "structured_output", "type": "object", "properties": copy.deepcopy(SCHEMA)}]
    old = re.compile(r'("line":"%s","path":)\["response"\]' % re.escape(line))
    walk_strings(tree, lambda text: old.sub(r'\1["structured_output","answer"]', text))
    replies = [n for n in dj_all(tree) if n.get("name") == "call_recipe"
               and (n.get("input") or {}).get("parameters", {}).get("action") == "reply"
               and "genie_error" not in n["input"]["parameters"]]
    if len(replies) != 1:
        sys.exit("expected one success reply call to the responder, found {}".format(len(replies)))
    reply = replies[0]
    for name, source in FROM.items():
        reply["input"]["parameters"][name] = dj.pill("workato_genie", line, ["structured_output", source])
    for top in reply.get("extended_input_schema") or []:
        if top.get("name") == "parameters":
            top["properties"] = dj.add(top["properties"], [dict(f, extends_schema=False) for f in PARAMS])
    return tree


def dj_all(node):
    yield node
    for child in node.get("block") or []:
        yield from dj_all(child)


def summary(tree):
    genie = dj.find(tree, lambda n: n.get("name") == "assign_task_to_genie" and "conversation_id" in (n.get("input") or {}))
    text = json.dumps(tree)
    line = genie["as"]
    return {"structured_output set": bool(genie["input"].get("structured_output")),
            "pills still reading response": text.count('\\"line\\":\\"%s\\",\\"path\\":[\\"response\\"]' % line),
            "pills reading structured_output.answer": text.count('\\"line\\":\\"%s\\",\\"path\\":[\\"structured_output\\",\\"answer\\"]' % line),
            "signals handed to the reply": sum(text.count('[\\"structured_output\\",\\"%s\\"]' % s) for s in FROM.values())}


def main():
    live = {rid: dj.get(rid) for rid in (RESPONDER, ORCHESTRATOR)}
    if "--rollback" in sys.argv:
        for rid in (RESPONDER, ORCHESTRATOR):
            dj.put(rid, json.loads(json.load(open(BACKUP.format("recipe_" + str(rid))))["code"]))
            print("rolled back", rid)
        return
    codes = {rid: json.loads(body["code"]) for rid, body in live.items()}
    trees = {RESPONDER: responder_tree(codes[RESPONDER]), ORCHESTRATOR: orchestrator_tree(codes[ORCHESTRATOR])}
    print("{} environment, token {}".format(ENV, CFG["token"]))
    print("orchestrator {} v{} running={}:".format(ORCHESTRATOR, live[ORCHESTRATOR].get("version_no"), live[ORCHESTRATOR].get("running")))
    print("  before:", summary(codes[ORCHESTRATOR]))
    print("  after: ", summary(trees[ORCHESTRATOR]))
    print("responder {} v{}: + {} in, + the switch {} (project property), current responder.py".format(
        RESPONDER, live[RESPONDER].get("version_no"), ", ".join(f["name"] for f in PARAMS), PROPERTY))
    if "--apply" not in sys.argv:
        print("\n(dry run: --apply to do it)")
        return
    for rid in (RESPONDER, ORCHESTRATOR):
        path = BACKUP.format("recipe_" + str(rid))
        if not os.path.exists(path):
            json.dump({"version_no": live[rid].get("version_no"), "code": live[rid]["code"]}, open(path, "w"))
    if ENV == "dev":                                          # test / prod: made by hand (their tokens cannot create properties)
        st, have = dj.api("GET", "/properties?prefix={}&project_id={}".format(PROPERTY, DEV_PROJECT))
        if PROPERTY not in (have if isinstance(have, dict) else {}):
            dj.api("POST", "/properties?project_id={}".format(DEV_PROJECT), {"properties": {PROPERTY: "on"}})
        st, have = dj.api("GET", "/properties?prefix={}&project_id={}".format(PROPERTY, DEV_PROJECT))
        print("project property {} in dev: exists={}, value on={}".format(
            PROPERTY, isinstance(have, dict) and PROPERTY in have, isinstance(have, dict) and have.get(PROPERTY) == "on"))
    dj.put(RESPONDER, trees[RESPONDER])                       # first: the orchestrator maps inputs the responder must already have
    after = dj.get(RESPONDER)
    py = dj.find(json.loads(after["code"]), lambda n: n.get("name") == "invoke_custom_py_code")
    print("responder saved v{} running={} code matches={}".format(after.get("version_no"), after.get("running"),
                                                                  py["input"]["code"] == open(dj.SOURCE).read()))
    dj.put(ORCHESTRATOR, trees[ORCHESTRATOR])
    after = dj.get(ORCHESTRATOR)
    print("orchestrator saved v{} running={}".format(after.get("version_no"), after.get("running")))
    print("  now:", summary(json.loads(after["code"])))


if __name__ == "__main__":
    main()
