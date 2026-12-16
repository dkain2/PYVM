"""Dev recipe 67602782 (Daily-FxRates-NetSuite-EDWS3) -> prod 69130163, with JDBC swapped for Databricks.
Reads backup/dev_67602782_before.json, writes put_body.json. Changes, each one a difference prod has and dev had:
  1 early `stop` step removed          2 whole flow inside try / catch (async call of Error_Receiver_Callable, dev flow 61333383)
  3 list schema: Date is text, and step 'insert_to_list' maps date   4 loops clear_scope false   5 S3 upload not skipped
  6 SQL table netsuite_fx_rates_dev -> netsuite_fx_rates   7 last logger + SQL step skipped (as in prod)
  8 jdbc -> databricks (connection 19545127), steps renumbered, config updated. Dev-only ids stay (lookup table 4391172)."""
import copy, json, uuid

SRC = "backup/dev_67602782_before.json"
TEMPLATE = "../udemy_64082661/backup/dev_62439580_final2.json"
r = json.load(open(SRC))
code = json.loads(r["code"])
cfg = json.loads(r["config"]) if isinstance(r["config"], str) else r["config"]
tmpl = json.load(open(TEMPLATE))
tcode = json.loads(tmpl["code"])
tcfg = json.loads(tmpl["config"]) if isinstance(tmpl["config"], str) else tmpl["config"]


def walk(n):
    yield n
    for c in n.get("block") or []:
        yield from walk(c)


def find(root, f):
    return next((n for n in walk(root) if f(n)), None)


log = []
# 1 early stop
body = code["block"]
stops = [n for n in body if n.get("keyword") == "stop"]
assert len(stops) == 1
code["block"] = body = [n for n in body if n.get("keyword") != "stop"]
log.append("removed stop step " + stops[0]["as"])

# 3 Date is text in prod's list
def text_date(prop):
    return {"control_type": "text", "label": "Date", "name": "date", "type": "string", "optional": True}

def fix_date(node):
    if isinstance(node, dict):
        if node.get("name") == "date" and node.get("type") == "date_time":
            node.clear(); node.update(text_date(None)); return 1
        return sum(fix_date(v) for v in list(node.values()))
    if isinstance(node, list):
        return sum(fix_date(v) for v in node)
    return 0

decl = find(code, lambda n: n.get("name") == "declare_list")
schema = json.loads(decl["input"]["list_item_schema_json"])
assert fix_date(schema) == 1
decl["input"]["list_item_schema_json"] = json.dumps(schema, separators=(",", ":"))
fixed = fix_date(decl["extended_output_schema"]) + fix_date(decl["extended_input_schema"])
ins = find(code, lambda n: n.get("name") == "insert_to_list")
fixed += fix_date(ins["extended_input_schema"])
for n in walk(code):                                   # steps that read the list (csv) carry no date_time schema of their own
    if n is not decl and n is not ins and n.get("provider") != "workato_variable":
        fixed += fix_date(n.get("extended_input_schema") or [])
log.append("date schema pieces changed: %d" % fixed)
date_log = find(code, lambda n: n.get("as") == "9635dee8")
assert date_log and date_log["provider"] == "logger"
item = {"date": "#{_dp('{\"pill_type\":\"output\",\"provider\":\"logger\",\"line\":\"9635dee8\",\"path\":[\"message\"]}')}"}
item.update(ins["input"]["list_item"])
ins["input"]["list_item"] = item

# 4 clear_scope, 5 S3 upload, 6 table name
loops = [n for n in walk(code) if n.get("keyword") == "foreach"]
assert len(loops) == 3
for n in loops:
    n["clear_scope"] = "false"
s3 = find(code, lambda n: n.get("provider") == "amazon_s3")
s3["skip"] = False
sql_edits = 0
for n in walk(code):
    msg = (n.get("input") or {}).get("message") if n.get("provider") == "logger" else None
    if isinstance(msg, str) and "netsuite_fx_rates_dev" in msg:
        n["input"]["message"] = msg.replace("netsuite_fx_rates_dev", "netsuite_fx_rates"); sql_edits += 1
assert sql_edits == 1
log.append("loops clear_scope false; S3 upload un-skipped; table name fixed in %d step" % sql_edits)

# 8 jdbc -> databricks
dbx_t = find(tcode, lambda n: n.get("provider") == "databricks")
swapped = []
for n in walk(code):
    if n.get("provider") == "jdbc":
        new = copy.deepcopy(dbx_t)
        for key in ("number", "as", "uuid", "skip"):
            new[key] = n[key] if key in n else new.get(key)
        new["input"] = {"update_only": n["input"]["update_only"], "sql": n["input"]["sql"]}
        n.clear(); n.update(new); swapped.append(n["as"])
assert len(swapped) == 3
log.append("jdbc -> databricks: " + ", ".join(swapped))

# 7 the last logger + databricks step are skipped in prod
last_two = [n for n in walk(code) if n.get("as") in ("8a342a10", "fb8c2e7e")]
assert len(last_two) == 2
for n in last_two:
    n["skip"] = True

# 2 try / catch with the error receiver
call_t = find(tcode, lambda n: n.get("as") == "5c20d72e")
catch_as = uuid.uuid4().hex[:8]
call = copy.deepcopy(call_t)
call["name"] = "call_recipe_async"
call["as"] = uuid.uuid4().hex[:8]
call["uuid"] = str(uuid.uuid4())
call.pop("extended_output_schema", None)
pill = lambda path: "#{_dp('{\"pill_type\":\"output\",\"provider\":\"catch\",\"line\":\"%s\",\"path\":[%s]}')}" % (catch_as, path)
call["input"] = {"flow_id": "61333383", "parameters": {
    "recipe_name": call_t["input"]["parameters"]["recipe_name"], "recipe_id": call_t["input"]["parameters"]["recipe_id"],
    "recipe_job_id": call_t["input"]["parameters"]["recipe_job_id"], "recipe_job_url": call_t["input"]["parameters"]["recipe_job_url"],
    "error_summary": "Error Occured while processing Daily-FxRates-NetSuite-EDWS3",
    "error_description": "Error Occured when processing Daily-FxRates-NetSuite-EDWS3 Recipe\nError type - " + pill('"type"')
        + "\nErrored Step Number - " + pill('"line_number"') + "\nError Message - " + pill('"message"'),
    "error_severity": "P3 - Medium", "error_type": pill('"type"'), "error_code": pill('"http_response","code"')}}
call["description"] = 'Call <span class="provider">Error_Receiver_Callable</span> asynchronously'
catch = {"number": 0, "as": catch_as, "keyword": "catch", "input": {"max_retry_count": "0", "retry_interval": "2"},
         "block": [call], "uuid": str(uuid.uuid4()), "skip": False}
try_step = {"number": 0, "keyword": "try", "input": {}, "block": body + [catch], "uuid": str(uuid.uuid4()), "skip": False}
code["block"] = [try_step]
log.append("try/catch added, catch %s calls flow 61333383" % catch_as)

n = [0]
for step in walk(code):
    step["number"] = n[0]; n[0] += 1
log.append("steps now: %d" % n[0])

# config: jdbc out, databricks + recipe function in
new_cfg = [c for c in cfg if c["provider"] != "jdbc"]
new_cfg.append(next(c for c in tcfg if c["provider"] == "workato_recipe_function"))
new_cfg.append(next(c for c in tcfg if c["provider"] == "databricks"))
log.append("config providers: " + ", ".join("%s:%s" % (c["provider"], c.get("account_id")) for c in new_cfg))

json.dump({"code": json.dumps(code, separators=(",", ":")), "config": json.dumps(new_cfg, separators=(",", ":"))}, open("put_body.json", "w"))
print("\n".join(log))
