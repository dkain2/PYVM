"""PRODUCTION direct responder: copies the three DEV recipes of folder 36633115 (not the thinking animator) into
recipes/direct responder of the production Integra project, with production's genie, bot user and Slack connection.
New recipes are left STOPPED. Safe to run again (existing recipes are updated while stopped).
    python3 -I deploy_prod_direct.py [--apply]"""
import ast, json, os, sys, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
PROJECT_FOLDER, RECIPES_FOLDER, FOLDER_NAME = 36452242, 36452246, "direct responder"
DEV_LF, DEV_ORCH, DEV_MAIN, ANIMATOR = 84276585, 84276596, 84276597, 84281764
DEV_GENIE, DEV_BOT, PROD_BOT = "gin-AccXxr3B-hBP9TL-CD", "U0CEWGKA6AE", "U0CL84X3LG3"
DEV_SLACK, PROD_SLACK = 22515453, 22548048
GENIE_NAME = "Integra Direct Assistant"


def api(token, method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + os.environ[token], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:500]))


def dev(*a):
    return api("WORKATO_API_TOKEN", *a)


def prod(*a):
    return api("WORKATO_PROD_API_TOKEN", *a)


def walk(node):
    yield node
    for child in node.get("block") or []:
        yield from walk(child)


def without_animator(code):
    """Drops the `if thinking_rotate` block that calls the animator, and renumbers."""
    for node in list(walk(code)):
        if node.get("block"):
            node["block"] = [c for c in node["block"]
                             if not any(str((s.get("input") or {}).get("flow_id")) == str(ANIMATOR) for s in c.get("block") or [])]
    for number, step in enumerate(walk(code)):
        step["number"] = number
    return code


def main():
    apply = "--apply" in sys.argv
    ast.parse(open(SOURCE).read())
    source = dev("GET", "/agentic/genies/" + DEV_GENIE)["data"]
    genies = prod("GET", "/agentic/genies?per_page=50")["data"]
    genie = next((g["id"] for g in genies if g["name"] == GENIE_NAME), None)
    folders = prod("GET", "/folders?parent_id={}&per_page=100".format(RECIPES_FOLDER))
    folder = next((f["id"] for f in folders if f["name"] == FOLDER_NAME), None)
    print("genie:", genie or "to create", "| folder:", folder or "to create")
    if not apply:
        return
    if not genie:
        fields = {k: source[k] for k in ("name", "description", "instructions", "ai_provider") if source.get(k)}
        genie = prod("POST", "/agentic/genies", dict(fields, folder_id=PROJECT_FOLDER))["data"]["id"]
    saved = prod("GET", "/agentic/genies/" + genie)["data"]
    print("genie", genie, "| instructions equal dev:", saved["instructions"].strip() == source["instructions"].strip())
    if not folder:
        folder = prod("POST", "/folders", {"name": FOLDER_NAME, "parent_id": RECIPES_FOLDER})["id"]
    there = {r["name"]: r for r in prod("GET", "/recipes?folder_id={}&per_page=100".format(folder))["items"]}
    new_ids = {}
    for old in (DEV_LF, DEV_ORCH, DEV_MAIN):                  # callee first: the caller needs its new id
        live = dev("GET", "/recipes/{}".format(old))
        code = json.loads(live["code"])
        if old == DEV_LF:
            next(n for n in walk(code) if n.get("name") == "invoke_custom_py_code")["input"]["code"] = open(SOURCE).read()
        if old == DEV_ORCH:
            code = without_animator(code)
        text = json.dumps(code)
        for before, after in [(DEV_GENIE, genie), (DEV_BOT, PROD_BOT)] + [(str(a), str(b)) for a, b in new_ids.items()]:
            text = text.replace(before, after)
        assert str(ANIMATOR) not in text and DEV_GENIE not in text and DEV_BOT not in text
        assert not any(str(i) in text for i in new_ids), "a dev recipe id is left"
        config = live["config"] if isinstance(live["config"], list) else json.loads(live["config"])
        for entry in config:
            if entry.get("account_id") == DEV_SLACK:
                entry["account_id"] = PROD_SLACK
        body = {"name": live["name"], "code": text, "config": json.dumps(config)}
        existing = there.get(live["name"])
        if existing:
            assert not existing["running"], "stop {} first".format(existing["id"])
            prod("PUT", "/recipes/{}".format(existing["id"]), {"recipe": body})
            new_ids[old] = existing["id"]
        else:
            new_ids[old] = prod("POST", "/recipes", {"recipe": dict(body, folder_id=str(folder))})["id"]
        after = prod("GET", "/recipes/{}".format(new_ids[old]))
        print(old, "->", new_ids[old], after["name"], "| folder", after["folder_id"], "| running", after["running"])


main()
