"""PRODUCTION copy of deploy_responder_trigger_fix.py: "Master Responder - Main" (84026112) trigger. Its second condition built 'conv:' + channel + ':' +
thread_ts, which fails with "argument must not be nil" on any message that is not in a thread; the failure was shown to
whoever messaged Integra directly, and the event never reached the other recipes listening to it. Now: never a direct
message (those go to the direct responder), then the same two checks as before (a channel genie's keyword, or a reply in
a genie's thread), safe without a thread. Only the trigger condition changes.
    python3 -I deploy_responder_trigger_fix.py [--apply | --rollback]
Production's Master Responder - Main (84026112) needs the same change: the same code, its own recipe id."""
import json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPE = 84026112
BACKUP = HERE + "/backup/prod_84026112_before_trigger_fix.json"
TOKEN = os.environ["WORKATO_PROD_API_TOKEN"]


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


def fixed_filter(old, line):
    first, second = old["conditions"]
    assert old["operand"] == "or" and first["operand"] == "contains" and second["operand"] == "equals_to", "not the old filter"
    assert first["lhs"].startswith("=") and second["lhs"].startswith("=") and "thread_ts" in second["rhs"]

    def pill(name):
        return "_dp('" + json.dumps({"pill_type": "output", "provider": "slack_bot", "line": line,
                                     "path": ["message", name]}, separators=(",", ":")) + "')"

    keywords, thread = first["lhs"][1:], second["lhs"][1:]
    text, ts = pill("text"), pill("thread_ts")
    wanted = ("=(" + text + ".present? ? ((" + keywords + ").include?(" + text + ".upcase) ? 'yes' : '') : '') + "
              "(" + ts + ".present? ? ((" + thread + ") == " + ts + " ? 'yes' : '') : '')")
    return {"type": "compound", "operand": "and", "conditions": [
        {"operand": "not_equals_to", "lhs": "#{" + pill("channel_type") + "}", "rhs": "im",
         "uuid": "b7d0c0b4-6a53-4a3e-9d0e-0f3f6a0f2c11"},
        {"operand": "contains", "lhs": wanted, "rhs": "yes", "uuid": first["uuid"]},
    ]}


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
    if code["filter"]["operand"] == "and":
        print("already fixed: v{} running={}".format(live["version_no"], live["running"]))
        return
    code["filter"] = fixed_filter(code["filter"], code["as"])
    print("live is v{}, running={}".format(live["version_no"], live["running"]))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    if not os.path.exists(BACKUP):
        json.dump(live, open(BACKUP, "w"))
    put(json.dumps(code))
    time.sleep(2)
    after = api("GET", "/recipes/{}".format(RECIPE))
    assert json.loads(after["code"])["filter"] == code["filter"], "the new filter was not saved"
    print("saved as version", after["version_no"], "running:", after["running"])


main()
