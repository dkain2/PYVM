"""
build_three_recipes.py -- the "3-recipe pattern" for one Python step (dev workspace, Workato API).

    <Name> - Function      recipe function, one optional input `payload` -> try -> the Python step (masked)
                           -> catch -> Notify Via Email - Callable v2 (44908641). The ONLY copy of the code and the
                           ONLY place tokens are mapped.
    <Name> - SCH           scheduler (daily at --time in --tz; weekly with --weekdays 1 = Mondays) -> try -> call the function with nothing -> catch -> 44908641
    <Name> - Slack Click   Workbot "New event" block_actions:button, trigger condition: action_id starts with --prefix
                           -> try -> call the function with payload = the whole trigger output (.to_json) -> catch -> 44908641
    <Name> - Main          (only with --command /name) Workbot slash command -> try -> call the function with payload =
                           the command's whole `context` (.to_json: user, text, trigger_id, channel...) -> catch -> 44908641.
                           Use it with --no-sch for a pattern that is "one function, one slash command, one click recipe".

The Python decides by itself: a payload means a click, no payload means the scheduled run (see recipe_stopper.py).
Every action step is masked. All three are created STOPPED: map the tokens in the function, start the function first.

USAGE (from this folder)
    python3 build_three_recipes.py --name "Recipe Stopper" --folder 36600529 \
        --code ../../recipe_stopper/recipe_stopper.py \
        --inputs ../../recipe_stopper/recipe_stopper_input_schema.json \
        --outputs ../../recipe_stopper/recipe_stopper_output_schema.json \
        --prefix recipe_stopper_ --time 13:00 --tz Asia/Kolkata \
        --map '{"dry_run": "no"}'                       # dry run: prints the plan, writes nothing
    ... --apply                                          # creates the three recipes (state saved in <name>.ids.json)
    python3 build_three_recipes.py --name "Recipe Stopper" --code ... --inputs ... --outputs ... --push-code
                                                         # later: new code + schemas into the FUNCTION only,
                                                         # mappings kept; stops and restarts it if it was running
Options: --no-sch / --no-click build only the parts wanted; --env-prop is not needed (tokens are mapped by hand).

TOKEN: WORKATO_API_TOKEN from the environment, else the WORKATO_API_TOKEN line of ~/.zshrc. Never printed.

LESSONS BAKED IN (2026-12-07)
  * POST /api/recipes wants folder_id as a STRING.
  * A Python step's code_input.data mappings are DROPPED unless the step carries extended_input_schema (the
    form-schema-builder wrapper with data.properties = the fields). A call step's parameters likewise need an
    extended_input_schema ("Parameters" object with the fields). Mappings are therefore set with a PUT after creation.
  * Workato refuses to change a running recipe: stop, PUT, start.
  * The error call's datapills point at the catch step's `as`, so it is rewritten to the new catch's id.
"""

import argparse
import copy
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://www.workato.com/api"
TPL = json.load(open(os.path.join(HERE, "templates.json")))


def token():
    if os.environ.get("WORKATO_API_TOKEN"):
        return os.environ["WORKATO_API_TOKEN"]
    for line in open(os.path.expanduser("~/.zshrc")):
        m = re.match(r'^\s*[Ee]xport\s+WORKATO_API_TOKEN=["\']?([^"\'\s]+)', line)
        if m:
            return m.group(1)
    sys.exit("no WORKATO_API_TOKEN in the environment or ~/.zshrc")


def api(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]


hexid = lambda: secrets.token_hex(4)                                       # noqa: E731
new_uuid = lambda: str(uuid.uuid4())                                       # noqa: E731
APP = lambda name, acc=None: {"keyword": "application", "name": name, "provider": name,  # noqa: E731
                              "skip_validation": False, "account_id": acc}
PAYLOAD_FIELD = {"control_type": "text-area", "label": "Payload", "name": "payload", "type": "string", "optional": True,
                 "hint": "A Slack click recipe passes the whole Workbot button event (.to_json). Leave out for the "
                         "scheduled run."}


class Spec:
    def __init__(self, args):
        self.name, self.folder = args.name, str(args.folder or "")
        self.code = open(args.code).read()
        self.inputs = json.load(open(args.inputs))
        self.outputs = json.load(open(args.outputs))
        self.prefix, self.time, self.tz = args.prefix, args.time, args.tz
        self.weekdays = ",".join(d.strip() for d in (args.weekdays or "").split(",") if d.strip())
        self.extra = json.loads(args.map) if args.map else {}
        self.command = (args.command or "").strip()
        self.command_words = (args.command_domain, args.command_name, args.command_scope)
        self.state_file = os.path.join(HERE, re.sub(r"[^a-z0-9]+", "_", self.name.lower()).strip("_") + ".ids.json")

    def ids(self):
        return json.load(open(self.state_file)) if os.path.exists(self.state_file) else {}

    def save(self, ids):
        json.dump(ids, open(self.state_file, "w"), indent=1)


def py_fields(spec):
    out = []
    for f in spec.inputs:
        f = dict(f)
        f["parent"] = ["code_input", "data"]
        out.append(f)
    return out


def py_step(spec, number, data):
    eis = copy.deepcopy(TPL["py_extended_input_schema"])
    for top in eis:
        for p in top.get("properties") or []:
            if p.get("name") == "data":
                p["properties"] = py_fields(spec)
    eos = copy.deepcopy(TPL["py_extended_output_schema"])
    eos[0]["properties"] = spec.outputs
    return {"number": number, "provider": "py_eval", "name": "invoke_custom_py_code", "as": hexid(), "keyword": "action",
            "mask_data": True, "comment": "{}: the whole logic. Masked: it carries tokens.".format(spec.name),
            "extended_input_schema": eis, "extended_output_schema": eos,
            "input": {"name": spec.name, "code": spec.code,
                      "code_input": {"schema": json.dumps(py_fields(spec)), "data": data},
                      "code_output_schema_json": json.dumps(spec.outputs), "payload_asset_type": "inline"},
            "uuid": new_uuid()}


def handler(number):
    catch = copy.deepcopy(TPL["catch"])
    old_as = catch["as"]
    catch.update(number=number, uuid=new_uuid(), comment="Handle errors")
    catch["as"] = hexid()
    call = copy.deepcopy(TPL["error_call"])
    call.update(number=number + 1, uuid=new_uuid(), mask_data=True, comment="Send the error to Notify Via Email - Callable v2")
    call["as"] = hexid()
    for k, v in list(call["input"]["parameters"].items()):
        if isinstance(v, str):
            call["input"]["parameters"][k] = v.replace(old_as, catch["as"])
    catch["block"] = [call]
    return catch


def wrap(trigger, first_step):
    tr = {"number": 1, "keyword": "try", "input": {}, "comment": "Watch for failures", "uuid": new_uuid()}
    tr["block"] = [first_step, handler(3)]
    return dict(trigger, block=[tr])


def function_tree(spec):
    trig = {"number": 0, "provider": "workato_recipe_function", "name": "execute", "as": hexid(), "keyword": "trigger",
            "input": {"parameters_schema_json": json.dumps([PAYLOAD_FIELD]), "result_schema_json": "[]"},
            "extended_output_schema": [{"label": "Parameters", "name": "parameters", "type": "object",
                                        "properties": [PAYLOAD_FIELD]}], "uuid": new_uuid()}
    return wrap(trig, py_step(spec, 2, {}))


def function_mappings(spec, fn_tree):
    pill = ("#{_dp('{\"pill_type\":\"output\",\"provider\":\"workato_recipe_function\",\"line\":\"%s\","
            "\"path\":[\"parameters\",\"payload\"]}')}" % fn_tree["as"])
    data = {"payload": pill}
    data.update(spec.extra)
    return data


def call_step(spec, fn_id, params):
    return {"number": 2, "provider": "workato_recipe_function", "name": "call_recipe_async", "as": hexid(),
            "keyword": "action", "mask_data": True, "comment": "Everything happens in {} - Function".format(spec.name),
            "dynamicPickListSelection": {"flow_id": spec.name + " - Function"},
            "input": {"flow_id": str(fn_id), "parameters": params},
            "extended_input_schema": [{"label": "Parameters", "name": "parameters", "type": "object",
                                       "properties": [dict(PAYLOAD_FIELD)]}],
            "uuid": new_uuid()}


DAY_NAMES = {"0": "Sunday", "1": "Monday", "2": "Tuesday", "3": "Wednesday", "4": "Thursday", "5": "Friday",
             "6": "Saturday"}


def sch_tree(spec, fn_id):
    hh, mm = (spec.time.split(":") + ["00"])[:2]
    at = "{:02d}:{:02d}:00.000".format(int(hh), int(mm))
    if spec.weekdays:                    # weekly on these days (Workato numbers them 0 = Sunday .. 6 = Saturday)
        trig = copy.deepcopy(TPL["clock_weekly_trigger"])
        trig["input"] = dict(trig["input"], time_unit="weeks", trigger_every="1", trigger_at=at, timezone=spec.tz,
                             days_of_week=spec.weekdays)
        trig["dynamicPickListSelection"]["days_of_week"] = [
            {"label": DAY_NAMES.get(d, d), "value": d} for d in spec.weekdays.split(",")]
        trig["as"] = hexid()
    else:
        trig = copy.deepcopy(TPL["clock_trigger"])
        trig["input"] = dict(trig["input"], time_unit="days", trigger_every="1", trigger_at=at, timezone=spec.tz)
    trig["uuid"] = new_uuid()
    return wrap(trig, call_step(spec, fn_id, {}))


def click_tree(spec, fn_id):
    trig = copy.deepcopy(TPL["workbot_click_trigger"])
    for c in trig["filter"]["conditions"]:
        c["rhs"], c["uuid"] = spec.prefix, new_uuid()
    pill = ("=_dp('{\"pill_type\":\"output\",\"provider\":\"slack_bot\",\"line\":\"%s\",\"path\":[\"block_actions:button\"]}')"
            ".to_json" % trig["as"])
    return wrap(trig, call_step(spec, fn_id, {"payload": pill}))


def command_tree(spec, fn_id):
    """The slash command: the trigger is the live /iprofile one; the function gets its whole context."""
    trig = copy.deepcopy(TPL["workbot_command_trigger"])
    domain, name, scope = spec.command_words
    trig["input"] = dict(trig["input"], domain=domain, name=name, scope=scope,
                         slash_command={"enable": "true", "name": spec.command})
    trig["description"] = 'New <span class="provider">{} {} {}</span> command to <span class="provider">Slack Workbot</span>'.format(
        domain, name, scope)
    trig["uuid"] = new_uuid()
    pill = ("=_dp('{\"pill_type\":\"output\",\"provider\":\"slack_bot\",\"line\":\"%s\",\"path\":[\"context\"]}')"
            ".to_json" % trig["as"])
    return wrap(trig, call_step(spec, fn_id, {"payload": pill}))


def adopt_main(spec, rid):
    """Give an EXISTING slash-command recipe the new body: its trigger is kept exactly, its steps become
    try -> call the function with the command's whole context -> catch.

    A Workbot command (App / Action / Data words and its slash command) belongs to the recipe that
    defined it: a second recipe with the same words is never sent the command (found 2026-12-17: the
    new Main had no jobs while the old recipe was stopped). So the command's owner is adopted instead
    of duplicated."""
    fn_id = spec.ids().get("function")
    if not fn_id:
        sys.exit("no function id in " + spec.state_file)
    st, r = api("GET", "/recipes/%s" % rid)
    if not isinstance(r, dict) or not r.get("code"):
        sys.exit("cannot read recipe {}: {} {}".format(rid, st, r))
    old = json.loads(r["code"])
    if old.get("name") != "bot_command_v2":
        sys.exit("recipe {} does not start with a Workbot command (it is {})".format(rid, old.get("name")))
    trig = {k: v for k, v in old.items() if k != "block"}
    trig["job_report_config"] = {"custom_column_0": "#{_dp('{\"pill_type\":\"output\",\"provider\":\"slack_bot\","
                                                    "\"line\":\"%s\",\"path\":[\"context\",\"user_name\"]}')}" % trig["as"]}
    trig["job_report_schema"] = [{"name": "custom_column_0", "label": "user"}]
    pill = ("=_dp('{\"pill_type\":\"output\",\"provider\":\"slack_bot\",\"line\":\"%s\",\"path\":[\"context\"]}')"
            ".to_json" % trig["as"])
    tree = wrap(trig, call_step(spec, fn_id, {"payload": pill}))
    config = [APP("slack_bot", TPL["slack_bot_account_id"]), APP("workato_recipe_function")]
    v = put_tree(rid, tree, config, extra={
        "name": spec.name + " - Main",
        "description": "The {} slash command: passes the command's whole context to {} - Function "
                       "(recipe {}). The command belongs to this recipe, so it was re-used, not copied.".format(
                           spec.command or "/command", spec.name, fn_id)})
    ids = spec.ids()
    ids["main"] = int(rid)
    spec.save(ids)
    print("recipe {} is now '{} - Main' -> version {}".format(rid, spec.name, v))


def create(spec, name, tree, config, description):
    st, r = api("POST", "/recipes", {"recipe": {"name": name, "folder_id": spec.folder, "description": description,
                                                "code": json.dumps(tree), "config": json.dumps(config)}})
    if st not in (200, 201) or not isinstance(r, dict) or not r.get("id"):
        sys.exit("create {} failed: {} {}".format(name, st, r))
    put_tree(r["id"], tree)              # a create drops step mappings; the same tree PUT again keeps them
    return r["id"]


def put_tree(rid, tree, config=None, extra=None):
    """PUT a recipe's code (stop / start around it when it runs). Returns the new version.
    `extra` adds fields to the recipe body (name, description)."""
    st, r = api("GET", "/recipes/%s" % rid)
    running = isinstance(r, dict) and r.get("running")
    if running:
        api("PUT", "/recipes/%s/stop" % rid)
    body = {"code": json.dumps(tree)}
    if config:
        body["config"] = json.dumps(config)
    body.update(extra or {})
    st, resp = api("PUT", "/recipes/%s" % rid, {"recipe": body})
    if running:                          # a start right after the update can be lost: check and try again
        for wait in (0, 3, 6, 10):
            time.sleep(wait)
            api("PUT", "/recipes/%s/start" % rid)
            if api("GET", "/recipes/%s?exclude_code=true" % rid)[1].get("running"):
                break
        else:
            print("WARNING: recipe {} did not start again: start it by hand".format(rid))
    if st != 200:
        sys.exit("update {} failed: {} {}".format(rid, st, resp))
    return api("GET", "/recipes/%s" % rid)[1].get("version_no")


def set_function_mappings(spec, fn_id):
    st, r = api("GET", "/recipes/%s" % fn_id)
    tree = json.loads(r["code"])
    py = tree["block"][0]["block"][0]
    fresh = py_step(spec, py["number"], function_mappings(spec, tree))
    py.update({k: fresh[k] for k in ("extended_input_schema", "extended_output_schema", "input", "mask_data")})
    return put_tree(fn_id, tree)


def push_code(spec):
    """New code and schemas into the function's Python step; the mappings already there are kept."""
    fn_id = spec.ids().get("function")
    if not fn_id:
        sys.exit("no function id in " + spec.state_file)
    st, r = api("GET", "/recipes/%s" % fn_id)
    tree = json.loads(r["code"])
    py = tree["block"][0]["block"][0]
    data = py["input"]["code_input"]["data"]
    fresh = py_step(spec, py["number"], data)
    py.update({k: fresh[k] for k in ("extended_input_schema", "extended_output_schema", "input", "mask_data")})
    v = put_tree(fn_id, tree)
    st, r = api("GET", "/recipes/%s" % fn_id)
    live = json.loads(r["code"])["block"][0]["block"][0]["input"]
    print("function {} -> version {} | code == local {} | mappings {}".format(
        fn_id, v, live["code"] == spec.code, sorted(live["code_input"]["data"])))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--name", required=True)
    ap.add_argument("--folder", help="folder id (create only)")
    ap.add_argument("--code", required=True)
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--outputs", required=True)
    ap.add_argument("--prefix", default="", help="Slack action_id prefix the click recipe listens to")
    ap.add_argument("--time", default="13:00")
    ap.add_argument("--tz", default="Asia/Kolkata")
    ap.add_argument("--weekdays", default="", help="weekly instead of daily: Workato day numbers, 0 = Sunday, 1 = Monday")
    ap.add_argument("--map", default="", help='extra constant mappings for the Python step, JSON, e.g. {"dry_run":"no"}')
    ap.add_argument("--command", default="", help="slash command (e.g. /iprofile): also builds '<Name> - Main'")
    ap.add_argument("--command-domain", default="plank", help="Workbot app domain of the command (default plank)")
    ap.add_argument("--command-name", default="channel", help="Workbot command name (default channel)")
    ap.add_argument("--command-scope", default="profile", help="Workbot command scope (default profile)")
    ap.add_argument("--adopt-main", default="", help="recipe id of an existing slash-command recipe to re-use as Main "
                                                     "(its trigger is kept, its steps replaced)")
    ap.add_argument("--no-sch", action="store_true")
    ap.add_argument("--no-click", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--push-code", action="store_true")
    args = ap.parse_args()
    spec = Spec(args)
    if args.push_code:
        push_code(spec)
        return
    if args.adopt_main:
        adopt_main(spec, args.adopt_main)
        return
    if not args.no_click and not spec.prefix:
        sys.exit("--prefix is needed for the click recipe (or --no-click)")
    plan = ["{} - Function: payload -> Python step (masked) -> catch -> 44908641".format(spec.name)]
    if not args.no_sch:
        plan.append("{} - SCH: {} {} {} -> call the function with nothing".format(
            spec.name, "weekly on day(s) " + spec.weekdays if spec.weekdays else "daily", spec.time, spec.tz))
    if spec.command:
        plan.append("{} - Main: slash command {} ({} {} {}) -> call the function with the command's whole context".format(
            spec.name, spec.command, *spec.command_words))
    if not args.no_click:
        plan.append("{} - Slack Click: action_id starts with {} -> call the function with the whole event".format(
            spec.name, spec.prefix))
    print("folder {} | existing ids {}\n  ".format(spec.folder, spec.ids()) + "\n  ".join(plan))
    # build everything once to catch template problems before writing anything
    probe = function_tree(spec)
    sch_tree(spec, 0)
    if spec.prefix:
        click_tree(spec, 0)
    if spec.command:
        command_tree(spec, 0)
    print("trees build fine; Python step mappings:", sorted(function_mappings(spec, probe)))
    if not args.apply:
        print("dry run: nothing created (add --apply)")
        return
    if not spec.folder:
        sys.exit("--folder is needed to create")
    ids = spec.ids()
    if not ids.get("function"):
        ids["function"] = create(spec, spec.name + " - Function", function_tree(spec),
                                 [APP("workato_recipe_function"), APP("py_eval")],
                                 "The whole {} logic in one place. Called by the SCH recipe with nothing and by the Slack "
                                 "Click recipe with the button event in payload. Change the code here only.".format(spec.name))
        spec.save(ids)
    print("function", ids["function"], "-> version", set_function_mappings(spec, ids["function"]))
    if not args.no_sch and not ids.get("sch"):
        ids["sch"] = create(spec, spec.name + " - SCH", sch_tree(spec, ids["function"]),
                            [APP("clock"), APP("workato_recipe_function")],
                            "{} {} {}: calls {} - Function with nothing.".format(
                                "Weekly (days " + spec.weekdays + ")" if spec.weekdays else "Daily", spec.time, spec.tz,
                                spec.name))
        spec.save(ids)
    if spec.command and not ids.get("main"):
        ids["main"] = create(spec, spec.name + " - Main", command_tree(spec, ids["function"]),
                             [APP("slack_bot", TPL["slack_bot_account_id"]), APP("workato_recipe_function")],
                             "The {} slash command: passes the command's whole context to {} - Function.".format(
                                 spec.command, spec.name))
        spec.save(ids)
    if not args.no_click and not ids.get("click"):
        ids["click"] = create(spec, spec.name + " - Slack Click", click_tree(spec, ids["function"]),
                              [APP("slack_bot", TPL["slack_bot_account_id"]), APP("workato_recipe_function")],
                              "Slack buttons whose action_id starts with {}: passes the whole Workbot event to {} - "
                              "Function.".format(spec.prefix, spec.name))
        spec.save(ids)
    print("created:", ids, "(all stopped; map the tokens in the function, start the function first)")


if __name__ == "__main__":
    main()
