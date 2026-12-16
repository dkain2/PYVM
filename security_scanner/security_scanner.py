"""
security_scanner.py -- the weekly security review of development recipes, and its Slack buttons, in ONE Python step.

Replaces five recipes in "Workato Security Scanner" (31913810):
    73989108 Workato Security Scanner                      weekly scan -> Google Sheet "Check Results" -> Slack
    74395298 Weekly Notifier - Workato Security Scanner    re-sends every "reported" sheet row each week
    73994723 Recipe Steps Masker                           Workbot command behind "Mask The Action"
    73994987 Recipe Steps Masker Do Nothing                Workbot command behind "I Will Take Care"
    74013726 False Positive Updater                        Workbot command behind "False Positive"
with the 3-recipe pattern in folder "defender" (36602720):
    Security Scanner - Function     input `payload` (optional) -> this step (masked). Tokens are mapped HERE.
    Security Scanner - SCH          scheduler (Mondays 14:00 Asia/Kolkata) -> calls the function with nothing (mode run)
    Security Scanner - Slack Click  Workbot "New event" block_actions:button, action id starts with security_scanner_
                                    -> calls the function with the trigger's whole output (.to_json) (mode click)

THE CHECKS (the old scanner's rules, unchanged; every action step of a recipe's code)
    SEC-CR-01 Critical  a sensitive field (token / secret / password / api key / ...) holds a hardcoded secret literal.
    SEC-CR-02 High      a step handles sensitive fields but mask_data is off, so the values show in the job data.
    A field reported by SEC-CR-01 is not reported again by SEC-CR-02 at the same step. ignore_fields (exact names,
    case and separators ignored) are never flagged. recipe_ignore_list recipes are not checked.
    The findings of one step are kept as ONE finding (both checks, its fields), keyed by recipe and step.

THE RUN (no payload)
    1. Reads the findings and the scan state from the records table. If the table cannot be read, nothing is scanned
       (dry_run still scans and reports).
    2. Scans the recipes changed since the last complete scan (all of them on the first run, or with full_scan = yes;
       recipe_ids = only these). A recipe that is fixed is changed, so it is scanned again. Pages of page_size recipes
       (with their code) are read `parallel` at a time; when the time budget runs short the scan stops and the NEXT
       run carries on from that page.
    3. New finding -> open. A finding not there any more -> fixed. False positives stay quiet for that step.
    4. Messages: one card per recipe with new findings, and (remind = yes) a reminder card for every recipe whose
       open findings were last sent remind_days or more ago (this replaces the Weekly Notifier). At most max_messages
       a run; the rest go next run. Owner = the author of the recipe's first version from owner_email_domain (the cache
       shared with recipe_stopper.py / health_check.py). Owner active in Workato within stale_days -> a direct message
       (owner_slack_map, else Slack users.lookupByEmail); inactive, unknown or not in Slack -> fallback_channel.
       test_send_to sends every card there instead. summary_channel (optional) gets one summary.
    5. dry_run = yes: scans and reports, writes nothing, sends nothing.

THE CLICK (payload = the Workbot trigger output, any shape)
    security_scanner_mask   Mask step(s): sets mask_data on the card's steps (stop, update, start when it runs). A
                            hardcoded secret stays open: masking hides the value, it does not remove it.
    security_scanner_mine   I'll fix it: nothing changes in the recipe; the card shows what to do; reminders go on
                            until the next scan finds it fixed.
    security_scanner_fp     False positive: these steps are not flagged again.
    The card's buttons become one outcome (who, when). Problems are answered privately to the person who clicked.

THE RECORDS TABLE ("Workato Ops Records", 194515), record_id unique:
    security_finding  security_finding:dev:<recipe id>:<step number>   one per flagged step
    security_scan     security_scan:dev                                 last complete scan / where a scan stopped
    recipe_owner      (recipe_stopper.py / health_check.py's owner cache, read and extended)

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

VERSION = "1.0.0"
RECORDS_TABLE = "5645ddef-70bc-47d4-8405-f8abcbf4afe0"      # Workato Ops Records (data table 194515, dev)
FALLBACK_CHANNEL = "C05TZV0TD36"                            # where the old scanner posted for inactive / unknown owners
ENV = "dev"
PREFIX = "security_scanner_"
A_MASK, A_MINE, A_FP = PREFIX + "mask", PREFIX + "mine", PREFIX + "fp"
ASK = "ss_ask"
OUTCOME = "ss_outcome"
HEADER = "ss_header"
LEAD = "ss_lead"
FINDING, SCAN, OWNERS = "security_finding", "security_scan", "recipe_owners"
RECORD_TYPES = {FINDING: "security_finding", SCAN: "security_scan", OWNERS: "recipe_owner"}
RECORD_ID_COLUMNS = ("record_id", "record_key")
CELL = 9500
ACTIVE = ("open", "owner_fixing")                           # still to be fixed: reminded, shown on the card
CLOSED = ("fixed", "masked", "false_positive")

OWNER_SLACK_MAP = ('{"dkain@coursera.org": "U038ZCDAY6P", "svayala@coursera.org": "U05KF0K2NP4", '
                   '"ahandoo@coursera.org": "U05NQAA7NP6", "aedossa@coursera.org": "U029BCDA22K"}')
IGNORE_FIELDS = (
    "access_control_allow_credentials, application_primary_key, Application_Primary_Key__c, application_surrogate_key, "
    "EDW_Unique_Key__c, issue_key, cache_creation_1h_input_tokens, cache_creation_5m_input_tokens, "
    "cache_read_input_tokens, output_tokens, total_tokens, uncached_input_tokens, "
    "claude_token_usage_cost_report_import_set_name, claude_token_usage_report_import_set_name, "
    "token_usage_last_run_date, github_authentication_token_expiration, next_token, continuation_token, "
    "x_accepted_oauth_scopes, x_oauth_scopes, x_oauth_scopes_available, x_oauth_scopes_granted, x_oauth_client_id, "
    "client_id_key, oauth2, secret_scanning, secret_scanning_non_provider_patterns, secret_scanning_push_protection, "
    "x_slack_edge_shared_secret_outcome, x_slack_shared_secret_outcome, x_li_route_key, u_certificate_name, "
    "u_certificate_url, Refresh Token URL, Refresh Token Grant Type, access_token_expiry, refresh_token_expiry, "
    "refresh_token_expires_in, authorization_error, authorization_status, authorized_at, certificate_name, "
    "certificate_url, certificateName, certificateURL, contentCertificateUrl, Course_Certificate_URL, "
    "integrationKeyType, keyPrefix, polymorphicForeignKey, projectTypeKey, projectTemplateKey, useAsOperationKey, "
    "token_cost_last_run_date, jwt_payload, customer_key, ESRequestKey, nextPageToken")

# (name, kind, default[, min, max]). Every one is a text input of the step (no pick lists: steps are called from recipes).
SETTINGS = (
    ("mode", "str", ""),
    ("payload", "str", ""),
    ("workato_api_token", "secret", ""),
    ("slack_bot_token", "secret", ""),
    ("records_table_id", "str", RECORDS_TABLE),
    ("env_label", "str", "Development"),
    ("timezone", "str", "Asia/Kolkata"),
    ("dry_run", "bool", False),
    ("full_scan", "bool", False),
    ("recipe_ids", "str", ""),
    ("test_recipe_ids", "str", ""),
    ("recipe_ignore_list", "str", ""),
    ("ignore_fields", "str", IGNORE_FIELDS),
    ("remind", "bool", True),
    ("remind_days", "int", 6, 1, 90),
    ("max_messages", "int", 40, 0, 300),
    ("test_send_to", "str", ""),
    ("owner_slack_map", "str", OWNER_SLACK_MAP),
    ("owner_email_domain", "str", "coursera.org"),
    ("show_last_updater", "bool", True),
    ("owner_calls", "int", 150, 0, 1000),
    ("stale_days", "int", 90, 1, 3650),
    ("fallback_channel", "str", FALLBACK_CHANNEL),
    ("summary_channel", "str", ""),
    ("page_size", "int", 10, 5, 100),
    ("time_budget", "int", 80, 15, 85),
    ("http_timeout", "int", 25, 3, 60),
    ("parallel", "int", 3, 1, 10),
    ("now", "str", ""),
    ("workato_api_base", "str", "https://www.workato.com/api"),
    ("data_tables_base", "str", "https://data-tables.workato.com/api/v1/tables"),
    ("slack_api_base", "str", "https://slack.com/api/"),
    ("app_host", "str", "https://app.workato.com"),
)

INPUT_HELP = {
    "mode": ("Mode", "Blank = automatic: a payload means a Slack click, otherwise the weekly run. run or click to force"),
    "payload": ("Slack click payload", "The click recipe's whole trigger output (the Workbot block_actions:button event), "
                                       "e.g. the trigger datapill .to_json. Blank for the weekly run"),
    "workato_api_token": ("Workato API token", "Development workspace API client token: reads recipes (with code), "
                                               "versions and members, masks steps (update, stop, start) and reads/"
                                               "writes the records table"),
    "slack_bot_token": ("Slack bot token", "xoxb token of the Workbot app the click recipe listens to (chat:write, "
                                           "users:read.email)"),
    "records_table_id": ("Records table id", "Workato Ops Records (default). Findings and the scan state are kept there"),
    "env_label": ("Environment name", "Shown in the messages. Default Development"),
    "timezone": ("Timezone", "Decides today. Default Asia/Kolkata"),
    "dry_run": ("Dry run", "yes = scan and report only: nothing written, no messages. Default no"),
    "full_scan": ("Full scan", "yes = check every recipe, not only those changed since the last scan. Default no"),
    "recipe_ids": ("Only these recipes", "Comma separated ids, for a test. Blank = the normal scan"),
    "test_recipe_ids": ("Test: check these now", "Comma separated ids for a TEST: each is checked straight away and its "
                                                 "card is sent every time (even if it was sent before or no reminder "
                                                 "is due), marked Test, to test_send_to or else the owner. The scan "
                                                 "state is not touched and the owner still gets the real card on the "
                                                 "weekly run. Blank = the normal run"),
    "recipe_ignore_list": ("Recipes to skip", "Comma separated ids never checked"),
    "ignore_fields": ("Ignore fields", "Comma separated exact field names that look sensitive but are not secrets "
                                       "(e.g. next_page_token). Case and separators ignored, never a substring"),
    "remind": ("Send reminders", "yes (default): open findings are sent again every remind_days (the old Weekly "
                                 "Notifier)"),
    "remind_days": ("Remind every (days)", "Default 6, so a weekly run reminds every week"),
    "max_messages": ("Most messages per run", "New findings first, Critical first; the rest go next run. Default 40"),
    "test_send_to": ("Test: send to", "Optional: every card goes here instead of the owner: a Slack user id (U...), an "
                                      "email or a channel id (C...)"),
    "owner_slack_map": ("Owner Slack ids", "JSON {email: Slack id} used before looking the email up in Slack"),
    "owner_email_domain": ("Owner email domain", "The owner is the author of the first version written by this "
                                                 "domain. Default coursera.org. none = the author of version 1"),
    "show_last_updater": ("Show last updater", "yes (default) or no: also name who last updated the recipe (the newest "
                          "version by the owner email domain), when that is not the owner"),
    "owner_calls": ("Owner lookups", "Most API calls spent finding owners not remembered yet. Default 150"),
    "stale_days": ("Active within (days)", "An owner with no Workato activity for longer goes to fallback_channel. "
                                           "Default 90"),
    "fallback_channel": ("Fallback channel", "Gets the card when the owner is inactive, unknown or not in Slack. "
                                             "Default C05TZV0TD36"),
    "summary_channel": ("Summary channel", "Optional: one summary of each run. Blank = none"),
    "page_size": ("Recipes per page", "Recipes read per call, with their code. Default 10 (memory: pages in flight = parallel x this)"),
    "time_budget": ("Time budget (s)", "All calls share it; an unfinished scan carries on next run. Default 80"),
    "http_timeout": ("HTTP timeout (s)", "Default 25"),
    "parallel": ("Parallel calls", "Pages (or recipes, with recipe_ids) read at the same time. Default 3"),
    "now": ("Now (testing)", "ISO time to run as. Leave blank"),
    "workato_api_base": ("Workato API base", "Default https://www.workato.com/api"),
    "data_tables_base": ("Data tables API base", "Default https://data-tables.workato.com/api/v1/tables"),
    "slack_api_base": ("Slack API base", "Default https://slack.com/api/"),
    "app_host": ("Workato app host", "For links. Default https://app.workato.com"),
}

FLAGGED_FIELDS = (("recipe_id", "string"), ("name", "string"), ("url", "string"), ("owner_email", "string"),
                  ("severity", "string"), ("steps", "string"), ("fields", "string"), ("new", "boolean"),
                  ("sent_to", "string"), ("message_ts", "string"), ("note", "string"))

OUTPUT_DEFAULTS = (
    ("ok", False), ("error", ""), ("mode", ""), ("version", VERSION), ("dry_run", False),
    ("scan_type", ""), ("test_run", False), ("scan_complete", False), ("scanned_count", 0), ("next_page", 0),
    ("active_findings", 0), ("new_count", 0), ("fixed_count", 0), ("recipes_flagged", 0),
    ("messages_sent", 0), ("reminders_sent", 0), ("messages_waiting", 0), ("flagged", []), ("summary_text", ""),
    ("action", ""), ("recipe_id", ""), ("recipe_name", ""), ("result", ""), ("steps", ""), ("clicked_by", ""),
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
    try:
        return date.fromisoformat(text_of(value).strip()[:10])
    except ValueError:
        return None


def iso_day(d):
    return d.isoformat() if d else ""


def ids_of(text):
    return [i for i in re.split(r"[\s,;]+", text_of(text)) if i.strip().isdigit()]


def mrkdwn(text):
    return text_of(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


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
            cfg[name] = raw if name in ("payload", "owner_slack_map") and not isinstance(raw, str) \
                else text_of(raw).strip()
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
        self.started = time.time()
        self.deadline = self.started + cfg["time_budget"]
        self.lock = threading.Lock()
        self.warnings, self.calls = [], 0
        self.app = cfg["app_host"].rstrip("/")

    def warn(self, text):
        with self.lock:
            if text not in self.warnings:
                self.warnings.append(clip(text, 400))

    def left(self):
        return self.deadline - time.time()

    def call(self, method, url, headers, payload=None):
        left = self.left()
        if left < 1.5:
            return None, "time budget used up", 0
        with self.lock:
            self.calls += 1
        return http_call(method, url, headers, payload, max(1.5, min(self.cfg["http_timeout"], left)))

    def recipe_url(self, rid):
        return "{}/recipes/{}".format(self.app, rid)

    def iso_now(self):
        return self.now.astimezone(timezone.utc).isoformat()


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


def members_lookup(ctx):
    """{email (lower): member} of the workspace members, or None when they cannot be read."""
    out = {}
    for page in range(1, 51):
        body, err, _ = workato(ctx, "GET", "/members", {"page[number]": page, "page[size]": 100})
        if err:
            ctx.warn("members not read, so owner activity was not checked: " + clip(err, 160))
            return None
        data = items_of(body)
        for m in data:
            if isinstance(m, dict):
                email = text_of(m.get("email")).strip().lower()
                if email and email not in out:
                    out[email] = m
        if len(data) < 100:
            break
    return out


# ------------------------------------------------------------------------------------------------ the checks
# The old scanner's rules (73989108 step 6), kept as they were. Only the entry point changed.

REMOVE_KEYS = {"visible_config_fields", "extended_input_schema", "extended_output_schema", "uuid"}
SENSITIVE_SUBSTRINGS = (
    "password", "passwd", "passwrd", "pwd", "passphrase", "pass_phrase", "passcode",
    "secret", "client_secret", "clientsecret", "app_secret", "shared_secret",
    "secret_key", "secretkey", "secret_id", "signing_secret", "webhook_secret",
    "token", "jwt", "oauth",
    "api_key", "apikey", "api-key", "access_key", "accesskey",
    "private_key", "privatekey", "signing_key", "encryption_key",
    "subscription_key", "consumer_key", "license_key", "ssh_key",
    "account_key", "storage_key", "auth_key", "client_key", "app_key",
    "aws_secret", "aws_access_key", "azure_key",
    "authoriz", "authoris", "credential", "bearer", "basic_auth",
    "connection_string", "connectionstring", "conn_str", "connstr", "dsn",
    "signature", "hmac", "certificate", "keystore", "truststore",
)
STRONG_TOKENS = {"auth", "otp", "totp", "mfa"}
NON_SENSITIVE_KEY_PHRASES = {
    "primary_key", "foreign_key", "sort_key", "sortkey", "partition_key",
    "partitionkey", "record_key", "row_key", "rowkey", "range_key",
    "idempotency_key", "unique_key", "composite_key", "natural_key",
    "business_key", "surrogate_key", "hash_key", "cache_key", "lookup_key",
    "group_key", "map_key", "join_key", "merge_key", "dedupe_key", "dedup_key",
    "index_key", "object_key", "s3_key", "file_key", "blob_key", "public_key",
}
_NON_SENSITIVE_KEY_NORMALIZED = {re.sub(r"[^a-z0-9]", "", phrase) for phrase in NON_SENSITIVE_KEY_PHRASES}
NAME_BEARING_KEYS = {"name", "param", "property_name", "field", "header", "column"}
SKIP_SUBTREE_KEYS = {"response_schema", "headers_schema"}
DP_PATTERN = re.compile(r"_dp\('((?:\\'|[^'])*)'\)")
DEFAULT_IGNORE_FIELDS = ("next_page_token", "page_token", "token_type", "signature_algorithm")


def _parse_possible_json(value):
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped or stripped[0] not in "{[":
        return value
    try:
        return json.loads(stripped)
    except (TypeError, ValueError):
        return value


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(_parse_possible_json(v)) for k, v in obj.items() if k not in REMOVE_KEYS}
    if isinstance(obj, list):
        return [_clean(item) for item in obj]
    return obj


def _normalize_field(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _leaf(name):
    text = str(name)
    if ":" in text:
        text = text.rsplit(":", 1)[-1]
    return text.strip()


def _is_sensitive_name(identifier):
    if not isinstance(identifier, str):
        return False
    norm = identifier.strip().lower()
    if not norm:
        return False
    if any(sub in norm for sub in SENSITIVE_SUBSTRINGS):
        return True
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identifier)
    tokens = {t for t in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if t}
    if tokens & STRONG_TOKENS:
        return True
    if "key" in tokens and norm != "key":
        return re.sub(r"[^a-z0-9]", "", norm) not in _NON_SENSITIVE_KEY_NORMALIZED
    return False


def _extract_dp_identifiers(text):
    identifiers = []
    for raw in DP_PATTERN.findall(text):
        try:
            pill = json.loads(raw.replace('\\"', '"'))
        except (TypeError, ValueError):
            continue
        if not isinstance(pill, dict):
            continue
        for key in ("property_name", "name"):
            value = pill.get(key)
            if isinstance(value, str):
                identifiers.append(value)
        path = pill.get("path")
        if isinstance(path, list):
            identifiers.extend(part for part in path if isinstance(part, str))
    return identifiers


def _collect_sensitive_fields(node, found):
    if isinstance(node, dict):
        for key, value in node.items():
            key_leaf = _leaf(key)
            if _is_sensitive_name(key_leaf):
                found.add(key_leaf)
            if key in SKIP_SUBTREE_KEYS:
                continue
            if key in NAME_BEARING_KEYS and isinstance(value, str):
                value_leaf = _leaf(value)
                if _is_sensitive_name(value_leaf):
                    found.add(value_leaf)
            _collect_sensitive_fields(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_sensitive_fields(item, found)
    elif isinstance(node, str):
        for identifier in _extract_dp_identifiers(node):
            identifier_leaf = _leaf(identifier)
            if _is_sensitive_name(identifier_leaf):
                found.add(identifier_leaf)


def _looks_like_secret_value(value):
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or "_dp(" in text:
        return False
    if "://" in text or text.lower().startswith(("http://", "https://")):
        return False
    if len(text) < 16 or " " in text:
        return False
    if not re.fullmatch(r"[A-Za-z0-9+/=_\-\.:]+", text):
        return False
    return any(c.isalpha() for c in text) and any(c.isdigit() for c in text)


def _collect_hardcoded_secrets(node, found):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in SKIP_SUBTREE_KEYS:
                continue
            key_leaf = _leaf(key)
            if _is_sensitive_name(key_leaf) and _looks_like_secret_value(value):
                found.add(key_leaf)
        for name_key in NAME_BEARING_KEYS:
            name_value = node.get(name_key)
            if isinstance(name_value, str):
                name_leaf = _leaf(name_value)
                if _is_sensitive_name(name_leaf):
                    if _looks_like_secret_value(node.get("value")):
                        found.add(name_leaf)
                    break
        for key, value in node.items():
            if key in SKIP_SUBTREE_KEYS:
                continue
            _collect_hardcoded_secrets(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_hardcoded_secrets(item, found)


def _ui_step_number(step):
    """The Workato UI numbers steps from 1; the code's `number` from 0. Display only; masking matches `number`."""
    try:
        return int(step.get("number")) + 1
    except (TypeError, ValueError):
        return step.get("number")


def check_unmasked_sensitive_data(code, exclude=None, ignore=None):
    exclude = exclude or set()
    ignore = ignore or set()
    findings = []

    def walk(step, path):
        if not isinstance(step, dict):
            return
        if step.get("keyword") == "action":
            found = set()
            _collect_sensitive_fields(step.get("input") or {}, found)
            found = {f for f in found if (path, f) not in exclude and _normalize_field(f) not in ignore}
            if found and step.get("mask_data") is not True:
                fields = sorted(found)
                ui_step = _ui_step_number(step)
                findings.append({
                    "step_number": step.get("number"), "actual_step_number": ui_step, "path": path,
                    "provider": step.get("provider"), "action": step.get("name"),
                    "mask_data": bool(step.get("mask_data")), "sensitive_fields": fields,
                    "message": ("Step {} handles sensitive field(s) [{}] but mask_data is not enabled, so these "
                                "values are visible in the job report.").format(ui_step, ", ".join(fields)),
                })
        for index, child in enumerate(step.get("block", []) or [], start=1):
            walk(child, "{}.{}".format(path, index))

    walk(code, "0")
    return {"check_id": "SEC-CR-02", "check_title": "Sensitive data in an action is not masked (visible in job data)",
            "severity": "High", "status": "Fail" if findings else "Pass", "findings": findings,
            "findings_count": len(findings)}


def check_hardcoded_secrets(code, ignore=None):
    ignore = ignore or set()
    findings = []

    def walk(step, path):
        if not isinstance(step, dict):
            return
        if step.get("keyword") == "action":
            found = set()
            _collect_hardcoded_secrets(step.get("input") or {}, found)
            found = {f for f in found if _normalize_field(f) not in ignore}
            if found:
                fields = sorted(found)
                ui_step = _ui_step_number(step)
                findings.append({
                    "step_number": step.get("number"), "actual_step_number": ui_step, "path": path,
                    "provider": step.get("provider"), "action": step.get("name"),
                    "mask_data": bool(step.get("mask_data")), "hardcoded_fields": fields,
                    "message": ("Step {} has a hardcoded secret value in field(s) [{}]. The credential is baked into "
                                "the recipe (and its history/job data) -- move it to a connection or project property "
                                "and rotate the exposed secret.").format(ui_step, ", ".join(fields)),
                })
        for index, child in enumerate(step.get("block", []) or [], start=1):
            walk(child, "{}.{}".format(path, index))

    walk(code, "0")
    return {"check_id": "SEC-CR-01", "check_title": "Hardcoded secret value in an action (credential baked into the "
                                                    "recipe)",
            "severity": "Critical", "status": "Fail" if findings else "Pass", "findings": findings,
            "findings_count": len(findings)}


def ignore_set(text):
    names = [n.strip() for n in list(DEFAULT_IGNORE_FIELDS) + text_of(text).split(",") if n.strip()]
    return {_normalize_field(n) for n in names if _normalize_field(n)}


def parse_code(rec):
    code = rec.get("code")
    if isinstance(code, str):
        code = json.loads(code) if code.strip() else None
    return code if isinstance(code, dict) else None


def check_recipe(rec, ignore_norm):
    """The flagged steps of one recipe: [{step, ui_step, path, provider, action, masked, hardcoded, unmasked, checks,
    severity, message}], one per step. None when the recipe has no readable code."""
    code = parse_code(rec)
    if code is None:
        return None
    code = _clean(code)
    cr01 = check_hardcoded_secrets(code, ignore=ignore_norm)
    pairs = {(f["path"], field) for f in cr01["findings"] for field in f["hardcoded_fields"]}
    cr02 = check_unmasked_sensitive_data(code, exclude=pairs, ignore=ignore_norm)
    steps = {}
    for check in (cr01, cr02):
        for f in check["findings"]:
            key = text_of(f["step_number"])
            s = steps.setdefault(key, {"step": key, "ui_step": f["actual_step_number"], "path": f["path"],
                                       "provider": text_of(f["provider"]), "action": text_of(f["action"]),
                                       "masked": bool(f.get("mask_data")), "hardcoded": [], "unmasked": [],
                                       "checks": [], "messages": []})
            s["checks"].append(check["check_id"])
            s["messages"].append(f["message"])
            if check["check_id"] == "SEC-CR-01":
                s["hardcoded"] = f["hardcoded_fields"]
            else:
                s["unmasked"] = f["sensitive_fields"]
    out = []
    for s in sorted(steps.values(), key=lambda x: to_int(x["step"], 0)):
        s["severity"] = "Critical" if s["hardcoded"] else "High"
        s["message"] = " ".join(s.pop("messages"))
        out.append(s)
    return out


def mask_steps(code, targets):
    """Sets mask_data = true on the steps whose `number` is in targets. -> (masked, already_masked, found)."""
    targets = {text_of(t) for t in targets}
    masked, already, found = [], [], set()

    def walk(step):
        if not isinstance(step, dict):
            return
        number = step.get("number")
        if number is not None and text_of(number) in targets:
            found.add(text_of(number))
            if step.get("mask_data") is True:
                already.append(text_of(number))
            else:
                step["mask_data"] = True
                masked.append(text_of(number))
        for child in step.get("block", []) or []:
            walk(child)

    walk(code)
    return masked, already, found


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
        missing = sorted({"record_type", "snapshot_date", "env", "kind", "part", "parts", "payload", "taken_at"}
                         - self.columns)
        if missing:
            self.ctx.warn("records table has no column {}".format(", ".join(missing)))
            return False
        self.key_col = next((c for c in RECORD_ID_COLUMNS if c in self.columns), "")
        if not self.key_col:
            self.ctx.warn("records table has no record_id column")
            return False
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

    def document(self, kind, record_id, payload_text, part=1, parts=1):
        return {"record_type": RECORD_TYPES.get(kind, kind), "kind": kind, self.key_col: record_id,
                "snapshot_date": iso_day(self.ctx.today), "env": ENV, "part": part, "parts": parts,
                "payload": payload_text, "taken_at": self.ctx.iso_now()}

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
        return self.query({"$and": [{self.key_col: {"$eq": record_id}}, {"kind": {"$eq": kind}}]}, cap=20)

    def write(self, kind, record_id, payload, row_id=""):
        """Updates the row when its id is known, else upserts by record_id (extra copies removed)."""
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=True, default=str)
        if len(text) > CELL:
            raise FetchError("a {} record is too long for one cell ({} characters)".format(kind, len(text)))
        doc = self.document(kind, record_id, text)
        if row_id:
            self.update(row_id, doc)
            return
        found = self.by_key(record_id, kind)
        if found:
            self.update(row_id_of(found[0]), doc)
            for extra in found[1:]:
                self.delete(row_id_of(extra))
        else:
            self.insert(doc)

    def findings(self):
        """{record_id: {"row": row id, "p": payload}} of every security_finding row (the newest per record_id)."""
        out = {}
        for row in self.query({"$and": [{"kind": {"$eq": FINDING}}, {"env": {"$eq": ENV}}]}, cap=20000):
            key = text_of(row.get(self.key_col))
            if key and (key not in out or text_of(row.get("taken_at")) > out[key]["t"]):
                out[key] = {"row": row_id_of(row), "p": loads(row.get("payload")), "t": text_of(row.get("taken_at"))}
        return out

    def state(self):
        """(payload, row id) of the scan state row."""
        rows = self.by_key(scan_key(), SCAN)
        if not rows:
            return {}, ""
        return loads(rows[0].get("payload")), row_id_of(rows[0])

    def owners(self):
        rows = self.query({"$and": [{"kind": {"$eq": OWNERS}}, {"env": {"$eq": ENV}}]}, cap=400)
        groups = {}
        for row in rows:
            groups.setdefault((text_of(row.get("snapshot_date")), text_of(row.get("taken_at"))), []).append(row)
        for key in sorted(groups, reverse=True):
            parts = sorted(groups[key], key=lambda r: to_int(r.get("part"), 1))
            if len(parts) < (to_int(parts[0].get("parts"), 1) or 1):
                continue
            data = loads("".join(text_of(r.get("payload")) for r in parts))
            if data:
                return data
        return {}

    def save_owners(self, data):
        """Writes the owner cache in parts, then removes every older copy (one copy is kept)."""
        old = self.query({"$and": [{"kind": {"$eq": OWNERS}}, {"env": {"$eq": ENV}}]}, cap=400)
        text = json.dumps(data, separators=(",", ":"), ensure_ascii=True, default=str)
        chunks = [text[i:i + CELL] for i in range(0, len(text), CELL)] or [""]
        for n, chunk in enumerate(chunks, 1):
            key = "{}:{}:{}:{}".format(RECORD_TYPES[OWNERS], ENV, iso_day(self.ctx.today), n)
            self.insert(self.document(OWNERS, key, chunk, n, len(chunks)))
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


def finding_key(rid, step):
    return "{}:{}:{}:{}".format(RECORD_TYPES[FINDING], ENV, rid, step)


def scan_key():
    return "{}:{}".format(RECORD_TYPES[SCAN], ENV)


# ------------------------------------------------------------------------------------------------ owners


def owner_domain(ctx):
    domain = text_of(ctx.cfg["owner_email_domain"]).strip().lower().lstrip("@")
    return "" if domain in ("none", "any", "anyone", "*", "-") else domain


def find_owner(ctx, rec, budget, start=1):
    """(owner {name, email} or None, checked): the author of the recipe's FIRST version written by an
    owner_email_domain address (recipe_stopper.py / health_check.py's rule and cache format)."""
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
    domain = owner_domain(ctx)
    if not rec.get("version_no"):
        body, err, _ = workato(ctx, "GET", "/recipes/{}".format(rec.get("id")), {"exclude_code": "yes"})
        if err or not isinstance(body, dict):
            return ""
        rec = dict(body, id=rec.get("id"))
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
    """{recipe id: {name, email}} for the given recipes, from the shared cache, looking up only what it lacks."""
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


def slack_map_of(value):
    """email (lower) -> Slack id, from a dict, its JSON, or a list of {email, slack_id}."""
    data = value
    if isinstance(value, str):
        try:
            data = json.loads(value) if value.strip() else {}
        except ValueError:
            return {}
    pairs = data.items() if isinstance(data, dict) else [
        (e.get("email"), e.get("slack_id") or e.get("slackId") or e.get("id")) for e in data
        if isinstance(e, dict)] if isinstance(data, list) else []
    return {text_of(e).strip().lower(): text_of(s).strip() for e, s in pairs if text_of(e).strip() and text_of(s).strip()}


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
    return text_of(user.get("id")) or None


def reply_privately(ctx, response_url, text):
    if not response_url:
        return
    _body, err, _ = ctx.call("POST", response_url, {"Content-Type": "application/json"},
                             {"response_type": "ephemeral", "replace_original": False, "text": text})
    if err:
        ctx.warn("private reply not sent: " + clip(err, 160))


def button(text, action, value, style=None, confirm=None):
    b = {"type": "button", "action_id": action, "text": {"type": "plain_text", "text": text, "emoji": True},
         "value": value}
    if style:
        b["style"] = style
    if confirm:
        b["confirm"] = confirm
    return b


def confirm(title, text, yes):
    return {"title": {"type": "plain_text", "text": title}, "text": {"type": "mrkdwn", "text": text},
            "confirm": {"type": "plain_text", "text": yes}, "deny": {"type": "plain_text", "text": "Cancel"}}


E_TITLE = ":shield:"


def title_of(critical, reminder):
    """What is wrong, said plainly (not "breach": nothing says anyone got in)."""
    what = "hardcoded secret in recipe" if critical else "secrets exposed in job data"
    return "Reminder: " + what if reminder else what[0].upper() + what[1:]


COLOR_CRITICAL, COLOR_HIGH, COLOR_DONE, COLOR_MINE, COLOR_FP = "#DC2626", "#F59E0B", "#16A34A", "#2563EB", "#94A3B8"


def short_day(ctx, d):
    text = "{} {} {}".format(d.strftime("%a"), d.day, d.strftime("%b"))
    return text if d.year == ctx.today.year else text + " " + str(d.year)


def short_time(ctx):
    t = ctx.now.astimezone(ctx.tz)
    return "{} {}, {}:{:02d} {}".format(t.day, t.strftime("%b"), (t.hour % 12) or 12, t.minute,
                                        "AM" if t.hour < 12 else "PM")


def steps_text(steps):
    nums = [text_of(s) for s in steps]
    return nums[0] if len(nums) == 1 else ", ".join(nums[:-1]) + " and " + nums[-1]


def finding_line(f):
    where = "*Step {}* · {} · {}".format(f.get("ui_step"), mrkdwn(f.get("provider")), mrkdwn(f.get("action")))
    parts = []
    if f.get("hardcoded"):
        parts.append("hardcoded secret in " + ", ".join("`{}`".format(mrkdwn(x)) for x in f["hardcoded"][:6]))
    if f.get("unmasked"):
        parts.append("not masked: " + ", ".join("`{}`".format(mrkdwn(x)) for x in f["unmasked"][:6]))
    return "• {} — {}".format(where, "; ".join(parts) or "sensitive data")


def card(ctx, item, mention, to_owner, reason="", test=False):
    """One recipe's card: header, facts, greeting, the flagged steps, a tip, one row of buttons.
    item = {recipe_id, name, owner, owner_email, findings: [payloads], reminder, first_seen}. -> (blocks, text, color)"""
    rid, name = item["recipe_id"], item["name"]
    url = ctx.recipe_url(rid)
    link = "<{}|{}>".format(url, mrkdwn(clip(name, 70)))
    findings = item["findings"]
    critical = any(f.get("hardcoded") for f in findings)
    steps = [f.get("ui_step") for f in findings]
    facts = ["*Critical*" if critical else "*High*",
             "{} step{}".format(len(findings), "" if len(findings) == 1 else "s")]
    if item.get("owner") or item.get("owner_email"):
        facts.append(":bust_in_silhouette: " + mrkdwn(item.get("owner") or item.get("owner_email")))
    if item.get("updater"):
        facts.append(":pencil2: Last updated by " + mrkdwn(item["updater"]))
    if item.get("reminder"):
        first = parse_day(item.get("first_seen"))
        facts.append("Reminder · found {}".format(short_day(ctx, first) if first else "earlier"))
    facts.append(mrkdwn(ctx.cfg["env_label"]).upper())
    if test:
        facts.insert(0, ":test_tube: *Test*")
    what = "secrets that show up in the job data" if not critical else "a hardcoded secret"
    if item.get("reminder"):
        found = "{} still has the {} below.".format(link, "problem" if len(findings) == 1 else "problems")
    else:
        found = "the weekly security review found {} in {}.".format(what, link)
    if to_owner:
        lead = "{}{}".format("Hi {}, ".format(mention) if mention else "", found)
    else:
        lead = "Hi team, {}, so I'm posting here.\n{}".format(reason or "I couldn't find the owner", found[0].upper()
                                                               + found[1:])
    lines = [finding_line(f) for f in findings[:8]]
    if len(findings) > 8:
        lines.append("…and {} more steps".format(len(findings) - 8))
    tip = ("*Mask* hides these values in the job data. " if any(not f.get("masked") for f in findings) else "") + (
        "A hardcoded secret must also move to a connection or project property, and be rotated."
        if critical else "Nothing else in the recipe changes.")
    value = json.dumps({"v": 1, "r": rid, "n": clip(name, 80), "s": [text_of(f.get("step")) for f in findings][:30]},
                       separators=(",", ":"))
    row = []
    to_mask = [f.get("ui_step") for f in findings if not f.get("masked")]
    if to_mask:
        row.append(button(":lock: Mask step{} {}".format("" if len(to_mask) == 1 else "s", steps_text(to_mask)),
                          A_MASK, value, "primary",
                          confirm("Mask these steps?", "I'll turn on *Mask data* for step{} {} of *{}* in {}. If it "
                                  "runs, it is stopped and started again.".format(
                                      "" if len(to_mask) == 1 else "s", steps_text(to_mask), mrkdwn(clip(name, 60)),
                                      mrkdwn(ctx.cfg["env_label"])), "Mask")))
    row.append(button(":hammer_and_wrench: I'll fix it", A_MINE, value))
    row.append(button("False positive", A_FP, value, None,
                      confirm("Not a real secret?", "I won't flag step{} {} of this recipe again.".format(
                          "" if len(steps) == 1 else "s", steps_text(steps)), "Yes, false positive")))
    row.append({"type": "button", "action_id": "ss_link_open", "url": url,
                "text": {"type": "plain_text", "text": "Open", "emoji": True}})
    blocks = [
        {"type": "header", "block_id": HEADER, "text": {"type": "plain_text", "emoji": True, "text": clip(
            "{} {} · {}".format(E_TITLE, title_of(critical, item.get("reminder")), name), 150)}},
        {"type": "context", "block_id": "ss_meta", "elements": [{"type": "mrkdwn", "text": "  ·  ".join(facts)}]},
        {"type": "section", "block_id": LEAD, "text": {"type": "mrkdwn", "text": lead}},
        {"type": "section", "block_id": "ss_steps", "text": {"type": "mrkdwn", "text": "\n".join(lines)[:2900]}},
        {"type": "context", "block_id": ASK + "_tip", "elements": [{"type": "mrkdwn", "text": tip}]},
        {"type": "actions", "block_id": ASK + "_main", "elements": row},
    ]
    text = "{}: {} ({} step{})".format(title_of(critical, item.get("reminder")), name, len(findings),
                                      "" if len(findings) == 1 else "s")
    return blocks, text, COLOR_CRITICAL if critical else COLOR_HIGH


def outcome(ctx, sentence, fields=(), by=""):
    blocks = [{"type": "section", "block_id": OUTCOME, "text": {"type": "mrkdwn", "text": sentence}}]
    if fields:
        blocks.append({"type": "section", "block_id": OUTCOME + "_facts",
                       "fields": [{"type": "mrkdwn", "text": "*{}*\n{}".format(k, v)} for k, v in fields]})
    if by:
        blocks.append({"type": "context", "block_id": OUTCOME + "_by",
                       "elements": [{"type": "mrkdwn", "text": "{} · {}".format(by, short_time(ctx))}]})
    return blocks


def swap_ask(message_blocks, new_blocks, header_text=None):
    """The message with its button blocks (ss_ask*, ss_outcome*) replaced by new_blocks; header renamed if given."""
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
        if bid == LEAD and header_text:          # decided: the greeting no longer applies
            continue
        out.append(b)
    if not placed:
        out.extend(new_blocks)
    return out


def message_parts(message):
    for att in message.get("attachments") or []:
        if isinstance(att, dict) and isinstance(att.get("blocks"), list) and att["blocks"]:
            return att["blocks"], text_of(att.get("color")) or COLOR_HIGH, True
    return (message.get("blocks") or []), COLOR_HIGH, False


def send_card(ctx, method, base, blocks, text, color, in_attachment=True):
    """chat.postMessage / chat.update with the blocks in one coloured attachment; plain blocks if Slack refuses."""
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


# ------------------------------------------------------------------------------------------------ the run


def fetch_page(ctx, page, since, ignore, ignore_norm):
    """(results, count, error): results = {rid: {"rec": slim recipe, "findings": [...]}} for every recipe on the page
    that was checked (empty findings = clean)."""
    params = {"page": page, "per_page": ctx.cfg["page_size"]}
    if since:
        params["updated_after"] = since
    body, err, _ = workato(ctx, "GET", "/recipes", params)
    if err:
        return {}, 0, err
    items = [r for r in items_of(body) if isinstance(r, dict)]
    return check_items(ctx, items, ignore, ignore_norm), len(items), None


def slim(rec):
    return {k: rec.get(k) for k in ("id", "name", "version_no", "version_author_name", "version_author_email",
                                    "running", "folder_id", "updated_at")}


def check_items(ctx, items, ignore, ignore_norm):
    out = {}
    for rec in items:
        rid = text_of(rec.get("id"))
        if not rid or rid in ignore:
            continue
        try:
            found = check_recipe(rec, ignore_norm)
        except Exception as exc:  # noqa: BLE001 - one odd recipe must not stop the scan
            ctx.warn("recipe {} not checked: {}".format(rid, clip(str(exc), 120)))
            continue
        if found is None:
            continue
        out[rid] = {"rec": slim(rec), "findings": found}
    return out


def scan(ctx, plan, ignore, ignore_norm):
    """Reads and checks the recipes. -> (results, complete, next_page)."""
    cfg = ctx.cfg
    results = {}
    if plan["type"] == "ids":
        def one(rid):
            body, err, _ = workato(ctx, "GET", "/recipes/{}".format(rid))
            if err:
                ctx.warn("recipe {} not read: {}".format(rid, clip(err, 160)))
                return {}
            return check_items(ctx, [body] if isinstance(body, dict) else [], ignore, ignore_norm)
        with concurrent.futures.ThreadPoolExecutor(max_workers=cfg["parallel"]) as pool:
            for part in pool.map(one, plan["ids"]):
                results.update(part)
        return results, True, 0
    page = plan["page"]
    reserve = max(20.0, cfg["time_budget"] * 0.3)       # time kept for the table, owners and Slack
    while True:
        if ctx.left() < reserve:
            return results, False, page
        wave = list(range(page, page + cfg["parallel"]))
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(wave)) as pool:
            got = list(pool.map(lambda p: fetch_page(ctx, p, plan["since"], ignore, ignore_norm), wave))
        for n, (part, count, err) in zip(wave, got):
            if err:
                if n == 1 and not results:
                    raise FetchError("recipe list: " + err)
                ctx.warn("recipe list page {} failed, the scan carries on from there next run: {}".format(
                    n, clip(err, 160)))
                return results, False, n
            results.update(part)
            if count < cfg["page_size"]:
                return results, True, 0
        page += len(wave)
        if page > 2000:
            return results, True, 0


def active_of(stored_p):
    return text_of(stored_p.get("status")) in ACTIVE


def reconcile(ctx, results, stored):
    """Compares the scan with the stored findings. -> (changes {key: payload}, new keys, fixed keys)."""
    today = iso_day(ctx.today)
    by_recipe = {}
    for key, s in stored.items():
        by_recipe.setdefault(text_of(s["p"].get("recipe_id")), []).append(key)
    changes, new, fixed = {}, [], []
    for rid, res in results.items():
        rec = res["rec"]
        current = {}
        for f in res["findings"]:
            key = finding_key(rid, f["step"])
            current[key] = f
            old = stored.get(key)
            p = dict(old["p"]) if old else {"v": 1, "recipe_id": rid, "step": f["step"], "first_seen": today,
                                            "status": "open", "sent": []}
            status = text_of(p.get("status"))
            p.update({k: f[k] for k in ("ui_step", "path", "provider", "action", "masked", "hardcoded", "unmasked",
                                        "checks", "severity", "message")})
            p.update(name=text_of(rec.get("name")), last_seen=today)
            if status == "false_positive":
                changes[key] = p
                continue
            if old is None or status in ("fixed", "masked"):
                if old is not None:
                    p["reopened"] = today
                p["status"] = "open"
                p.pop("fixed_on", None)
                new.append(key)
            changes[key] = p
        for key in by_recipe.get(rid, []):
            if key in current:
                continue
            p = dict(stored[key]["p"])
            if active_of(p):
                p.update(status="fixed", fixed_on=today)
                changes[key] = p
                fixed.append(key)
    return changes, new, fixed


def route(ctx, owner_email, members, smap):
    """(channel or user id, to_owner, mention, reason)."""
    cfg = ctx.cfg
    test_to = cfg["test_send_to"]
    if test_to:
        if "@" in test_to:
            uid = slack_user_by_email(ctx, test_to)
            if uid:
                return uid, True, "<@{}>".format(uid), ""
            ctx.warn("test_send_to {} is not in Slack, so the fallback channel was used".format(test_to))
            return cfg["fallback_channel"], False, "", "this is a test"
        return test_to, test_to.startswith(("U", "W", "D")), "<@{}>".format(test_to) if test_to.startswith(
            ("U", "W")) else "", "this is a test"
    email = text_of(owner_email).strip().lower()
    if not email:
        return cfg["fallback_channel"], False, "", "I couldn't find the owner"
    if members is not None:
        member = members.get(email)
        if not member:
            return cfg["fallback_channel"], False, "", "the owner ({}) is no longer a Workato member".format(
                mrkdwn(email))
        last = parse_day(((member.get("last_activity_log") or {}).get("created_at")))
        if last is None or (ctx.today - last).days > cfg["stale_days"]:
            return cfg["fallback_channel"], False, "", "the owner ({}) has not used Workato for {}+ days".format(
                mrkdwn(email), cfg["stale_days"])
    uid = smap.get(email) or slack_user_by_email(ctx, email)
    if not uid:
        return cfg["fallback_channel"], False, "", "the owner ({}) is not in Slack".format(mrkdwn(email))
    return uid, True, "<@{}>".format(uid), ""


def run(ctx, result):
    cfg = ctx.cfg
    dry = cfg["dry_run"]
    result["dry_run"] = dry
    records = Records(ctx)
    if not records.open():
        if not dry:
            raise FetchError("the records table could not be opened, so nothing was scanned (see warnings)")
        records = None
    stored, (state, state_row) = ({}, ({}, "")) if records is None else (records.findings(), records.state())
    ignore = set(ids_of(cfg["recipe_ignore_list"]))
    ignore_norm = ignore_set(cfg["ignore_fields"])
    pending = state.get("pending") if isinstance(state.get("pending"), dict) else None
    tests = ids_of(cfg["test_recipe_ids"])
    only = ids_of(cfg["recipe_ids"])
    result["test_run"] = bool(tests)
    if tests:
        plan = {"type": "ids", "ids": tests}
        ignore -= set(tests)                                # a test checks the recipe even when it is skipped
    elif only:
        plan = {"type": "ids", "ids": only}
    elif cfg["full_scan"] or not (state.get("last_scan_at") or pending):
        plan = {"type": "full", "since": "", "page": 1, "started": ctx.iso_now()}
    elif pending:
        plan = {"type": "continued", "since": text_of(pending.get("since")), "page": to_int(pending.get("page"), 1),
                "started": text_of(pending.get("started")) or ctx.iso_now()}
    else:
        plan = {"type": "changed", "since": text_of(state.get("last_scan_at")), "page": 1, "started": ctx.iso_now()}
    result["scan_type"] = plan["type"]
    results, complete, next_page = scan(ctx, plan, ignore, ignore_norm)
    result.update(scanned_count=len(results), scan_complete=complete, next_page=next_page)

    changes, new, fixed = reconcile(ctx, results, stored)
    result.update(new_count=len(new), fixed_count=len(fixed))
    current = {k: v["p"] for k, v in stored.items()}
    current.update(changes)
    active = {k: p for k, p in current.items() if active_of(p)}
    result["active_findings"] = len(active)
    result["recipes_flagged"] = len({p.get("recipe_id") for p in active.values()})

    # the cards: new findings first, then reminders
    by_recipe = {}
    for key, p in active.items():
        by_recipe.setdefault(text_of(p.get("recipe_id")), []).append((key, p))
    new_rids = {text_of(current[k].get("recipe_id")) for k in new}
    due = []
    for rid, pairs in by_recipe.items():
        pairs.sort(key=lambda kp: to_int(kp[1].get("step"), 0))
        last = max((parse_dt(p.get("last_sent")) for _k, p in pairs if p.get("last_sent")), default=None)
        is_new = rid in new_rids or last is None            # never sent (yet): the first card, not a reminder
        if tests:
            if rid not in tests:
                continue
        elif not is_new:
            if not cfg["remind"]:
                continue
            if last and (ctx.now - last).total_seconds() < cfg["remind_days"] * 86400 - 3600:
                continue
        critical = any(p.get("hardcoded") for _k, p in pairs)
        first = min((text_of(p.get("first_seen")) for _k, p in pairs), default="")
        due.append((0 if is_new else 1, 0 if critical else 1, first, rid, pairs, is_new))
    due.sort()
    for rid in tests:
        if rid not in by_recipe:
            ctx.warn("test recipe {}: nothing to report (no finding, or fixed / masked / false positive)".format(rid))
    send, waiting = due[:cfg["max_messages"]], due[cfg["max_messages"]:]
    result["messages_waiting"] = len(waiting)

    owners = {}
    if send:
        known = {rid: results[rid]["rec"] for _a, _b, _c, rid, _p, _n in send if rid in results}
        stored_owner = {rid: pairs[0][1].get("owner") for _a, _b, _c, rid, pairs, _n in send
                        if isinstance(pairs[0][1].get("owner"), dict) and pairs[0][1]["owner"].get("email")}
        need = [rec for rid, rec in known.items() if rid not in stored_owner]
        if need:
            try:
                owners.update(resolve_owners(ctx, records, need))
            except FetchError as exc:
                ctx.warn("owners not read: " + clip(str(exc), 160))
        for rid, owner in stored_owner.items():
            owners.setdefault(rid, owner)
    can_send = not dry and bool(cfg["slack_bot_token"])
    if send and not dry and not cfg["slack_bot_token"]:
        ctx.warn("no slack_bot_token, so no message was sent")
    members = members_lookup(ctx) if send and can_send and not cfg["test_send_to"] else None
    smap = slack_map_of(cfg["owner_slack_map"])
    flagged = []
    for _a, _b, first, rid, pairs, is_new in send:
        findings = [p for _k, p in pairs]
        owner = owners.get(rid) or {"name": "", "email": ""}
        name = text_of(findings[0].get("name")) or rid
        item = {"recipe_id": rid, "name": name, "owner": owner.get("name"), "owner_email": owner.get("email"),
                "findings": findings, "reminder": not is_new, "first_seen": first}
        entry = {"recipe_id": rid, "name": name, "url": ctx.recipe_url(rid), "owner_email": owner.get("email") or "",
                 "severity": "Critical" if any(f.get("hardcoded") for f in findings) else "High",
                 "steps": ", ".join(text_of(f.get("ui_step")) for f in findings),
                 "fields": ", ".join(sorted({x for f in findings for x in (f.get("hardcoded") or []) +
                                             (f.get("unmasked") or [])}))[:500],
                 "new": is_new, "sent_to": "", "message_ts": "", "note": ""}
        if can_send:
            item["updater"] = other_updater(ctx, results[rid]["rec"] if rid in results else {"id": rid}, owner.get("email"))
            target, to_owner, mention, reason = route(ctx, owner.get("email"), members, smap)
            blocks, text, color = card(ctx, item, mention, to_owner, reason,
                                       test=bool(tests or cfg["test_send_to"]))
            body, err = send_card(ctx, "chat.postMessage", {"channel": target, "unfurl_links": False}, blocks, text,
                                  color)
            if err:
                ctx.warn("card for {} not sent: {}".format(rid, clip(err, 160)))
                entry["note"] = clip(err, 160)
            else:
                entry.update(sent_to=text_of(body.get("channel") or target), message_ts=text_of(body.get("ts")))
                result["messages_sent" if is_new else "reminders_sent"] += 1
                for key, p in pairs:
                    p = changes.get(key) or dict(p)
                    p["owner"] = owner
                    if tests:                               # a test is not the owner being told
                        p["test_sent"] = {"c": entry["sent_to"], "ts": entry["message_ts"], "at": ctx.iso_now()}
                        changes[key] = p
                        continue
                    p["last_sent"] = ctx.iso_now()
                    p["sent"] = (list(p.get("sent") or []) + [{"c": entry["sent_to"], "ts": entry["message_ts"],
                                                               "at": ctx.iso_now()}])[-6:]
                    changes[key] = p
        else:
            entry["note"] = "dry run" if dry else "not sent"
        flagged.append(entry)
    result["flagged"] = flagged

    if records is not None and not dry:
        def save(kp):
            key, p = kp
            try:
                records.write(FINDING, key, p, (stored.get(key) or {}).get("row", ""))
                return None
            except FetchError as exc:
                return "{}: {}".format(key, clip(str(exc), 120))
        with concurrent.futures.ThreadPoolExecutor(max_workers=cfg["parallel"]) as pool:
            errors = [e for e in pool.map(save, list(changes.items())) if e]
        if errors:
            ctx.warn("{} finding(s) not saved, e.g. {}".format(len(errors), errors[0]))
        if plan["type"] != "ids":
            new_state = dict(state, v=1)
            if complete and not errors:
                new_state.update(last_scan_at=plan["started"], last_complete=ctx.iso_now(), pending=None,
                                 last_scanned=len(results))
            elif complete:
                ctx.warn("some findings were not saved, so the next run scans the same recipes again")
            else:
                new_state["pending"] = {"since": plan["since"], "started": plan["started"], "page": next_page}
            try:
                records.write(SCAN, scan_key(), new_state, state_row)
            except FetchError as exc:
                ctx.warn("scan state not saved: " + clip(str(exc), 160))
    summarize(ctx, result, waiting, dry)
    result["ok"] = True


def summarize(ctx, result, waiting, dry):
    r = result
    text = ("{}Security scan ({}): {} recipes checked{}. {} new, {} fixed, {} still open in {} recipes. {} cards, {} "
            "reminders sent{}.").format(
        "[dry run] " if dry else "", r["scan_type"], r["scanned_count"],
        "" if r["scan_complete"] else ", not finished (carries on from page {} next run)".format(r["next_page"]),
        r["new_count"], r["fixed_count"], r["active_findings"], r["recipes_flagged"], r["messages_sent"],
        r["reminders_sent"], ", {} waiting".format(len(waiting)) if waiting else "")
    result["summary_text"] = text
    ch = ctx.cfg["summary_channel"]
    if not ch or dry or not ctx.cfg["slack_bot_token"]:
        return
    lines = []
    for e in r["flagged"][:30]:
        lines.append("• <{}|{}> · {} · step {}{}".format(e["url"], mrkdwn(clip(e["name"], 70)), e["severity"],
                                                        e["steps"], "" if e["new"] else " · reminder"))
    blocks = [{"type": "header", "text": {"type": "plain_text", "emoji": True, "text": ":shield: Weekly security review"}},
              {"type": "section", "text": {"type": "mrkdwn", "text": mrkdwn(text)}}]
    if lines:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)[:2900]}})
    _body, err = slack(ctx, "chat.postMessage", {"channel": ch, "text": text, "blocks": blocks})
    if err:
        ctx.warn("summary not sent: " + clip(err, 160))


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


def update_card(ctx, channel, ts, response_url, message, new_blocks, header=None, color=None, text=""):
    blocks, old_color, in_attachment = message_parts(message)
    blocks = swap_ask(blocks, new_blocks, header)
    color = color or old_color
    text = text or header or "Security review"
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


def mask_in_workato(ctx, rid, steps):
    """(masked, already, not_found, error). Stops a running recipe for the update and always starts it again."""
    body, err, _ = workato(ctx, "GET", "/recipes/{}".format(rid))
    if err:
        return [], [], [], err
    try:
        code = parse_code(body if isinstance(body, dict) else {})
    except ValueError:
        code = None
    if code is None:
        return [], [], [], "the recipe's code could not be read"
    masked, already, found = mask_steps(code, steps)
    not_found = [s for s in steps if text_of(s) not in found]
    if not masked:
        return masked, already, not_found, None
    running = bool(body.get("running"))
    if running:
        err = stop_recipe(ctx, rid)
        if err:
            return [], already, not_found, "could not stop it for the update: " + err
    _b, err, _s = workato(ctx, "PUT", "/recipes/{}".format(rid), payload={"recipe": {"code": json.dumps(code)}})
    start_err = start_recipe(ctx, rid) if running else None
    if err:
        return [], already, not_found, "update refused: " + err + (" (and it did not start again: {})".format(
            start_err) if start_err else "")
    if start_err:
        ctx.warn("recipe {} was masked but did not start again: {}".format(rid, clip(start_err, 200)))
    return masked, already, not_found, None


def click(ctx, result):
    cfg = ctx.cfg
    payload = read_payload(cfg["payload"])
    actions = payload.get("actions") if isinstance(payload.get("actions"), list) else []
    action = actions[0] if actions and isinstance(actions[0], dict) else {}
    action_id = text_of(action.get("action_id"))
    result["action"] = action_id
    value = loads(text_of(action.get("value")))
    rid = text_of(value.get("r"))
    name = text_of(value.get("n")) or rid
    steps = [text_of(s) for s in value.get("s") or [] if text_of(s).strip()]
    result.update(recipe_id=rid, recipe_name=name)
    user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
    uid, uname = text_of(user.get("id")), text_of(user.get("name") or user.get("username"))
    result["clicked_by"] = uid
    channel = text_of((payload.get("channel") or {}).get("id") or (payload.get("container") or {}).get("channel_id"))
    message = payload.get("message") if isinstance(payload.get("message"), dict) else {}
    ts = text_of(message.get("ts") or (payload.get("container") or {}).get("message_ts"))
    response_url = text_of(payload.get("response_url"))
    if action_id not in (A_MASK, A_MINE, A_FP):
        result.update(ok=True, result="ignored")
        return
    if not rid.isdigit() or not steps:
        result.update(ok=True, result="no recipe in the button")
        return
    records = Records(ctx)
    found = {}
    if records.open():
        for s in steps:
            try:
                rows = records.by_key(finding_key(rid, s), FINDING)
            except FetchError as exc:
                ctx.warn(clip(str(exc), 160))
                rows = []
            if rows:
                found[s] = {"row": row_id_of(rows[0]), "p": loads(rows[0].get("payload"))}
    else:
        records = None
    ui = {s: text_of(found[s]["p"].get("ui_step")) if s in found else text_of(to_int(s, 0) + 1) for s in steps}
    who = "<@{}>".format(uid) if uid else (uname or "someone")
    answer = {"by": {"id": uid, "name": uname}, "at": ctx.iso_now(), "action": action_id}
    status_of = {}
    if action_id == A_MASK:
        targets = [s for s in steps if not (found.get(s, {}).get("p") or {}).get("masked")] or steps
        masked, already, not_found, err = mask_in_workato(ctx, rid, targets)
        if err:
            reply_privately(ctx, response_url, "I couldn't mask *{}*, Workato said:\n>{}\nPlease <{}|open it> and "
                            "turn on *Mask data* on step {} yourself.".format(
                                mrkdwn(name), mrkdwn(clip(err, 300)), ctx.recipe_url(rid),
                                steps_text([ui[s] for s in targets])))
            result.update(ok=True, result="mask failed", error=clip(err, 300))
            return
        hard = [s for s in steps if (found.get(s, {}).get("p") or {}).get("hardcoded")]
        for s in steps:
            status_of[s] = "open" if s in hard else "masked"
        done_steps = [ui[s] for s in masked + already]
        sentence = ("Done, step{} {} {} masked in {}.".format("" if len(done_steps) == 1 else "s",
                                                             steps_text(done_steps),
                                                             "is" if len(done_steps) == 1 else "are",
                                                             mrkdwn(cfg["env_label"]))
                    if done_steps else "Those steps are not in the recipe any more, so nothing was masked.")
        fields = [("Production", "If it runs there too, deploy this version")]
        if hard:
            fields.append(("Still to do", "Move the secret in step {} to a connection or project property, and rotate "
                                          "it".format(steps_text([ui[s] for s in hard]))))
        if not_found:
            fields.append(("Not found", "Step {}".format(steps_text([ui[s] for s in not_found]))))
        done = outcome(ctx, sentence, fields, "Masked by " + who)
        header = ":lock: Masked · " + name
        color = COLOR_HIGH if hard else COLOR_DONE
        result["result"] = "masked"
        result["steps"] = ", ".join(done_steps)
    elif action_id == A_MINE:
        for s in steps:
            status_of[s] = "owner_fixing"
        done = outcome(ctx, "Thanks for taking it on. Nothing in the recipe was changed.", [
            ("What to do", "1. Move any hardcoded secret to a connection or project property\n"
                           "2. Turn on *Mask data* on the flagged steps\n3. Rotate any secret that was exposed\n"
                           "4. Deploy the fix to Production if it runs there"),
            ("Next review", "I'll check it again and remind you while it's still there")], "Taken by " + who)
        header = ":hammer_and_wrench: Being fixed · " + name
        color = COLOR_MINE
        result["result"] = "owner_fixing"
    else:
        for s in steps:
            status_of[s] = "false_positive"
        done = outcome(ctx, "Okay, marked as a false positive. I won't flag step{} {} again.".format(
            "" if len(steps) == 1 else "s", steps_text([ui[s] for s in steps])), (), "Marked by " + who)
        header = ":white_check_mark: False positive · " + name
        color = COLOR_FP
        result["result"] = "false_positive"
    saved = records is not None
    if records is not None:
        for s in steps:
            p = dict(found.get(s, {}).get("p") or {"v": 1, "recipe_id": rid, "step": s, "name": name,
                                                   "first_seen": iso_day(ctx.today), "ui_step": ui[s]})
            p["status"] = status_of[s]
            p["answer"] = answer
            if status_of[s] == "masked" or action_id == A_MASK:
                p["masked"] = True
            try:
                records.write(FINDING, finding_key(rid, s), p, found.get(s, {}).get("row", ""))
            except FetchError as exc:
                saved = False
                ctx.warn("the answer was not recorded: " + clip(str(exc), 200))
    if not saved and action_id == A_FP:
        reply_privately(ctx, response_url, "I couldn't save that, so *{}* may be flagged again. Please press the "
                        "button once more.".format(mrkdwn(name)))
    update_card(ctx, channel, ts, response_url, message, done, header=header, color=color, text=header)
    result["ok"] = True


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
        if not cfg["workato_api_token"]:
            raise FetchError("workato_api_token is empty: map it in the function's Python step")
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
        if name == "flagged":
            out.append({"name": name, "label": label, "type": "array", "of": "object", "optional": True,
                        "properties": [{"name": n, "label": n.replace("_", " ").capitalize(), "type": t,
                                        "optional": True} for n, t in FLAGGED_FIELDS]})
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
        for fname, data in (("security_scanner_input_schema.json", input_schema()),
                            ("security_scanner_output_schema.json", output_schema())):
            with open(os.path.join(here, fname), "w") as fh:
                json.dump(data, fh, indent=2)
                fh.write("\n")
            print("wrote " + fname)
