"""Ninth push of integra/integra.md to the DEV Integra genie (2026-12-09): create_genie writes "What skills do I have?" and "What do I know about these projects?" as sections of their own. The text live before this push is saved as backup/integra_genie_v8_live.txt.
    python3 -I push_integra_v9.py            dry run
    python3 -I push_integra_v9.py --apply    save the live text, write the new one, read it back
    python3 -I push_integra_v9.py --rollback put the saved slim v1 text back"""
import json, os, sys, urllib.request

GENIE = "gin-AbxXsEGp-NgP9gw-CD"
HERE = os.path.dirname(os.path.abspath(__file__))
NEW = open(os.path.dirname(HERE) + "/integra.md").read()
SAVED = HERE + "/backup/integra_genie_v8_live.txt"
TOKEN = os.environ["WORKATO_API_TOKEN"]


def call(method, body=None):
    request = urllib.request.Request("https://www.workato.com/api/agentic/genies/" + GENIE, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=60))


live = call("GET")["data"]
print("live now:", len(live["instructions"]), "chars | new:", len(NEW), "| state", live["state"])
if "--rollback" in sys.argv:
    old = open(SAVED).read()
    call("PUT", {"instructions": old})
    print("rolled back:", call("GET")["data"]["instructions"] == old)
elif "--apply" in sys.argv:
    if not os.path.exists(SAVED):
        open(SAVED, "w").write(live["instructions"])
    call("PUT", {"instructions": NEW})
    after = call("GET")["data"]
    print("saved and read back equal:", after["instructions"] == NEW, "| state", after["state"])
else:
    print("dry run: nothing written")
