"""DEV orchestrator (Master Console - ORCHESTRATOR, 83099030): skip 'Assign task to genie' when the task is empty.

    python3 -I orchestrator_skip.py          stage the change in an editing session and print the result (saves nothing)
    python3 -I orchestrator_skip.py --push   stop the recipe, push the staged change, start it again, verify
    python3 -I orchestrator_skip.py --rollback   put the backed-up recipe back
The staged change: inside the loop, an `if forge_next's forge_task_instructions is present` around the
Integra step (its monitor/try/catch block). Nothing else moves."""
import importlib.util, json, os, re, sys, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("builder", "/Users/dkain/Documents/Claude - Projects/PYVM/integra/builder/builder.py")
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
TOKEN = os.environ["WORKATO_API_TOKEN"]
RECIPE = 83099030
SESSION = "orchestrator-skip-1"


def rest(method, path, body=None):
    request = urllib.request.Request("https://www.workato.com/api" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        raw = response.read().decode()
        return json.loads(raw) if raw else {}


if "--rollback" in sys.argv:
    old = json.load(open(HERE + "/backup/recipe_83099030.json"))
    rest("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        rest("PUT", "/recipes/{}".format(RECIPE), {"recipe": {"code": old["code"]}})
    finally:
        rest("PUT", "/recipes/{}/start".format(RECIPE))
    print("rolled back")
    raise SystemExit

mcp = b.McpClient(TOKEN, SESSION, timeout=90)
mcp.call("recipe_builder_pull", recipe_id=RECIPE)
before = mcp.call("recipe_builder_show")
lines = before.splitlines()
loop = next(i for i, l in enumerate(lines) if "# step: 21" in l)
print("---- BEFORE (steps 21-28)")
print("\n".join(l[:150] for l in lines[loop:loop + 10]))
if "if" in "".join(l for l in lines[loop:loop + 14] if "step: 23" in l):
    raise SystemExit("step 23 is already an if: nothing to do")

mcp.call("recipe_builder_add_step", type="if", position=23, parent=21,
         comment="Only when the console left a task for Integra (a job done in Python leaves it empty)")
mcp.call("recipe_builder_set_condition", step=23, operand="and",
         conditions=[{"lhs": "call_recipe_22['result']['forge_task_instructions']", "operand": "present"}])
mcp.call("recipe_builder_move_step", position=24, new_position=24, new_parent=23)
after = mcp.call("recipe_builder_show")
problems = b.inconsistencies(after)
print("---- AFTER (staged, not saved)")
alines = after.splitlines()
start = next(i for i, l in enumerate(alines) if "# step: 21" in l)
print("\n".join(l[:170] for l in alines[start:start + 16]))
print("validator problems:", problems or "none")
tail = [l for l in alines if re.search(r"# step: (2[7-9]|30)\b", l)]
print("later steps still present:", tail)
if "--push" in sys.argv:
    if problems:
        raise SystemExit("the validator reports problems: not pushing")
    rest("PUT", "/recipes/{}/stop".format(RECIPE))
    try:
        print(mcp.call("recipe_builder_push")[:200].replace("\n", " "))
    finally:
        rest("PUT", "/recipes/{}/start".format(RECIPE))
    time.sleep(2)
    print("running:", rest("GET", "/recipes/{}".format(RECIPE))["running"])
