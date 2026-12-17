"""
Deploys the Crew Guide to the DEV Workato workspace (where the Workbot "plank" recipes live), on top of the 3-recipe builder.

    python3 deploy_crew_guide.py plan                 # what each command would do, nothing written
    python3 deploy_crew_guide.py build   [--apply]    # "Crew Guide - Function" and "Crew Guide - Slack Click" (builder, stopped)
    python3 deploy_crew_guide.py welcome [--apply]    # "Crew Guide - Welcome": new member / iwelcome -> the function (stopped)
    python3 deploy_crew_guide.py push                 # new info.py + schemas into the function (mappings kept)
    python3 deploy_crew_guide.py slash   [--apply]    # recipe 77054587 (/info): backup, then call the function; the old
                                                      # modal stays as the fallback in its catch branch
    python3 deploy_crew_guide.py start                # function, then click (and the welcome one with --welcome)
    python3 deploy_crew_guide.py revert               # put 77054587 back exactly as the backup holds it
    python3 deploy_crew_guide.py status

Ids are kept in ../workato_patterns/three_recipe/crew_guide.ids.json (function, click) plus welcome there too.
Token: WORKATO_API_TOKEN, as the builder reads it. Never printed. Nothing is created without --apply.

THE SLASH RECIPE AFTER `slash --apply`
    trigger  /info   -> try -> call "Crew Guide - Function" (async) with the command's context as JSON
                        catch -> error mail (44908641), then the OLD "How to use" modal (the original step, kept): if the
                        call cannot be made (the function is stopped, say) the person still gets the old guide.
    The 45 skipped steps left over from a health-check recipe are gone from the live version (the backup and Workato's
    version history keep them).
"""

import argparse
import copy
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BUILDER_DIR = os.path.join(HERE, "..", "workato_patterns", "three_recipe")
FOLDER = "32529039"                       # the plank project folder that holds /info, /iprofile ...
SLASH_RECIPE = 77054587
NAME = "Crew Guide"
PREFIX = "crewguide_"
EXTRA = {"welcome_skip_active": "no"}      # constants mapped on the function (a test: someone who already logs is welcomed too)
TOKENS = {                                # project properties of project 16493240, as Spotter - LF maps them
    "workato_api_token": "dev_workato_api_key_dheeraj",
    "slack_bot_token": "slackbot-key",
}
BACKUP_DIR = os.path.join(HERE, "backup")
DESCRIPTION_SLASH = ("The /info slash command (Workbot, domain plank). Calls Crew Guide - Function with the command's context. "
                     "The function opens the Crew Guide modal. If the call fails, the catch branch opens the old How to use modal.")


def load_builder():
    spec = importlib.util.spec_from_file_location("three_recipe_builder", os.path.join(BUILDER_DIR, "build_three_recipes.py"))
    module = importlib.util.module_from_spec(spec)
    saved, sys.argv = sys.argv, ["x"]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = saved
    return module


B = load_builder()


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def spec():
    pill = lambda name: "#{_dp('{\"pill_type\":\"project_property\",\"property_name\":\"%s\"}')}" % name       # noqa: E731
    args = argparse.Namespace(name=NAME, folder=FOLDER, code=os.path.join(HERE, "info.py"),
                              inputs=os.path.join(HERE, "info_input_schema.json"), outputs=os.path.join(HERE, "info_output_schema.json"),
                              prefix=PREFIX, time="13:00", tz="Asia/Kolkata", weekdays="",
                              map=json.dumps(dict({k: pill(v) for k, v in TOKENS.items()}, **EXTRA)),
                              command="", command_domain="plank", command_name="channel", command_scope="profile")   # newer builder fields, unused here
    return B.Spec(args)


def ids(s):
    return s.ids()


def save(s, new):
    s.save(new)


def pill_whole(trigger_as, path):
    return "=_dp('{\"pill_type\":\"output\",\"provider\":\"slack_bot\",\"line\":\"%s\",\"path\":%s}').to_json" % (trigger_as, json.dumps(path))


def put_with(rid, tree, extra=None):
    """Like the builder's put_tree, plus other recipe fields (description) in the same update."""
    st, r = B.api("GET", "/recipes/%s" % rid)
    running = isinstance(r, dict) and r.get("running")
    if running:
        B.api("PUT", "/recipes/%s/stop" % rid)
    body = {"code": json.dumps(tree)}
    body.update(extra or {})
    st, resp = B.api("PUT", "/recipes/%s" % rid, {"recipe": body})
    if running:
        for wait in (0, 3, 6, 10):
            time.sleep(wait)
            B.api("PUT", "/recipes/%s/start" % rid)
            if B.api("GET", "/recipes/%s?exclude_code=true" % rid)[1].get("running"):
                break
        else:
            print("WARNING: recipe {} did not start again: start it by hand".format(rid))
    if st != 200:
        sys.exit("update {} failed: {} {}".format(rid, st, resp))
    return B.api("GET", "/recipes/%s" % rid)[1].get("version_no")


# ------------------------------------------------------------------------------------------------- welcome recipe


# NOTE (2026-12-17): the live Welcome recipe was changed BY HAND to the `member_joined_channel` event (channel_join never arrived as a
# message event), passing that event's object as the payload. welcome_tree below is the earlier message-event version: do not rebuild
# the live recipe from it. Typed `iwelcome @name` needs a message event, so it is not in the live recipe.
def welcome_tree(s, fn_id):
    """New event `message` in the watched channel, when it is a join or starts with iwelcome -> the function."""
    st, r = B.api("GET", "/recipes/83047407")                    # Spotter - Main: the live message trigger to copy
    template = json.loads(r["code"])
    trig = {k: v for k, v in template.items() if k not in ("block", "job_report_schema", "job_report_config")}
    trig["as"] = "welcome_" + B.hexid()
    trig["uuid"] = B.new_uuid()
    message = [p for p in trig["extended_output_schema"] if p["name"] == "message"][0]
    have = {p["name"] for p in message["properties"]}
    for name, label in (("subtype", "Subtype"), ("bot_id", "Bot id")):
        if name not in have:
            message["properties"].append({"control_type": "text", "label": label, "type": "string", "name": name})
    path = lambda *p: "{\"pill_type\":\"output\",\"provider\":\"slack_bot\",\"line\":\"%s\",\"path\":%s}" % (trig["as"], json.dumps(list(p)))  # noqa: E731
    channel_check = trig["filter"]["conditions"][0]
    channel_check["rhs"] = "#{_dp('%s')}" % path("message", "channel")
    channel_check["uuid"] = B.new_uuid()
    trigger_check = {"operand": "is_true", "rhs": "", "uuid": B.new_uuid(),
                     "lhs": "=(_dp('%s').to_s == 'channel_join') || _dp('%s').to_s.match?(/\\A\\s*iwelcome\\b/i)" % (path("message", "subtype"), path("message", "text"))}
    trig["filter"]["conditions"] = [channel_check, trigger_check]
    pill = "=_dp('%s').to_json" % path("message")
    return B.wrap(trig, B.call_step(s, fn_id, {"payload": pill}))


# ------------------------------------------------------------------------------------------------- slash recipe


def slash_tree(s, fn_id, tree):
    """The /info recipe's tree with its body replaced: call the function; the catch error-mails, then opens the old modal."""
    tree = copy.deepcopy(tree)
    try_step = tree["block"][0]
    assert try_step.get("keyword") == "try", "unexpected recipe shape: no try block"
    catch = next(x for x in try_step["block"] if x.get("keyword") == "catch")
    modal = copy.deepcopy(next(x for x in try_step["block"] if x.get("name") == "block_kit_modals" and not x.get("skip")))
    error_call = catch["block"][0]
    call = B.call_step(s, fn_id, {"payload": pill_whole(tree["as"], ["context"])})
    call["number"] = 2
    catch["number"] = 3
    error_call["number"] = 4
    modal["number"] = 5
    modal["comment"] = "Fallback: the old guide, opened only if the Crew Guide function could not be called"
    catch["block"] = [error_call, modal]
    try_step["block"] = [call, catch]
    return tree


# ------------------------------------------------------------------------------------------------- commands


def cmd_plan(_a):
    s = spec()
    print("folder", FOLDER, "| ids", ids(s))
    print("build   : {0} - Function (code info.py, tokens from project properties {1}) and {0} - Slack Click (action_id starts with {2})".format(
        NAME, ", ".join(TOKENS.values()), PREFIX))
    print("welcome : {} - Welcome (message event in the watched channel: channel_join or iwelcome) -> the function".format(NAME))
    print("slash   : recipe {} -> backup, then call the function; old modal in the catch".format(SLASH_RECIPE))


def builder_args(*extra):
    import subprocess
    cmd = [sys.executable, os.path.join(BUILDER_DIR, "build_three_recipes.py"), "--name", NAME,
           "--code", os.path.join(HERE, "info.py"), "--inputs", os.path.join(HERE, "info_input_schema.json"),
           "--outputs", os.path.join(HERE, "info_output_schema.json")] + list(extra)
    subprocess.check_call(cmd)


def cmd_build(a):
    s = spec()
    extra = ["--folder", FOLDER, "--prefix", PREFIX, "--no-sch", "--map", json.dumps(s.extra)]
    builder_args(*(extra + (["--apply"] if a.apply else [])))


def cmd_push(_a):
    builder_args("--push-code")


def cmd_welcome(a):
    s = spec()
    known = ids(s)
    if not known.get("function"):
        sys.exit("build the function first")
    tree = welcome_tree(s, known["function"])
    print("welcome tree builds fine; trigger condition:", tree["filter"]["conditions"][1]["lhs"][:140], "...")
    if not a.apply:
        print("dry run: nothing created (add --apply)")
        return
    if known.get("welcome"):
        sys.exit("already created: {}".format(known["welcome"]))
    known["welcome"] = B.create(s, NAME + " - Welcome", tree, [B.APP("slack_bot", B.TPL["slack_bot_account_id"]), B.APP("workato_recipe_function")],
                                "A new member joined (channel_join) or someone typed iwelcome @name in the watched channel: passes the message "
                                "event to {} - Function, which sends the welcome button.".format(NAME))
    save(s, known)
    print("created welcome recipe", known["welcome"], "(stopped)")


def cmd_slash(a):
    s = spec()
    known = ids(s)
    if not known.get("function"):
        sys.exit("build the function first")
    st, r = B.api("GET", "/recipes/%s" % SLASH_RECIPE)
    if st != 200:
        sys.exit("cannot read recipe {}: {} {}".format(SLASH_RECIPE, st, r))
    tree = slash_tree(s, known["function"], json.loads(r["code"]))
    n_before = len(json.loads(r["code"])["block"][0]["block"])
    print("recipe {} '{}' running={} v{}: {} steps in the try block -> {} (call, catch[error mail, old modal])".format(
        SLASH_RECIPE, r["name"], r["running"], r["version_no"], n_before, len(tree["block"][0]["block"])))
    if not a.apply:
        print("dry run: nothing changed (add --apply)")
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path = os.path.join(BACKUP_DIR, "recipe_{}_before_crew_guide.json".format(SLASH_RECIPE))
    if not os.path.exists(path):                           # the FIRST backup is the original; never overwritten
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(r, handle, ensure_ascii=False, indent=1)
        print("backup written:", path)
    v = put_with(SLASH_RECIPE, tree, {"description": DESCRIPTION_SLASH})
    print("recipe {} -> version {}".format(SLASH_RECIPE, v))


def cmd_remap(_a):
    s = spec()
    v = B.set_function_mappings(s, ids(s)["function"])
    print("function mappings reset (tokens + {}) -> version {}".format(", ".join(EXTRA), v))


def cmd_revert(_a):
    path = os.path.join(BACKUP_DIR, "recipe_{}_before_crew_guide.json".format(SLASH_RECIPE))
    r = json.loads(read(path))
    v = put_with(SLASH_RECIPE, json.loads(r["code"]), {"description": r.get("description") or ""})
    print("recipe {} put back from the backup -> version {}".format(SLASH_RECIPE, v))


def cmd_start(a):
    s = spec()
    known = ids(s)
    order = [("function", known.get("function")), ("click", known.get("click"))] + ([("welcome", known.get("welcome"))] if a.welcome else [])
    for label, rid in order:
        if not rid:
            print(label, "not built")
            continue
        B.api("PUT", "/recipes/%s/start" % rid)
        time.sleep(2)
        print(label, rid, "running:", B.api("GET", "/recipes/%s?exclude_code=true" % rid)[1].get("running"))


def cmd_status(_a):
    s = spec()
    known = ids(s)
    known = dict(known, slash=SLASH_RECIPE)
    for label, rid in known.items():
        st, r = B.api("GET", "/recipes/%s?exclude_code=true" % rid)
        if isinstance(r, dict):
            print("{:9} {}  v{}  running={}  jobs ok/failed {}/{}  {}".format(label, rid, r.get("version_no"), r.get("running"),
                                                                           r.get("job_succeeded_count"), r.get("job_failed_count"), r.get("name")))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("plan", cmd_plan), ("build", cmd_build), ("welcome", cmd_welcome), ("push", cmd_push), ("slash", cmd_slash),
                     ("start", cmd_start), ("remap", cmd_remap), ("revert", cmd_revert), ("status", cmd_status)):
        p = sub.add_parser(name)
        p.add_argument("--apply", action="store_true")
        p.add_argument("--welcome", action="store_true")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
