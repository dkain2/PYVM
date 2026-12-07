"""Fourth push of integra/builder/builder.py to the DEV console function recipe (builder - LF, 83173222).
Live is v49; this adds the recipe digest for the plan job and its input plan_digest (dev value: on).

    python3 -I deploy_v4.py            dry run: checks everything, writes nothing
    python3 -I deploy_v4.py --apply    stop the recipe, update it, read it back, start it again (always started again)
    python3 -I deploy_v4.py --rollback put the v49 recipe code back (backup/recipe_83173222_v49.json)

Changes in the Python step only: `code`, and one more optional input, plan_digest (dev value: on). The other switch values stay."""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPE = 83173222
PYVM = "/Users/dkain/Documents/Claude - Projects/PYVM/integra/builder"
V47 = HERE + "/backup/recipe_83173222_v49.json"
NEW_INPUTS = {"plan_digest": "on"}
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


def step(node):
    if node.get("provider") == "py_eval" and node.get("name") == "invoke_custom_py_code":
        return node
    for child in node.get("block") or []:
        found = step(child)
        if found:
            return found


def changed(recipe, new_code):
    code = json.loads(recipe["code"])
    node = step(code)
    node["input"]["code"] = new_code
    code_input = node["input"]["code_input"]
    schema = json.loads(code_input["schema"])
    local = {f["name"]: f for f in json.load(open(PYVM + "/builder_input_schema.py"))}
    have = {f["name"] for f in schema}
    added = []
    for name, value in NEW_INPUTS.items():
        if name not in have:
            entry = dict(local[name], parent=["code_input", "data"])
            schema.append(entry)
            added.append(entry)
        code_input["data"][name] = value
        if "code_input.data." + name not in node["visible_config_fields"]:
            node["visible_config_fields"].append("code_input.data." + name)
    # the pasted hints of the inputs that were already there may have changed: keep them in step with the file
    for entry in schema:
        if entry["name"] in local and entry["name"] not in NEW_INPUTS:
            entry["hint"] = local[entry["name"]]["hint"]
    code_input["schema"] = json.dumps(schema, separators=(",", ":"))
    for top in node.get("extended_input_schema") or []:
        for prop in top.get("properties") or []:
            if prop.get("name") == "data":
                have_ext = {p["name"] for p in prop["properties"]}
                prop["properties"] += [e for e in added if e["name"] not in have_ext]
                for p in prop["properties"]:
                    if p["name"] in local and p["name"] not in NEW_INPUTS:
                        p["hint"] = local[p["name"]]["hint"]
    return json.dumps(code), [e["name"] for e in added]


def main():
    if "--rollback" in sys.argv:
        old = json.load(open(V47))
        api("PUT", "/recipes/{}/stop".format(RECIPE))
        try:
            api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": old["code"]}})
        finally:
            api("PUT", "/recipes/{}/start".format(RECIPE))
        print("rolled back to v49")
        return
    new_code = open(PYVM + "/builder.py").read()
    ast.parse(new_code)
    live = api("GET", "/recipes/{}".format(RECIPE))
    if not os.path.exists(V47):
        json.dump(live, open(V47, "w"))
    baseline = json.load(open(V47))
    if live["version_no"] != baseline["version_no"] or live["code"] != baseline["code"]:
        raise SystemExit("the live recipe is not the v49 that was backed up (it is v{}): someone changed it; not overwriting".format(live["version_no"]))
    code_json, added = changed(live, new_code)
    print("python step code: {} -> {} chars; new inputs: {} (values {}); live is v{}".format(
        len(step(json.loads(live["code"]))["input"]["code"]), len(new_code), added or "none", NEW_INPUTS, live["version_no"]))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    api("PUT", "/recipes/{}/stop".format(RECIPE))
    error = None
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": code_json}})
        after = api("GET", "/recipes/{}".format(RECIPE))
        got = step(json.loads(after["code"]))
        assert got["input"]["code"] == new_code, "the saved code is not the new code"
        data = got["input"]["code_input"]["data"]
        for name, value in dict(NEW_INPUTS, skill_builder="python", genie_creator="python", integra_retry="smart", unique_names="old").items():
            assert data[name] == value, name
        assert after["version_no"] > live["version_no"], "no new version"
        print("saved as version", after["version_no"])
    except BaseException as exc:                                                    # noqa: BLE001
        error = exc
    finally:
        api("PUT", "/recipes/{}/start".format(RECIPE))
    time.sleep(2)
    print("running:", api("GET", "/recipes/{}".format(RECIPE))["running"])
    if error:
        raise SystemExit("FAILED after the update: {!r} (the recipe was started again)".format(error))


main()
