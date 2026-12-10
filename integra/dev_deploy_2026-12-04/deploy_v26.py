"""Twenty-sixth push of integra/builder/builder.py to the DEV console function recipe (builder - LF, 83173222).
Only the Python step's `code` changes (2026-12-10): the job-instructions editor gets "Update skills & knowledge": the genie's attached
skills are read from Workato and written as a "What skills do I have?" part (a genie built before had them inside "How do I get things
done?", often out of date: the old list is moved, lines a person wrote are kept, missing skills added, nothing removed), and a
knowledge-base part is added when the genie has a knowledge base. Preview first, read-back after, Restore previous (a line patch).

    python3 -I deploy_v26.py            dry run: backs up the live recipe, checks, writes nothing
    python3 -I deploy_v26.py --apply    stop, update the code, read it back, start again (always started again)
    python3 -I deploy_v26.py --rollback put the backed-up recipe code back (backup/recipe_83173222_v74.json)"""
import ast, json, os, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPE = 83173222
CODE = os.path.dirname(HERE) + "/builder/builder.py"
BACKUP = HERE + "/backup/recipe_83173222_v74.json"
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


def main():
    if "--rollback" in sys.argv:
        old = json.load(open(BACKUP))
        api("PUT", "/recipes/{}/stop".format(RECIPE))
        try:
            api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": old["code"]}})
        finally:
            api("PUT", "/recipes/{}/start".format(RECIPE))
        print("rolled back to the backed-up recipe")
        return
    new_code = open(CODE).read()
    ast.parse(new_code)
    live = api("GET", "/recipes/{}".format(RECIPE))
    if not os.path.exists(BACKUP):
        json.dump(live, open(BACKUP, "w"))
    code = json.loads(live["code"])
    node = step(code)
    data = node["input"]["code_input"]["data"]
    keep = {k: data.get(k) for k in ("skill_builder", "genie_creator", "integra_retry", "unique_names", "plan_digest")}
    print("live is v{}, running={}, switches {}; code {} -> {} chars".format(
        live["version_no"], live["running"], keep, len(node["input"]["code"]), len(new_code)))
    if "--apply" not in sys.argv:
        print("dry run: nothing written")
        return
    node["input"]["code"] = new_code
    api("PUT", "/recipes/{}/stop".format(RECIPE))
    error = None
    try:
        api("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": json.dumps(code)}})
        after = api("GET", "/recipes/{}".format(RECIPE))
        got = step(json.loads(after["code"]))
        assert got["input"]["code"] == new_code, "the saved code is not the new code"
        for k, v in keep.items():
            assert got["input"]["code_input"]["data"].get(k) == v, k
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
