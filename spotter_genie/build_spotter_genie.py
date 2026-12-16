"""
build_spotter_genie.py -- creates the Spotter Genie test set in the Coursera Workato DEV workspace (REST API).

    Spotter Genie - Main        Slack trigger on the project's `test_channel` (NOT the live plank channel), same
                                activity-word condition as Spotter - Main (83047407) -> calls Spotter Genie - LF.
    Spotter Genie - LF          the rounds: Python (ack) -> repeat { Python (plan) -> if it has a question,
                                Assign task to genie "Spotter" } -> Python (commit).
    Spotter Genie - Python LF   the ONLY copy of spotter_genie.py (masked), tokens mapped here from project properties.

Everything is created STOPPED. Step shapes are taken from live recipes (83047214 Spotter - LF, 83047407 Spotter -
Main, 83102097 Orchestrator Responder - LF, 84276585 Agent Responder - LF), never written by hand.
The live Spotter recipes are only read.

USAGE
    python3 build_spotter_genie.py                 # dry run: builds the three trees, prints the plan
    python3 build_spotter_genie.py --apply         # creates what is not made yet (ids in spotter_genie.ids.json)
    python3 build_spotter_genie.py --push-code     # new spotter_genie.py + schemas into Python LF only

TOKEN: WORKATO_API_TOKEN from the environment (dev workspace). Never printed.
"""

import argparse
import copy
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://www.workato.com/api"
IDS = os.path.join(HERE, "spotter_genie.ids.json")
CODE = os.path.join(HERE, "spotter_genie.py")

FOLDER_ID = "36698851"                       # Spotter Genie, under project 16493240 [Genie] Workato Orchestrator
GENIE_HANDLE = "gin-AcfQbtat-AkaGcP-CD"      # Spotter (genie)
LIVE_LF, LIVE_MAIN, ORCH_TEMPLATE, RESP_TEMPLATE = 83047214, 83047407, 83102097, 84276585
TEST_CHANNEL_PROPERTY = "test_channel"       # project property; the live recipe uses trigger_plank_channel
DRY_RUN_PROPERTY = "spotter_genie_dry_run"   # project property, "true" until the user flips it
ERROR_USER = "U038ZCDAY6P"                   # the live recipes post their errors to this person
PROBE = False                                # experiment switch, see python_lf_tree
DEBUG_UNMASK = True                          # test phase: only the Python step stays masked (it carries tokens)

NAMES = {"main": "Spotter Genie - Main", "lf": "Spotter Genie - LF", "py": "Spotter Genie - Python LF"}


def token():
    tok = os.environ.get("WORKATO_API_TOKEN")
    if not tok:
        sys.exit("WORKATO_API_TOKEN is not set")
    return tok


def api(method, path, body=None):
    req = urllib.request.Request(
        BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:600]


def recipe_code(rid):
    st, r = api("GET", "/recipes/%s" % rid)
    if st != 200:
        sys.exit("cannot read recipe %s: %s %s" % (rid, st, r))
    return r, json.loads(r["code"])


hexid = lambda: secrets.token_hex(4)          # noqa: E731
new_uuid = lambda: str(uuid.uuid4())          # noqa: E731


def pill(provider, line, path, kind="output"):
    return "#{_dp('%s')}" % json.dumps({"pill_type": kind, "provider": provider, "line": line, "path": path},
                                         separators=(",", ":"))


def formula_pill(provider, line, path):
    return "=_dp('%s')" % json.dumps({"pill_type": "output", "provider": provider, "line": line, "path": path},
                                      separators=(",", ":"))


def prop_pill(name):
    return "#{_dp('%s')}" % json.dumps({"pill_type": "project_property", "property_name": name}, separators=(",", ":"))


def find(node, **match):
    if all(node.get(k) == v for k, v in match.items()):
        return node
    for ch in node.get("block") or []:
        f = find(ch, **match)
        if f:
            return f
    return None


def renumber(node, counter=None):
    counter = counter if counter is not None else [0]
    node["number"] = counter[0]
    counter[0] += 1
    for ch in node.get("block") or []:
        renumber(ch, counter)
    return node


# ---------------------------------------------------------------- fields
def f_text(name, label=None, hint=None):
    f = {"control_type": "text", "label": label or name, "name": name, "type": "string", "optional": True}
    if hint:
        f["hint"] = hint
    return f


def f_bool(name, label=None):
    return {"control_type": "checkbox", "label": label or name, "render_input": "boolean_conversion",
            "parse_output": "boolean_conversion", "name": name, "type": "boolean", "optional": True,
            "toggle_hint": "Select from option list",
            "toggle_field": {"label": label or name, "control_type": "text", "toggle_hint": "Use custom value",
                             "name": name, "type": "boolean", "optional": True}}


def f_int(name, label=None):
    return {"control_type": "number", "label": label or name, "parse_output": "integer_conversion", "name": name,
            "optional": True, "type": "integer", "render_input": "integer_conversion"}


GENIE_INPUTS = [
    f_text("genie_phase", hint="ack | plan | commit. Blank = the old run with OpenAI."),
    f_text("genie_answers", hint="JSON list of the genie's answers so far (the previous plan round's genie_answers)."),
    f_text("genie_last_answer", hint="The genie's latest answer, with genie_answered = yes."),
    f_text("genie_answered", hint="yes when genie_last_answer is a fresh answer to add."),
    f_text("thinking_ts", hint="The Thinking... message the ack round posted."),
    f_text("fast_extract", hint="on | off (blank = off): read a plain log like 'isteps 5000' in Python, not by the genie."),
]
MESSAGE_PARAMS = [f_text(n) for n in ("text", "user_id", "channel", "message_ts", "thread_ts", "bot_id", "subtype",
                                       "dry_run", "skip_post")]
LF_PARAMS = MESSAGE_PARAMS[:7]                                   # what Main passes; dry_run comes from the property
PY_PARAMS = MESSAGE_PARAMS + GENIE_INPUTS
RESULT = [f_bool("ok", "Succeeded"), f_text("error", "Error"), f_text("skipped", "Skipped"),
          f_text("scenario"), f_text("outcome"), f_text("thread_text"), f_bool("posted_thread"),
          f_int("rows_written"), f_int("llm_calls"), f_bool("llm_used"), f_text("user_name"),
          f_text("thinking_ts"), f_bool("genie_need"), f_text("genie_task"), f_text("genie_kind"),
          f_text("genie_answers"), f_text("genie_phase"), f_text("warnings_text")]
PY_OUT = [f_bool("ok", "Succeeded"), f_text("error", "Error"), f_text("skipped"), f_text("scenario"),
          f_text("outcome"), f_text("thread_text"), f_bool("posted_thread"), f_int("rows_written"),
          f_int("llm_calls"), f_bool("llm_used"), f_text("user_name"), f_text("thinking_ts"),
          f_bool("genie_need"), f_text("genie_task"), f_text("genie_kind"), f_text("genie_answers"),
          f_text("genie_phase"), f_text("warnings_text"), f_text("genie_next"), f_bool("genie_more"),
          {"label": "Warnings", "name": "warnings", "optional": True, "type": "array", "of": "string"}]


def simple(f):
    """A field as the working recipes write it inside parameters_schema_json / result_schema_json."""
    keep = ("control_type", "label", "name", "optional", "type", "hint", "of", "properties")
    return {k: v for k, v in f.items() if k in keep}


def with_parent(fields, parent):
    out = []
    for f in fields:
        f = copy.deepcopy(f)
        f["parent"] = parent
        out.append(f)
    return out


def ext_field(f):
    """A schema field in the extended_* form (extends_schema false)."""
    f = copy.deepcopy(f)
    f.setdefault("extends_schema", False)
    return f


# ---------------------------------------------------------------- the Python step
def python_step(trig_as, extra):
    """The Python step of Spotter Genie - LF: the live Spotter LF's own step (so every attribute is one Workato runs),
    with this set's code, schemas and mappings. `extra` are the mappings that differ (the rounds' variables).
    There is no separate Python function: a return_result in one never gave its caller a result (2026-12-15, many
    tries), while the Python step's output works as a pill in the same recipe."""
    _, live = recipe_code(LIVE_LF)
    py = copy.deepcopy(find(live, provider="py_eval"))
    py.pop("block", None)
    live_data = py["input"]["code_input"]["data"]
    # tokens from the project properties, exactly the pills the live step uses
    data = {"workato_api_token": live_data["workato_api_token"], "slack_bot_token": live_data["slack_bot_token"],
            "enable_coach": "false", "challenge_banner": live_data["challenge_banner"]}
    for name in ("text", "user_id", "channel", "message_ts", "thread_ts", "bot_id", "subtype"):
        data[name] = pill("workato_recipe_function", trig_as, ["parameters", name])
    data.update(extra)
    live_in = json.loads(py["input"]["code_input"]["schema"])
    in_fields = ([{k: v for k, v in f.items() if k != "parent"} for f in live_in] +
                 [dict(g, details={"real_name": g["name"]}) for g in GENIE_INPUTS])
    py["input"] = {"payload_asset_type": "inline", "code": open(CODE).read(), "name": "spotter_genie",
                   "code_input": {"schema": json.dumps(with_parent(in_fields, ["code_input", "data"])), "data": data},
                   "code_output_schema_json": json.dumps(PY_OUT)}
    for top in py["extended_input_schema"]:
        for p in top.get("properties") or []:
            if "properties" in p:
                p["properties"] = with_parent(in_fields, ["code_input", "data"])
    py["extended_output_schema"][0]["properties"] = PY_OUT
    py["toggleCfg"] = {"code_input.data.enable_coach": True}
    py["visible_config_fields"] = (["name", "code_input", "code_output_schema_json", "payload_asset_type", "code",
                                    "code_input.schema", "code_input.data"] +
                                   ["code_input.data." + n for n in data])
    py["mask_data"] = True               # it carries the tokens
    py["comment"] = "spotter_genie.py: the whole Spotter step, one round per run (ack, plan..., commit). Masked: tokens."
    py["description"] = 'Execute <span class="provider">Python</span> code: <span class="provider">spotter_genie</span>'
    return py


# ---------------------------------------------------------------- orchestrator LF
def declare_variable_step(template, as_, names):
    st = copy.deepcopy(template)
    st["as"] = as_
    st["uuid"] = new_uuid()
    schema = [{"control_type": "text", "label": n, "name": n, "type": "string", "optional": True,
               "parent": ["variables", "data"]} for n in names]
    st["input"] = {"variables": {"schema": json.dumps(schema), "data": {n: "" for n in names}}}
    props = [{"control_type": "text", "label": n, "type": "string", "name": n, "optional": True, "sticky": True,
              "extends_schema": False, "parent": ["variables", "data"], "hint": "Defaults to nil if not supplied."}
             for n in names]
    for p in st["extended_input_schema"][0]["properties"]:
        if p.get("name") == "data":
            p["properties"] = props
    st["extended_output_schema"] = copy.deepcopy(props)        # the variables as pills (declare_variable_4['answers'])
    st["visible_config_fields"] = ["variables", "variables.schema", "variables.data"] + ["variables.data." + n for n in names]
    return st


def update_variables_step(template, decl, values, comment):
    """values: {variable name: pill or text}. decl is the declare_variable step."""
    st = copy.deepcopy(template)
    st["as"] = "update_variables_" + hexid()[:4]
    st["uuid"] = new_uuid()
    names = list(values)
    keys = ["%s:%s:%s" % (decl["uuid"], decl["as"], n) for n in names]
    st["input"] = dict({"name": "\n".join(keys)}, **values)
    st["dynamicPickListSelection"] = {"name": [{"label": "%s (step %s)" % (n, decl["number"]), "value": k}
                                               for n, k in zip(names, keys)]}
    st["extended_input_schema"] = [{"control_type": "text", "label": n, "type": "string", "name": n,
                                    "optional": True, "sticky": True, "extends_schema": False,
                                    "hint": "Provide a value for the variable. When the value is not supplied, the "
                                            "variable is not updated.", "strip_interpolation": True} for n in names]
    st["visible_config_fields"] = ["name"] + names
    st["comment"] = comment
    st["mask_data"] = not DEBUG_UNMASK
    return st


def lf_tree():
    """Spotter Genie - LF: one recipe. Variables hold the round (phase), the genie's answers so far and the
    Thinking... message; a repeat loop runs the Python step once per round, asks the genie when the round stopped at
    a question, and ends when the Python says there is no next round (commit ran)."""
    _, orch = recipe_code(ORCH_TEMPLATE)
    t_try, t_catch = find(orch, number=1), find(orch, number=21)
    t_genie = find(orch, provider="workato_genie", name="assign_task_to_genie")
    t_decl = find(orch, provider="workato_variable", name="declare_variable")
    t_upd = find(orch, provider="workato_variable", name="update_variables")
    t_repeat = find(orch, keyword="repeat")
    t_while = find(orch, keyword="while_condition")
    t_if = find(orch, number=3)
    t_inner_catch = find(orch, number=15)
    t_post = find(orch, provider="slack_bot", name="post_bot_message")

    trig_as = hexid()
    trig = {"number": 0, "provider": "workato_recipe_function", "name": "execute", "as": trig_as, "keyword": "trigger",
            "input": {"parameters_schema_json": json.dumps([simple(f) for f in LF_PARAMS]), "result_schema_json": "[]"},
            "extended_output_schema": [{"extends_schema": False, "label": "Parameters", "name": "parameters",
                                        "type": "object", "properties": [ext_field(f) for f in LF_PARAMS]}],
            "uuid": new_uuid(), "skip": False, "title": None, "description": None,
            # job report: the words of the message
            "job_report_schema": [{"name": "custom_column_8", "label": "text"}],
            "job_report_config": {"custom_column_8": pill("workato_recipe_function", trig_as, ["parameters", "text"])}}

    decl = declare_variable_step(t_decl, "declare_variable_rounds",
                                 ["phase", "answers", "last_answer", "answered", "thinking_ts"])
    decl["input"]["variables"]["data"] = {"phase": "first", "answers": "", "last_answer": "", "answered": "no",
                                          "thinking_ts": ""}
    decl["comment"] = "The round we are in, what the genie has answered so far, and the Thinking... message."
    decl["mask_data"] = not DEBUG_UNMASK
    var = lambda n: pill("workato_variable", decl["as"], [n])                    # noqa: E731

    py = python_step(trig_as, {"genie_phase": var("phase"), "genie_answers": var("answers"),
                               "genie_last_answer": var("last_answer"), "genie_answered": var("answered"),
                               "thinking_ts": var("thinking_ts"), "dry_run": prop_pill(DRY_RUN_PROPERTY),
                               "fast_extract": "on"})
    out = lambda n: pill("py_eval", py["as"], ["output", n])                      # noqa: E731

    after = update_variables_step(
        t_upd, decl, {"phase": out("genie_next"), "answers": out("genie_answers"), "thinking_ts": out("thinking_ts"),
                      "answered": "no"},
        "Next round; keep the answers and the Thinking... message. The answer just used is spent (answered = no).")

    ask = copy.deepcopy(t_genie)
    ask.update({"as": "assign_task_to_genie_" + hexid()[:4], "uuid": new_uuid(), "mask_data": not DEBUG_UNMASK,
                "comment": "Ask the Spotter genie the question the Python step stopped at."})
    ask["input"] = {"genie_handle": GENIE_HANDLE, "task_instructions": out("genie_task")}
    ask["toggleCfg"] = {"genie_handle": True}
    ask["dynamicPickListSelection"] = {"genie_handle": "Spotter"}
    ask["visible_config_fields"] = ["task_instructions", "genie_handle"]
    got = update_variables_step(
        t_upd, decl,
        # an empty variable value means "not supplied", so every answer carries a mark the Python takes off
        {"last_answer": "[[answer]]" + pill("workato_genie", ask["as"], ["response"]), "answered": "yes"},
        "Hand the genie's answer to the next round.")
    inner_try = copy.deepcopy(t_try)
    inner_try.update(uuid=new_uuid(), comment="A failed genie task is an empty answer, not a failed message.")
    inner_catch = copy.deepcopy(t_inner_catch)
    inner_catch.update({"as": "catch_" + hexid()[:4], "uuid": new_uuid()})
    failed = update_variables_step(
        t_upd, decl, {"last_answer": "[[genie failed]] " + pill("catch", inner_catch["as"], ["message"]), "answered": "yes"},
        "Tell the Python step the genie failed; it uses its plain line.")
    inner_try["block"] = [ask, got, inner_catch]
    inner_catch["block"] = [failed]

    needs = copy.deepcopy(t_if)
    needs.update(uuid=new_uuid(), comment="The round stopped at a question.")
    needs["input"] = {"operand": "and", "type": "compound",
                      "conditions": [{"operand": "is_true", "lhs": out("genie_need")}]}
    needs["block"] = [inner_try]

    loop_end = copy.deepcopy(t_while)
    loop_end.update({"as": "while_condition_" + hexid()[:4], "uuid": new_uuid()})
    loop_end["input"] = {"operand": "and", "type": "compound",
                         "conditions": [{"operand": "is_true", "lhs": out("genie_more")}]}
    loop = copy.deepcopy(t_repeat)
    loop.update({"as": "repeat_" + hexid()[:4], "uuid": new_uuid(),
                 "comment": "One round per run: first (ack + plan), plan again after each genie answer, then commit."})
    loop["block"] = [py, after, needs, loop_end]

    outer_try = copy.deepcopy(t_try)
    outer_try["uuid"] = new_uuid()
    outer_catch = copy.deepcopy(t_catch)
    outer_catch.update({"as": "catch_" + hexid(), "uuid": new_uuid()})
    post = copy.deepcopy(t_post)
    post.update({"as": hexid(), "uuid": new_uuid()})
    post["input"] = {"channel": ERROR_USER, "message": {
        "attachment_text": pill("catch", outer_catch["as"], ["message"]),
        "title": "Spotter Genie - LF", "color": "danger"}}
    post["toggleCfg"] = {"channel": True, "message.color": True}
    outer_catch["block"] = [post]
    outer_try["block"] = [decl, loop, outer_catch]
    trig["block"] = [outer_try]
    return renumber(trig)


# ---------------------------------------------------------------- Main
def main_tree(lf_id):
    _, main = recipe_code(LIVE_MAIN)
    tree = copy.deepcopy(main)
    # the live recipe listens on trigger_plank_channel; this one on the test channel
    for cond in tree["filter"]["conditions"]:
        if "trigger_plank_channel" in str(cond.get("lhs")):
            cond["lhs"] = cond["lhs"].replace("trigger_plank_channel", TEST_CHANNEL_PROPERTY)
            cond["uuid"] = new_uuid()
    assert TEST_CHANNEL_PROPERTY in json.dumps(tree["filter"]), "trigger condition not found"
    call = find(tree, name="call_recipe_async")
    call["input"]["flow_id"] = str(lf_id)
    call["dynamicPickListSelection"] = {"flow_id": NAMES["lf"]}
    for k in list(call["input"]["parameters"]):
        if k not in ("text", "user_id", "channel", "message_ts", "thread_ts"):
            del call["input"]["parameters"][k]
    call["extended_input_schema"] = [{"label": "Parameters", "name": "parameters", "type": "object",
                                      "properties": [ext_field(f) for f in LF_PARAMS]}]
    call["comment"] = "Everything happens in Spotter Genie - LF"
    return renumber(tree)


# ---------------------------------------------------------------- apply
def create(name, tree, config, description):
    st, r = api("POST", "/recipes", {"recipe": {"name": name, "folder_id": FOLDER_ID, "description": description,
                                                "code": json.dumps(tree), "config": json.dumps(config)}})
    if st not in (200, 201) or not isinstance(r, dict) or not r.get("id"):
        sys.exit("create %s failed: %s %s" % (name, st, r))
    put_tree(r["id"], tree)
    return r["id"]


LF_CONFIG = [{"keyword": "application", "name": n, "provider": n, "skip_validation": False,
              "account_id": 12477069 if n == "slack_bot" else None}
             for n in ("workato_recipe_function", "py_eval", "workato_genie", "workato_variable", "slack_bot")]


def put_tree(rid, tree, start=True, config=None):
    """PUT the code (stop first when it runs) and start it again. A recipe Workato refuses to start says why."""
    st, r = api("GET", "/recipes/%s?exclude_code=true" % rid)
    running = isinstance(r, dict) and r.get("running")
    if running:
        api("PUT", "/recipes/%s/stop" % rid)
    body = {"code": json.dumps(tree)}
    if config:
        body["config"] = json.dumps(config)
    st, resp = api("PUT", "/recipes/%s" % rid, {"recipe": body})
    if start:
        for wait in (0, 3, 6):
            time.sleep(wait)
            st_start, started = api("PUT", "/recipes/%s/start" % rid)
            if api("GET", "/recipes/%s?exclude_code=true" % rid)[1].get("running"):
                break
        else:
            print("WARNING: recipe %s did not start: %s" % (rid, json.dumps(started)[:600]))
    if st != 200:
        sys.exit("update %s failed: %s %s" % (rid, st, resp))
    return api("GET", "/recipes/%s?exclude_code=true" % rid)[1].get("version_no")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--push-code", "--push-lf", dest="push", action="store_true",
                    help="rebuild Spotter Genie - LF (code, schemas, mappings, loop) from the templates and PUT it")
    args = ap.parse_args()
    ids = json.load(open(IDS)) if os.path.exists(IDS) else {}
    if args.push:
        v = put_tree(ids["lf"], lf_tree(), config=LF_CONFIG)
        print("LF", ids["lf"], "-> version", v)
        return
    lf_t = lf_tree()
    main_t = main_tree(ids.get("lf") or 0)
    for t in (lf_t, main_t):
        json.dumps(t)
    print("trees build fine. Python code %d chars." % len(open(CODE).read()))
    if not args.apply:
        print("dry run: nothing created (add --apply)")
        return
    if not ids.get("lf"):
        ids["lf"] = create(NAMES["lf"], lf_t, LF_CONFIG,
                           "Runs the Spotter Python step in rounds and asks the Spotter genie every question the "
                           "Python step stops at (replaces OpenAI).")
        json.dump(ids, open(IDS, "w"), indent=1)
    if not ids.get("main"):
        apps = [{"keyword": "application", "name": n, "provider": n, "skip_validation": False,
                 "account_id": 12477069 if n == "slack_bot" else None} for n in ("slack_bot", "workato_recipe_function")]
        ids["main"] = create(NAMES["main"], main_tree(ids["lf"]), apps,
                             "Slack trigger on the project's test_channel (not the live plank channel) -> "
                             "Spotter Genie - LF.")
        json.dump(ids, open(IDS, "w"), indent=1)
    print("created (all stopped):", ids)


if __name__ == "__main__":
    main()
