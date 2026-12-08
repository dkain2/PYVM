"""Aegis security checks (Python).

Deterministic, rule-based security checks over Workato recipe metadata. Checks are
added one at a time as they are validated.

Implemented:
  - SEC-CR-02: an action handles sensitive fields (token/secret/password/key/...)
    but mask_data is not enabled -> those values are visible in the job report.

Inputs:
    devToken            (str, required)   Workato API token (dev).
    recipe_id           (str, required)   the recipe to review (one per call).
    recipe_ignore_list  (str, optional)   Comma-separated recipe ids to skip.
    owner_slack_map     (dict|json|list)  email -> Slack id (e.g. a DM channel id like
                                          "D038ZCDCBPV") for the main developers. Accepts
                                          {email: slack_id}, a JSON string of that, or
                                          [{email, slack_id}, ...]. For an active creator NOT
                                          in the map, notify.target is the EMAIL (with
                                          target_is_email = true) so the recipe can resolve the
                                          Slack id via its own Slack connector.
    stale_days          (int, optional)   activity window for "active" (default 90).
    fallback_channel    (str, optional)   Slack channel for inactive/unmapped creators.
    ignore_fields       (str|list)        field names that look sensitive but are not.

Output (flat, one recipe):
    recipe_id, recipe_name, version_author_name, version_author_email, status
    (Pass / Fail / Skipped), total_findings, ignored_fields, checks (only non-empty),
    and notify (type/target/target_is_email/slack_id/email/active/...).
"""

import json
import re
import time
from datetime import datetime

import requests


BASE_URL = "https://www.workato.com/api"
REQUEST_TIMEOUT = 60
MAX_HTTP_RETRIES = 4
MAX_PAGES = 1000
DEFAULT_STALE_DAYS = 90
DEFAULT_FALLBACK_CHANNEL = "C05TZV0TD36"
# Version 1 (and sometimes later versions) is the federated migration author
# (federated-<hash>@workato.localhost), not a real person. Scan versions upward,
# skipping these, until a real author email is found.
FEDERATED_EMAIL_DOMAIN = "@workato.localhost"
MAX_VERSION_LOOKBACK = 10
# Field names that match a sensitive keyword but are not secrets. Matched by
# EXACT name (separator/case-insensitive), never as a substring, so this can
# never blind a real secret like access_token. Extend via the ignore_fields input.
DEFAULT_IGNORE_FIELDS = ("next_page_token", "page_token", "token_type", "signature_algorithm")

# Bulky, non-essential keys removed to shrink the payload before validation.
REMOVE_KEYS = {
    "visible_config_fields",
    "extended_input_schema",
    "extended_output_schema",
    "uuid",
}

# Substrings that mark a name as a secret / credential (matched anywhere in the
# normalized identifier).
SENSITIVE_SUBSTRINGS = (
    # passwords / passphrases
    "password", "passwd", "passwrd", "pwd", "passphrase", "pass_phrase", "passcode",
    # secrets
    "secret", "client_secret", "clientsecret", "app_secret", "shared_secret",
    "secret_key", "secretkey", "secret_id", "signing_secret", "webhook_secret",
    # tokens
    "token", "jwt", "oauth",
    # api / access keys
    "api_key", "apikey", "api-key", "access_key", "accesskey",
    "private_key", "privatekey", "signing_key", "encryption_key",
    "subscription_key", "consumer_key", "license_key", "ssh_key",
    "account_key", "storage_key", "auth_key", "client_key", "app_key",
    "aws_secret", "aws_access_key", "azure_key",
    # auth / credentials
    "authoriz", "authoris", "credential", "bearer", "basic_auth",
    # connection strings / signatures / cert material
    "connection_string", "connectionstring", "conn_str", "connstr", "dsn",
    "signature", "hmac", "certificate", "keystore", "truststore",
)
# Whole-word (token) matches for bare names.
STRONG_TOKENS = {"auth", "otp", "totp", "mfa"}
# "*key" compound names that are NOT secrets (database / lookup keys). A compound
# containing the token "key" is treated as sensitive UNLESS it is one of these.
NON_SENSITIVE_KEY_PHRASES = {
    "primary_key", "foreign_key", "sort_key", "sortkey", "partition_key",
    "partitionkey", "record_key", "row_key", "rowkey", "range_key",
    "idempotency_key", "unique_key", "composite_key", "natural_key",
    "business_key", "surrogate_key", "hash_key", "cache_key", "lookup_key",
    "group_key", "map_key", "join_key", "merge_key", "dedupe_key", "dedup_key",
    "index_key", "object_key", "s3_key", "file_key", "blob_key", "public_key",
}
# Separator-insensitive form of the allowlist, so "primaryKey" == "primary_key".
_NON_SENSITIVE_KEY_NORMALIZED = {re.sub(r"[^a-z0-9]", "", phrase) for phrase in NON_SENSITIVE_KEY_PHRASES}
# Keys whose string VALUES also carry a field / param / header name worth
# scanning (e.g. form_body params live as {"param": "client_secret"}, schema
# fields as {"name": "access_token"}, headers as {"header": "Authorization"}).
NAME_BEARING_KEYS = {"name", "param", "property_name", "field", "header", "column"}

# Subtrees NOT scanned: response/output schema metadata. These describe what the
# step RECEIVES (auto-generated by the connector), not fields the recipe sends or
# secrets it holds -- scanning them yields false positives like an "authtoken"
# response header. Request-side data (request body/headers/form_body) is untouched.
SKIP_SUBTREE_KEYS = {"response_schema", "headers_schema"}

# Datapill references embedded in string values, e.g.
#   
# Sensitive material often flows through these rather than through a field name,
# so their property_name / name / path are scanned too.
DP_PATTERN = re.compile(r"_dp\('((?:\\'|[^'])*)'\)")


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _should_retry(status_code):
    return status_code == 429 or status_code >= 500


def _retry_delay(response, attempt):
    retry_after = response.headers.get("Retry-After")
    if retry_after:
        try:
            return min(max(int(retry_after), 1), 60)
        except (TypeError, ValueError):
            pass
    return min(2 ** attempt, 30)


def get_recipe(recipe_id, token, params=None):
    url = "{}/recipes/{}".format(BASE_URL, recipe_id)
    attempt = 0
    while True:
        response = requests.get(
            url,
            headers={"Authorization": "Bearer {}".format(token), "Accept": "application/json"},
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        if _should_retry(response.status_code) and attempt < MAX_HTTP_RETRIES:
            time.sleep(_retry_delay(response, attempt))
            attempt += 1
            continue
        if response.status_code >= 400:
            raise ConnectionError(
                "Workato API error {} for {}: {}".format(response.status_code, url, response.text)
            )
        return response.json()


def _is_federated_email(email):
    """Federated migration authors look like federated-<hash>@workato.localhost —
    not a real human, so we keep scanning past them."""
    return FEDERATED_EMAIL_DOMAIN in str(email or "").strip().lower()


def get_recipe_creator(recipe_id, token, max_versions=MAX_VERSION_LOOKBACK):
    """Find the original human creator by scanning recipe versions from v1 upward.
    Version 1 (and sometimes later versions) is the federated migration author
    (federated-...@workato.localhost), which isn't a real person. We read each
    version code-free (exclude_code=yes), skip any whose author email is a
    @workato.localhost address, and return the first real email found. Scans up to
    `max_versions` versions and stops early once a version no longer exists. Returns
    empty strings if no real email is found."""
    for version_no in range(1, max_versions + 1):
        try:
            version = get_recipe(recipe_id, token, params={"exclude_code": "yes", "version_no": version_no})
        except Exception:
            # version_no beyond the recipe's history (or unreadable) -> stop scanning
            break
        if not isinstance(version, dict):
            break

        email = str(version.get("version_author_email") or "").strip()
        name = str(version.get("version_author_name") or "").strip()
        if email and not _is_federated_email(email):
            return {"version_author_name": name, "version_author_email": email}

    return {"version_author_name": "", "version_author_email": ""}


def _get_json(url, token, params=None):
    attempt = 0
    while True:
        response = requests.get(
            url,
            headers={"Authorization": "Bearer {}".format(token), "Accept": "application/json"},
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        if _should_retry(response.status_code) and attempt < MAX_HTTP_RETRIES:
            time.sleep(_retry_delay(response, attempt))
            attempt += 1
            continue
        if response.status_code >= 400:
            raise ConnectionError(
                "Workato API error {} for {}: {}".format(response.status_code, url, response.text)
            )
        return response.json() if response.text.strip() else {}


def _date_only(value):
    return value[:10] if isinstance(value, str) and len(value) >= 10 else ""


def _days_since(date_str):
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None
    return (datetime.now().date() - day).days


def _iter_members(token):
    page = 1
    while page <= MAX_PAGES:
        payload = _get_json(
            "{}/members".format(BASE_URL), token,
            {"page[number]": page, "page[size]": 100},
        )
        data = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(data, list) or not data:
            return
        for member in data:
            yield member
        if len(data) < 100:
            return
        page += 1


def build_members_lookup(token):
    """email (lower) -> member. Paginated ONCE and reused across a batch, so notify
    routing doesn't re-scan all members per recipe."""
    lookup = {}
    for member in _iter_members(token):
        if isinstance(member, dict):
            email = str(member.get("email") or "").strip().lower()
            if email and email not in lookup:
                lookup[email] = member
    return lookup


def resolve_notify(email, members_lookup, slack_map, stale_days=DEFAULT_STALE_DAYS,
                   fallback_channel=DEFAULT_FALLBACK_CHANNEL):
    """Decide where a recipe's finding notification should go, using a prebuilt members
    lookup and an email->Slack-id map.

    Active (activity within stale_days) -> DM the creator (type "user"):
      - in owner_slack_map -> target = the mapped Slack id (post the DM directly).
      - not in the map     -> target = the creator's EMAIL, and target_is_email = true.
                              The recipe resolves the Slack id from that email via its own
                              Slack connector (check target_is_email, or that target has "@").
    Inactive / deactivated / not found / no email -> fallback channel (type "channel").
    """
    email_norm = str(email or "").strip().lower()
    result = {
        "type": "channel",
        "target": fallback_channel,
        "slack_id": slack_map.get(email_norm, "") if email_norm else "",
        "target_is_email": False,
        "email": email or "",
        "found": False,
        "active": False,
        "last_activity": "",
        "days_since_activity": None,
        "reason": "",
    }
    if not email_norm:
        result["reason"] = "no creator email; routed to fallback channel"
        return result

    member = members_lookup.get(email_norm)
    if not member:
        result["reason"] = "creator not found in members (likely deactivated); routed to fallback channel"
        return result

    result["found"] = True
    last_activity = _date_only((member.get("last_activity_log") or {}).get("created_at"))
    days = _days_since(last_activity)
    result["last_activity"] = last_activity
    result["days_since_activity"] = days

    if days is None or days > stale_days:
        result["reason"] = "creator inactive (no activity within {} days); routed to fallback channel".format(stale_days)
        return result

    result["active"] = True
    slack_id = slack_map.get(email_norm, "")
    if slack_id:
        result.update({
            "type": "user",
            "target": slack_id,
            "reason": "creator active within {} days; DM via mapped Slack id".format(stale_days),
        })
    else:
        # Not in the map -> hand back the email; the recipe looks up the Slack id.
        result.update({
            "type": "user",
            "target": email,
            "target_is_email": True,
            "reason": "creator active within {} days; not in owner_slack_map -- resolve Slack id from email".format(stale_days),
        })
    return result


# ---------------------------------------------------------------------------
# Cleansing
# ---------------------------------------------------------------------------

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
    """Expand stringified JSON (so nested schemas are walkable) and drop bulky
    noise keys. Field/param/schema names needed by the checks are preserved."""
    if isinstance(obj, dict):
        cleaned = {}
        for key, value in obj.items():
            if key in REMOVE_KEYS:
                continue
            cleaned[key] = _clean(_parse_possible_json(value))
        return cleaned
    if isinstance(obj, list):
        return [_clean(item) for item in obj]
    return obj


def _parse_code(recipe):
    code = recipe.get("code")
    if isinstance(code, str):
        code = json.loads(code)
    if not isinstance(code, dict):
        raise ValueError("Recipe code is missing or has an unsupported shape")
    return code


# ---------------------------------------------------------------------------
# Sensitive-name detection
# ---------------------------------------------------------------------------

def _normalize_field(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _leaf(name):
    """Reduce a datapill reference like 'uuid:hash:access_token' to its trailing
    field name ('access_token'). Plain names are returned unchanged. This keeps
    real leaves (access_token) flagged and makes cursor leaves (next_token,
    nextPageToken) matchable by the ignore list, instead of the unique full ref."""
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
    # Split camelCase ("consumerKey" -> consumer, key) as well as separators.
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identifier)
    tokens = {t for t in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if t}
    if tokens & STRONG_TOKENS:
        return True
    # A compound "*key" name (api_key-style) is sensitive unless it is a
    # well-known non-secret key (primary_key, record_key, sort_key, ...). Bare
    # "key" alone (e.g. a lookup-table key field) is not treated as sensitive.
    if "key" in tokens and norm != "key":
        return re.sub(r"[^a-z0-9]", "", norm) not in _NON_SENSITIVE_KEY_NORMALIZED
    return False


def _extract_dp_identifiers(text):
    """Pull identifier-like fields (property_name / name / path) out of any
    _dp(...) datapill references embedded in a string value."""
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
    """Walk a step's input subtree; collect anything that looks like a secret or
    credential -- a key name, a name/param value, or an identifier referenced by
    a datapill inside a string value."""
    if isinstance(node, dict):
        for key, value in node.items():
            key_leaf = _leaf(key)
            if _is_sensitive_name(key_leaf):
                found.add(key_leaf)
            if key in SKIP_SUBTREE_KEYS:
                continue  # response/output schema metadata -- not scanned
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
    """True when a string is a hardcoded, opaque secret literal -- not a datapill
    reference and not a short enum/keyword (e.g. HMAC-SHA256, Bearer, refresh_token)."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or "_dp(" in text:            # datapill / property reference -> not hardcoded
        return False
    if "://" in text or text.lower().startswith(("http://", "https://")):
        return False
    if len(text) < 16 or " " in text:         # opaque secrets are long and space-free
        return False
    if not re.fullmatch(r"[A-Za-z0-9+/=_\-\.:]+", text):
        return False
    return any(c.isalpha() for c in text) and any(c.isdigit() for c in text)


def _collect_hardcoded_secrets(node, found):
    """Collect sensitive field names whose value is a hardcoded secret literal."""
    if isinstance(node, dict):
        # Direct: {"api_key": "<literal secret>"}
        for key, value in node.items():
            if key in SKIP_SUBTREE_KEYS:
                continue
            key_leaf = _leaf(key)
            if _is_sensitive_name(key_leaf) and _looks_like_secret_value(value):
                found.add(key_leaf)
        # Name/value pair: {"header": "consumerSecret", "value": "<literal secret>"}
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
                continue  # response/output schema metadata -- not scanned
            _collect_hardcoded_secrets(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_hardcoded_secrets(item, found)


# ---------------------------------------------------------------------------
# Check: SEC-CR-02 — unmasked sensitive data in an action
# ---------------------------------------------------------------------------

def _ui_step_number(step):
    """The Workato UI numbers steps 1-based; the code's `number` field is 0-based.
    Return the UI (actual) step number for display. `step_number` (the raw code
    number) is still what the masking connector matches on -- do not use this for
    matching, only for display."""
    number = step.get("number")
    try:
        return int(number) + 1
    except (TypeError, ValueError):
        return number


def check_unmasked_sensitive_data(code, exclude=None, ignore=None):
    # `exclude` is a set of (step_path, field) pairs already reported as hardcoded
    # by SEC-CR-01, so the same field is not double-flagged here. `ignore` is a set
    # of normalized field names to skip (non-secret lookalikes like next_page_token).
    exclude = exclude or set()
    ignore = ignore or set()
    findings = []

    def walk(step, path):
        if not isinstance(step, dict):
            return
        if step.get("keyword") == "action":
            found = set()
            _collect_sensitive_fields(step.get("input") or {}, found)
            found = {
                field for field in found
                if (path, field) not in exclude and _normalize_field(field) not in ignore
            }
            # mask_data is masked only when explicitly True; False or absent = not masked.
            if found and step.get("mask_data") is not True:
                fields = sorted(found)
                ui_step = _ui_step_number(step)
                findings.append({
                    "step_number": step.get("number"),
                    "actual_step_number": ui_step,
                    "path": path,
                    "provider": step.get("provider"),
                    "action": step.get("name"),
                    "mask_data": bool(step.get("mask_data")),
                    "sensitive_fields": fields,
                    "message": (
                        "Step {} handles sensitive field(s) [{}] but mask_data is not "
                        "enabled, so these values are visible in the job report."
                    ).format(ui_step, ", ".join(fields)),
                })
        for index, child in enumerate(step.get("block", []) or [], start=1):
            walk(child, "{}.{}".format(path, index))

    walk(code, "0")
    return {
        "check_id": "SEC-CR-02",
        "check_title": "Sensitive data in an action is not masked (visible in job data)",
        "severity": "High",
        "status": "Fail" if findings else "Pass",
        "findings": findings,
        "findings_count": len(findings),
    }


# ---------------------------------------------------------------------------
# Check: SEC-CR-01 — hardcoded secret literal in an action
# ---------------------------------------------------------------------------

def check_hardcoded_secrets(code, ignore=None):
    ignore = ignore or set()
    findings = []

    def walk(step, path):
        if not isinstance(step, dict):
            return
        if step.get("keyword") == "action":
            found = set()
            _collect_hardcoded_secrets(step.get("input") or {}, found)
            found = {field for field in found if _normalize_field(field) not in ignore}
            if found:
                fields = sorted(found)
                ui_step = _ui_step_number(step)
                findings.append({
                    "step_number": step.get("number"),
                    "actual_step_number": ui_step,
                    "path": path,
                    "provider": step.get("provider"),
                    "action": step.get("name"),
                    "hardcoded_fields": fields,
                    "message": (
                        "Step {} has a hardcoded secret value in field(s) [{}]. The credential "
                        "is baked into the recipe (and its history/job data) -- move it to a "
                        "connection or project property and rotate the exposed secret."
                    ).format(ui_step, ", ".join(fields)),
                })
        for index, child in enumerate(step.get("block", []) or [], start=1):
            walk(child, "{}.{}".format(path, index))

    walk(code, "0")
    return {
        "check_id": "SEC-CR-01",
        "check_title": "Hardcoded secret value in an action (credential baked into the recipe)",
        "severity": "Critical",
        "status": "Fail" if findings else "Pass",
        "findings": findings,
        "findings_count": len(findings),
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _parse_ignore(value):
    if not value:
        return set()
    items = value if isinstance(value, list) else str(value).split(",")
    return {str(item).strip() for item in items if str(item).strip()}


def _parse_int(value, default):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _parse_slack_map(value):
    """email (lower) -> Slack id. Accepts a dict, a JSON string of one, or a list of
    {email, slack_id} entries."""
    if not value:
        return {}
    data = value
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            return {}
    mapping = {}
    if isinstance(data, dict):
        pairs = data.items()
    elif isinstance(data, list):
        pairs = [
            (
                entry.get("email"),
                entry.get("slack_id") or entry.get("slackId") or entry.get("id"),
            )
            for entry in data
            if isinstance(entry, dict)
        ]
    else:
        return {}
    for email, slack_id in pairs:
        email_norm = str(email or "").strip().lower()
        slack_id_text = str(slack_id or "").strip()
        if email_norm and slack_id_text:
            mapping[email_norm] = slack_id_text
    return mapping


def _empty_notify():
    return {
        "type": "", "target": "", "slack_id": "", "target_is_email": False, "email": "",
        "found": False, "active": False,
        "last_activity": "", "days_since_activity": None, "reason": "",
    }


def _review_recipe(recipe_id, token, ignore, ignore_fields_norm, ignore_fields_display,
                   slack_map, stale_days, fallback_channel):
    if recipe_id in ignore:
        return {
            "recipe_id": recipe_id,
            "recipe_name": "",
            "version_author_name": "",
            "version_author_email": "",
            "status": "Skipped",
            "total_findings": 0,
            "ignored_fields": ignore_fields_display,
            "checks": [],
            "notify": dict(_empty_notify(), reason="skipped"),
        }

    recipe = get_recipe(recipe_id, token)
    recipe_name = recipe.get("name", "")
    creator = get_recipe_creator(recipe_id, token)
    code = _clean(_parse_code(recipe))

    # Run SEC-CR-01 first; SEC-CR-02 then skips any field already reported as
    # hardcoded at the same step, so a hardcoded+unmasked field is flagged once.
    cr01 = check_hardcoded_secrets(code, ignore=ignore_fields_norm)
    hardcoded_pairs = {
        (finding["path"], field)
        for finding in cr01["findings"]
        for field in finding["hardcoded_fields"]
    }
    cr02 = check_unmasked_sensitive_data(code, exclude=hardcoded_pairs, ignore=ignore_fields_norm)
    all_checks = [cr01, cr02]
    status = "Fail" if any(c["status"] == "Fail" for c in all_checks) else "Pass"
    # Only surface checks that actually found something -- no passing-check noise.
    checks = [c for c in all_checks if c["findings_count"] > 0]

    # Only fetch members / resolve notify routing when there is actually something to report.
    if status == "Fail":
        notify = resolve_notify(
            creator["version_author_email"], build_members_lookup(token), slack_map,
            stale_days, fallback_channel,
        )
    else:
        notify = dict(_empty_notify(), reason="no findings")

    return {
        "recipe_id": recipe_id,
        "recipe_name": recipe_name,
        "version_author_name": creator["version_author_name"],
        "version_author_email": creator["version_author_email"],
        "status": status,
        "total_findings": sum(c["findings_count"] for c in checks),
        "ignored_fields": ignore_fields_display,
        "checks": checks,
        "notify": notify,
    }


def main(input):
    token = input.get("devToken") or input.get("dev_token") or input.get("token")
    recipe_id = input.get("recipe_id") or input.get("devRecipeId") or input.get("id")
    ignore = _parse_ignore(input.get("recipe_ignore_list"))
    stale_days = _parse_int(input.get("stale_days"), DEFAULT_STALE_DAYS)
    fallback_channel = input.get("fallback_channel") or DEFAULT_FALLBACK_CHANNEL
    slack_map = _parse_slack_map(input.get("owner_slack_map") or input.get("slack_map"))

    # Field names that look sensitive but are not secrets (defaults + user input).
    extra = input.get("ignore_fields")
    extra_names = [n.strip() for n in (extra if isinstance(extra, list) else str(extra or "").split(",")) if n.strip()]
    ignore_fields_display = []
    ignore_fields_norm = set()
    for name in list(DEFAULT_IGNORE_FIELDS) + extra_names:
        key = _normalize_field(name)
        if key and key not in ignore_fields_norm:
            ignore_fields_norm.add(key)
            ignore_fields_display.append(name)

    if not token:
        raise ValueError("Missing required input: devToken")
    if not recipe_id:
        raise ValueError("Missing required input: recipe_id")
    recipe_id = str(recipe_id).strip()

    # Flat output for one recipe (fields at the top level, no results[] wrapper).
    return _review_recipe(
        recipe_id, token, ignore, ignore_fields_norm, ignore_fields_display,
        slack_map, stale_days, fallback_channel,
    )
