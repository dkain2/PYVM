"""2026-12-10: the DEV channel-genie "Responder - LF" (83918693) could answer one @mention twice, because Slack sends it
as two events. Adds only mention_claimed() and its call in ask(), copied from integra/responder/responder.py, to the
code the recipe already runs (which is older than that file). Nothing else in the recipe changes.
    python3 -I deploy_responder_mention_guard.py [--apply | --rollback]
Production's Responder - LF (84026114) would take the same patch: the same code, its own recipe id and backup."""
import json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
RECIPE = 83918693
BACKUP = HERE + "/backup/recipe_83918693_before_mention_guard.json"
TOKEN = os.environ["WORKATO_API_TOKEN"]
ASK = "def ask(input, table, slack, result):\n"
FIRST = "# 2026-12-10: a channel mention reaches the Slack trigger twice (the message, and app_mention), so a channel genie"
BEFORE = "\n    filters = [{\"record_type\": {\"$eq\": GENIE_TYPE}}, {\"channel\": {\"$eq\": channel}}]\n"
SKIPPED = "        result[\"skipped\"] = skipped\n        return\n"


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


def python_step(node):
    if node.get("name") == "invoke_custom_py_code":
        return node
    for child in node.get("block") or []:
        found = python_step(child)
        if found:
            return found


def patched(code):
    local = open(SOURCE).read()
    block = local[local.index(FIRST):local.index(ASK)]
    after_skip = local[local.index(SKIPPED, local.index(ASK)) + len(SKIPPED):]
    call = after_skip[:after_skip.index(BEFORE)]
    assert "mention_claimed(table, result, channel, message_ts)" in call, "unexpected call lines"
    for old, new in ((ASK, block + ASK), (SKIPPED + BEFORE, SKIPPED + call + BEFORE)):
        assert code.count(old) == 1, "the live code does not look as expected"
        code = code.replace(old, new)
    compile(code, "responder", "exec")
    return code


def put(code_text):
    api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        api("PUT", "/recipes/{}/start".format(RECIPE))


def main():
    live = api("GET", "/recipes/{}".format(RECIPE))
    if "--rollback" in sys.argv:
        put(json.load(open(BACKUP))["code"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    code = json.loads(live["code"])
    step = python_step(code)
    if "def mention_claimed" in step["input"]["code"]:
        print("already patched: v{} running={}".format(live["version_no"], live["running"]))
        return
    step["input"]["code"] = patched(step["input"]["code"])
    print("live is v{}, running={}".format(live["version_no"], live["running"]))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    assert python_step(json.loads(after["code"]))["input"]["code"] == step["input"]["code"], "the new code was not saved"
    print("saved as version", after["version_no"], "running:", after["running"])


main()
