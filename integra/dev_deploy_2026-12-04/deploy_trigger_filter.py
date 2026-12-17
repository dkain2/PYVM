"""2026-12-16, DEV only: the Slack trigger of "Agent Master Responder - Main" (84276597) ignores messages the Integra apps post
themselves. Before, only IntegraDev (property integra_bot_user_id) was left out, so prod Integra's lines ("Asking Udemy...",
"Which Workato is this about?") in a thread the dev bot also has a row for started three dev jobs each (84276597, 84276596,
84276585) for nothing. The condition is on the trigger, so those events start no job and cost no task.
Added to the trigger condition (all AND): sender is not Integra (U0CL84X3LG3), not IntegraTest (U0CSK54ASQM), and, as a plain
id too, not IntegraDev (U0B2MKCLNTW; the property clause stays).
    python3 -I deploy_trigger_filter.py             dry run
    python3 -I deploy_trigger_filter.py --apply
    python3 -I deploy_trigger_filter.py --rollback  the recipe as it was"""
import copy, json, os, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPE, FOLDER = 84276597, 36633115
BOTS = (("Integra", "U0CL84X3LG3"), ("IntegraTest", "U0CSK54ASQM"), ("IntegraDev", "U0B2MKCLNTW"))
BACKUP = HERE + "/backup/recipe_84276597_before_trigger_filter.json"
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


def change(code):
    """Adds the three conditions; returns how many were added (0 when they are there)."""
    conditions = code["filter"]["conditions"]
    template = next(c for c in conditions if c.get("operand") == "not_equals_to" and '"path":["message","user"]' in str(c.get("lhs")))
    added = 0
    for _name, user_id in BOTS:
        if any(c.get("operand") == "not_equals_to" and c.get("rhs") == user_id for c in conditions):
            continue
        new = copy.deepcopy(template)
        new.update(rhs=user_id, uuid=str(uuid.uuid4()))
        conditions.insert(conditions.index(template) + 1, new)
        added += 1
    return added


def put(code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(RECIPE))


def main():
    live = api("GET", "/recipes/{}".format(RECIPE))
    assert live["folder_id"] == FOLDER, live["folder_id"]            # the DEV master responder, never prod
    if "--rollback" in sys.argv:
        put(json.load(open(BACKUP))["code"], live["running"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    code = json.loads(live["code"])
    before = len(code["filter"]["conditions"])
    added = change(code)
    print("live is v{}, running={}; trigger conditions {} -> {} ({} added)".format(
        live["version_no"], live["running"], before, len(code["filter"]["conditions"]), added))
    if "--apply" not in sys.argv or not added:
        print("dry run (or nothing to add): nothing written")
        return
    if not os.path.exists(BACKUP):
        json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    ids = [c.get("rhs") for c in json.loads(after["code"])["filter"]["conditions"] if c.get("operand") == "not_equals_to"]
    print("now v{}, running={}; excluded senders in the condition: {}".format(
        after["version_no"], after["running"], [u for _n, u in BOTS if u in ids]))


main()
