"""Read-only checks of the deployed dev console recipe (builder - LF, 83173222)."""
import copy, importlib.util, json, os, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BUILDER = "/Users/dkain/Documents/Claude - Projects/PYVM/integra/builder/builder.py"
spec = importlib.util.spec_from_file_location("builder", BUILDER)
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
TOKEN = os.environ["WORKATO_API_TOKEN"]
NEW_INPUTS = ("unique_names",)


def get(path):
    request = urllib.request.Request("https://www.workato.com/api" + path, headers={"Authorization": "Bearer " + TOKEN})
    return json.load(urllib.request.urlopen(request, timeout=60))


def python_step(node):
    if node.get("provider") == "py_eval":
        return node
    for child in node.get("block") or []:
        found = python_step(child)
        if found:
            return found


new = get("/recipes/83173222")
old = json.load(open(HERE + "/backup/recipe_83173222_v47.json"))
new_code, old_code = json.loads(new["code"]), json.loads(old["code"])
step_new, step_old = python_step(new_code), python_step(old_code)
print("version", old["version_no"], "->", new["version_no"], "| running", new["running"])
print("deployed code == local builder.py:", step_new["input"]["code"] == open(BUILDER).read())

a, c = copy.deepcopy(new_code), copy.deepcopy(old_code)
for node in (python_step(a), python_step(c)):
    node["input"]["code"] = ""
    node["input"]["code_input"]["schema"] = ""
    data = node["input"]["code_input"]["data"]
    node["input"]["code_input"]["data"] = {k: v for k, v in data.items() if k not in NEW_INPUTS}
    node["visible_config_fields"] = [v for v in node["visible_config_fields"] if not v.endswith(NEW_INPUTS)]
    for top in node.get("extended_input_schema") or []:
        for prop in top.get("properties") or []:
            if prop.get("name") == "data":
                prop["properties"] = [dict(q, hint="") for q in prop["properties"] if q["name"] not in NEW_INPUTS]   # hints are refreshed by the deploy
print("rest of the recipe unchanged:", json.dumps(a, sort_keys=True) == json.dumps(c, sort_keys=True))
data = step_new["input"]["code_input"]["data"]
print("switch values:", {k: data.get(k) for k in ("skill_builder", "genie_creator", "integra_retry", "unique_names")})
print("schema has them:", [f["name"] for f in json.loads(step_new["input"]["code_input"]["schema"]) if f["name"] in NEW_INPUTS])
print("connections unchanged:", json.dumps(new["config"], sort_keys=True) == json.dumps(old["config"], sort_keys=True))

mcp = b.McpClient(TOKEN, "verify-deploy-2", timeout=60)
mcp.call("recipe_builder_pull", recipe_id=83173222)
shown = mcp.call("recipe_builder_show")
print("Workato's own validator:", b.inconsistencies(shown) or "no problems")
