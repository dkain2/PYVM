"""Swap the JDBC 'Export query result' step of dev 65264574 for the native Databricks one.
Exact original code is kept; only that one step is replaced (new step JSON taken from a
builder-generated scratch push so its schemas are right). SQL, target url and timeout are
carried over from the original step unchanged. usage: build_after.py before.json scratch.json out.json"""
import copy, json, sys
before, scratch, out = sys.argv[1:4]
b = json.load(open(before)); s = json.load(open(scratch))
cb, cs = json.loads(b['code']), json.loads(s['code'])
def find(x, pred):
    if pred(x): return x
    for c in x.get('block') or []:
        r = find(c, pred)
        if r: return r
old = find(cb, lambda x: x.get('provider') == 'jdbc')
new = find(cs, lambda x: x.get('provider') == 'databricks')
assert old and new
step = copy.deepcopy(new)
step['number'] = old['number']; step['as'] = old['as']; step['uuid'] = old['uuid']
step.pop('comment', None)
step['input'] = {"delimiter": old['input']['delimiter'],
                 "sql": old['input']['sql'],                      # byte-for-byte from the JDBC step
                 "target_url": old['input']['target_url_v2'],     # field renamed by the native action
                 "timeout": old['input']['timeout']}              # 600, same as prod
old.clear(); old.update(step)
cfg = b['config'] if isinstance(b['config'], str) else json.dumps(b['config'])
cfg = [c for c in json.loads(cfg) if c['provider'] != 'jdbc']
cfg.append({"keyword": "application", "name": "databricks", "provider": "databricks", "skip_validation": True, "account_id": 19545127})
json.dump({"recipe": {"code": json.dumps(cb, separators=(',', ':')), "config": json.dumps(cfg, separators=(',', ':'))}}, open(out, 'w'))
print('replaced step', step['number'], '| input keys', list(step['input']), '| timeout', step['input']['timeout'])
print('target_url value:', step['input']['target_url'])
