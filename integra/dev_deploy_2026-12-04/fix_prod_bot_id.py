"""PRODUCTION direct Main (84282527): the trigger filter had the dev bot's user id. Only those ids change.
    python3 -I fix_prod_bot_id.py [--apply | --rollback]"""
import json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPE, DEV_BOT, PROD_BOT = 84282527, "U0CEWGKA6AE", "U0CL84X3LG3"
BACKUP = HERE + "/backup/recipe_84282527_before_bot_id.json"


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ["WORKATO_PROD_API_TOKEN"],
                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


def put(code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(RECIPE))


live = api("GET", "/recipes/{}".format(RECIPE))
if "--rollback" in sys.argv:
    put(json.load(open(BACKUP))["code"], live["running"])
    sys.exit("rolled back")
print("live v{} running={} dev ids: {}".format(live["version_no"], live["running"], live["code"].count(DEV_BOT)))
if "--apply" in sys.argv and DEV_BOT in live["code"]:
    json.dump(live, open(BACKUP, "w"))
    put(live["code"].replace(DEV_BOT, PROD_BOT), live["running"])
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    print("saved v{} running={} dev ids: {} prod ids: {}".format(
        after["version_no"], after["running"], after["code"].count(DEV_BOT), after["code"].count(PROD_BOT)))
