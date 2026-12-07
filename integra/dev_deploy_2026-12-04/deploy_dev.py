"""Push integra/builder/builder.py to the DEV console function recipe (builder - LF, 83173222).

    python3 -I deploy_dev.py            # dry run: checks everything, prints what would change, writes nothing
    python3 -I deploy_dev.py --apply    # backs up, stops the recipe, updates it, verifies, starts it again
    python3 -I deploy_dev.py --rollback # puts the backed-up recipe code back

What changes in the Python step (step 2 of the recipe): its `code`, three new optional inputs
(skill_builder, genie_creator, integra_retry) in its input schema, and their values (fixed, dev only).
Nothing else in the recipe is touched. The recipe is always started again, even when a step fails."""
import ast, json, os, sys, time, urllib.error, urllib.request

RECIPE = 83173222
EXPECTED_VERSION = int(os.environ.get("EXPECT_VERSION", "46"))
PYVM = "/Users/dkain/Documents/Claude - Projects/PYVM/integra/builder"
BACKUP = os.path.dirname(os.path.abspath(__file__)) + "/backup/recipe_83173222.json"
SWITCHES = {"skill_builder": "python", "genie_creator": "python", "integra_retry": "smart"}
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


def step2(code):
    def find(node):
        if node.get("provider") == "py_eval" and node.get("name") == "invoke_custom_py_code":
            return node
        for child in node.get("block") or []:
            found = find(child)
            if found:
                return found
    return find(code)


def modified(recipe, new_code):
    code = json.loads(recipe["code"])
    step = step2(code)
    step["input"]["code"] = new_code
    code_input = step["input"]["code_input"]
    schema = json.loads(code_input["schema"])
    local = {f["name"]: f for f in json.load(open(PYVM + "/builder_input_schema.py"))}
    have = {f["name"] for f in schema}
    added = []
    for name, value in SWITCHES.items():
        if name not in have:
            entry = dict(local[name], parent=["code_input", "data"])
            schema.append(entry)
            added.append(entry)
        code_input["data"][name] = value
        field = "code_input.data." + name
        if field not in step["visible_config_fields"]:
            step["visible_config_fields"].append(field)
    code_input["schema"] = json.dumps(schema, separators=(",", ":"))
    for top in step.get("extended_input_schema") or []:
        for prop in top.get("properties") or []:
            if prop.get("name") == "data":
                names = {p["name"] for p in prop["properties"]}
                prop["properties"] += [e for e in added if e["name"] not in names]
    return json.dumps(code), [e["name"] for e in added]


def main():
    if "--rollback" in sys.argv:
        old = json.load(open(BACKUP))
        api("PUT", "/recipes/{}/stop".format(RECIPE))
        try:
            api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": old["code"]}})
        finally:
            api("PUT", "/recipes/{}/start".format(RECIPE))
        print("rolled back to the backed-up code")
        return
    new_code = open(PYVM + "/builder.py").read()
    ast.parse(new_code)
    live = api("GET", "/recipes/{}".format(RECIPE))
    backup = json.load(open(BACKUP))
    if live["version_no"] != EXPECTED_VERSION or live["code"] != backup["code"]:
        raise SystemExit("the live recipe is not the one that was backed up (version {}): someone changed it; "
                         "refusing to overwrite".format(live["version_no"]))
    code_json, added = modified(live, new_code)
    print("python step code: {} -> {} chars; new inputs: {}; values: {}".format(
        len(step2(json.loads(live["code"]))["input"]["code"]), len(new_code), added or "already there", SWITCHES))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    api("PUT", "/recipes/{}/stop".format(RECIPE))
    error = None
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_json}})
        after = api("GET", "/recipes/{}".format(RECIPE))
        got = step2(json.loads(after["code"]))
        assert got["input"]["code"] == new_code, "the saved code is not the new code"
        for name, value in SWITCHES.items():
            assert got["input"]["code_input"]["data"][name] == value, name
        assert after["version_no"] > live["version_no"], "no new version"
        print("saved as version", after["version_no"])
    except BaseException as exc:                                                    # noqa: BLE001
        error = exc
    finally:
        api("PUT", "/recipes/{}/start".format(RECIPE))
    time.sleep(2)
    state = api("GET", "/recipes/{}".format(RECIPE))
    print("running:", state["running"])
    if error:
        raise SystemExit("FAILED after the update: {!r} (the recipe was started again)".format(error))


main()
