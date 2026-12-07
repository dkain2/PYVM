"""Put integra/integra.md (the slim job description) on the DEV Integra genie, and read it back.
    python3 -I push_integra.py           dry run
    python3 -I push_integra.py --apply   write, verify; the old text is already saved in backup/
    python3 -I push_integra.py --rollback  put the saved old text back"""
import json, os, sys, urllib.request

GENIE = "gin-AbxXsEGp-NgP9gw-CD"
HERE = os.path.dirname(os.path.abspath(__file__))
NEW = open("/Users/dkain/Documents/Claude - Projects/PYVM/integra/integra.md").read()
OLD = open(HERE + "/backup/integra_genie_live_instructions.txt").read()
TOKEN = os.environ["WORKATO_API_TOKEN"]


def call(method, body=None):
    request = urllib.request.Request("https://www.workato.com/api/agentic/genies/" + GENIE, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=60))


live = call("GET")["data"]
print("live now:", len(live["instructions"]), "chars | state", live["state"], "| matches the saved backup:", live["instructions"] == OLD)
if "--rollback" in sys.argv:
    call("PUT", {"instructions": OLD})
    print("rolled back:", call("GET")["data"]["instructions"] == OLD)
elif "--apply" in sys.argv:
    if live["instructions"] != OLD and live["instructions"] != NEW:
        raise SystemExit("the live instructions are neither the backed-up text nor the new text: someone changed them; not overwriting")
    call("PUT", {"instructions": NEW})
    after = call("GET")["data"]
    print("written:", len(after["instructions"]), "chars | read back identical:", after["instructions"] == NEW, "| state", after["state"],
          "| name", after["name"], "| skills", after["skills_count"], "| model", after.get("ai_model"))
else:
    print("would write", len(NEW), "chars (dry run)")
