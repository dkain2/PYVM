"""Build dev recipe 72318301 (FX_rates_savedsearch) as an exact copy of prod 72480277,
with the two JDBC "Run custom SQL" steps replaced by the native Databricks connector.

Everything is built from real step JSON that already lives in the Udemy dev workspace
(so the legacy "Create variable" form prod uses is kept, which the builder cannot make).
Only dev-specific assets differ from prod, because they must:
  NetSuite connection 17186415, NetSuite folder 4228070, lookup table 4391172,
  error handler function 61333383, Databricks connection 19545127.

usage: build_recipe.py <out_payload.json>
"""
import copy, json, random, sys, uuid

HERE = __import__('os').path.dirname(__import__('os').path.abspath(__file__))
B = HERE + '/backup/'
rng = random.Random(72480277)           # stable ids so a rebuild gives the same JSON


def load(p):
    d = json.load(open(p))
    return json.loads(d['code'])


def find(s, pred):
    if pred(s):
        return s
    for c in s.get('block') or []:
        r = find(c, pred)
        if r:
            return r


old = load(B + 'dev_72318301_before.json')                    # original dev recipe (templates)
scr = load(B + 'dev_72318301_scratch.json')                   # builder-made trigger/try/catch/async
inv = load(HERE + '/../udemy_64082661/backup/dev_62439580_final2.json')   # databricks step template

T = {
    'search': find(old, lambda s: s.get('name') == 'search_object_v2'),
    'foreach': find(old, lambda s: s.get('keyword') == 'foreach'),
    'get_file': find(old, lambda s: s.get('name') == 'get_file_by_id'),
    'declare': find(old, lambda s: s.get('name') == 'declare_variable'),
    'parse': find(old, lambda s: s.get('name') == 'parse_csv'),
    'lookup': find(old, lambda s: s.get('name') == 'search_entries'),
    'logger': find(old, lambda s: s.get('name') == 'log_message'),
    'if': find(old, lambda s: s.get('keyword') == 'if'),
    'db': find(inv, lambda s: s.get('provider') == 'databricks'),
    'trigger': scr,
    'try': find(scr, lambda s: s.get('keyword') == 'try'),
    'catch': find(scr, lambda s: s.get('keyword') == 'catch'),
    'async': find(scr, lambda s: s.get('name') == 'call_recipe_async'),
}


def new_id():
    return '%08x' % rng.getrandbits(32)


def pill(provider, line, *path):
    return "_dp('" + json.dumps({"pill_type": "output", "provider": provider, "line": line, "path": list(path)},
                                 separators=(',', ':')) + "')"


def interp(p):
    return '#{' + p + '}'


def mk(tpl, **over):
    s = copy.deepcopy(tpl)
    s.pop('block', None)
    s['uuid'] = str(uuid.UUID(int=rng.getrandbits(128), version=4))
    s['as'] = over.pop('as_', new_id())
    s.update(over)
    return s


LOOKUP_CUR = {"entries_col3": ["entries", {"path_element_type": "current_item"}, "entry", "col3"]}

HEADER_SCHEMA = "[{\"name\":\"BaseCurrency\",\"type\":\"string\",\"optional\":true,\"label\":\"Base Currency\",\"control_type\":\"text\"},{\"name\":\"TransactionCurrency\",\"type\":\"string\",\"optional\":true,\"control_type\":\"text\",\"label\":\"Transaction currency\"},{\"name\":\"ExchangeRate\",\"type\":\"string\",\"optional\":true,\"control_type\":\"text\",\"label\":\"Exchange rate\"},{\"name\":\"EffectiveDate\",\"type\":\"date_time\",\"optional\":false,\"control_type\":\"date\",\"label\":\"Effective date\",\"render_input\":\"date_conversion\",\"parse_output\":\"date_conversion\"},{\"name\":\"BaseCurrencyName\",\"type\":\"string\",\"optional\":true,\"control_type\":\"text\",\"label\":\"Base currency name\"},{\"name\":\"TransactionCurrencyName\",\"type\":\"string\",\"optional\":true,\"control_type\":\"text\",\"label\":\"Transaction currency name\"}]"
LINES_SCHEMA = [{"label": "Lines", "name": "lines", "of": "object", "type": "array", "properties": [
    {"control_type": "text", "label": "BaseCurrency", "type": "string", "name": "column_0"},
    {"control_type": "text", "label": "TransactionCurrency", "type": "string", "name": "column_1"},
    {"control_type": "text", "label": "ExchangeRate", "type": "string", "name": "column_2"},
    {"control_type": "date", "label": "EffectiveDate", "type": "date_time", "name": "column_3",
     "render_input": "date_conversion", "parse_output": "date_conversion"},
    {"control_type": "text", "label": "BaseCurrencyName", "type": "string", "name": "column_4"},
    {"control_type": "text", "label": "TransactionCurrencyName", "type": "string", "name": "column_5"}]}]


def file_block(search_as, skip, clear_scope, wrap_if):
    """foreach files -> (if today in name ->) get_file, variable, parse csv, foreach lines -> 2 lookups, 2 loggers, databricks"""
    fe = mk(T['foreach'], clear_scope='true' if clear_scope else 'false',
            source=interp(pill('netsuite', search_as, 'Files')))
    fe_as = fe['as']
    gf = mk(T['get_file'], input={'id': interp(pill('foreach', fe_as, 'internal_id'))})
    dv = mk(T['declare'])
    dv['input'] = copy.deepcopy(T['declare']['input'])
    dv['input']['variables']['data']['test'] = '=' + pill('netsuite', gf['as'], 'content') + '.decode_base64.as_utf8'
    pc = mk(T['parse'])
    pc['input'] = {"col_sep": ",", "skip_first_line": "true", "column_value_by": "index", "quote_char": "\"",
                   "csv_content": interp(pill('workato_variable', dv['as'], 'test')),
                   "header_schema": HEADER_SCHEMA}
    pc['extended_output_schema'] = copy.deepcopy(LINES_SCHEMA)
    fe2 = mk(T['foreach'], clear_scope='true' if clear_scope else 'false',
             source=interp(pill('csv_parser', pc['as'], 'lines')))
    fe2_as = fe2['as']
    lk1 = mk(T['lookup']); lk1['input'] = {"lookup_table_id": "4391172",
                                           "parameters": {"col1": interp(pill('foreach', fe2_as, 'column_1'))}}
    lk2 = mk(T['lookup']); lk2['input'] = {"lookup_table_id": "4391172",
                                           "parameters": {"col1": interp(pill('foreach', fe2_as, 'column_0'))}}
    lg1 = mk(T['logger']); lg1['input'] = {"user_logs_enabled": "false",
        "message": '=' + pill('foreach', fe2_as, 'column_3') + '.to_s.to_date(format: "MM/DD/YYYY").strftime("%Y-%m-%d")'}
    ent = LOOKUP_CUR['entries_col3']
    lg2 = mk(T['logger']); lg2['input'] = {"user_logs_enabled": "false",
        "message": '="INSERT INTO finance.rms_reference.xignite_daily_fx_rates VALUES (\'" + '
                   + pill('logger', lg1['as'], 'message') + ' + "\', \'" + '
                   + pill('lookup_table', lk1['as'], *ent) + ' + "\', \'" + '
                   + pill('lookup_table', lk2['as'], *ent) + ' + "\', \'" + '
                   + pill('foreach', fe2_as, 'column_2') + ' + "\', \'" + "NetSuite" + "\')"'}
    db = mk(T['db']); db['input'] = {"update_only": "false", "sql": interp(pill('logger', lg2['as'], 'message'))}
    fe2['block'] = [lk1, lk2, lg1, lg2, db]
    inner = [gf, dv, pc, fe2]
    if wrap_if:
        cond = mk(T['if']); cond.pop('as', None)
        cond['input'] = copy.deepcopy(T['if']['input'])
        cond['input']['conditions'][0]['lhs'] = interp(pill('foreach', fe_as, 'name'))
        cond['input']['conditions'][0]['uuid'] = str(uuid.UUID(int=rng.getrandbits(128), version=4))
        cond['block'] = inner
        cond.pop('skip', None)
        fe['block'] = [cond]
    else:
        fe['block'] = inner

    def mark(s):
        if skip:
            s['skip'] = True
        else:
            s.pop('skip', None)
        for c in s.get('block') or []:
            mark(c)
    mark(fe)
    return fe


def build():
    trig = mk(T['trigger'])
    trig['input'] = {"time_unit": "days", "trigger_every": "1", "trigger_at": "06:00:00.000",
                     "timezone": "America/Los_Angeles"}
    search = mk(T['search'])
    search['input'] = copy.deepcopy(T['search']['input'])
    search['input']['limit'] = "1000"               # prod value (dev test copy had 25)
    try_ = mk(T['try']); try_.pop('as', None); try_.pop('comment', None)
    try_['input'] = {}
    catch = mk(T['catch']); catch['input'] = {"max_retry_count": "0", "retry_interval": "2"}
    asy = mk(T['async']); asy.pop('comment', None)
    asy['input'] = copy.deepcopy(T['async']['input'])
    cl = catch['as']
    for k, v in asy['input']['parameters'].items():     # re-point catch pills to the new catch step
        asy['input']['parameters'][k] = v.replace(T['catch']['as'], cl)
    catch['block'] = [asy]
    skipped = file_block(search['as'], skip=True, clear_scope=False, wrap_if=False)
    active = file_block(search['as'], skip=False, clear_scope=True, wrap_if=True)
    try_['block'] = [search, skipped, active, catch]
    trig['block'] = [try_]
    n = [0]

    def renum(s):
        s['number'] = n[0]; n[0] += 1
        for c in s.get('block') or []:
            renum(c)
    renum(trig)
    return trig


def cfg(name, acct=None, skip_validation=False):
    return {"keyword": "application", "name": name, "provider": name, "skip_validation": skip_validation,
            "account_id": acct}


if __name__ == '__main__':
    code = build()
    config = [cfg('clock'), cfg('netsuite', 17186415), cfg('workato_variable'), cfg('logger'), cfg('csv_parser'),
              cfg('lookup_table'), cfg('databricks', 19545127, True), cfg('workato_recipe_function')]
    json.dump({"recipe": {"code": json.dumps(code, separators=(',', ':')),
                          "config": json.dumps(config, separators=(',', ':'))}}, open(sys.argv[1], 'w'))
    print('built', sys.argv[1])
