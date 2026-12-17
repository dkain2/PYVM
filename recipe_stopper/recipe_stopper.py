"""
recipe_stopper.py -- stops idle development recipes and lets their owners keep them running from Slack.

Replaces recipe 73183348 "Bulk Recipe Stopper - SCH" (Google Sheet + Workbot command recipes 73186484 / 73187467) with ONE
Python step that lives in ONE recipe function, so a change is made in one place. Folder "Recipe Stopper" (36600529):

    Recipe Stopper - Function     84227075  input `payload` (optional) -> this step (masked). Tokens are mapped HERE.
    Recipe Stopper - SCH          84225429  scheduler (daily 13:00 Asia/Kolkata) -> calls the function with nothing
                                            (mode run)
    Recipe Stopper - Slack Click  84225428  Workbot "New event" block_actions:button, action id starts with
                                            recipe_stopper_ -> calls the function with the trigger's whole output
                                            (.to_json) in `payload` (mode click)

THE RUN (no payload)
    1. Only on run_days (default mon-fri) in `timezone` (default Asia/Kolkata). The old recipe checked the weekday on the
       account's Pacific date, so it skipped Mondays and ran on Saturdays.
    2. Reads the rules from the records table (record_type recipe_stop_rule): "never" (with a reason) or "keep running
       until a date". exclude_recipe_ids are never stopped either. If the rules cannot be read, NOTHING is stopped.
    3. Lists the running development recipes. A recipe is idle when its last run (or, with stop_never_ran = yes and no run
       at all, its creation) is idle_days (7) or more ago. Workato's last-run date misses runs started by a Slack button or
       an event, so with check_jobs = yes (default) the newest job is read too and a recent one keeps the recipe running.
    4. Stops the most idle first, at most max_stops (25) a run; the rest wait for the next run.
    5. Finds each owner (owner_rule): by default the author of the NEWEST version written by an owner_email_domain
       (coursera.org) address: the versions are read from the current one (say 68) downward, and the first author whose
       email ends with the domain is the owner (contractors, service accounts and blank authors are skipped). owner_rule
       = first keeps the old rule (the first such version, read from version 1 upward). Owners are remembered in the
       records table. Sends the owner a direct message (dm_owner) with what happened and what they can do; no owner or
       not in Slack -> fallback_channel.
    6. Keeps a row per stop (record_type recipe_stop) with the Slack message, so a click can update it.
    7. summary_channel (optional) gets one summary of the run. dry_run = yes stops nothing and messages no owner.

THE CLICK (payload = the Workbot trigger output, any shape: object, JSON, the {"block_actions:button": {...}} wrapper)
    The message is compact (one coloured attachment like the error alert: header, one facts line, two short lines,
    ONE row of buttons) and changes step by step:
    recipe_stopper_run         Run again for keep_days (7, moved off a weekend): starts it, rule "until" that day.
    recipe_stopper_pick_date   Keep until...: the row becomes date picker + Save date + Back (nothing else happens).
    recipe_stopper_until       Save date: starts it, rule "until" the picked date (tomorrow .. max_until_days ahead).
    recipe_stopper_ask_reason  Never stop...: the row becomes a reason box + Never stop it + Back.
    recipe_stopper_never       Never stop it: needs min_reason_chars (50); starts it, rule "never" with the reason.
    recipe_stopper_leave       Leave stopped: nothing is started; the stop row records the answer.
    recipe_stopper_back        Back to the row of choices.
    A final choice turns the row into one outcome line, renames the header, and colours the bar green (running) or
    grey (left stopped). A problem (start refused, short reason, a past date) is answered privately to the person who
    clicked (response_url), the message untouched. If Slack refuses a block inside the attachment (an input box can
    be), the message is sent as plain blocks instead.

THE RECORDS TABLE ("Workato Ops Records", 194515), one row each, record_id unique:
    recipe_stop_rule  record_id recipe_stop_rule:dev:<recipe id>          kind recipe_stop_rule
    recipe_stop       record_id recipe_stop:dev:<recipe id>:<YYYY-MM-DD>  kind recipe_stop
    recipe_owner      record_id recipe_owner:dev:<YYYY-MM-DD>:<part>      kind recipe_owners (health_check.py's cache;
                      used only with owner_rule = first, which is that cache's rule)
    recipe_owner_newest  record_id recipe_owner_newest:dev:<YYYY-MM-DD>:<part>  kind recipe_owners_newest (this step's
                      own cache for the newest-author rule, so health_check.py's owners are never changed)
    Columns used: record_type, record_id, snapshot_date, env, kind, part, parts, payload (long text, 10,000 characters
    at most: longer JSON is split into parts of 9,500), taken_at. Written by column name.

NEVER RAISES. Problems end up in `warnings`; a failure returns ok = false with `error`. Standard library only.
"""

import concurrent.futures
import json
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

VERSION = "1.1.0"
RECORDS_TABLE = "5645ddef-70bc-47d4-8405-f8abcbf4afe0"      # Workato Ops Records (data table 194515, dev)
FALLBACK_CHANNEL = "C02BT3TAWJY"                            # where the old recipe posted when the owner was unknown
ENV = "dev"
PREFIX = "recipe_stopper_"
A_RUN, A_UNTIL, A_NEVER, A_LEAVE = PREFIX + "run", PREFIX + "until", PREFIX + "never", PREFIX + "leave"
A_DATE, A_REASON = PREFIX + "date", PREFIX + "reason"       # the date picker and the reason box (never run anything)
A_PICK, A_ASK, A_BACK = PREFIX + "pick_date", PREFIX + "ask_reason", PREFIX + "back"   # change the message only
ASK = "rs_ask"                                              # block ids of the choices start with this
OUTCOME = "rs_outcome"
HEADER = "rs_header"
RULE, STOP, OWNERS, OWNERS_NEWEST = "recipe_stop_rule", "recipe_stop", "recipe_owners", "recipe_owners_newest"
RECORD_TYPES = {RULE: "recipe_stop_rule", STOP: "recipe_stop", OWNERS: "recipe_owner",
                OWNERS_NEWEST: "recipe_owner_newest"}
RECORD_ID_COLUMNS = ("record_id", "record_key")
CELL = 9500                                                 # characters a payload part holds (long text: 10,000)
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# (name, kind, default[, min, max]). Every one is a text input of the step (no pick lists: steps are called from recipes).
SETTINGS = (
    ("mode", "str", ""),
    ("payload", "str", ""),
    ("workato_api_token", "secret", ""),
    ("slack_bot_token", "secret", ""),
    ("records_table_id", "str", RECORDS_TABLE),
    ("env_label", "str", "Development"),
    ("idle_days", "int", 7, 1, 365),
    ("run_days", "str", "mon,tue,wed,thu,fri"),
    ("timezone", "str", "Asia/Kolkata"),
    ("dry_run", "bool", False),
    ("max_stops", "int", 25, 0, 200),
    ("recipe_ids", "str", ""),
    ("test_recipe_ids", "str", ""),
    ("test_send_to", "str", ""),
    ("exclude_recipe_ids", "str", ""),
    ("check_jobs", "bool", True),
    ("stop_never_ran", "bool", False),
    ("owner_email_domain", "str", "coursera.org"),
    ("owner_rule", "str", "newest"),
    ("show_last_updater", "bool", True),
    ("owner_calls", "int", 150, 0, 1000),
    ("dm_owner", "bool", True),
    ("fallback_channel", "str", FALLBACK_CHANNEL),
    ("summary_channel", "str", ""),
    ("keep_days", "int", 7, 1, 90),
    ("max_until_days", "int", 365, 7, 3650),
    ("min_reason_chars", "int", 50, 0, 500),
    ("time_budget", "int", 75, 15, 85),
    ("http_timeout", "int", 20, 3, 60),
    ("parallel", "int", 6, 1, 8),
    ("now", "str", ""),
    ("workato_api_base", "str", "https://www.workato.com/api"),
    ("data_tables_base", "str", "https://data-tables.workato.com/api/v1/tables"),
    ("slack_api_base", "str", "https://slack.com/api/"),
    ("app_host", "str", "https://app.workato.com"),
)

INPUT_HELP = {
    "mode": ("Mode", "Blank = automatic: a payload means a Slack click, otherwise the daily run. run or click to force"),
    "payload": ("Slack click payload", "The click recipe's whole trigger output (the Workbot block_actions:button event), "
                                       "e.g. the trigger datapill .to_json. Blank for the daily run"),
    "workato_api_token": ("Workato API token", "Development workspace API client token: lists, stops and starts "
                                               "recipes, reads jobs and versions, and reads/writes the records table"),
    "slack_bot_token": ("Slack bot token", "xoxb token of the Workbot app the click recipe listens to (chat:write, "
                                           "users:read.email)"),
    "records_table_id": ("Records table id", "Workato Ops Records (default). Rules, stops and owners are kept there"),
    "env_label": ("Environment name", "Shown in the messages. Default Development"),
    "idle_days": ("Idle days", "Stop a running recipe that has not run for this many days. Default 7"),
    "run_days": ("Run on", "Weekdays the run stops recipes, in timezone. Default mon,tue,wed,thu,fri. daily = every day"),
    "timezone": ("Timezone", "Decides today and the weekday. Default Asia/Kolkata"),
    "dry_run": ("Dry run", "yes = stop nothing and message no owner; the outputs list what would be stopped (and "
                           "summary_channel gets a preview). Default no"),
    "max_stops": ("Most stops per run", "The most idle go first; the rest wait for the next run. Default 25"),
    "recipe_ids": ("Only these recipes", "Comma separated ids, for a test. Blank = every running recipe"),
    "test_recipe_ids": ("Test: stop these now", "Comma separated ids for a TEST: each is stopped straight away (if it is "
                                                "running) and its message is sent, on any day, whatever its idle days "
                                                "or rules. The message says it is a test. Blank = the normal run"),
    "test_send_to": ("Test: send to", "Optional, with test_recipe_ids: where the test messages go instead of the owner: "
                                      "a Slack user id (U...), an email, or a channel id (C...)"),
    "exclude_recipe_ids": ("Never stop", "Comma separated ids never stopped (on top of the never rules in the table)"),
    "check_jobs": ("Check the newest job", "yes (default): read each idle recipe's newest job first, because "
                                            "Workato's last-run date misses runs started by a Slack button or an event"),
    "stop_never_ran": ("Stop recipes that never ran", "yes = a running recipe with no run at all counts as idle from "
                                                     "its creation. Default no (as before)"),
    "owner_email_domain": ("Owner email domain", "Only authors whose email ends with this domain can be the owner. "
                                                 "Default coursera.org. none = any author"),
    "owner_rule": ("Owner rule", "newest (default): the owner is the author of the newest version written by the owner "
                                 "email domain; the versions are read from the current one downward, skipping any other "
                                 "author. first = the old rule: the first such version, read from version 1 upward"),
    "show_last_updater": ("Show last updater", "yes (default) or no: also name who last updated the recipe (the newest "
                          "version by the owner email domain), when that is not the owner. With owner_rule newest the "
                          "owner is that person, so nothing more is shown"),
    "owner_calls": ("Owner lookups", "Most API calls spent finding owners not remembered yet. Default 150"),
    "dm_owner": ("Message the owner", "yes (default): a direct message to the owner; no = everything to "
                                      "fallback_channel"),
    "fallback_channel": ("Fallback channel", "Gets the message when the owner is unknown or not in Slack. Default "
                                             "C02BT3TAWJY"),
    "summary_channel": ("Summary channel", "Optional: one summary of each run (what was stopped, whose). Blank = none"),
    "keep_days": ("Run again for (days)", "'Run again' keeps the recipe running this many days (a weekend end moves "
                                          "to Monday). Default 7"),
    "max_until_days": ("Furthest date", "'Keep running until' accepts dates up to this many days ahead. Default 365"),
    "min_reason_chars": ("Reason length", "'Never stop' needs a reason at least this long. Default 50. 0 = none"),
    "time_budget": ("Time budget (s)", "All calls share it. Default 75"),
    "http_timeout": ("HTTP timeout (s)", "Default 20"),
    "parallel": ("Parallel calls", "Default 6"),
    "now": ("Now (testing)", "ISO time to run as. Leave blank"),
    "workato_api_base": ("Workato API base", "Default https://www.workato.com/api"),
    "data_tables_base": ("Data tables API base", "Default https://data-tables.workato.com/api/v1/tables"),
    "slack_api_base": ("Slack API base", "Default https://slack.com/api/"),
    "app_host": ("Workato app host", "For links. Default https://app.workato.com"),
}

STOPPED_FIELDS = (("recipe_id", "string"), ("name", "string"), ("url", "string"), ("owner", "string"),
                  ("owner_email", "string"), ("idle_days", "integer"), ("last_activity", "string"),
                  ("status", "string"), ("channel", "string"), ("message_ts", "string"), ("note", "string"))

OUTPUT_DEFAULTS = (
    ("ok", False), ("error", ""), ("mode", ""), ("version", VERSION),
    ("skipped_reason", ""), ("dry_run", False), ("rules_count", 0), ("running_count", 0), ("idle_count", 0),
    ("stopped_count", 0), ("notified_count", 0), ("skipped_by_rule", 0), ("kept_by_recent_job", 0),
    ("failed_count", 0), ("remaining_count", 0), ("due_count", 0), ("test_run", False), ("stopped", []), ("summary_text", ""),
    ("action", ""), ("recipe_id", ""), ("recipe_name", ""), ("result", ""), ("until", ""), ("clicked_by", ""),
    ("warnings", []), ("api_calls", 0), ("elapsed_ms", 0),
)


# ------------------------------------------------------------------------------------------------ small helpers


def text_of(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def to_int(value, default=None):
    try:
        if value is None or (isinstance(value, str) and not value.strip()):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def truthy(value):
    return text_of(value).strip().lower() in ("yes", "true", "1", "y", "on")


def clip(text, n):
    text = text_of(text)
    return text if len(text) <= n else text[: max(0, n - 1)].rstrip() + "…"


def parse_dt(value):
    text = text_of(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_day(value):
    text = text_of(value).strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def iso_day(d):
    return d.isoformat() if d else ""


def ids_of(text):
    return [i for i in re.split(r"[\s,;]+", text_of(text)) if i.strip().isdigit()]


def mrkdwn(text):
    return text_of(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt_int(value):
    n = to_int(value)
    return "{:,}".format(n) if n is not None else "—"


def nice_day(d):
    return "{} {} {}".format(d.strftime("%a"), d.day, d.strftime("%b %Y")) if d else "—"


def get_tz(name):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(text_of(name).strip() or "Asia/Kolkata")
        except Exception:  # noqa: BLE001 - unknown name, no tzdata
            pass
    return timezone(timedelta(hours=5, minutes=30))


def settings(inp):
    """(cfg, warnings): every SETTINGS entry from the inputs, blank = default, numbers clamped."""
    cfg, warnings = {}, []
    for spec in SETTINGS:
        name, kind, default = spec[0], spec[1], spec[2]
        raw = inp.get(name)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            cfg[name] = default
            continue
        if kind in ("str", "secret"):
            cfg[name] = raw if name == "payload" and not isinstance(raw, str) else text_of(raw).strip()
        elif kind == "bool":
            cfg[name] = truthy(raw)
        else:
            number = to_int(raw)
            if number is None:
                warnings.append("{} is not a number, so {} was used".format(name, default))
                number = default
            lo, hi = spec[3], spec[4]
            if not lo <= number <= hi:
                warnings.append("{} {} is outside {}..{}, so it was clamped".format(name, number, lo, hi))
                number = min(hi, max(lo, number))
            cfg[name] = number
    return cfg, warnings


class FetchError(Exception):
    pass


def http_call(method, url, headers, payload=None, timeout=20):
    """(body, error, status). Never raises."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib_request.Request(url, data=data, method=method, headers=headers or {})
    host = urllib_parse.urlsplit(url).netloc
    try:
        with urllib_request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib_error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            detail = ""
        return None, "{} {}: {}".format(host, exc.code, clip(detail, 300)), exc.code
    except Exception as exc:  # noqa: BLE001 - timeouts, DNS, TLS
        return None, "{}: {}: {}".format(host, type(exc).__name__, clip(str(exc), 200)), 0
    if not raw.strip():
        return {}, None, status
    try:
        return json.loads(raw), None, status
    except ValueError:
        return raw, None, status


class Ctx:
    def __init__(self, cfg, now):
        self.cfg = cfg
        self.tz = get_tz(cfg["timezone"])
        self.now = now
        self.today = now.astimezone(self.tz).date()
        self.deadline = time.time() + cfg["time_budget"]
        self.lock = threading.Lock()
        self.warnings, self.calls = [], 0
        self.app = cfg["app_host"].rstrip("/")

    def warn(self, text):
        with self.lock:
            if text not in self.warnings:
                self.warnings.append(clip(text, 400))

    def call(self, method, url, headers, payload=None):
        left = self.deadline - time.time()
        if left < 1.5:
            return None, "time budget used up", 0
        with self.lock:
            self.calls += 1
        return http_call(method, url, headers, payload, max(1.5, min(self.cfg["http_timeout"], left)))

    def recipe_url(self, rid):
        return "{}/recipes/{}".format(self.app, rid)


# ------------------------------------------------------------------------------------------------ Workato


def workato(ctx, method, path, params=None, payload=None):
    url = ctx.cfg["workato_api_base"].rstrip("/") + path
    if params:
        url += "?" + urllib_parse.urlencode(params)
    headers = {"Authorization": "Bearer " + ctx.cfg["workato_api_token"], "Accept": "application/json",
               "Content-Type": "application/json"}
    body, err, status = ctx.call(method, url, headers, payload)
    if isinstance(body, dict) and isinstance(body.get("result"), dict) and len(body) == 1:
        body = body["result"]
    return body, err, status


def items_of(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("items", "data", "result", "recipes"):
            if isinstance(body.get(key), list):
                return body[key]
    return []


def list_running(ctx):
    """Every running recipe of the workspace (the list carries last_run_at, version author, counters)."""
    out, seen = [], set()
    for page in range(1, 31):
        body, err, _ = workato(ctx, "GET", "/recipes", {"running": "true", "page": page, "per_page": 100,
                                                        "exclude_code": "true"})
        if err:
            if page == 1:
                raise FetchError("recipe list: " + err)
            ctx.warn("recipe list page {} failed, so it may be short: {}".format(page, clip(err, 160)))
            break
        got = [r for r in items_of(body) if isinstance(r, dict)]
        for r in got:
            rid = text_of(r.get("id"))
            if rid and rid not in seen and r.get("running") is not False:
                seen.add(rid)
                out.append(r)
        if len(got) < 100:
            break
    return out


def newest_job(ctx, rid):
    """(started_at of the newest job or None, error)."""
    body, err, _ = workato(ctx, "GET", "/recipes/{}/jobs".format(rid), {"per_page": 1})
    if err:
        return None, err
    jobs = [j for j in items_of(body) if isinstance(j, dict)]
    if not jobs:
        return None, None
    return parse_dt(jobs[0].get("started_at") or jobs[0].get("created_at") or jobs[0].get("completed_at")), None


def stop_recipe(ctx, rid):
    _body, err, _ = workato(ctx, "PUT", "/recipes/{}/stop".format(rid))
    if err and re.search(r"already|not running|is stopped", err, re.I):
        return None
    return err


def start_recipe(ctx, rid):
    body, err, _ = workato(ctx, "PUT", "/recipes/{}/start".format(rid))
    if err and re.search(r"already (?:running|started)", err, re.I):
        return None
    if not err and isinstance(body, dict) and body.get("success") is False:
        problems = body.get("code_errors") or body.get("config_errors") or body.get("errors") or "refused"
        return "start refused: {}".format(clip(json.dumps(problems) if not isinstance(problems, str) else problems, 300))
    return err


# ------------------------------------------------------------------------------------------------ the records table


class Records:
    """The shared records table ("Workato Ops Records"). Rows are written by column name; record_id is unique."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.table = ctx.cfg["records_table_id"]
        self.base = ctx.cfg["data_tables_base"].rstrip("/") + "/" + urllib_parse.quote(self.table, safe="")
        self.columns, self.key_col, self.ok = set(), "", False

    def headers(self):
        return {"Authorization": "Bearer " + self.ctx.cfg["workato_api_token"], "Content-Type": "application/json"}

    def open(self):
        body, err, _ = workato(self.ctx, "GET", "/data_tables/{}".format(urllib_parse.quote(self.table, safe="")))
        if err:
            self.ctx.warn("records table {}: {}".format(self.table, clip(err, 200)))
            return False
        data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else body
        self.columns = {text_of(f.get("name")) for f in (data or {}).get("schema") or [] if isinstance(f, dict)}
        needed = {"record_type", "snapshot_date", "env", "kind", "part", "parts", "payload", "taken_at"}
        missing = sorted(needed - self.columns)
        if missing:
            self.ctx.warn("records table has no column {}".format(", ".join(missing)))
            return False
        self.key_col = next((c for c in RECORD_ID_COLUMNS if c in self.columns), "")
        self.ok = True
        return True

    def query(self, where, cap=2000):
        rows, token = [], ""
        while len(rows) < cap:
            payload = {"where": where, "limit": 200}
            if token:
                payload["continuation_token"] = token
            body, err, _ = self.ctx.call("POST", self.base + "/query", self.headers(), payload)
            if err:
                raise FetchError("records table query: " + err)
            page = decode_rows(body)
            rows.extend(page)
            token = text_of((body or {}).get("continuation_token") or (body or {}).get("next_continuation_token"))
            if not token or not page:
                break
        return rows

    def document(self, record_type_key, record_id, day, env, payload_text, part=1, parts=1):
        doc = {"record_type": RECORD_TYPES.get(record_type_key, record_type_key), "kind": record_type_key,
               "snapshot_date": iso_day(day), "env": env, "part": part, "parts": parts, "payload": payload_text,
               "taken_at": self.ctx.now.astimezone(timezone.utc).isoformat()}
        if self.key_col:
            doc[self.key_col] = record_id
        return doc

    def insert(self, doc):
        body, err, _ = self.ctx.call("POST", self.base + "/records", self.headers(), {"document": doc})
        if err:
            raise FetchError("records table insert: " + err)
        return body

    def update(self, row_id, doc):
        _body, err, _ = self.ctx.call("PUT", self.base + "/records/" + urllib_parse.quote(row_id, safe=""),
                                      self.headers(), {"document": doc})
        if err:
            raise FetchError("records table update: " + err)

    def delete(self, row_id):
        _body, err, _ = self.ctx.call("DELETE", self.base + "/records/" + urllib_parse.quote(row_id, safe=""),
                                      self.headers())
        return err

    def by_key(self, record_id, kind):
        """The rows with this record_id (or, in a table without the column, none)."""
        if not self.key_col:
            return []
        return self.query({"$and": [{self.key_col: {"$eq": record_id}}, {"kind": {"$eq": kind}}]}, cap=20)

    def upsert(self, kind, record_id, day, env, payload):
        """One row per record_id: updated in place when it exists (extra copies are removed), added otherwise."""
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=True, default=str)
        if len(text) > CELL:
            raise FetchError("a {} record is too long for one cell ({} characters)".format(kind, len(text)))
        doc = self.document(kind, record_id, day, env, text)
        found = self.by_key(record_id, kind)
        if found:
            self.update(row_id_of(found[0]), doc)
            for extra in found[1:]:
                self.delete(row_id_of(extra))
        else:
            self.insert(doc)

    def rules(self):
        """{recipe id: rule payload} of every recipe_stop_rule row (the newest per recipe)."""
        out = {}
        for row in self.query({"kind": {"$eq": RULE}}, cap=5000):
            payload = loads(row.get("payload"))
            rid = text_of(payload.get("recipe_id"))
            if rid and (rid not in out or text_of(row.get("taken_at")) > out[rid].get("_taken", "")):
                payload["_taken"] = text_of(row.get("taken_at"))
                out[rid] = payload
        return out

    def owners(self, kind=OWNERS):
        """{"domain": ..., "o": {...}} of the newest owner cache of this kind (OWNERS is health_check.py's, same
        format), or {}."""
        rows = self.query({"$and": [{"kind": {"$eq": kind}}, {"env": {"$eq": ENV}}]}, cap=400)
        groups = {}
        for row in rows:
            groups.setdefault((text_of(row.get("snapshot_date")), text_of(row.get("taken_at"))), []).append(row)
        for key in sorted(groups, reverse=True):
            parts = sorted(groups[key], key=lambda r: to_int(r.get("part"), 1))
            want = to_int(parts[0].get("parts"), 1) or 1
            if len(parts) < want:
                continue
            data = loads("".join(text_of(r.get("payload")) for r in parts))
            if data:
                return data
        return {}

    def save_owners(self, data, kind=OWNERS):
        """Writes the owner cache in parts, then removes every older copy (one copy is kept)."""
        old = self.query({"$and": [{"kind": {"$eq": kind}}, {"env": {"$eq": ENV}}]}, cap=400)
        text = json.dumps(data, separators=(",", ":"), ensure_ascii=True, default=str)
        chunks = [text[i:i + CELL] for i in range(0, len(text), CELL)] or [""]
        for n, chunk in enumerate(chunks, 1):
            key = "{}:{}:{}:{}".format(RECORD_TYPES[kind], ENV, iso_day(self.ctx.today), n)
            self.insert(self.document(kind, key, self.ctx.today, ENV, chunk, n, len(chunks)))
        for row in old:
            self.delete(row_id_of(row))


def decode_rows(body):
    """Rows of a data tables query as {column: value} dicts ($record_id included)."""
    if not isinstance(body, dict):
        return []
    data = body.get("data") or []
    schema = body.get("schema") or []
    if isinstance(data, list) and data and isinstance(data[0], dict):
        out = []
        for item in data:
            doc = item.get("document") if isinstance(item.get("document"), dict) else item
            row = dict(doc)
            row["$record_id"] = item.get("$record_id") or item.get("id") or row.get("$record_id")
            out.append(row)
        return out
    columns = [f.get("name") for group in schema for f in (group if isinstance(group, list) else [group])
               if isinstance(f, dict)]
    out = []
    for row in data if isinstance(data, list) else []:
        values = [v for group in row for v in (group if isinstance(group, list) else [group])] \
            if isinstance(row, list) else []
        out.append(dict(zip(columns, values)))
    return out


def row_id_of(row):
    return text_of(row.get("$record_id") or "")


def loads(text):
    if isinstance(text, dict):
        return text
    try:
        value = json.loads(text_of(text))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def rule_key(rid):
    return "{}:{}:{}".format(RECORD_TYPES[RULE], ENV, rid)


def stop_key(rid, day):
    return "{}:{}:{}:{}".format(RECORD_TYPES[STOP], ENV, rid, iso_day(day))


def rule_due(rule, today):
    """True when a rule set from Slack (Run again / Keep until) has reached its date: the recipe is stopped that day,
    whether it ran or not. Rules copied from the old sheet carry no stop_on, so they never force a stop."""
    until = parse_day(rule.get("until"))
    return bool(rule.get("stop_on") and text_of(rule.get("rule")).lower() == "until" and until and until <= today)


def rule_holds(rule, today):
    """True when the rule keeps the recipe running today."""
    kind = text_of(rule.get("rule")).lower()
    if kind == "never":
        return True
    until = parse_day(rule.get("until"))
    return bool(until and until > today)


# ------------------------------------------------------------------------------------------------ owners


def owner_domain(ctx):
    domain = text_of(ctx.cfg["owner_email_domain"]).strip().lower().lstrip("@")
    return "" if domain in ("none", "any", "anyone", "*", "-") else domain


def owner_rule(ctx):
    """"newest" (default): the newest version written by an owner_email_domain address, read downward from the current
    version. "first": the old rule, the first such version, read upward from version 1."""
    rule = text_of(ctx.cfg.get("owner_rule")).strip().lower()
    return "first" if rule in ("first", "oldest", "old", "v1") else "newest"


def find_newest_owner(ctx, rec, budget, floor=0):
    """(owner {name, email} or None, covered). user, 2026-12-16: the owner is the author of the NEWEST version whose
    author email ends with owner_email_domain (coursera.org). The versions are read from the current one (e.g. 68) down
    to floor + 1: if the author's email does not end with the domain (a contractor, a service account, no email), one
    version down is read, until a coursera.org author is found. The current version's author comes free with the
    recipe list; a missing version (404, a gap in the history) is skipped.
    covered = the newest version the answer holds for (the current one): owner None with covered set means nobody in
    the versions above `floor` qualifies. covered None = the walk was cut short (call limit or an error), so nothing
    is known and nothing should be remembered."""
    domain = owner_domain(ctx)
    newest = to_int(rec.get("version_no"), 1) or 1
    rid = text_of(rec.get("id"))
    for version_no in range(newest, max(floor, 0), -1):
        if version_no == newest and rec.get("version_author_email"):
            name = text_of(rec.get("version_author_name")).strip()
            email = text_of(rec.get("version_author_email")).strip().lower()
        else:
            with ctx.lock:
                if budget["left"] <= 0:
                    budget["short"] = True
                    return None, None
                budget["left"] -= 1
            body, err, status = workato(ctx, "GET", "/recipes/{}".format(rid), {"exclude_code": "yes",
                                                                               "version_no": version_no})
            if err:
                if status == 404:
                    continue
                return None, None
            body = body if isinstance(body, dict) else {}
            body = body["result"] if isinstance(body.get("result"), dict) else body
            name = text_of(body.get("version_author_name")).strip()
            email = text_of(body.get("version_author_email")).strip().lower()
        if email and (not domain or email.endswith("@" + domain)):
            return {"name": name, "email": email}, newest
    return None, newest


def find_owner(ctx, rec, budget, start=1):
    """(owner {name, email} or None, checked). The old rule (owner_rule = first, health_check.py's): the author of the
    recipe's FIRST version written by an owner_email_domain (coursera.org) address. Versions are read from `start` (1, or
    where an earlier run stopped) upward until one is found or the newest is reached; the newest version's author comes
    free with the recipe list; a missing version (404) is skipped. checked = the newest version decided on (the newest one when nobody was found, the
    last one read when the call limit or an error stopped the walk, so the next run carries on); None = nothing read."""
    domain = owner_domain(ctx)
    newest = to_int(rec.get("version_no"), 1) or 1
    rid = text_of(rec.get("id"))
    first = max(1, start)
    for version_no in range(first, newest + 1):
        if version_no == newest and rec.get("version_author_email"):
            name = text_of(rec.get("version_author_name")).strip()
            email = text_of(rec.get("version_author_email")).strip().lower()
        else:
            with ctx.lock:
                if budget["left"] <= 0:
                    budget["short"] = True
                    return None, (version_no - 1 if version_no > first else None)
                budget["left"] -= 1
            body, err, status = workato(ctx, "GET", "/recipes/{}".format(rid), {"exclude_code": "yes",
                                                                               "version_no": version_no})
            if err:
                if status == 404:
                    continue
                return None, (version_no - 1 if version_no > first else None)
            body = body if isinstance(body, dict) else {}
            name = text_of(body.get("version_author_name")).strip()
            email = text_of(body.get("version_author_email")).strip().lower()
        if email and (not domain or email.endswith("@" + domain)):
            return {"name": name, "email": email}, version_no
    return None, newest


UPDATER_MAX_VERSIONS = 10      # how far back from the current version the last updater is looked for


def other_updater(ctx, rec, owner_email):
    """user, 2026-12-10: who last updated the recipe, when that is someone other than the owner, else "". Counted down
    from the current version to the newest one written by an owner_email_domain address; the current version's author
    comes free with the recipe. No owner = nobody from the domain ever saved it, so nothing is looked up."""
    owner_email = text_of(owner_email).strip().lower()
    if not (ctx.cfg["show_last_updater"] and owner_email):
        return ""
    if owner_rule(ctx) == "newest":      # the owner is already the newest domain author: nobody else to name
        return ""
    domain = owner_domain(ctx)
    newest = to_int(rec.get("version_no"), 1) or 1
    for version_no in range(newest, max(newest - UPDATER_MAX_VERSIONS, 0), -1):
        name, email = rec.get("version_author_name"), rec.get("version_author_email")
        if version_no != newest or not email:
            body, err, status = workato(ctx, "GET", "/recipes/{}".format(rec.get("id")),
                                        {"exclude_code": "yes", "version_no": version_no})
            if status == 404:            # a gap in the version history
                continue
            if err or not isinstance(body, dict):
                return ""
            body = body["result"] if isinstance(body.get("result"), dict) else body
            name, email = body.get("version_author_name"), body.get("version_author_email")
        email = text_of(email).strip().lower()
        if email and (not domain or email.endswith("@" + domain)):
            return "" if email == owner_email else text_of(name).strip() or email
    return ""


def resolve_owners(ctx, records, recs):
    """{recipe id: {name, email}} for the given recipes, from the cache, looking up only what it lacks."""
    if owner_rule(ctx) == "newest":
        return resolve_newest_owners(ctx, records, recs)
    domain = owner_domain(ctx)
    saved = records.owners() if records is not None else {}
    cache = {}
    if saved and saved.get("domain", "") == domain:
        cache = {text_of(k): v for k, v in (saved.get("o") or {}).items() if isinstance(v, list) and len(v) == 3}
    out, todo = {}, []
    for rec in recs:
        rid = text_of(rec.get("id"))
        entry = cache.get(rid)
        newest = to_int(rec.get("version_no"), 1) or 1
        if entry and (entry[1] or to_int(entry[2], 0) >= newest):
            out[rid] = {"name": entry[0], "email": entry[1]}
        else:
            todo.append(rec)
    budget = {"left": ctx.cfg["owner_calls"], "short": False}

    def one(rec):
        entry = cache.get(text_of(rec.get("id")))
        start = to_int(entry[2], 0) + 1 if entry and not entry[1] else 1
        return find_owner(ctx, rec, budget, start)
    with concurrent.futures.ThreadPoolExecutor(max_workers=ctx.cfg["parallel"]) as pool:
        found = list(pool.map(one, todo))
    changed = False
    for rec, (owner, checked) in zip(todo, found):
        rid = text_of(rec.get("id"))
        out[rid] = owner or {"name": "", "email": ""}
        if checked is not None:
            cache[rid] = [out[rid]["name"], out[rid]["email"], checked]
            changed = True
    if budget["short"]:
        ctx.warn("the owner lookup limit ({}) was reached, so some owners are unknown".format(ctx.cfg["owner_calls"]))
    if changed and records is not None and not ctx.cfg["dry_run"]:
        try:
            records.save_owners({"v": 1, "domain": domain, "o": cache})
        except FetchError as exc:
            ctx.warn("owners not remembered: " + clip(str(exc), 200))
    return out


def resolve_newest_owners(ctx, records, recs):
    """owner_rule newest. Remembered in this step's own cache (kind recipe_owners_newest), {recipe id: [name, email,
    version]}: the newest domain author among the versions up to `version`. A recipe whose current version is that one
    costs nothing. A recipe with newer versions is read from its current version down to the remembered one: a domain
    author found there is the new owner, none means the remembered owner stands. A recipe not remembered is read from
    its current version downward until a domain author is found."""
    domain = owner_domain(ctx)
    saved = records.owners(OWNERS_NEWEST) if records is not None else {}
    cache = {}
    if saved and saved.get("domain", "") == domain:
        cache = {text_of(k): v for k, v in (saved.get("o") or {}).items() if isinstance(v, list) and len(v) == 3}
    out, todo = {}, []
    for rec in recs:
        rid = text_of(rec.get("id"))
        entry = cache.get(rid)
        newest = to_int(rec.get("version_no"), 1) or 1
        if entry and to_int(entry[2], 0) >= newest:
            out[rid] = {"name": entry[0], "email": entry[1]}
        else:
            todo.append(rec)
    budget = {"left": ctx.cfg["owner_calls"], "short": False}

    def one(rec):
        entry = cache.get(text_of(rec.get("id")))
        return find_newest_owner(ctx, rec, budget, to_int(entry[2], 0) if entry else 0)
    with concurrent.futures.ThreadPoolExecutor(max_workers=ctx.cfg["parallel"]) as pool:
        found = list(pool.map(one, todo))
    changed = False
    for rec, (owner, covered) in zip(todo, found):
        rid = text_of(rec.get("id"))
        entry = cache.get(rid)
        if owner is None and covered is not None and entry:        # nobody newer qualifies: the remembered owner stands
            owner = {"name": text_of(entry[0]), "email": text_of(entry[1])}
        out[rid] = owner or {"name": "", "email": ""}
        if covered is not None:
            cache[rid] = [out[rid]["name"], out[rid]["email"], covered]
            changed = True
    if budget["short"]:
        ctx.warn("the owner lookup limit ({}) was reached, so some owners are unknown".format(ctx.cfg["owner_calls"]))
    if changed and records is not None and not ctx.cfg["dry_run"]:
        try:
            records.save_owners({"v": 1, "domain": domain, "o": cache}, OWNERS_NEWEST)
        except FetchError as exc:
            ctx.warn("owners not remembered: " + clip(str(exc), 200))
    return out


# ------------------------------------------------------------------------------------------------ Slack


def slack(ctx, method, payload=None, query=None):
    """(body, error)."""
    url = ctx.cfg["slack_api_base"].rstrip("/") + "/" + method
    if query:
        url += "?" + urllib_parse.urlencode(query)
    headers = {"Authorization": "Bearer " + ctx.cfg["slack_bot_token"], "Content-Type": "application/json; charset=utf-8"}
    body, err, _ = ctx.call("POST" if payload is not None else "GET", url, headers, payload)
    if err:
        return None, "slack.{}: {}".format(method, err)
    if not isinstance(body, dict) or not body.get("ok"):
        return None, "slack.{}: {}".format(method, text_of((body or {}).get("error") if isinstance(body, dict) else body)
                                           or "unknown")
    return body, None


def slack_user_by_email(ctx, email):
    if not email:
        return None
    body, err = slack(ctx, "users.lookupByEmail", query={"email": email})
    if err:
        if "users_not_found" not in err:
            ctx.warn(clip(err, 200))
        return None
    user = body.get("user") or {}
    if user.get("deleted"):
        return None
    profile = user.get("profile") or {}
    return {"id": text_of(user.get("id")), "name": text_of(profile.get("real_name") or user.get("real_name")
                                                            or user.get("name"))}


def reply_privately(ctx, response_url, text):
    """An ephemeral answer to the person who clicked (response_url needs no token)."""
    if not response_url:
        return
    body, err, _ = ctx.call("POST", response_url, {"Content-Type": "application/json"},
                            {"response_type": "ephemeral", "replace_original": False, "text": text})
    if err:
        ctx.warn("private reply not sent: " + clip(err, 160))


# ------------------------------------------------------------------------------------------------ the message


def next_weekday(d):
    return d + timedelta(days=2) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


def button(text, action, value, style=None, confirm=None):
    b = {"type": "button", "action_id": action, "text": {"type": "plain_text", "text": text, "emoji": True},
         "value": value}
    if style:
        b["style"] = style
    if confirm:
        b["confirm"] = confirm
    return b


COLOR_STOPPED, COLOR_RUNNING, COLOR_LEFT = "#F59E0B", "#16A34A", "#94A3B8"
E_STOP, E_NEVER, E_RUN, E_LEFT = ":stop2:", ":infinity2:", ":arrow_forward:", ":wave:"   # workspace emoji for stop / never
STILL_NEED = "*Still need it?* Pick one and I'll start it again."


def card_value(ctx, item):
    return json.dumps({"v": 1, "r": item["recipe_id"], "n": clip(item["name"], 120), "d": iso_day(ctx.today),
                       "u": iso_day(ctx.today + timedelta(days=30)), "l": item["url"]}, separators=(",", ":"))


def main_buttons(ctx, value):
    """The one row of choices."""
    url = loads(value).get("l") or ""
    row = [button(":arrow_forward: Run again {} days".format(ctx.cfg["keep_days"]), A_RUN, value, "primary"),
           button(":date: Keep until…", A_PICK, value),
           button(E_NEVER + " Never stop…", A_ASK, value),
           button(":wave: Leave stopped", A_LEAVE, value)]
    if url:
        row.append({"type": "button", "action_id": "rs_link_open", "url": url,
                    "text": {"type": "plain_text", "text": "Open", "emoji": True}})
    return [{"type": "actions", "block_id": ASK + "_main", "elements": row}]


def date_view(ctx, value):
    """Step 2 of Keep until: the date picker, Save, Back."""
    default = loads(value).get("u") or iso_day(ctx.today + timedelta(days=30))
    return [{"type": "context", "block_id": ASK + "_date_hint", "elements": [{"type": "mrkdwn", "text":
                "Pick the last day it should run. I'll stop it that day and let you know."}]},
            {"type": "actions", "block_id": ASK + "_date", "elements": [
        {"type": "datepicker", "action_id": A_DATE, "initial_date": default,
         "placeholder": {"type": "plain_text", "text": "Keep running until…", "emoji": True}},
        button(":floppy_disk: Save date", A_UNTIL, value, "primary"),
        button("Back", A_BACK, value)]}]


def reason_view(ctx, value):
    """Step 2 of Never stop: the reason box, Never stop it, Back."""
    n = ctx.cfg["min_reason_chars"]
    return [{"type": "input", "block_id": ASK + "_reason", "optional": True,
             "label": {"type": "plain_text", "text": "Why must it never stop?" + (" ({}+ characters)".format(n) if n else ""),
                       "emoji": True},
             "element": {"type": "plain_text_input", "action_id": A_REASON, "multiline": True,
                         "placeholder": {"type": "plain_text", "text": "e.g. Part of the CICD flow, called on every "
                                                                       "release"}}},
            {"type": "actions", "block_id": ASK + "_never", "elements": [
                button(E_NEVER + " Never stop it", A_NEVER, value, "primary", {
                    "title": {"type": "plain_text", "text": "Never stop this recipe?"},
                    "text": {"type": "mrkdwn", "text": "It will not be stopped automatically again."},
                    "confirm": {"type": "plain_text", "text": "Yes, never stop"},
                    "deny": {"type": "plain_text", "text": "Cancel"}}),
                button("Back", A_BACK, value)]}]


def stop_card(ctx, item, mention, to_owner, preview=False):
    """The compact message about one stopped recipe: header, one facts line, one or two short lines, one row of
    buttons. -> (blocks, text, color)."""
    cfg = ctx.cfg
    name = item["name"]
    link = "<{}|{}>".format(item["url"], mrkdwn(clip(name, 60)))
    last = item.get("last_activity")
    if item.get("kept_until"):
        idle = "Kept until *{}*".format(short_day(ctx, item["kept_until"]))
    elif not last:
        idle = "Never ran"
    elif item["idle_days"]:
        idle = "Idle *{} days* (last run {})".format(item["idle_days"], last.strftime("%d %b"))
    else:
        idle = "Last run *today*"
    facts = [(":calendar: " if item.get("kept_until") else ":hourglass_flowing_sand: ") + idle]
    if item.get("owner") or item.get("owner_email"):
        facts.append(":bust_in_silhouette: " + mrkdwn(item.get("owner") or item.get("owner_email")))
    if item.get("updater"):
        facts.append(":pencil2: Last updated by " + mrkdwn(item["updater"]))
    facts.append("{} jobs · {} tasks".format(fmt_int(item.get("succeeded")), fmt_int(item.get("tasks"))))
    facts.append(mrkdwn(cfg["env_label"]).upper())
    if preview:
        facts.insert(0, ":test_tube: *Dry run*")
    elif item.get("test"):
        facts.insert(0, ":test_tube: *Test run*")
    if item.get("kept_until"):
        hello = "Hi {}, ".format(mention) if to_owner and mention else ("Hi, " if to_owner else "Hi team, ")
        lead = "{}the time chosen for {} is up, so I stopped it.".format(hello, link)
    elif to_owner:
        lead = "{}I stopped {} to save tasks.".format("Hi {}, ".format(mention) if mention else "", link)
    elif item.get("test"):
        lead = "I stopped {} to save tasks.".format(link)
    elif item.get("owner_email"):
        lead = "Hi team, {} is not in Slack, so I'm posting here.\nI stopped {} to save tasks.".format(
            mrkdwn(item["owner_email"]), link)
    else:
        lead = "Hi team, I couldn't find the owner, so I'm posting here.\nI stopped {} to save tasks.".format(link)
    if preview:
        lead = lead.replace("I stopped", "I would stop")
    lead += "\n" + STILL_NEED
    value = card_value(ctx, item)
    blocks = [
        {"type": "header", "block_id": HEADER,
         "text": {"type": "plain_text", "text": clip(E_STOP + " Stopped · " + name, 150), "emoji": True}},
        {"type": "context", "block_id": "rs_meta", "elements": [{"type": "mrkdwn", "text": "  ·  ".join(facts)}]},
        {"type": "section", "block_id": "rs_lead", "text": {"type": "mrkdwn", "text": lead}},
    ] + main_buttons(ctx, value)
    text = "Stopped {} ({})".format(name, "idle {} days".format(item["idle_days"]) if item["idle_days"] else "test")
    return blocks, text, COLOR_STOPPED


def short_day(ctx, d):
    """'Mon 14 Dec' (the year only when it is not this year)."""
    text = "{} {} {}".format(d.strftime("%a"), d.day, d.strftime("%b"))
    return text if d.year == ctx.today.year else text + " " + str(d.year)


def short_time(ctx):
    """'7 Dec, 10:51 PM' in the step's timezone."""
    t = ctx.now.astimezone(ctx.tz)
    return "{} {}, {}:{:02d} {}".format(t.day, t.strftime("%b"), (t.hour % 12) or 12, t.minute,
                                        "AM" if t.hour < 12 else "PM")


def outcome(ctx, sentence, fields=(), by=""):
    """What was decided, plainly: one short sentence, the facts as labelled fields, who and when in grey."""
    blocks = [{"type": "section", "block_id": OUTCOME, "text": {"type": "mrkdwn", "text": sentence}}]
    if fields:
        blocks.append({"type": "section", "block_id": OUTCOME + "_facts",
                       "fields": [{"type": "mrkdwn", "text": "*{}*\n{}".format(k, v)} for k, v in fields]})
    if by:
        blocks.append({"type": "context", "block_id": OUTCOME + "_by",
                       "elements": [{"type": "mrkdwn", "text": "{} · {}".format(by, short_time(ctx))}]})
    return blocks


def swap_ask(message_blocks, new_blocks, header_text=None):
    """The message with its choice blocks (block ids rs_ask*, rs_outcome) replaced by new_blocks, and the header
    renamed when header_text is given."""
    out, placed = [], False
    for b in message_blocks:
        if not isinstance(b, dict):
            continue
        bid = text_of(b.get("block_id"))
        if bid == HEADER and header_text:
            b = dict(b, text={"type": "plain_text", "text": clip(header_text, 150), "emoji": True})
        if bid.startswith(ASK) or bid.startswith(OUTCOME):
            if not placed:
                out.extend(new_blocks)
                placed = True
            continue
        out.append(b)
    if not placed:
        out.extend(new_blocks)
    return out


def outcome_blocks(message_blocks, header_text, line):
    return swap_ask(message_blocks, [{"type": "section", "block_id": OUTCOME, "text": {"type": "mrkdwn", "text": line}}],
                    header_text)


def message_parts(message):
    """(blocks, color, in_attachment) of a posted message."""
    for att in message.get("attachments") or []:
        if isinstance(att, dict) and isinstance(att.get("blocks"), list) and att["blocks"]:
            return att["blocks"], text_of(att.get("color")) or COLOR_STOPPED, True
    return (message.get("blocks") or []), COLOR_STOPPED, False


def send_card(ctx, method, base, blocks, text, color, in_attachment=True):
    """chat.postMessage / chat.update with the blocks in one coloured attachment (the error alert's look). If Slack
    refuses a block there (an input box can be), the same blocks go as a plain message. -> (body, error)."""
    if in_attachment:
        payload = dict(base, text="", attachments=[{"color": color, "blocks": blocks, "fallback": text}])
        if method == "chat.update":
            payload["blocks"] = []
        body, err = slack(ctx, method, payload)
        if not err or not re.search(r"invalid_blocks|not supported|invalid_attachments", err):
            return body, err
        ctx.warn("Slack refused the blocks in an attachment, so a plain message was used: " + clip(err, 120))
    payload = dict(base, text=text, blocks=blocks)
    if method == "chat.update":
        payload["attachments"] = []
    return slack(ctx, method, payload)


def summary_blocks(ctx, done, dry):
    stopped = [d for d in done if d["status"] in ("stopped", "would_stop")]
    title = "{} {} idle {} recipe{} {}".format(
        ":test_tube:" if dry else ":octagonal_sign:", len(stopped), ctx.cfg["env_label"].lower(),
        "" if len(stopped) == 1 else "s", "would be stopped" if dry else "stopped")
    lines = []
    for d in stopped[:40]:
        who = mrkdwn(d["owner"] or d["owner_email"] or "owner unknown")
        if d.get("updater"):
            who += " (updated by {})".format(mrkdwn(d["updater"]))
        lines.append("• <{}|{}> · {} · {} days".format(d["url"], mrkdwn(clip(d["name"], 80)), who, d["idle_days"]))
    if len(stopped) > 40:
        lines.append("…and {} more".format(len(stopped) - 40))
    failed = [d for d in done if d["status"] == "failed"]
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": clip(title, 150), "emoji": True}}]
    if lines:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)[:2900]}})
    if failed:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": ":warning: Could not stop: " + ", ".join(
            mrkdwn(clip(d["name"], 50)) for d in failed[:10])}]})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
        "Idle = no run for {}+ days. Owners got a message with Run again / Keep until / Never stop.".format(
            ctx.cfg["idle_days"])}]})
    return blocks, title


# ------------------------------------------------------------------------------------------------ the run


def due(ctx):
    words = [w for w in re.split(r"[,\s;|]+", text_of(ctx.cfg["run_days"]).lower()) if w]
    if any(w in ("daily", "every", "everyday", "always", "all") for w in words):
        return True
    return WEEKDAYS[ctx.today.weekday()] in {w[:3] for w in words}


def test_run(ctx, result, ids):
    """test_recipe_ids: each recipe is stopped now (when running) and its message sent, on any day, whatever its idle
    days or rules. Messages are marked as a test and go to test_send_to when it is set."""
    result["test_run"] = True
    records = Records(ctx)
    if not records.open():
        raise FetchError("the records table could not be opened")
    rules = records.rules()
    recs = []
    for rid in ids:
        body, err, _ = workato(ctx, "GET", "/recipes/{}".format(rid), {"exclude_code": "true"})
        if err or not isinstance(body, dict) or not body.get("id"):
            ctx.warn("test recipe {} not read: {}".format(rid, clip(err or "no recipe", 160)))
            continue
        if rid in rules and rule_holds(rules[rid], ctx.today):
            ctx.warn("test recipe {} has a {} rule; it is stopped anyway because it is a test".format(
                rid, rules[rid].get("rule")))
        recs.append(body)
    owners = resolve_owners(ctx, records, recs) if recs else {}
    done = []
    for r in recs:
        started, _err = newest_job(ctx, text_of(r.get("id"))) if ctx.cfg["check_jobs"] else (None, None)
        last = max([d for d in (parse_dt(r.get("last_run_at")), started) if d] or [None]) \
            if (r.get("last_run_at") or started) else None
        done.append(stop_and_tell(ctx, records, r, last, owners, test=True))
    finish(ctx, result, done)


def run(ctx, result):
    cfg = ctx.cfg
    result["dry_run"] = cfg["dry_run"]
    tests = ids_of(cfg["test_recipe_ids"])
    if tests:
        if not cfg["workato_api_token"]:
            raise FetchError("workato_api_token is required")
        test_run(ctx, result, tests)
        return
    only = set(ids_of(cfg["recipe_ids"]))
    if not due(ctx) and not only:
        result["skipped_reason"] = "{} is not a run day ({})".format(ctx.today.strftime("%A"), cfg["run_days"])
        result["ok"] = True
        return
    if not cfg["workato_api_token"]:
        raise FetchError("workato_api_token is required")
    records = Records(ctx)
    if not records.open():
        raise FetchError("the records table could not be opened, so nothing was stopped (the never rules live there)")
    rules = records.rules()
    result["rules_count"] = len(rules)
    never = set(ids_of(cfg["exclude_recipe_ids"]))
    running = list_running(ctx)
    if only:
        running = [r for r in running if text_of(r.get("id")) in only]
    result["running_count"] = len(running)
    cutoff = ctx.now - timedelta(days=cfg["idle_days"])
    idle, date_due = [], []
    for r in running:
        rid = text_of(r.get("id"))
        rule = rules.get(rid)
        if rid not in never and rule and rule_due(rule, ctx.today):
            date_due.append((r, parse_dt(r.get("last_run_at"))))     # its chosen time is up: stopped, active or not
            continue
        if rid in never or (rule and rule_holds(rule, ctx.today)):
            result["skipped_by_rule"] += 1
            continue
        last = parse_dt(r.get("last_run_at"))
        if last is None:
            if not cfg["stop_never_ran"]:
                continue
            last_seen = parse_dt(r.get("created_at"))
        else:
            last_seen = last
        if last_seen is None or last_seen > cutoff:
            continue
        idle.append((r, last))
    idle.sort(key=lambda x: (x[1] or datetime(1970, 1, 1, tzinfo=timezone.utc)))
    pool_size = cfg["parallel"]
    # the newest job, in rounds, most idle first, until max_stops are confirmed: Workato's last_run_at misses runs started
    # by a Slack button or an event, so a recent job keeps the recipe running. Nothing unchecked is ever stopped.
    chosen, looked = [], 0
    if cfg["check_jobs"]:
        while len(chosen) < cfg["max_stops"] and looked < len(idle) and ctx.deadline - time.time() > 25:
            batch = idle[looked: looked + max(pool_size * 2, cfg["max_stops"] - len(chosen))]
            looked += len(batch)
            with concurrent.futures.ThreadPoolExecutor(max_workers=pool_size) as pool:
                jobs = list(pool.map(lambda x: newest_job(ctx, text_of(x[0].get("id"))), batch))
            for (r, last), (started, err) in zip(batch, jobs):
                if err:
                    ctx.warn("newest job of {} not read, so it was left running: {}".format(r.get("id"), clip(err, 120)))
                    result["kept_by_recent_job"] += 1
                elif started and started > cutoff:
                    result["kept_by_recent_job"] += 1
                else:
                    chosen.append((r, max([d for d in (last, started) if d]) if (last or started) else None))
        extra = chosen[cfg["max_stops"]:]
        chosen = chosen[: cfg["max_stops"]]
        result["idle_count"] = len(chosen) + len(extra) + (len(idle) - looked)
        result["remaining_count"] = len(extra) + (len(idle) - looked)
    else:
        chosen = idle[: cfg["max_stops"]]
        result["idle_count"] = len(idle)
        result["remaining_count"] = max(0, len(idle) - len(chosen))
    room = max(0, cfg["max_stops"] - len(date_due))
    result["remaining_count"] += max(0, len(chosen) - room) + max(0, len(date_due) - cfg["max_stops"])
    result["due_count"] = len(date_due)
    jobs = [(r, last, rules.get(text_of(r.get("id")))) for r, last in date_due[: cfg["max_stops"]]] + \
           [(r, last, None) for r, last in chosen[:room]]
    owners = resolve_owners(ctx, records, [r for r, _, _ in jobs]) if jobs else {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=pool_size) as pool:
        done = list(pool.map(lambda e: stop_and_tell(ctx, records, e[0], e[1], owners, due_rule=e[2]), jobs))
    finish(ctx, result, done)


def make_item(ctx, r, last, owner):
    rid = text_of(r.get("id"))
    base = last or parse_dt(r.get("created_at")) or ctx.now
    succeeded, tasks = to_int(r.get("job_succeeded_count")), to_int(r.get("lifetime_task_count"))
    return {"recipe_id": rid, "name": text_of(r.get("name")).strip() or "(no name)", "url": ctx.recipe_url(rid),
            "idle_days": max(0, (ctx.now - base).days), "last_activity": last.astimezone(ctx.tz).date() if last else None,
            "succeeded": succeeded, "tasks": tasks,
            "avg": int(round(float(tasks) / succeeded)) if succeeded and tasks is not None else None,
            "owner": owner["name"], "owner_email": owner["email"], "updater": other_updater(ctx, r, owner["email"]),
            "status": "", "channel": "", "message_ts": "",
            "note": "", "test": False}


def stop_and_tell(ctx, records, r, last, owners, test=False, due_rule=None):
    """Stops one recipe (a test also takes one that is already stopped), messages its owner, records the stop.
    due_rule: the Slack rule whose date has come; it is marked used up after the stop."""
    rid = text_of(r.get("id"))
    item = make_item(ctx, r, last, owners.get(rid) or {"name": "", "email": ""})
    item["test"] = test
    item["kept_until"] = parse_day(due_rule.get("until")) if due_rule else None
    if ctx.cfg["dry_run"]:
        item["status"] = "would_stop"
        return item
    if test and r.get("running") is False:
        item["status"] = "already_stopped"
    else:
        err = stop_recipe(ctx, rid)
        if err:
            item.update(status="failed", note=clip(err, 200))
            return item
        item["status"] = "stopped"
    notify(ctx, item)
    if due_rule:
        try:
            used = {k: v for k, v in due_rule.items() if not k.startswith("_")}
            used.update(rule="used", used_at=ctx.now.astimezone(timezone.utc).isoformat())
            records.upsert(RULE, rule_key(rid), ctx.today, ENV, used)
        except FetchError as exc:
            ctx.warn("the date rule of {} was not marked used: {}".format(rid, clip(str(exc), 160)))
    try:
        records.upsert(STOP, stop_key(rid, ctx.today), ctx.today, ENV, {
            "v": 1, "recipe_id": rid, "name": item["name"], "owner": item["owner"],
            "owner_email": item["owner_email"], "idle_days": item["idle_days"],
            "last_activity": iso_day(item["last_activity"]), "succeeded": item["succeeded"], "tasks": item["tasks"],
            "stopped_at": ctx.now.astimezone(timezone.utc).isoformat(), "status": item["status"], "test": test,
            "reason": "chosen date reached" if due_rule else "idle",
            "slack": {"channel": item["channel"], "ts": item["message_ts"]}})
    except FetchError as exc:
        ctx.warn("stop of {} not recorded: {}".format(rid, clip(str(exc), 160)))
    return item


def finish(ctx, result, done):
    cfg = ctx.cfg
    result["stopped"] = [{k: (iso_day(v) if isinstance(v, date) else v) for k, v in d.items()
                          if k in dict(STOPPED_FIELDS)} for d in done]
    result["stopped_count"] = sum(1 for d in done if d["status"] in ("stopped", "would_stop", "already_stopped"))
    result["failed_count"] = sum(1 for d in done if d["status"] == "failed")
    result["notified_count"] = sum(1 for d in done if d["message_ts"])
    for d in done:
        if d["status"] == "failed":
            ctx.warn("{} ({}) could not be stopped: {}".format(clip(d["name"], 60), d["recipe_id"], d["note"]))
    if result["remaining_count"]:
        ctx.warn("{} more idle recipes wait for the next run (max_stops {})".format(result["remaining_count"],
                                                                                    cfg["max_stops"]))
    blocks, title = summary_blocks(ctx, done, cfg["dry_run"])
    result["summary_text"] = title
    if cfg["summary_channel"] and done and cfg["slack_bot_token"]:
        _body, err = slack(ctx, "chat.postMessage", {"channel": cfg["summary_channel"], "text": title,
                                                     "blocks": blocks, "unfurl_links": False})
        if err:
            ctx.warn("summary not posted: " + clip(err, 160))
    result["ok"] = True


def notify(ctx, item):
    """Posts the stop card to the owner (direct message) or the fallback channel. Fills channel / message_ts."""
    cfg = ctx.cfg
    if not cfg["slack_bot_token"]:
        ctx.warn("no slack_bot_token, so nobody was told about " + item["recipe_id"])
        return
    # a test may send elsewhere: test_send_to = a channel id, a Slack user id, or an email
    target = cfg["test_send_to"].strip() if item.get("test") else ""
    user, channel = None, ""
    if re.match(r"^[CGD][A-Z0-9]{6,}$", target):
        channel = target
    elif re.match(r"^[UW][A-Z0-9]{6,}$", target):
        user = {"id": target}
    elif target:
        user = slack_user_by_email(ctx, target)
        if not user:
            ctx.warn("test_send_to {} is not a Slack user, so the message went the normal way".format(target))
    if not channel and not user and cfg["dm_owner"] and item["owner_email"]:
        user = slack_user_by_email(ctx, item["owner_email"])
    to_owner = bool(user and user.get("id"))
    if not channel:
        channel = user["id"] if to_owner else cfg["fallback_channel"]
    if not channel:
        ctx.warn("no owner in Slack and no fallback_channel for " + item["recipe_id"])
        return
    blocks, text, color = stop_card(ctx, item, "<@{}>".format(user["id"]) if to_owner else "", to_owner)
    body, err = send_card(ctx, "chat.postMessage", {"channel": channel, "unfurl_links": False}, blocks, text, color)
    if err:
        item["note"] = clip(err, 200)
        ctx.warn("{}: message not posted: {}".format(item["recipe_id"], clip(err, 160)))
        return
    item["channel"] = text_of(body.get("channel") or channel)
    item["message_ts"] = text_of(body.get("ts"))


# ------------------------------------------------------------------------------------------------ the click


def read_payload(raw):
    """The block_actions payload as a dict from any shape the recipe passes."""
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("payload="):
            text = (urllib_parse.parse_qs(text).get("payload") or [""])[0]
        try:
            raw = json.loads(text) if text else {}
        except ValueError:
            try:
                raw = json.loads(text.replace("=>", ":").replace(":nil", ":null"))
            except ValueError:
                raw = {}
    if isinstance(raw, dict):
        for key in ("block_actions:button", "block_actions"):
            if isinstance(raw.get(key), dict):
                return raw[key]
    return raw if isinstance(raw, dict) else {}


def state_value(payload, action_id):
    """What the person typed or picked in the message's inputs (Slack sends it with every click)."""
    values = ((payload.get("state") or {}).get("values") or {}) if isinstance(payload.get("state"), dict) else {}
    for block in values.values():
        if isinstance(block, dict) and isinstance(block.get(action_id), dict):
            item = block[action_id]
            return text_of(item.get("selected_date") or item.get("value") or "").strip()
    return ""


def update_card(ctx, channel, ts, response_url, message, new_blocks, header=None, color=None, text=""):
    """Rewrites the posted message: its choice blocks swapped for new_blocks (and the header / bar colour changed)."""
    blocks, old_color, in_attachment = message_parts(message)
    blocks = swap_ask(blocks, new_blocks, header)
    if header:                                   # decided: the greeting and the question no longer apply
        blocks = [b for b in blocks if b.get("block_id") != "rs_lead"]
    color = color or old_color
    text = text or header or "Recipe Stopper"
    if channel and ts and ctx.cfg["slack_bot_token"]:
        _body, err = send_card(ctx, "chat.update", {"channel": channel, "ts": ts}, blocks, text, color, in_attachment)
        if not err:
            return True
        ctx.warn("message not updated: " + clip(err, 160))
    if response_url:
        payload = {"replace_original": True, "text": "" if in_attachment else text}
        if in_attachment:
            payload["attachments"] = [{"color": color, "blocks": blocks, "fallback": text}]
        else:
            payload["blocks"] = blocks
        _b, err, _s = ctx.call("POST", response_url, {"Content-Type": "application/json"}, payload)
        if not err:
            return True
        ctx.warn("message not replaced: " + clip(err, 160))
    return False


def click(ctx, result):
    cfg = ctx.cfg
    payload = read_payload(cfg["payload"])
    actions = payload.get("actions") if isinstance(payload.get("actions"), list) else []
    action = actions[0] if actions and isinstance(actions[0], dict) else {}
    action_id = text_of(action.get("action_id"))
    result["action"] = action_id
    raw_value = text_of(action.get("value"))
    value = loads(raw_value)
    rid = text_of(value.get("r"))
    name = text_of(value.get("n")) or rid
    result.update(recipe_id=rid, recipe_name=name)
    user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
    uid, uname = text_of(user.get("id")), text_of(user.get("name") or user.get("username"))
    result["clicked_by"] = uid
    channel = text_of((payload.get("channel") or {}).get("id") or (payload.get("container") or {}).get("channel_id"))
    message = payload.get("message") if isinstance(payload.get("message"), dict) else {}
    ts = text_of(message.get("ts") or (payload.get("container") or {}).get("message_ts"))
    response_url = text_of(payload.get("response_url"))
    if action_id not in (A_RUN, A_UNTIL, A_NEVER, A_LEAVE, A_PICK, A_ASK, A_BACK):
        result.update(ok=True, result="ignored")
        return
    if not rid.isdigit():
        result.update(ok=True, result="no recipe in the button")
        return
    # the steps that only change the message
    if action_id in (A_PICK, A_ASK, A_BACK):
        view = {A_PICK: date_view, A_ASK: reason_view, A_BACK: main_buttons}[action_id](ctx, raw_value)
        update_card(ctx, channel, ts, response_url, message, view, text="Stopped " + name)
        result.update(ok=True, result={A_PICK: "asked for a date", A_ASK: "asked for a reason", A_BACK: "back"}[action_id])
        return
    stop_day = parse_day(value.get("d")) or ctx.today
    who = "<@{}>".format(uid) if uid else (uname or "someone")
    rule, until, done, header, color = None, None, [], "", COLOR_RUNNING
    if action_id == A_LEAVE:
        done = outcome(ctx, "Okay, it stays stopped. Thanks for letting me know.",
                       [("Need it again?", "<{}|Start it in Workato> any time".format(ctx.recipe_url(rid)))],
                       "Answered by " + who)
        header = E_LEFT + " Left stopped · " + name
        color = COLOR_LEFT
    else:
        if action_id == A_NEVER:
            reason = state_value(payload, A_REASON)
            if len(reason) < cfg["min_reason_chars"]:
                reply_privately(ctx, response_url, "Please add a little more detail: why does *{}* need to run all "
                                "the time? At least {} characters (you wrote {}). Then press *Never stop it* again."
                                .format(mrkdwn(name), cfg["min_reason_chars"], len(reason)))
                result.update(ok=True, result="reason too short")
                return
            rule = {"rule": "never", "reason": reason}
            done = outcome(ctx, "Got it, it's running again and I won't stop it from now on.",
                           [("Reason", mrkdwn(clip(reason, 500)))], "Set by " + who)
            header = E_NEVER + " Never stopped · " + name
        else:
            if action_id == A_RUN:
                until = next_weekday(ctx.today + timedelta(days=cfg["keep_days"]))
            else:
                until = parse_day(state_value(payload, A_DATE)) or parse_day(value.get("u"))
                latest = ctx.today + timedelta(days=cfg["max_until_days"])
                if until is None or until <= ctx.today or until > latest:
                    reply_privately(ctx, response_url, "That date doesn't work. Please pick a day after today and no "
                                    "later than *{}*, then press *Save date*.".format(short_day(ctx, latest)))
                    result.update(ok=True, result="date not allowed")
                    return
            rule = {"rule": "until", "until": iso_day(until), "stop_on": True}
            done = outcome(ctx, "Got it, it's running again.",
                           [("Running until", short_day(ctx, until)),
                            ("On that day", "I'll stop it and let you know")],
                           "Set by " + who)
            header = "{} Running until {} {} · {}".format(E_RUN, until.day, until.strftime("%b"), name)
            result["until"] = iso_day(until)
        err = start_recipe(ctx, rid)
        if err:
            reply_privately(ctx, response_url, "I couldn't start *{}*, Workato said:\n>{}\nPlease <{}|open it in "
                            "Workato>, fix that, then press the button again.".format(
                                mrkdwn(name), mrkdwn(clip(err, 300)), ctx.recipe_url(rid)))
            result.update(ok=True, result="start failed", error=clip(err, 300))
            return
    records = Records(ctx)
    saved = False
    if records.open():
        try:
            if rule:
                rule.update({"v": 1, "recipe_id": rid, "name": name, "source": "slack",
                             "by": {"id": uid, "name": uname}, "set_at": ctx.now.astimezone(timezone.utc).isoformat()})
                records.upsert(RULE, rule_key(rid), ctx.today, ENV, rule)
            found = records.by_key(stop_key(rid, stop_day), STOP)
            stop = loads(found[0].get("payload")) if found else {"v": 1, "recipe_id": rid, "name": name}
            stop.update({"status": {A_RUN: "restarted", A_UNTIL: "restarted_until", A_NEVER: "never_stop",
                                    A_LEAVE: "left_stopped"}[action_id],
                         "answer": {"by": {"id": uid, "name": uname}, "at": ctx.now.astimezone(timezone.utc).isoformat(),
                                    "until": result["until"]}})
            records.upsert(STOP, stop_key(rid, stop_day), stop_day, ENV, stop)
            saved = True
        except FetchError as exc:
            ctx.warn("the answer was not recorded: " + clip(str(exc), 200))
    if rule and not saved:
        reply_privately(ctx, response_url, "*{}* is running again, but I couldn't save your choice, so it may be "
                        "stopped on the next run. Please press the button once more.".format(mrkdwn(name)))
    update_card(ctx, channel, ts, response_url, message, done, header=header, color=color, text=header)
    result.update(ok=True, result={A_RUN: "restarted", A_UNTIL: "restarted_until", A_NEVER: "never_stop",
                                   A_LEAVE: "left_stopped"}[action_id])


# ------------------------------------------------------------------------------------------------ entry


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    started = time.time()
    result = {k: (list(v) if isinstance(v, list) else v) for k, v in OUTPUT_DEFAULTS}
    ctx = None
    try:
        cfg, warnings = settings(input if isinstance(input, dict) else {})
        now = parse_dt(cfg["now"]) or datetime.now(timezone.utc)
        ctx = Ctx(cfg, now)
        for w in warnings:
            ctx.warn(w)
        has_payload = bool(cfg["payload"]) and cfg["payload"] not in ("{}", "null")
        mode = cfg["mode"].lower() or ("click" if has_payload else "run")
        result["mode"] = mode
        if mode == "click":
            click(ctx, result)
        else:
            run(ctx, result)
    except Exception as exc:  # noqa: BLE001 - the recipe gets an answer it can branch on
        result["ok"] = False
        result["error"] = "{}: {}".format(type(exc).__name__, clip(str(exc), 400))
    if ctx is not None:
        result["warnings"] = list(ctx.warnings)
        result["api_calls"] = ctx.calls
    result["elapsed_ms"] = int((time.time() - started) * 1000)
    return result


# ------------------------------------------------------------------------------------------------ schemas


def input_schema():
    out = []
    for spec in SETTINGS:
        name = spec[0]
        label, hint = INPUT_HELP.get(name, (name.replace("_", " ").capitalize(), ""))
        if len(spec) > 3:
            hint = "{} ({} to {})".format(hint, spec[3], spec[4]) if hint else "{} to {}".format(spec[3], spec[4])
        field = {"control_type": "password" if spec[1] == "secret" else "text-area" if name == "payload" else "text",
                 "label": label, "name": name, "type": "string", "optional": True}
        if hint:
            field["hint"] = hint
        out.append(field)
    return out


def output_schema():
    types = {bool: "boolean", int: "integer", str: "string"}
    out = []
    for name, default in OUTPUT_DEFAULTS:
        label = name.replace("_", " ").capitalize()
        if name == "stopped":
            out.append({"name": name, "label": label, "type": "array", "of": "object", "optional": True,
                        "properties": [{"name": n, "label": n.replace("_", " ").capitalize(), "type": t,
                                        "optional": True} for n, t in STOPPED_FIELDS]})
        elif name == "warnings":
            out.append({"name": name, "label": label, "type": "array", "of": "string", "optional": True})
        else:
            out.append({"name": name, "label": label, "type": types.get(type(default), "string"), "optional": True})
    return out


if __name__ == "__main__":
    import os
    import sys
    if "--write-schemas" in sys.argv:
        here = os.path.dirname(os.path.abspath(__file__))
        for fname, data in (("recipe_stopper_input_schema.json", input_schema()),
                            ("recipe_stopper_output_schema.json", output_schema())):
            with open(os.path.join(here, fname), "w") as fh:
                json.dump(data, fh, indent=2)
                fh.write("\n")
            print("wrote " + fname)
