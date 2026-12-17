"""DEV (2026-12-16, the user's ask): the Create Jira button and typed "create jira" for Integra.
  1. the direct responder (84276585) gets jira_key / jira_error / jira_context in (action jira_done), a jira_button switch,
     nine jira_* outputs, and the current responder.py;
  2. two function recipes finished from the builder skeletons: "Integra Jira - Coursera" (84386652, connection 22578874, board
     DI, the Jira steps copied from error notifier v2's live recipe 44908641) and "Integra Jira - Udemy" (84386833, connection
     22667776, board ITBSYS--10002): create the ticket, call the responder (jira_done) with the key or the error, return;
  3. Integra Click (84329424) and the orchestrator (84276596) get two IFs after their call to the responder: jira_run and
     system = udemy -> Udemy's function; jira_run and system not udemy -> Coursera's function.
    python3 -I deploy_create_jira.py [--env dev|test|prod]            show what would change (default dev; nothing is written)
    python3 -I deploy_create_jira.py [--env ...] --apply              do it (backs up the three live recipes first, in backup/)
    python3 -I deploy_create_jira.py [--env ...] --apply --code-only  only the responder (new inputs and the current responder.py)
    python3 -I deploy_create_jira.py [--env ...] --rollback           put the three recipes back, stop the two function recipes
dev = the first build (the function recipes were finished from builder skeletons; --apply again only pushes the responder).
test (the Coursera TEST workspace) and prod copy dev's two finished function recipes into their own folder, with their own
responder id, project-property tokens and Jira connections, then edit their responder, Click and orchestrator the same way.
Tokens: WORKATO_API_TOKEN (dev, also read for the copy), COURSERA_WORKATO_TEST_API_TOKEN (test), WORKATO_PROD_API_TOKEN (prod).
No token or property value is printed."""
import copy, json, os, secrets, sys, time, urllib.error, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(os.path.dirname(HERE), "responder", "responder.py")
ENVS = {
    "dev": {"responder": 84276585, "orchestrator": 84276596, "click": 84329424, "folder": 36633115,
            "token": "WORKATO_API_TOKEN", "coursera": 22578874, "udemy": 22667776, "fns": (84386652, 84386833)},
    "test": {"responder": 84355799, "orchestrator": 84355798, "click": 84355800, "folder": 36698724,
             "token": "COURSERA_WORKATO_TEST_API_TOKEN", "coursera": 22660087, "udemy": 22668033, "fns": None},
    "prod": {"responder": 84282524, "orchestrator": 84282526, "click": 84329605, "folder": 36637517,
             "token": "WORKATO_PROD_API_TOKEN", "coursera": 22668020, "udemy": 22668025, "fns": None}}
ENV = sys.argv[sys.argv.index("--env") + 1] if "--env" in sys.argv else "dev"
if ENV not in ENVS:
    sys.exit("--env must be dev, test or prod")
CFG = ENVS[ENV]
RESPONDER, ORCHESTRATOR, CLICK = CFG["responder"], CFG["orchestrator"], CFG["click"]
DEV_RESPONDER, DEV_FNS, ALERT = 84276585, (84386652, 84386833), 44908641
FN_COURSERA, FN_UDEMY = CFG["fns"] or (0, 0)                  # test / prod: made by main()
IDS = os.path.join(HERE, "create_jira_{}.ids.json".format(ENV))
BACKUP = os.path.join(HERE, "backup", ("" if ENV == "dev" else ENV + "_") + "{}_{}_before_create_jira.json")
NAMES = {FN_COURSERA: "Integra Jira - Coursera", FN_UDEMY: "Integra Jira - Udemy"}
DESCRIPTIONS = {
    FN_COURSERA: "Makes the Jira ticket Integra's Create Jira button (or typed 'create jira') asks for on Coursera's Jira (board "
                 "DI, connection 22578874), then calls the responder (jira_done) to put the ticket's link in the Slack thread.",
    FN_UDEMY: "Makes the Jira ticket Integra's Create Jira button (or typed 'create jira') asks for on Udemy's Jira (board "
              "ITBSYS, connection 22667776), then calls the responder (jira_done) to put the ticket's link in the Slack thread."}
NEW_PARAMS = [
    {"control_type": "text", "label": "jira_key", "name": "jira_key", "optional": True, "type": "string",
     "details": {"real_name": "jira_key"}, "hint": "jira_done: the key of the Jira ticket that was made."},
    {"control_type": "text", "label": "jira_error", "name": "jira_error", "optional": True, "type": "string",
     "details": {"real_name": "jira_error"}, "hint": "jira_done: why the Jira ticket could not be made."},
    {"control_type": "text-area", "label": "jira_context", "name": "jira_context", "optional": True, "type": "string",
     "details": {"real_name": "jira_context"}, "hint": "jira_done: the jira_context the step returned with jira_run, unchanged."}]
SWITCH = {"control_type": "text", "label": "jira_button", "name": "jira_button", "optional": True, "type": "string",
          "details": {"real_name": "jira_button"}, "hint": "on (blank = on) or off: the Create Jira button and typed create jira."}
NEW_PARAMS += [
    {"control_type": "text-area", "label": "jira_ai_response", "name": "jira_ai_response", "optional": True, "type": "string",
     "details": {"real_name": "jira_ai_response"}, "hint": "jira_write: the genie's answer (the ticket as JSON)."},
    {"control_type": "text", "label": "jira_title", "name": "jira_title", "optional": True, "type": "string",
     "details": {"real_name": "jira_title"}, "hint": "jira_done: the ticket's final summary, shown under its link."}]
SWITCH_AI = {"control_type": "text", "label": "jira_ai", "name": "jira_ai", "optional": True, "type": "string",
             "details": {"real_name": "jira_ai"}, "hint": "on (blank = on) or off: whether the genie writes the ticket's text."}
DEV_GENIE = "gin-Acg8KcrX-o3wksX-CD"                          # "Integra Jira Writer" (dev)
GENIE_PROPERTY = "jira_genie_handle"
DEV_PROJECT = 18280980
SWITCH_IDS = {"control_type": "text", "label": "jira_user_ids", "name": "jira_user_ids", "optional": True, "type": "string",
              "details": {"real_name": "jira_user_ids"},
              "hint": "Slack member IDs, comma or space separated: only they may create a Jira ticket (blank = anyone)."}
TEXT_OUTPUTS = ("jira_system", "jira_summary", "jira_description", "jira_priority", "jira_labels", "jira_business_value",
                "jira_reporter_email", "jira_assignee_email", "jira_context", "jira_ai_task", "jira_ai")
NEW_OUTPUTS = [
    {"control_type": "checkbox", "label": "Jira run", "name": "jira_run", "optional": True, "type": "boolean",
     "render_input": "boolean_conversion", "parse_output": "boolean_conversion", "toggle_hint": "Select from option list",
     "toggle_field": {"label": "Jira run", "control_type": "text", "toggle_hint": "Use custom value", "name": "jira_run",
                      "optional": True, "type": "boolean"}}] + [
    {"control_type": "text", "label": name.replace("_", " ").capitalize(), "name": name, "optional": True, "type": "string"}
    for name in TEXT_OUTPUTS]
CALLER_PARAMS = ("summary", "description", "business_value", "priority", "labels", "reporter_email", "assignee_email", "ai_task", "context")
CALLER_FROM = {"summary": "jira_summary", "description": "jira_description", "business_value": "jira_business_value",
               "priority": "jira_priority", "labels": "jira_labels", "reporter_email": "jira_reporter_email",
               "assignee_email": "jira_assignee_email", "ai_task": "jira_ai_task", "context": "jira_context"}
REPORTER_FALLBACK = "6241df4b5f63fd0069b0d281"          # the Coursera connection's own account (as error notifier v2 does)


def api(method, path, body=None, token=None):
    req = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + os.environ[token or CFG["token"]],
                                          "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]


def get(rid, token=None):
    st, body = api("GET", "/recipes/{}".format(rid), token=token)
    if st != 200:
        sys.exit("read {} failed: {} {}".format(rid, st, body))
    return body


hexid = lambda: secrets.token_hex(4)                                       # noqa: E731
new_uuid = lambda: str(uuid.uuid4())                                       # noqa: E731


def dp(provider, line, path):
    return "_dp('%s')" % json.dumps({"pill_type": "output", "provider": provider, "line": line, "path": path},
                                    separators=(",", ":"))


pill = lambda provider, line, path: "#{%s}" % dp(provider, line, path)      # noqa: E731


def prop(name):
    return "#{_dp('%s')}" % json.dumps({"pill_type": "project_property", "property_name": name}, separators=(",", ":"))


def find(node, test):
    for child in node.get("block") or []:
        if test(child):
            return child
        hit = find(child, test)
        if hit:
            return hit


def add(fields, extra):
    names = {f.get("name") for f in fields}
    return fields + [copy.deepcopy(f) for f in extra if f["name"] not in names]


def renumber(tree):
    """Every step `number` in order, 0 for the trigger (Workato refuses to start a recipe whose numbers have gaps)."""
    count = [0]

    def walk(node):
        node["number"] = count[0]
        count[0] += 1
        for child in node.get("block") or []:
            walk(child)
    walk(tree)
    return tree


# --- 1. the responder ---------------------------------------------------------------------------------------------
def responder_tree(code):
    tree = copy.deepcopy(code)
    trig = tree["input"]
    trig["parameters_schema_json"] = json.dumps(add(json.loads(trig["parameters_schema_json"]), NEW_PARAMS))
    trig["result_schema_json"] = json.dumps(add(json.loads(trig["result_schema_json"]), NEW_OUTPUTS))
    for top in tree.get("extended_output_schema") or []:
        if top.get("name") == "parameters":
            top["properties"] = add(top["properties"], [dict(f, extends_schema=False) for f in NEW_PARAMS])
    py = find(tree, lambda n: n.get("name") == "invoke_custom_py_code")
    ret = find(tree, lambda n: n.get("name") == "return_result")
    ci = py["input"]["code_input"]
    ins = NEW_PARAMS + [SWITCH, SWITCH_IDS, SWITCH_AI]
    ci["schema"] = json.dumps(add(json.loads(ci["schema"]), [dict(f, parent=["code_input", "data"]) for f in ins]))
    for field in NEW_PARAMS:
        ci["data"][field["name"]] = pill("workato_recipe_function", tree["as"], ["parameters", field["name"]])
    ci["data"]["jira_user_ids"] = prop("jira_user_ids")
    for unmapped in ("jira_button", "jira_ai"):                # redundant switches: no property pill (it shows red until the property exists)
        ci["data"].pop(unmapped, None)
    for top in py.get("extended_input_schema") or []:
        for part in top.get("properties") or []:
            if part.get("name") == "data":
                part["properties"] = add(part.get("properties") or [], [dict(f, parent=["code_input", "data"]) for f in ins])
    py["input"]["code_output_schema_json"] = json.dumps(add(json.loads(py["input"]["code_output_schema_json"]), NEW_OUTPUTS))
    for top in py.get("extended_output_schema") or []:
        top["properties"] = add(top["properties"], NEW_OUTPUTS)
    for field in NEW_OUTPUTS:
        ret["input"]["result"].setdefault(field["name"], pill("py_eval", py["as"], ["output", field["name"]]))
    for top in ret.get("extended_input_schema") or []:
        if top.get("name") == "result":
            top["properties"] = add(top["properties"], [dict(f, extends_schema=False) for f in NEW_OUTPUTS])
    py["input"]["code"] = open(SOURCE).read()
    return tree


# --- 2. the function recipes --------------------------------------------------------------------------------------
def responder_call(number, comment, extra_params, ask_like):
    """A call_recipe step to the responder, shaped like the live Click recipe's (flow_id, tokens from project properties)."""
    step = copy.deepcopy(ask_like)
    step.update(number=number, uuid=new_uuid(), mask_data=True, comment=comment)
    step["as"] = "call_responder_" + hexid()[:4]
    params = {"action": "jira_done", "workato_api_token": prop("workato_api_key"), "slack_bot_token": prop("slack_key")}
    params.update(extra_params)
    step["input"] = {"flow_id": str(RESPONDER), "parameters": params}
    for top in step.get("extended_input_schema") or []:
        if top.get("name") == "parameters":
            keep = [f for f in top["properties"] if f["name"] in ("action", "workato_api_token", "slack_bot_token")]
            top["properties"] = add(keep, [dict(f, extends_schema=False) for f in NEW_PARAMS if f["name"] in params])
    step["extended_output_schema"] = [t for t in step.get("extended_output_schema") or []]
    return step


def result_schema_fields():
    return [{"control_type": "checkbox", "label": "Created", "type": "boolean", "name": "ok", "optional": True,
             "extends_schema": False},
            {"control_type": "text", "label": "Issue key", "type": "string", "name": "key", "optional": True,
             "extends_schema": False},
            {"control_type": "text", "label": "Error", "type": "string", "name": "error", "optional": True,
             "extends_schema": False}]


def function_tree(skeleton, alert, ask_like):
    """The finished Coursera function recipe: trigger -> try { reporter lookup, create issue, tell the responder, return }
    catch { tell the responder why, return }, with the Jira steps copied from error notifier v2's live recipe."""
    tree = copy.deepcopy(skeleton)
    trigger = tree["as"]
    param = lambda name: pill("workato_recipe_function", trigger, ["parameters", name])           # noqa: E731
    main = tree["block"][0]
    kids = main["block"]
    inner = next(k for k in kids if k["keyword"] == "try")                                          # the reporter lookup
    create = next(k for k in kids if k.get("name") == "create_issue")
    call_ok = next(k for k in kids if k.get("name") == "call_recipe")
    ret_ok = next(k for k in kids if k.get("name") == "return_result")
    catch = next(k for k in kids if k["keyword"] == "catch")
    call_err = next(k for k in catch["block"] if k.get("name") == "call_recipe")
    ret_err = next(k for k in catch["block"] if k.get("name") == "return_result")
    live_create = find(alert, lambda n: n.get("name") == "create_issue" and n.get("provider") == "jira"
                       and "customfield_13456" in (n.get("input") or {}))
    live_find = find(alert, lambda n: n.get("name") == "find_user" and n.get("provider") == "jira")

    found, old = copy.deepcopy(live_find), inner["block"][0]
    found["number"], found["as"], found["uuid"], found["comment"] = old["number"], old["as"], new_uuid(), old["comment"]
    email = dp("workato_recipe_function", trigger, ["parameters", "reporter_email"])
    found["input"] = {"query": "=%s.present? ? %s : 'no-email@invalid.invalid'" % (email, email)}
    inner["block"][0] = found
    log = find(inner, lambda n: n.get("name") == "log_message")
    log["input"] = {"message": "Jira found no user for the requester's email: the ticket is made with the connection's "
                               "account as its reporter."}

    node = copy.deepcopy(live_create)
    node["number"], node["as"], node["uuid"], node["comment"] = create["number"], create["as"], new_uuid(), create["comment"]
    who = dp("jira", found["as"], ["accountId"])
    value, summary = dp("workato_recipe_function", trigger, ["parameters", "business_value"]), \
        dp("workato_recipe_function", trigger, ["parameters", "summary"])
    node["input"] = {
        "project_issuetype_id": "DI--3", "sample_project_issuetype_id": "DI--3",
        "summary": param("summary"), "description": param("description"),
        "customfield_13456": "=%s.present? ? %s : %s" % (value, value, summary),
        "priority": param("priority"), "labels": param("labels"),
        "reporter_id": "=%s.present? ? %s : '%s'" % (who, who, REPORTER_FALLBACK)}
    node["toggleCfg"] = {"project_issuetype_id": True, "sample_project_issuetype_id": True, "priority": False}
    node["comment"] = "Create the Jira task on Coursera's DI board from what Integra found in the thread"
    kids[kids.index(create)] = node
    create = node

    ok_call = responder_call(call_ok["number"], call_ok["comment"], {
        "jira_key": pill("jira", create["as"], ["key"]), "jira_context": param("context")}, ask_like)
    ok_call["as"] = call_ok["as"]
    kids[kids.index(call_ok)] = ok_call
    err_call = responder_call(call_err["number"], call_err["comment"], {
        "jira_error": pill("catch", catch["as"], ["message"]), "jira_context": param("context")}, ask_like)
    err_call["as"] = call_err["as"]
    catch["block"][catch["block"].index(call_err)] = err_call
    for step, values in ((ret_ok, {"key": pill("jira", create["as"], ["key"])}),
                         (ret_err, {"error": pill("catch", catch["as"], ["message"])})):
        step["input"] = {"result": values}
        step["extended_input_schema"] = [{"extends_schema": False, "label": "Result", "name": "result", "type": "object",
                                          "properties": [f for f in result_schema_fields() if f["name"] in values]}]
    tree["input"]["result_schema_json"] = json.dumps([
        {"control_type": "checkbox", "label": "Created", "type": "boolean", "name": "ok", "optional": True},
        {"control_type": "text", "label": "Issue key", "type": "string", "name": "key", "optional": True},
        {"control_type": "text", "label": "Error", "type": "string", "name": "error", "optional": True}])
    tree["input"]["parameters_schema_json"] = json.dumps([
        {"control_type": "text", "label": "Summary", "name": "summary", "optional": False, "type": "string"},
        {"control_type": "text-area", "label": "Description", "name": "description", "optional": True, "type": "string"},
        {"control_type": "text-area", "label": "Business value", "name": "business_value", "optional": True, "type": "string"},
        {"control_type": "text", "label": "Priority", "name": "priority", "optional": True, "type": "string"},
        {"control_type": "text", "label": "Labels", "name": "labels", "optional": True, "type": "string"},
        {"control_type": "text", "label": "Reporter email", "name": "reporter_email", "optional": True, "type": "string"},
        {"control_type": "text-area", "label": "Context", "name": "context", "optional": True, "type": "string"}])
    return renumber(tree)


def udemy_tree(coursera, skeleton):
    """Udemy's function: the Coursera tree without the reporter lookup, whose create step is the Udemy skeleton's (ITBSYS)."""
    tree = copy.deepcopy(coursera)
    main = tree["block"][0]
    kids = main["block"]
    kids.remove(next(k for k in kids if k["keyword"] == "try"))
    old = next(k for k in kids if k.get("name") == "create_issue")
    node = copy.deepcopy(find(skeleton, lambda n: n.get("name") == "create_issue"))
    node["number"], node["as"], node["uuid"] = old["number"], old["as"], new_uuid()
    trigger = tree["as"]
    param = lambda name: pill("workato_recipe_function", trigger, ["parameters", name])           # noqa: E731
    node["input"] = {"project_issuetype_id": "ITBSYS--10002", "summary": param("summary"),
                     "description": param("description"), "labels": param("labels")}
    node["toggleCfg"] = {"project_issuetype_id": True}
    node["comment"] = "Create the Jira task on Udemy's ITBSYS board from what Integra found in the thread"
    kids[kids.index(old)] = node
    tree["uuid"] = new_uuid()
    return renumber(tree)


# --- 3. the callers -----------------------------------------------------------------------------------------------
def caller_ifs(first_number, source_as, source_provider, fn_ids):
    """Two IFs: jira_run and system = udemy -> Udemy's function; jira_run and system <> udemy -> Coursera's. The values come
    from the responder call `source_as` (its result)."""
    out = []
    for fn, operand, label in ((FN_UDEMY, "equals_to", "Udemy"), (FN_COURSERA, "not_equals_to", "Coursera")):
        res = lambda name: pill(source_provider, source_as, ["result", name])                         # noqa: E731
        call = {"number": first_number + 1, "keyword": "action", "provider": "workato_recipe_function",
                "name": "call_recipe_async", "as": "call_jira_" + hexid()[:4], "mask_data": True, "uuid": new_uuid(),
                "comment": "Make the ticket on {}'s Jira, then the responder puts its link in the thread".format(label),
                "dynamicPickListSelection": {"flow_id": NAMES[fn]},
                "input": {"flow_id": str(fn), "parameters": {p: res(CALLER_FROM[p]) for p in CALLER_PARAMS}},
                "extended_input_schema": [{"name": "parameters", "label": "Parameters", "type": "object", "properties": [
                    {"control_type": "text", "label": p.replace("_", " ").capitalize(), "name": p, "type": "string",
                     "optional": p != "summary"} for p in CALLER_PARAMS]}],
                "extended_output_schema": [{"name": "result", "label": "Result", "type": "object", "properties": [
                    {"control_type": "text", "label": "Issue key", "name": "key", "type": "string", "optional": True},
                    {"control_type": "text", "label": "Error", "name": "error", "type": "string", "optional": True}]}],
                "visible_config_fields": ["flow_id", "parameters"], "skip": False, "title": None, "description": None}
        cond = {"number": first_number, "keyword": "if", "uuid": new_uuid(),
                "comment": "{}: the Create Jira button or typed 'create jira' asked for a ticket".format(label),
                "input": {"type": "compound", "operand": "and", "conditions": [
                    {"operand": "is_true", "lhs": "=" + dp(source_provider, source_as, ["result", "jira_run"]),
                     "uuid": new_uuid()},
                    {"operand": operand, "lhs": res("jira_system"), "rhs": "udemy", "uuid": new_uuid()}]},
                "block": [call]}
        out.append(cond)
        first_number += 2
    return out


def ensure_caller_params(tree):
    """Every "Make the ticket on ..." call passes assignee_email too (older callers were built without it)."""
    for node in all_nodes(tree):
        if node.get("name") == "call_recipe" and str(node.get("comment") or "").startswith("Make the ticket on"):
            params = node["input"]["parameters"]
            if "assignee_email" not in params and "reporter_email" in params:
                params["assignee_email"] = params["reporter_email"].replace("jira_reporter_email", "jira_assignee_email")
            if "ai_task" not in params and "reporter_email" in params:
                params["ai_task"] = params["reporter_email"].replace("jira_reporter_email", "jira_ai_task")
            node["name"] = "call_recipe_async"                    # the function posts its own result in the thread; a genie may take a while
            node["extended_output_schema"] = []
            for top in node.get("extended_input_schema") or []:
                if top.get("name") == "parameters":
                    top["properties"] = add(top["properties"], [
                        {"control_type": "text", "label": "Assignee email", "name": "assignee_email", "type": "string", "optional": True},
                        {"control_type": "text-area", "label": "Ai task", "name": "ai_task", "type": "string", "optional": True}])
    return tree


def add_result_fields(step):
    for top in step.get("extended_output_schema") or []:
        if top.get("name") == "result":
            top["properties"] = add(top["properties"], [dict(f, extends_schema=False) for f in NEW_OUTPUTS])


def click_tree(code):
    tree = copy.deepcopy(code)
    tried = tree["block"][0]
    ask = next(k for k in tried["block"] if k.get("name") == "call_recipe")
    add_result_fields(ask)
    if find(tried, lambda n: str(n.get("comment") or "").startswith(("Udemy: the Create", "Coursera: the Create"))):
        return renumber(ensure_caller_params(tree))                                # already there
    at = tried["block"].index(ask) + 1
    # after the IF that runs a text button (the existing step 3), before the catch
    at = max(at, next(i for i, k in enumerate(tried["block"]) if k["keyword"] == "if") + 1)
    for n, step in enumerate(caller_ifs(0, ask["as"], "workato_recipe_function", None)):
        tried["block"].insert(at + n, step)
    return renumber(tree)


def orchestrator_tree(code):
    tree = copy.deepcopy(code)
    tried = tree["block"][0]
    ask = next(k for k in tried["block"] if k.get("name") == "call_recipe")
    add_result_fields(ask)
    if find(tried, lambda n: str(n.get("comment") or "").startswith(("Udemy: the Create", "Coursera: the Create"))):
        return renumber(ensure_caller_params(tree))
    at = tried["block"].index(ask) + 1
    for n, step in enumerate(caller_ifs(0, ask["as"], "workato_recipe_function", None)):
        tried["block"].insert(at + n, step)
    return renumber(tree)


def put(rid, tree, name=None, description=None, config=None):
    st, body = api("GET", "/recipes/{}?exclude_code=true".format(rid))
    running = isinstance(body, dict) and body.get("running")
    if running:
        api("PUT", "/recipes/{}/stop".format(rid))
    recipe = {"code": json.dumps(tree)}
    if name:
        recipe["name"] = name
    if description:
        recipe["description"] = description
    if config:
        recipe["config"] = json.dumps(config)
    try:
        st, resp = api("PUT", "/recipes/{}".format(rid), {"recipe": recipe})
    finally:
        if running:
            start(rid)
    if st != 200:
        sys.exit("update {} failed: {} {}".format(rid, st, resp))


def start(rid):
    for wait in (0, 3, 6, 10):
        time.sleep(wait)
        st, resp = api("PUT", "/recipes/{}/start".format(rid))
        if api("GET", "/recipes/{}?exclude_code=true".format(rid))[1].get("running"):
            return True
    print("WARNING: recipe {} did not start: {} {}".format(rid, st, str(resp)[:300]))
    return False


def outline(tree):
    out = []

    def walk(n, d=0):
        out.append("  " * d + "{} #{} {}".format(n.get("keyword"), n.get("number"), (n.get("comment") or n.get("name") or "")[:70]))
        for c in n.get("block") or []:
            walk(c, d + 1)
    walk(tree)
    return "\n".join(out)


def lookup_try(template, trigger, param, comment, log_text):
    """A copy of the reporter-lookup try block (find_user + catch with a log) that looks up `param`'s email instead."""
    block = copy.deepcopy(template)
    for node in all_nodes(block):
        node["uuid"] = new_uuid()
        node["as"] = node["name"] + "_" + hexid()[:4] if node.get("name") else node["keyword"] + "_" + hexid()[:4]
    block["comment"] = comment
    found = find(block, lambda n: n.get("name") == "find_user")
    email = dp("workato_recipe_function", trigger, ["parameters", param])
    found["input"] = {"query": "=%s.present? ? %s : 'no-email@invalid.invalid'" % (email, email)}
    found["comment"] = comment
    log = find(block, lambda n: n.get("name") == "log_message")
    log["input"] = {"message": log_text}
    log["comment"] = log_text
    return block, found["as"]


def account_formula(found_as):
    who = dp("jira", found_as, ["accountId"])
    return "=%s.present? ? %s : '%s'" % (who, who, REPORTER_FALLBACK)


def add_people(coursera, udemy):
    """(coursera tree, udemy tree) with the people lookups; the Coursera function's reporter lookup is the template."""
    c = copy.deepcopy(coursera)
    c_trigger = c["as"]
    c_kids = c["block"][0]["block"]
    c_reporter_try = next(k for k in c_kids if k["keyword"] == "try")
    c_reporter_as = find(c_reporter_try, lambda n: n.get("name") == "find_user")["as"]
    template = copy.deepcopy(c_reporter_try)

    def widen(tree):
        schema = json.loads(tree["input"]["parameters_schema_json"])
        tree["input"]["parameters_schema_json"] = json.dumps(add(schema, [
            {"control_type": "text", "label": "Assignee email", "name": "assignee_email", "optional": True, "type": "string"}]))
        for top in tree.get("extended_output_schema") or []:
            if top.get("name") == "parameters":
                top["properties"] = add(top["properties"], [{"control_type": "text", "label": "Assignee email",
                                                              "name": "assignee_email", "optional": True, "type": "string",
                                                              "extends_schema": False}])

    def has_assignee(tree):
        return any("assignee_email" in json.dumps(n.get("input") or {}) for n in all_nodes(tree) if n.get("name") == "find_user")

    out = []
    for tree, kind in ((c, "coursera"), (copy.deepcopy(udemy), "udemy")):
        if has_assignee(tree):
            for block in all_nodes(tree):                     # an earlier run left the reporter's comment on the assignee's log
                found = find(block, lambda n: n.get("name") == "find_user") if block.get("keyword") == "try" else None
                if found and "assignee_email" in json.dumps(found.get("input") or {}):
                    log = find(block, lambda n: n.get("name") == "log_message")
                    log["comment"] = log["input"]["message"]
            out.append(tree)
            continue
        widen(tree)
        trigger = tree["as"]
        kids = tree["block"][0]["block"]
        create = next(k for k in kids if k.get("name") == "create_issue")
        assign_try, assign_as = lookup_try(
            template, trigger, "assignee_email", "Jira account of the recipe's last editor (assignee). No match must not stop the ticket",
            "Jira found no user for the recipe's last editor: the ticket is assigned to the connection's account.")
        if kind == "udemy":
            report_try, report_as = lookup_try(
                template, trigger, "reporter_email", "Jira account of the person who asked (reporter). No match must not stop the ticket",
                "Jira found no user for the requester's email: the ticket is made with the connection's account as its reporter.")
            at = kids.index(create)
            kids[at:at] = [report_try, assign_try]
            create["input"]["reporter_id"] = account_formula(report_as)
        else:
            report_as = c_reporter_as
            at = kids.index(next(k for k in kids if k["keyword"] == "try")) + 1
            kids.insert(at, assign_try)
        create["input"]["assignee_id"] = account_formula(assign_as)
        create["input"].pop("reporter", None)
        if kind == "udemy":
            create["input"].setdefault("priority", "P2 - Medium")
        out.append(renumber(tree))
    return out[0], out[1]


def add_ai(tree, genie_tpl, ask_like):
    """The genie writes the ticket: IF (a task was built and `jira_genie_handle` is set) -> try { the genie step } catch { log }, then
    the responder's jira_write turns its answer (or, when it gave none, the plain draft) into the final fields that create_issue
    uses. Idempotent."""
    tree = copy.deepcopy(tree)
    if find(tree, lambda n: ((n.get("input") or {}).get("parameters") or {}).get("action") == "jira_write"):
        return tree
    trigger = tree["as"]
    param = lambda name: pill("workato_recipe_function", trigger, ["parameters", name])           # noqa: E731
    tree["input"]["parameters_schema_json"] = json.dumps(add(json.loads(tree["input"]["parameters_schema_json"]), [
        {"control_type": "text-area", "label": "AI task", "name": "ai_task", "optional": True, "type": "string"}]))
    for top in tree.get("extended_output_schema") or []:
        if top.get("name") == "parameters":
            top["properties"] = add(top["properties"], [{"control_type": "text-area", "label": "AI task", "name": "ai_task",
                                                          "optional": True, "type": "string", "extends_schema": False}])
    kids = tree["block"][0]["block"]
    create = next(k for k in kids if k.get("name") == "create_issue")
    template = copy.deepcopy(next(k for k in kids if k["keyword"] == "try"))
    genie = copy.deepcopy(genie_tpl)
    genie.update(uuid=new_uuid(), as_="")
    genie.pop("as_")
    genie["as"] = "assign_task_to_genie_" + hexid()[:4]
    genie["comment"] = "Ask the Integra Jira Writer genie to write the ticket's fields from the thread"
    genie["mask_data"] = True
    genie["input"] = {"genie_handle": prop(GENIE_PROPERTY), "task_instructions": param("ai_task")}
    genie["toggleCfg"] = {"genie_handle": False}
    genie.pop("dynamicPickListSelection", None)
    block = copy.deepcopy(template)
    for node in all_nodes(block):
        node["uuid"] = new_uuid()
        node["as"] = (node["name"] if node.get("name") else node["keyword"]) + "_" + hexid()[:4]
    block["comment"] = "A genie that fails must not stop the ticket: the plain draft is used instead"
    block["block"][0] = genie
    log = find(block, lambda n: n.get("name") == "log_message")
    log["input"] = {"message": "The genie did not write the ticket: the plain draft is used instead."}
    log["comment"] = "The genie did not write the ticket: the plain draft is used instead"
    gate = {"number": 0, "keyword": "if", "uuid": new_uuid(), "comment": "Only when a task was built and the genie is set up (project property jira_genie_handle)",
            "input": {"type": "compound", "operand": "and", "conditions": [
                {"operand": "present", "lhs": param("ai_task"), "rhs": "", "uuid": new_uuid()},
                {"operand": "present", "lhs": prop(GENIE_PROPERTY), "rhs": "", "uuid": new_uuid()}]},
            "block": [block]}
    write = responder_call(0, "Turn the genie's answer into the ticket's final fields (the plain draft where it gave nothing)", {
        "action": "jira_write", "jira_context": param("context"),
        "jira_ai_response": pill("workato_genie", genie["as"], ["response"])}, ask_like)
    out = lambda name: pill("workato_recipe_function", write["as"], ["result", name])             # noqa: E731
    done = next(k for k in kids if k.get("name") == "call_recipe"
                and (k["input"].get("parameters") or {}).get("action") == "jira_done")
    done["input"]["parameters"]["jira_title"] = out("jira_summary")
    for top in done.get("extended_input_schema") or []:
        if top.get("name") == "parameters":
            top["properties"] = add(top["properties"], [dict(f, extends_schema=False) for f in NEW_PARAMS if f["name"] == "jira_title"])
    at = kids.index(create)
    kids[at:at] = [gate, write]
    inputs = create["input"]
    inputs["summary"], inputs["description"], inputs["labels"] = out("jira_summary"), out("jira_description"), out("jira_labels")
    if "customfield_13456" in inputs:                                    # Coursera: Business Value, priority from the severity
        value, summary = dp("workato_recipe_function", write["as"], ["result", "jira_business_value"]), \
            dp("workato_recipe_function", write["as"], ["result", "jira_summary"])
        inputs["customfield_13456"] = "=%s.present? ? %s : %s" % (value, value, summary)
        inputs["priority"] = out("jira_priority")
    return renumber(tree)


def all_nodes(node):
    yield node
    for child in node.get("block") or []:
        yield from all_nodes(child)


def env_function_tree(dev_code, tokens):
    """dev's finished function recipe for this environment: the responder call goes to this environment's responder with this
    environment's token properties (read from its Click recipe), every step gets a fresh uuid."""
    tree = copy.deepcopy(dev_code)
    for node in all_nodes(tree):
        node["uuid"] = new_uuid()
        if node.get("name") == "call_recipe" and (node.get("input") or {}).get("flow_id") == str(DEV_RESPONDER):
            node["input"]["flow_id"] = str(RESPONDER)
            node["input"]["parameters"].update(tokens)
    return tree


def function_config(kind):
    """The recipe's connections, as dev's: the function adapter, Jira with this environment's connection, and (Coursera's
    function logs when the reporter is not found) the Logger adapter."""
    config = [{"keyword": "application", "name": "workato_recipe_function", "provider": "workato_recipe_function",
               "skip_validation": False, "account_id": None},
              {"keyword": "application", "name": "jira", "provider": "jira", "skip_validation": False,
               "account_id": CFG[kind]}]
    config.append({"keyword": "application", "name": "logger", "provider": "logger", "skip_validation": False,
                   "account_id": None})
    config.append({"keyword": "application", "name": "workato_genie", "provider": "workato_genie", "skip_validation": False,
                   "account_id": None})
    return config


def make_function(rid, kind, tree):
    """Update the function recipe `rid`, or create it (stopped) in this environment's folder."""
    name, description = NAMES_BY_KIND[kind], DESCRIPTIONS_BY_KIND[kind]
    if rid:
        put(rid, tree, name, description, function_config(kind))
        return rid
    st, body = api("POST", "/recipes", {"recipe": {"name": name, "folder_id": str(CFG["folder"]), "code": json.dumps(tree),
                                                   "config": json.dumps(function_config(kind)),
                                                   "description": description}})
    if st not in (200, 201) or not isinstance(body, dict) or not body.get("id"):
        sys.exit("create {} failed: {} {}".format(name, st, body))
    put(body["id"], tree)                     # a create drops step mappings; the same tree PUT again keeps them
    return body["id"]


NAMES_BY_KIND = {"coursera": "Integra Jira - Coursera", "udemy": "Integra Jira - Udemy"}
DESCRIPTIONS_BY_KIND = {"coursera": DESCRIPTIONS[FN_COURSERA] if FN_COURSERA in DESCRIPTIONS else
                        "Makes the Jira ticket Integra's Create Jira button (or typed 'create jira') asks for on Coursera's Jira "
                        "(board DI), then calls the responder (jira_done) to put the ticket's link in the Slack thread.",
                        "udemy": "Makes the Jira ticket Integra's Create Jira button (or typed 'create jira') asks for on Udemy's "
                                 "Jira (board ITBSYS), then calls the responder (jira_done) to put the ticket's link in the "
                                 "Slack thread."}


def main():
    global FN_COURSERA, FN_UDEMY, NAMES
    ids = json.load(open(IDS)) if os.path.exists(IDS) else (
        {"coursera": CFG["fns"][0], "udemy": CFG["fns"][1]} if CFG["fns"] else {})
    if "--rollback" in sys.argv:
        for rid in (RESPONDER, ORCHESTRATOR, CLICK):
            put(rid, json.loads(json.load(open(BACKUP.format("recipe", rid)))["code"]))
            print("rolled back", rid)
        for rid in ids.values():
            api("PUT", "/recipes/{}/stop".format(rid))
        print("{} environment: the two function recipes are stopped".format(ENV))
        return
    live = {rid: get(rid) for rid in (RESPONDER, ORCHESTRATOR, CLICK)}
    codes = {rid: json.loads(body["code"]) for rid, body in live.items()}
    click_call = find(codes[CLICK], lambda n: n.get("name") == "call_recipe"
                      and (n.get("input") or {}).get("flow_id") == str(RESPONDER))
    tokens = {k: click_call["input"]["parameters"][k] for k in ("workato_api_token", "slack_bot_token")}
    fn_trees = {}
    if ENV == "dev":                                         # dev's own function recipes, as they are now, plus the people lookups
        live_fn = {kind: json.loads(get(rid)["code"]) for kind, rid in ids.items()}
        fn_trees["coursera"], fn_trees["udemy"] = add_people(live_fn["coursera"], live_fn["udemy"])
        genie_tpl = find(codes[ORCHESTRATOR], lambda n: n.get("name") == "assign_task_to_genie"
                         and "conversation_id" not in (n.get("input") or {}))
        for kind in ("coursera", "udemy"):
            fn_trees[kind] = add_ai(fn_trees[kind], genie_tpl, click_call)
    else:                                                    # copies of dev's finished function recipes
        dev = {rid: json.loads(get(rid, "WORKATO_API_TOKEN")["code"]) for rid in DEV_FNS}
        fn_trees = {"coursera": env_function_tree(dev[DEV_FNS[0]], tokens), "udemy": env_function_tree(dev[DEV_FNS[1]], tokens)}
    apply = "--apply" in sys.argv
    FN_COURSERA, FN_UDEMY = ids.get("coursera") or 111, ids.get("udemy") or 222            # placeholders in a dry run
    NAMES = {FN_COURSERA: NAMES_BY_KIND["coursera"], FN_UDEMY: NAMES_BY_KIND["udemy"]}
    if "--code-only" in sys.argv:                            # only the responder: no function recipe, no caller is touched
        fn_trees = {}
    trees = {RESPONDER: responder_tree(codes[RESPONDER]), CLICK: click_tree(codes[CLICK]),
             ORCHESTRATOR: orchestrator_tree(codes[ORCHESTRATOR])}
    print("{} environment, token {}".format(ENV, CFG["token"]))
    for rid in (CLICK, ORCHESTRATOR):
        print("\n{} {} (v{}, running={})".format(rid, live[rid]["name"], live[rid].get("version_no"), live[rid].get("running")))
        print(outline(trees[rid]))
    for kind, tree in fn_trees.items():
        print(outline(tree) if ENV == "dev" else "")
        print("\nfunction recipe {} -> {} in folder {}, Jira connection {}, responder {} ({})".format(
            NAMES_BY_KIND[kind], "update " + str(ids[kind]) if ids.get(kind) else "create", CFG["folder"], CFG[kind], RESPONDER,
            "tokens from the Click recipe"))
    print("\nresponder {} v{} running={}: + {} in, + {} out".format(
        RESPONDER, live[RESPONDER].get("version_no"), live[RESPONDER].get("running"),
        ", ".join(f["name"] for f in NEW_PARAMS + [SWITCH]), ", ".join(f["name"] for f in NEW_OUTPUTS)))
    if not apply:
        print("\n(dry run: --apply to do it)")
        return
    for rid in (RESPONDER, ORCHESTRATOR, CLICK):
        path = BACKUP.format("recipe", rid)
        if not os.path.exists(path):
            json.dump({"version_no": live[rid].get("version_no"), "code": live[rid]["code"]}, open(path, "w"))
    # order: the responder first (the function recipes call it), then the functions, then the callers that call them
    put(RESPONDER, trees[RESPONDER])
    after = get(RESPONDER)
    py = find(json.loads(after["code"]), lambda n: n.get("name") == "invoke_custom_py_code")
    print("responder saved v{} running={} code matches={}".format(after.get("version_no"), after.get("running"),
                                                                  py["input"]["code"] == open(SOURCE).read()))
    for kind, tree in fn_trees.items():
        ids[kind] = make_function(ids.get(kind), kind, tree)
        json.dump(ids, open(IDS, "w"))
        print(NAMES_BY_KIND[kind], ids[kind], "started:", start(ids[kind]))
    if "--code-only" in sys.argv:
        return
    if ENV == "dev":                                          # the dev property is made here; test / prod: by hand, with that genie's handle
        st, have = api("GET", "/properties?prefix={}&project_id={}".format(GENIE_PROPERTY, DEV_PROJECT))
        if GENIE_PROPERTY not in (have if isinstance(have, dict) else {}):
            api("POST", "/properties?project_id={}".format(DEV_PROJECT), {"properties": {GENIE_PROPERTY: DEV_GENIE}})
        st, have = api("GET", "/properties?prefix={}&project_id={}".format(GENIE_PROPERTY, DEV_PROJECT))
        print("project property {} in dev:".format(GENIE_PROPERTY), isinstance(have, dict) and have.get(GENIE_PROPERTY) == DEV_GENIE)
    FN_COURSERA, FN_UDEMY = ids["coursera"], ids["udemy"]
    NAMES = {FN_COURSERA: NAMES_BY_KIND["coursera"], FN_UDEMY: NAMES_BY_KIND["udemy"]}
    trees[CLICK], trees[ORCHESTRATOR] = click_tree(codes[CLICK]), orchestrator_tree(codes[ORCHESTRATOR])
    put(CLICK, trees[CLICK])
    put(ORCHESTRATOR, trees[ORCHESTRATOR])
    for rid in (RESPONDER, FN_COURSERA, FN_UDEMY, CLICK, ORCHESTRATOR):
        body = get(rid)
        print(rid, body["name"], "v{}".format(body.get("version_no")), "running=", body.get("running"))


if __name__ == "__main__":
    main()
