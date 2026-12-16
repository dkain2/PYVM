"""2026-12-15, DEV, Coursera TEST and (2026-12-15, the user: "push fix to test and prod") PROD: pushes integra/responder/responder.py (the Python source only)
so a usage question ("top 10 recipes by task consumption") on Udemy's side is answered from Udemy's recipe list.
    python3 -I deploy_udemy_usage.py --target dev|test|prod            dry run: the lines that would change
    python3 -I deploy_udemy_usage.py --target dev|test|prod --apply [--label name] [--full]
    python3 -I deploy_udemy_usage.py --target dev|test|prod --rollback
dev  = the dev direct responder 84276585 (folder 36633115), token WORKATO_API_TOKEN
test = Agent Responder - LF 84355799 (folder 36698724), token COURSERA_WORKATO_TEST_API_TOKEN
prod = (--full: the whole local file, as pushed 2026-12-15 with system_icons; without it only the usage block) Agent Responder - LF 84282524 (project 18717207), token WORKATO_PROD_API_TOKEN
Nothing else in the recipe changes (inputs, mappings, schema)."""
import ast, difflib, json, os, sys, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.dirname(HERE) + "/responder/responder.py"
TARGETS = {"dev": (84276585, 36633115, "WORKATO_API_TOKEN"),
           "test": (84355799, 36698724, "COURSERA_WORKATO_TEST_API_TOKEN"),
           "prod": (84282524, "project 18717207", "WORKATO_PROD_API_TOKEN")}
NAME = sys.argv[sys.argv.index("--target") + 1] if "--target" in sys.argv else ""
if NAME not in TARGETS:
    raise SystemExit("give --target dev, test or prod")
RECIPE, FOLDER, TOKEN_NAME = TARGETS[NAME]
LABEL = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else "udemy_usage"     # names the backup file
BACKUP = HERE + "/backup/{}_recipe_{}_before_{}{}.json".format(NAME, RECIPE, LABEL, "_full" if "--full" in sys.argv else "")
TOKEN = os.environ[TOKEN_NAME]


def api(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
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


def put(code_text, running):
    if running:
        api("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_text}})
    finally:
        if running:
            api("PUT", "/recipes/{}/start".format(RECIPE))


ANCHOR = "    earlier = [] if cid else [t for t in topic if t != question][-2:]       # Udemy has not heard these yet\n"


def only_usage(live_code):
    """prod: the live code with just the usage block added before `earlier = ...` in ask_udemy. The rest of the local
    file (e.g. system_icons, 2026-12-15) is not in prod yet and stays out."""
    local = open(SOURCE).read()
    start = local.index('    # 2026-12-15, the user: "top 10 recipes by task consumption"')
    block = local[start:local.index(ANCHOR, start)]
    assert live_code.count(ANCHOR) == 1 and block not in live_code
    return live_code.replace(ANCHOR, block + ANCHOR)


def main():
    live = api("GET", "/recipes/{}".format(RECIPE))
    if str(FOLDER).startswith("project "):
        assert str(live.get("project_id")) == FOLDER.split()[1], live.get("project_id")      # the prod project
    else:
        assert live["folder_id"] == FOLDER, live["folder_id"]
    if "--rollback" in sys.argv:
        put(json.load(open(BACKUP))["code"], live["running"])
        print("rolled back; running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
        return
    code = json.loads(live["code"])
    step = python_step(code)
    old = step["input"]["code"]
    new = only_usage(old) if NAME == "prod" and "--full" not in sys.argv else open(SOURCE).read()
    ast.parse(new)
    changed = [l for l in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0)
               if l[:1] in "+-" and l[:3] not in ("+++", "---")]
    print("lines changed in the Python source: {}".format(len(changed)))
    print("\n".join(changed[:40]))
    if "--apply" not in sys.argv:
        print("dry run; recipe running:", live["running"])
        return
    json.dump({"id": RECIPE, "code": live["code"]}, open(BACKUP, "w"))
    step["input"]["code"] = new
    put(json.dumps(code), live["running"])
    after = api("GET", "/recipes/{}".format(RECIPE))
    check = python_step(json.loads(after["code"]))["input"]["code"] == new
    print("applied; running: {}; code matches local: {}".format(after["running"], check))


main()
