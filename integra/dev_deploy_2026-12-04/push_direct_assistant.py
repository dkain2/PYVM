"""Push integra/workato_direct_assistant.md to the DEV genie "Integra Direct Assistant". The text live before the first
push is saved in backup/. Udemy's copy of this genie is updated by hand.
    python3 -I push_direct_assistant.py [--apply | --rollback]"""
import json, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
GENIE = "gin-AccXxr3B-hBP9TL-CD"
NEW = open(os.path.dirname(HERE) + "/workato_direct_assistant.md").read().rstrip("\n")
SAVED = HERE + "/backup/direct_assistant_before_running_first.txt"


def call(method, body=None):
    request = urllib.request.Request("https://www.workato.com/api/agentic/genies/" + GENIE, method=method,
                                     data=json.dumps(body).encode() if body else None,
                                     headers={"Authorization": "Bearer " + os.environ["WORKATO_API_TOKEN"],
                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode() or "{}")


live = call("GET")["data"]
print("live:", len(live["instructions"]), "chars | new:", len(NEW), "| state", live["state"])
if "--rollback" in sys.argv:
    call("PUT", {"instructions": open(SAVED).read()})
    print("rolled back")
elif "--apply" in sys.argv:
    if not os.path.exists(SAVED):
        open(SAVED, "w").write(live["instructions"])
    call("PUT", {"instructions": NEW})
    after = call("GET")["data"]
    print("saved and read back equal:", after["instructions"].rstrip("\n") == NEW, "| state", after["state"])
else:
    print("dry run: nothing written")
