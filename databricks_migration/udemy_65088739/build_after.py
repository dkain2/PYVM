"""Recipe 65088739 -> dev 63861545. Step 1: bring dev back to prod's wiring (un-skip steps, restore
file URL / download / upload flow, input_mode). Step 2: Databricks native export step (SQL byte-identical).
usage: build_after.py before.json scratch.json out.json"""
import copy, json, sys
before, scratch, out = sys.argv[1:4]
b = json.load(open(before)); s = json.load(open(scratch))
cb, cs = json.loads(b['code']), json.loads(s['code'])
def walk(x):
    yield x
    for c in x.get('block') or []: yield from walk(c)
def by_no(n): return next(x for x in walk(cb) if x.get('number') == n)
dp = lambda **k: "_dp('%s')" % json.dumps(k, separators=(',', ':'))
DL = dp(pill_type="output", provider="onprem_files", line="4f39a4bc", path=["content"])
URL = dp(pill_type="output", provider="onprem_files", line="f5971ec7", path=["url"])
# 1. prod wiring
for n in (4, 9, 26, 28, 29): by_no(n)['skip'] = False
by_no(11)['input']['csv_data']['csv'] = "#{%s}" % DL
by_no(13)['input']['fileContent'] = "#{%s}" % DL
by_no(21)['input'].pop('input_mode', None)
# 2. databricks step
old = by_no(5); assert old['provider'] == 'databricks'
new = next(x for x in walk(cs) if x.get('provider') == 'databricks')
st = copy.deepcopy(new)
for k in ('number', 'as', 'uuid'): st[k] = old[k]
st.pop('comment', None)
st['input'] = {"delimiter": "comma", "sql": old['input']['sql'], "target_url": "#{%s}" % URL, "timeout": "600"}
old.clear(); old.update(st)
cfg = b['config'] if isinstance(b['config'], list) else json.loads(b['config'])
json.dump({"recipe": {"code": json.dumps(cb, separators=(',', ':')), "config": json.dumps(cfg, separators=(',', ':'))}}, open(out, 'w'))
print('ok')
