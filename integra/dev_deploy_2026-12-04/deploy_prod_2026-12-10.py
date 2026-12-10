"""PRODUCTION deploy of the dev Integra project's changes (2026-12-10), everything except the sub-project-genies folder.

What it changes in production (project 18717207, folder 36452242), in this order:
  1. Master Console - ORCHESTRATOR  84026109   only the block that calls Integra: wrapped in "only when the console left a task for Integra"
                                               (spliced from dev 83099030, steps renumbered; nothing else in the recipe changes).
                                               2026-12-10 live: without the renumbering production would not start ("number 26 is out of sequence")
  2. builder - LF                   84026110   the Python step's code (integra/builder/builder.py) and its input schema; the five switch
                                               inputs get the values dev runs with (skill_builder / genie_creator python, integra_retry smart,
                                               plan_digest on, unique_names blank); production's other input mappings are kept
  3. Responder - LF                 84026114   the Python step's code (integra/responder/responder.py); its inputs are unchanged
Not touched: Main, Click, Orchestrator Responder - LF, Master Responder - Main, the analyst skill, daily-kb-sync (identical in dev and production),
the genies (instructions), the data table, connections, and everything in sub-project-genies.

    python3 -I deploy_prod_2026-12-10.py              dry run: reads production and dev, backs production up, checks, writes nothing
    python3 -I deploy_prod_2026-12-10.py --apply      stop, write, read back, start again (a recipe is always started again), one recipe at a time
    python3 -I deploy_prod_2026-12-10.py --rollback   put every backed-up production recipe back (backup/prod_<id>_before.json)
Needs WORKATO_API_TOKEN (dev, read only) and WORKATO_PROD_API_TOKEN (production)."""
import ast, copy, json, os, re, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEV, PROD = os.environ["WORKATO_API_TOKEN"], os.environ["WORKATO_PROD_API_TOKEN"]
ORCH_DEV, ORCH_PROD = 83099030, 84026109
LF_DEV, LF_PROD = 83173222, 84026110
RESP_DEV, RESP_PROD = 83918693, 84026114
SWITCHES = ("skill_builder", "genie_creator", "integra_retry", "unique_names", "plan_digest")


def api(token, method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        raise SystemExit("HTTP {} {} {}: {}".format(error.code, method, path, error.read().decode()[:300]))


def py_step(node):
    if node.get("provider") == "py_eval" and node.get("name") == "invoke_custom_py_code":
        return node
    for child in node.get("block") or []:
        found = py_step(child)
        if found:
            return found


def find(node, test, parent=None):
    """(node, parent block list, index) of the first node for which test(node) is true."""
    if test(node):
        return node, parent, None
    for index, child in enumerate(node.get("block") or []):
        if test(child):
            return child, node["block"], index
        found = find(child, test, node["block"])
        if found[0] is not None:
            return found
    return None, None, None


def renumber(node, counter):
    """Step numbers run 0, 1, 2 ... in the order the steps appear (a block's children after their parent)."""
    node["number"] = counter[0]
    counter[0] += 1
    for child in node.get("block") or []:
        renumber(child, counter)


def is_task_if(node):
    return node.get("keyword") == "if" and "left a task for Integra" in str(node.get("comment") or "")


def is_task_try(node):
    return node.get("keyword") == "try" and "Forge's task fails or times out" in str(node.get("comment") or "")


def plan():
    """{recipe id: (live production recipe, new code dict)} and a list of human lines."""
    lines, out = [], {}
    # 1. orchestrator: splice the dev block over the production one
    dev_orch, live_orch = api(DEV, "GET", "/recipes/{}".format(ORCH_DEV)), api(PROD, "GET", "/recipes/{}".format(ORCH_PROD))
    dev_code, prod_code = json.loads(dev_orch["code"]), json.loads(live_orch["code"])
    new_if, _p, _i = find(dev_code, is_task_if)
    old_try, parent, index = find(prod_code, is_task_try)
    already, _p2, _i2 = find(prod_code, is_task_if)
    if already is not None:
        lines.append("ORCHESTRATOR {}: already has the 'only when the console left a task for Integra' block: skipped".format(ORCH_PROD))
    else:
        assert new_if is not None, "dev orchestrator has no 'left a task for Integra' block"
        assert old_try is not None and parent is not None, "production orchestrator has no Integra try block to wrap"
        new_code = copy.deepcopy(prod_code)
        _o, new_parent, new_index = find(new_code, is_task_try)
        new_parent[new_index] = copy.deepcopy(new_if)
        renumber(new_code, [0])                      # Workato refuses to start a recipe whose step numbers are out of sequence
        text_ids = set(re.findall(r"\b\d{8}\b", json.dumps(new_if)))
        lines.append("ORCHESTRATOR {} (v{}): wrap the Integra call in an 'if task present'; eight-digit ids inside the block: {}".format(
            ORCH_PROD, live_orch["version_no"], sorted(text_ids) or "none"))
        assert not text_ids - set(re.findall(r"\b\d{8}\b", live_orch["code"])), "the block uses an id production's orchestrator does not"
        out[ORCH_PROD] = (live_orch, new_code)
    # 2. builder LF
    dev_lf, live_lf = api(DEV, "GET", "/recipes/{}".format(LF_DEV)), api(PROD, "GET", "/recipes/{}".format(LF_PROD))
    dev_step, prod_code_lf = py_step(json.loads(dev_lf["code"])), json.loads(live_lf["code"])
    new_lf = copy.deepcopy(prod_code_lf)
    step = py_step(new_lf)
    new_text = open(os.path.join(ROOT, "builder", "builder.py")).read()
    ast.parse(new_text)
    step["input"]["code"] = new_text
    dev_names, prod_names = schema_names(dev_step["input"]["code_input"]["schema"]), schema_names(step["input"]["code_input"]["schema"])
    step["input"]["code_input"]["schema"] = copy.deepcopy(dev_step["input"]["code_input"]["schema"])
    if "extended_input_schema" in dev_step:
        step["extended_input_schema"] = copy.deepcopy(dev_step["extended_input_schema"])
    data = step["input"]["code_input"]["data"]
    dev_data = dev_step["input"]["code_input"]["data"]
    for name in SWITCHES:
        data[name] = dev_data.get(name, "")
    lines.append("builder - LF {} (v{}): Python {} -> {} chars; input schema +{}; switches set to {}".format(
        LF_PROD, live_lf["version_no"], len(py_step(prod_code_lf)["input"]["code"]), len(new_text), sorted(set(dev_names) - set(prod_names)),
        {k: data[k] for k in SWITCHES}))
    assert not set(prod_names) - set(dev_names), "production has inputs dev lacks: " + str(sorted(set(prod_names) - set(dev_names)))
    out[LF_PROD] = (live_lf, new_lf)
    # 3. responder LF
    live_r = api(PROD, "GET", "/recipes/{}".format(RESP_PROD))
    new_r = json.loads(live_r["code"])
    rstep = py_step(new_r)
    rtext = open(os.path.join(ROOT, "responder", "responder.py")).read()
    ast.parse(rtext)
    lines.append("Responder - LF {} (v{}): Python {} -> {} chars".format(RESP_PROD, live_r["version_no"], len(rstep["input"]["code"]), len(rtext)))
    rstep["input"]["code"] = rtext
    out[RESP_PROD] = (live_r, new_r)
    return out, lines


def schema_names(schema):
    """The input names in a code_input schema (a JSON string or a list)."""
    fields = json.loads(schema) if isinstance(schema, str) else schema
    return [f.get("name") for f in fields]


def backup_path(recipe_id):
    return os.path.join(HERE, "backup", "prod_{}_before.json".format(recipe_id))


def main():
    if "--rollback" in sys.argv:
        for recipe_id in (RESP_PROD, LF_PROD, ORCH_PROD):          # the reverse of the deploy order
            path = backup_path(recipe_id)
            if not os.path.exists(path):
                print("no backup for", recipe_id)
                continue
            old = json.load(open(path))
            api(PROD, "PUT", "/recipes/{}/stop".format(recipe_id))
            try:
                api(PROD, "PUT", "/recipes/{}".format(recipe_id), {"recipe": {"code": old["code"]}})
            finally:
                api(PROD, "PUT", "/recipes/{}/start".format(recipe_id))
            print("rolled back", recipe_id, "to its backed-up version", old.get("version_no"))
        return
    targets, lines = plan()
    print("\n".join(lines))
    for recipe_id, (live, _new) in targets.items():
        if not os.path.exists(backup_path(recipe_id)):
            json.dump(live, open(backup_path(recipe_id), "w"))
    print("backed up production recipes:", sorted(targets))
    if "--apply" not in sys.argv:
        print("dry run: nothing written to production")
        return
    for recipe_id, (live, new_code) in targets.items():            # orchestrator first: it works with the old and the new builder
        print("-> {} ...".format(recipe_id), end=" ", flush=True)
        api(PROD, "PUT", "/recipes/{}/stop".format(recipe_id))
        error = None
        try:
            api(PROD, "PUT", "/recipes/{}".format(recipe_id), {"recipe": {"code": json.dumps(new_code)}})
            after = api(PROD, "GET", "/recipes/{}".format(recipe_id))
            assert after["version_no"] > live["version_no"], "no new version"
            got = json.loads(after["code"])
            if py_step(new_code) is not None and recipe_id != ORCH_PROD:
                assert py_step(got)["input"]["code"] == py_step(new_code)["input"]["code"], "the saved code is not the new code"
            else:
                assert find(got, is_task_if)[0] is not None, "the saved orchestrator has no task-present block"
            print("saved as version", after["version_no"])
        except BaseException as exc:                                              # noqa: BLE001
            error = exc
        finally:
            api(PROD, "PUT", "/recipes/{}/start".format(recipe_id))
        time.sleep(2)
        running = api(PROD, "GET", "/recipes/{}".format(recipe_id))["running"]
        print("   running:", running)
        if error:
            raise SystemExit("FAILED on recipe {}: {!r} (it was started again; earlier recipes stay deployed, --rollback puts all back)".format(recipe_id, error))


main()
