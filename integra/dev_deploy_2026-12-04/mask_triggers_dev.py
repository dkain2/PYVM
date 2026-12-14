"""2026-12-11: job history showed the Workato API token and the Slack bot token in plain text on line 0 (the recipe
function trigger) of the DEV Responder - LF and the thinking animator: both get the tokens as parameters. This turns on
data masking for those triggers. python3 -I mask_triggers_dev.py [--apply | --rollback]"""
import json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPES = (84276585, 84281764)
TOKEN = os.environ["WORKATO_API_TOKEN"]


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:500]))


def put(recipe, code_text):
    api("PUT", "/recipes/{}/stop".format(recipe))
    try:
        api("PUT", "/recipes/{}".format(recipe), {"recipe": {"code": code_text}})
    finally:
        api("PUT", "/recipes/{}/start".format(recipe))


for recipe in RECIPES:
    backup = HERE + "/backup/recipe_{}_before_mask.json".format(recipe)
    live = api("GET", "/recipes/{}".format(recipe))
    if "--rollback" in sys.argv:
        put(recipe, json.load(open(backup))["code"])
        print(recipe, "rolled back")
        continue
    code = json.loads(live["code"])
    print(recipe, "v{} trigger mask_data={}".format(live["version_no"], code.get("mask_data")))
    if "--apply" in sys.argv and not code.get("mask_data"):
        json.dump(live, open(backup, "w"))
        code["mask_data"] = True
        put(recipe, json.dumps(code))
        time.sleep(2)
        after = api("GET", "/recipes/{}".format(recipe))
        print(recipe, "saved v{} running={} trigger mask_data={}".format(
            after["version_no"], after["running"], json.loads(after["code"]).get("mask_data")))
