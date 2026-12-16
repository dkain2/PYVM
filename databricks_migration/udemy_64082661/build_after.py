"""Build the Databricks-native version of dev recipe 62439580 from its exact JSON.
Removes the leftover JDBC steps, un-skips the block (prod has no skips), drops the
unused jdbc connection from config, renumbers steps. Everything else is untouched."""
import json, sys
src, dst = sys.argv[1], sys.argv[2]
d = json.load(open(src))
code = json.loads(d['code'])
cfg = d['config']
if isinstance(cfg, str): cfg = json.loads(cfg)

removed, unskipped = [], []
def strip(step):
    kept = []
    for c in step.get('block') or []:
        if c.get('provider') == 'jdbc':
            removed.append(c['as']); continue
        strip(c); kept.append(c)
    if 'block' in step: step['block'] = kept
    if step.get('skip') is True:
        step['skip'] = False; unskipped.append(step.get('as') or step.get('keyword'))
strip(code)

n = [0]
def renum(step):
    step['number'] = n[0]; n[0] += 1
    for c in step.get('block') or []: renum(c)
renum(code)

cfg = [c for c in cfg if c['provider'] != 'jdbc']
json.dump({'code': json.dumps(code, separators=(',', ':')), 'config': json.dumps(cfg, separators=(',', ':'))}, open(dst, 'w'))
print('removed jdbc steps:', removed)
print('un-skipped:', len(unskipped))
print('steps now:', n[0], '| config providers:', [c['provider'] for c in cfg])
