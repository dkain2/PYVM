"""
health_check.py -- the Workato Python step behind the daily "Workato Task & Recipes Insights" email.

It replaces the 48 steps of recipe 47138429 (Health Checkup Recipe): the recipe now only needs a scheduler, this
step, and a Send email step that sends the `html` it returns. Give it two keys:

    workato_dev_api_token     API client token of the DEV workspace   (old input name devToken also works)
    workato_prod_api_token    API client token of the PROD workspace  (old input name prodToken also works)

WHAT IT READS (Workato Developer API, read only)
    users/me            plan and billing period
    recipes             every recipe: lifetime tasks, jobs succeeded / failed, running, stop cause, version, dates
    agentic/genies      every genie: state, skills, model
    agentic/skills      every skill: its genies and the recipe behind it
    connections         authorization status, lost connections
    projects            names, to group recipes
    recipes/:id/jobs    the latest failed jobs of the worst failing recipes (error samples only)
    v2/usage/*          credits: billing period, purchased, used, by usage type (tasks, genie actions, events,
                        API calls), per day and per asset. Needs the usage privilege on the API client role; without
                        it the report says so and works from task counts alone.

WHAT IT STORES, FOR TOMORROW. Workato gives lifetime counters, not daily ones, so the step keeps a daily snapshot of
every recipe's counters (and of the genies, and the day's totals) in a data table, `snapshot_table_id`, written with
the store_env token. The next run subtracts. Columns, by name: snapshot_date (date), env, kind, part (integer),
parts (integer), payload (long text), taken_at (date time). A snapshot longer than one text cell is split into
parts. Same-day reruns replace that day's rows. Rows older than keep_days are pruned a few at a time.
The table is "Workato Ops Records" (194515), shared with other uses: each row carries record_type --
recipe_task_snapshot (kind recipes), genie_snapshot (genies), env_health_totals (totals), and daily_task_usage
(env all: date, daily and lifetime tasks per env, recipe counts; the history of lookup table 3970630 was copied in on
2026-12-07, and the step reads no lookup table since). Reads go by kind, so other record types never get in the way.
payload is a long-text column (since 2026-12-07; the old short-text one cut long payloads off). Long text holds
10,000 characters at most and a longer value is refused, so payloads are written in parts of payload_chars (9,500),
ASCII only (other characters as JSON unicode escapes), so a character is never more than one byte.

LAYOUT. The account-wide part comes first (header, tiles, credits, credits per week). Then one block per
environment, each opened by a coloured banner with its own tiles: everything about Production, then the
Development banner and everything about Development. No table mixes the two. Each section has its own colour.

WHAT THE REPORT SHOWS. Each part is a section. `detail` (brief | standard | full) picks a set, `sections` sets the
exact order, `show_sections` / `hide_sections` add and take away.
    hero         a thin banner: title and status (all clear / n to review). No date, no summary sentence
    kpis         tiles for both environments (off by default, add with show_sections): flagged, credits, recipes,
                 genies
    anomalies    everything flagged, worst first: task spikes and drops, dev consumption, failures, stopped
                 recipes, broken connections, genie spikes, credit pace
    credits      the billing pool: used / purchased, pace against time elapsed, projection, by usage type
    trend        task consumption trend: tasks per day, trend_days days (14 to 370), prod and dev in one light
                 container right after the header; over 120 days the bars are thin.
                 A day that is far over the rest switches the chart to a log scale so the other days stay visible
    weekly       credits per week by usage type (like the billing page), or tasks when credits are not readable
    changes      recipes deployed (changed) in the last day: version, author, age, first deployment
    tasks_prod   task usage and changes, recipes over min_tasks today: total, yesterday, today, change
    tasks_dev    the same for development
    month        top recipes by tasks this month, prod and dev
    genies       every genie: state, skills, skill calls and tasks today, credits, change
    lifecycle    recipes stopped, started, created, deleted since the last run
    connections  connections that are not authorized or were lost
    inventory    counts per environment: recipes running / stopped / ran today / idle, genies, skills, connections
    assets       top credit consumers yesterday (Usage API)
    declutter    last, development only, on declutter_on weekday(s) (default Monday): STOPPED recipes with no twin
                 in production (same project, same folder, same name) that were not run, stopped, edited or created
                 for declutter_days. Running recipes are never listed (Workato's last-run date misses button and
                 event runs). A suggestion list: nothing is deleted or stopped; other days cost no API calls.
                 Columns: project, folder, recipe, owner, last run. The owner is the author of the recipe's first
                 version by an owner_email_domain address (error_notification.py's rule), about one call a recipe,
                 capped by declutter_owner_calls; declutter_owner = no drops the column and the calls

NEVER FAILS THE RECIPE. A lookup that fails only adds a line to `warnings`; an exception still returns a small html
saying what went wrong, with ok = false.

Run it locally:
    python3 health_check.py --set workato_prod_api_token=... --set save_snapshot=no --out /tmp/health.html
    python3 health_check.py --write-schemas      # rewrite the two schema files from SETTINGS
"""

import concurrent.futures
import html as htmllib
import json
import math
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

VERSION = "1.0.0"

WORKATO_API = "https://www.workato.com/api"
DATA_TABLES_API = "https://data-tables.workato.com/api/v1/tables"
APP_HOST = "https://app.workato.com"
TEAM_CHARTER_URL = "https://coursera.atlassian.net/wiki/spaces/MUL/pages/2573336865/Team+Charter"
DASHBOARD_URL = "https://app.workato.com/dashboard/main?sort=failed_job_count&range=7.days"
SNAPSHOT_TABLE = "5645ddef-70bc-47d4-8405-f8abcbf4afe0"   # Workato Ops Records (data table 194515, dev)
# The day's account-wide usage row (record_type daily_task_usage): the outputs it is filled from, which are also its
# payload keys. Lookup table 3970630 used to get this row (recipe step 4); its history was copied in on 2026-12-07.
USAGE_KEYS = ("dev_daily_task_usage", "prod_daily_task_usage", "dev_lifetime_task_count", "prod_lifetime_task_count",
              "dev_recipe_count", "prod_recipe_count")
ENVS = ("prod", "dev")
ENV_LABELS = {"prod": "Production", "dev": "Development"}
STORE_COLUMNS = ("snapshot_date", "env", "kind", "part", "parts", "payload", "taken_at")
# The table is shared ("Workato Ops Records"): every row says what it is in record_type, so other recipes can keep their
# own rows beside these. The column is optional: a table without it still works, its rows are just not labelled.
# Reads still go by kind, so rows written before record_type existed keep counting.
RECORD_TYPE_COLUMN = "record_type"
# A unique key per row, when the table has the column: <record_type>:<env>:<YYYY-MM-DD>:<part>. recipe_stopper.py keys its
# rows the same way (recipe_stop_rule:dev:<recipe id>, recipe_stop:dev:<recipe id>:<date>).
RECORD_ID_COLUMNS = ("record_id", "record_key")
RECORD_TYPES = {
    "recipes": "recipe_task_snapshot",       # per env: every recipe's lifetime task / job counters, state, version
    "genies": "genie_snapshot",              # per env: every genie's state, skills, calls and tasks today
    "totals": "env_health_totals",           # per env: the day's tasks, jobs, failures, recipe counts, credits
    "daily_task_usage": "daily_task_usage",  # env "all": the day's tasks per env (once lookup table 3970630)
    "recipe_owners": "recipe_owner",         # per env, ONE row kept: each recipe's owner, so it is looked up once
}
USAGE_METRICS = ("tasks", "agent_actions", "events_processed", "api_calls", "business_actions",
                 "idp_pages_processed", "rows_consumed", "mcp_tool_calls")
METRIC_LABELS = {"tasks": "Tasks", "agent_actions": "Genie actions", "events_processed": "Events",
                 "api_calls": "API calls", "business_actions": "Business actions", "idp_pages_processed": "IDP pages",
                 "rows_consumed": "Rows", "mcp_tool_calls": "MCP tool calls"}
METRIC_COLORS = {"tasks": "#7C83DB", "agent_actions": "#C084FC", "events_processed": "#D4A373",
                 "api_calls": "#86B9A0", "business_actions": "#60A5FA", "idp_pages_processed": "#94A3B8",
                 "rows_consumed": "#CBD5E1", "mcp_tool_calls": "#F472B6"}
STOP_ERRORS = {"trigger_errors_limit": "too many trigger errors", "action_quota_limit": "action quota reached",
               "txn_quota_limit": "task quota reached", "trial_expired": "trial expired"}

# In the order they are drawn: what needs a look first, background last. A section with nothing to show is left out.
SECTION_HELP = (
    ("hero", "a thin banner with the title and the status"),
    ("trend", "task consumption trend: tasks per day over trend_days days, prod and dev in one light container"),
    ("kpis", "tiles for both environments: flagged, credits (only when readable), recipes, genies. Off by default: "
             "add it with show_sections"),
    ("anomalies", "everything flagged, worst first"),
    ("credits", "the billing pool: used / purchased, pace, projection, by usage type (only when readable)"),
    ("tasks_prod", "today against yesterday, prod recipes over min_tasks"),
    ("tasks_dev", "today against yesterday, dev recipes over dev_min_tasks"),
    ("changes", "recipes deployed in the last day"),
    ("lifecycle", "recipes stopped, started, created, deleted since the last run"),
    ("connections", "connections not authorized or lost"),
    ("genies", "every genie: state, skills, calls and tasks today"),
    ("month", "top recipes by tasks this month"),
    ("weekly", "credits (or tasks) per week, by usage type"),
    ("assets", "top credit consumers yesterday (Usage API)"),
    ("inventory", "counts per environment"),
    ("declutter", "stopped development recipes with no production twin, idle for a while: consider deleting"),
)
DEFAULT_SECTIONS = tuple(name for name, _ in SECTION_HELP)
# Names that are still accepted but draw nothing: failed jobs have their own report (error_v2).
RETIRED_SECTIONS = ("failures",)
DETAIL_PRESETS = {
    "brief": ("hero", "anomalies", "credits", "trend", "tasks_prod"),
    "standard": ("hero", "anomalies", "credits", "trend", "changes", "tasks_prod", "tasks_dev", "genies",
                 "lifecycle", "connections"),
    "full": tuple(n for n in DEFAULT_SECTIONS if n != "kpis"),     # the both-environments tiles are opt-in
}
SECTION_ALIASES = {"clean": "declutter", "cleanup": "declutter", "header": "hero", "tiles": "kpis", "flags": "anomalies", "alerts": "anomalies",
                   "billing": "credits", "usage": "credits", "chart": "trend", "daily": "trend", "weeks": "weekly",
                   "deployments": "changes", "updated": "changes", "prod": "tasks_prod", "dev": "tasks_dev",
                   "top": "month", "monthly": "month", "genie": "genies", "errors": "failures",
                   "stopped": "lifecycle", "connection": "connections", "counts": "inventory", "consumers": "assets"}
# What goes, in this order, when the email is over html_limit_kb ("lists" = lists cut to 10 rows). html_full keeps all.
TRIM_ORDER = ("assets", "inventory", "declutter", "weekly", "lists", "month", "lifecycle", "tasks_dev", "connections",
              "genies")

# Every setting: (name, kind, default[, min, max]). Kinds: str, secret, bool, int, float. Each is an input of the step
# AND a key of config_json. Blank falls back to config_json, then to the default.
SETTINGS = (
    ("workato_dev_api_token", "secret", ""),
    ("workato_prod_api_token", "secret", ""),
    ("envs", "str", "prod,dev"),
    ("snapshot_table_id", "str", SNAPSHOT_TABLE),
    ("store_env", "str", "dev"),
    ("save_snapshot", "bool", True),
    ("keep_days", "int", 120, 14, 1000),
    ("payload_chars", "int", 9500, 1000, 10000),
    ("prune_max", "int", 40, 0, 500),
    ("daily_usage_record", "bool", True),
    ("usage_api", "bool", True),
    ("usage_env", "str", "prod"),
    ("usage_asset_days", "int", 8, 1, 31),
    ("usage_max_pages", "int", 12, 1, 60),
    ("credit_limit", "int", 0, 0, 10 ** 12),
    ("include_genies", "bool", True),
    ("include_connections", "bool", True),
    ("dev_anomalies", "bool", False),
    ("dev_genies", "bool", False),
    ("genie_conversations", "bool", True),
    ("conversation_pages", "int", 4, 1, 20),
    ("declutter", "bool", True),
    ("declutter_on", "str", "monday"),
    ("declutter_days", "int", 30, 1, 730),
    ("declutter_n", "int", 60, 5, 500),
    ("declutter_max_calls", "int", 120, 0, 1000),
    ("declutter_owner", "bool", True),
    ("owner_email_domain", "str", "coursera.org"),
    ("show_last_updater", "bool", True),
    ("declutter_owner_calls", "int", 150, 0, 1000),
    ("error_samples", "int", 5, 0, 15),
    ("title", "str", "Workato Task & Recipes Insights"),
    ("subtitle", "str", ""),
    ("greeting", "str", ""),
    ("intro", "str", ""),
    ("note", "str", ""),
    ("detail", "str", "full"),
    ("sections", "str", ""),
    ("show_sections", "str", ""),
    ("hide_sections", "str", ""),
    ("timezone", "str", "Asia/Kolkata"),
    ("report_date", "str", ""),
    ("trend_days", "int", 120, 14, 370),
    ("baseline_days", "int", 7, 2, 28),
    ("min_tasks", "int", 200, 0, 10 ** 9),
    ("dev_min_tasks", "int", 200, 0, 10 ** 9),
    ("top_n", "int", 40, 5, 200),
    ("month_top_n", "int", 10, 3, 50),
    ("changes_envs", "str", "prod"),
    ("changes_n", "int", 25, 3, 200),
    ("failures_n", "int", 15, 3, 100),
    ("genies_n", "int", 10, 3, 200),
    ("spike_ratio", "float", 3.0, 1.2, 100.0),
    ("spike_min_tasks", "int", 1000, 1, 10 ** 9),
    ("dev_spike_min_tasks", "int", 300, 1, 10 ** 9),
    ("spike_z", "float", 3.5, 1.0, 20.0),
    ("total_spike_ratio", "float", 1.5, 1.05, 20.0),
    ("total_drop_ratio", "float", 0.4, 0.0, 0.95),
    ("dev_task_alert", "int", 5000, 0, 10 ** 9),
    ("fail_min", "int", 10, 1, 10 ** 6),
    ("fail_rate_pct", "int", 25, 1, 100),
    ("genie_spike_ratio", "float", 3.0, 1.2, 100.0),
    ("genie_min_calls", "int", 20, 1, 10 ** 6),
    ("credit_warn_pct", "int", 90, 50, 200),
    ("idle_days", "int", 30, 1, 365),
    ("subject_format", "str", "{icon} {title} : {date} · {status}"),
    ("skip_if_clear", "bool", False),
    ("to_email", "str", ""),
    ("alert_email", "str", ""),
    ("brand_color", "str", "#0056D2"),
    ("banner_style", "str", "light"),
    ("max_width", "int", 680, 560, 1400),
    ("logo_url", "str", ""),
    ("team_logo_url", "str", ""),
    ("team_name", "str", "IT Integration Solutions"),
    ("servicenow_url", "str", ""),
    ("slack_url", "str", ""),
    ("charter_url", "str", TEAM_CHARTER_URL),
    ("dashboard_url", "str", DASHBOARD_URL),
    ("billing_url", "str", ""),
    ("mask_emails", "bool", True),
    ("time_budget", "int", 80, 15, 85),
    ("http_timeout", "int", 25, 3, 60),
    ("parallel", "int", 4, 1, 8),
    ("html_limit_kb", "int", 100, 0, 5000),
    ("config_json", "str", ""),
    ("now", "str", ""),
    ("workato_api_base", "str", WORKATO_API),
    ("data_tables_base", "str", DATA_TABLES_API),
    ("app_host", "str", APP_HOST),
)
CONFIG_ONLY = {"workato_api_base", "data_tables_base", "app_host"}
CHOICES = {"detail": ("brief", "standard", "full"), "banner_style": ("light", "dark"), "store_env": ENVS, "usage_env": ENVS}
# Old input names (step 36 of the old recipe) that still work.
INPUT_ALIASES = {"workato_dev_api_token": ("devToken", "dev_api_token"),
                 "workato_prod_api_token": ("prodToken", "prod_api_token")}

INPUT_HELP = {
    "workato_dev_api_token": ("Workato DEV API token", "API client token of the development workspace"),
    "workato_prod_api_token": ("Workato PROD API token", "API client token of the production workspace"),
    "envs": ("Environments", "prod, dev or prod,dev (default): which workspaces to report on"),
    "snapshot_table_id": ("Records table id", "The data table that keeps each day's counters (columns: snapshot_date, "
                                              "env, kind, part, parts, payload, taken_at, and optional record_type). "
                                              "Default: Workato Ops Records (dev, 194515). none = keep no history"),
    "store_env": ("Snapshot table lives in", "dev (default) or prod: whose token reads and writes the table"),
    "save_snapshot": ("Save today's snapshot", "yes (default) or no. no = read only, e.g. for a test run"),
    "payload_chars": ("Payload part (characters)", "Characters per row in the long-text payload column, which holds "
                                                   "10,000 at most (a longer value is refused, the row is not saved). "
                                                   "Default 9500. A longer payload is split into parts (part / parts)"),
    "keep_days": ("Keep snapshots (days)", "Recipe snapshots older than this are pruned. Totals are kept. Default 120"),
    "prune_max": ("Prune per run", "Most old rows deleted in one run. Default 40. 0 = never prune"),
    "daily_usage_record": ("Daily usage record", "yes (default): save the day's account-wide task usage in the "
                                                 "records table as record_type daily_task_usage (env all). no = don't"),
    "usage_api": ("Read credits", "yes (default): use the Usage API (needs the usage privilege on the API client)"),
    "usage_env": ("Credits from", "prod (default) or dev: whose token reads the Usage API; the other is tried next"),
    "usage_asset_days": ("Credit history per asset (days)", "Days of per-recipe / per-genie credits read. Default 8"),
    "usage_max_pages": ("Usage pages", "Most pages of 1,000 rows read from the Usage API per call. Default 12"),
    "credit_limit": ("Credits purchased", "Overrides the purchased credits the API reports, e.g. 55000000. "
                                          "0 = from the API"),
    "include_genies": ("Genies", "yes (default) or no"),
    "dev_anomalies": ("Dev anomalies", "yes or no (default no): flag things in Development (spikes, drops, broken "
                                       "connections, stopped recipes, genies). no = nothing is flagged for dev, the "
                                       "dev connections table is left out, and its banner shows no status badge"),
    "dev_genies": ("Dev genies", "yes or no (default no): read and show the Development genies. no = left out of "
                                 "the cards, the tiles and the inventory"),
    "genie_conversations": ("Genie conversations", "yes (default) or no: count each genie's conversations of the last "
                                                  "24 hours against the 24 hours before (test conversations left "
                                                  "out). One to a few calls per genie"),
    "conversation_pages": ("Conversation pages", "Most pages of 50 conversations read per genie. Default 4, so a genie "
                                                "with more than 200 conversations a day shows 200+"),
    "declutter": ("Declutter list", "yes (default) or no: at the end of the report, list the STOPPED development "
                                    "recipes that have no twin in production (same project, same folder, same name) "
                                    "and were not run, stopped or edited for declutter_days. Running recipes are "
                                    "never listed. A suggestion list only: nothing is deleted or stopped"),
    "declutter_on": ("Declutter day", "The weekday(s) the declutter list is built and shown, e.g. monday (default) or "
                                    "mon,thu. daily = every day. On the other days it is skipped and costs no API "
                                    "calls"),
    "declutter_days": ("Declutter idle days", "A stopped dev recipe is listed when it was not run, stopped, edited "
                                             "or created in the last this-many days. Default 30"),
    "declutter_n": ("Declutter rows", "Most recipes listed. Default 60"),
    "declutter_max_calls": ("Declutter folder lookups", "Most API calls spent reading folder names to compare "
                                                      "folders. Default 120. Over it, the rest are compared by "
                                                      "project and recipe name only"),
    "declutter_owner": ("Declutter owners", "yes (default) or no: show the owner of each listed recipe. The owner is "
                                           "the author of the recipe's first version written by an owner_email_domain "
                                           "address (versions by contractors or service accounts are skipped), the "
                                           "same rule as the error alerts. Blank when no such version is found"),
    "owner_email_domain": ("Owner email domain", "The email domain an owner must have. Default coursera.org. none = "
                                                 "anyone: the author of version 1"),
    "show_last_updater": ("Show last updater", "yes (default) or no: also name who last updated the recipe (the newest "
                          "version by the owner email domain), when that is not the owner"),
    "declutter_owner_calls": ("Declutter owner lookups", "Most API calls spent finding owners (usually one a recipe). "
                                                        "Default 150. Over it, the rest are left blank"),
    "include_connections": ("Connections", "yes (default) or no"),
    "error_samples": ("Error samples", "How many failing recipes get their latest error read. Default 5. 0 = none"),
    "title": ("Title", "Default: Workato Task & Recipes Insights"),
    "subtitle": ("Subtitle", "A line under the title"),
    "greeting": ("Greeting", "A line above the banner, e.g. Hi Team,. Default: none"),
    "intro": ("Intro", "A line under the greeting. Default: none"),
    "note": ("Note", "A message in a box under the header (simple HTML allowed), e.g. a maintenance window"),
    "detail": ("Detail", "brief, standard or full (default): picks the set of sections"),
    "sections": ("Sections", "The exact sections, in order, comma separated. Blank = the detail set. Names: "),
    "show_sections": ("Show sections", "Sections to add to the detail set"),
    "hide_sections": ("Hide sections", "Sections to leave out"),
    "timezone": ("Timezone", "Decides the report date and month. Default Asia/Kolkata"),
    "report_date": ("Report date", "YYYY-MM-DD. Blank = today in timezone"),
    "trend_days": ("Trend length (days)", "Days in the daily charts, 14 to 370. Default 120. Over 120 the "
                                          "bars get thin and the dashed average line is left out"),
    "baseline_days": ("Baseline (days)", "Days a recipe's usual day is taken from. Default 7"),
    "min_tasks": ("Prod table threshold", "Prod recipes with more tasks than this today are listed. Default 200"),
    "dev_min_tasks": ("Dev table threshold", "Dev recipes with more tasks than this today are listed. Default 200"),
    "top_n": ("Rows per task table", "Default 40"),
    "month_top_n": ("Top recipes this month", "Rows per environment. Default 10"),
    "changes_envs": ("Deployments from", "prod (default), dev or prod,dev"),
    "changes_n": ("Deployment rows", "Default 25"),
    "failures_n": ("Failure rows", "Default 15"),
    "genies_n": ("Genie cards", "How many genie cards are shown, busiest first (most conversations in the last 24 hours). Default 10"),
    "spike_ratio": ("Recipe spike ratio", "A recipe spikes at this many times its usual day. Default 3"),
    "spike_min_tasks": ("Recipe spike minimum (prod)", "Ignore prod spikes under this many tasks. Default 1000"),
    "dev_spike_min_tasks": ("Recipe spike minimum (dev)", "Ignore dev spikes under this many tasks. Default 300"),
    "spike_z": ("Spike sensitivity", "Also needs this many robust deviations above the usual day. Default 3.5"),
    "total_spike_ratio": ("Environment spike ratio", "An environment's day over its usual day by this much. Default 1.5"),
    "total_drop_ratio": ("Environment drop ratio", "An environment's day under this share of its usual day. Default 0.4"),
    "dev_task_alert": ("Dev daily task alert", "Flag development using more tasks than this in a day. Default 5000. "
                                               "0 = off"),
    "fail_min": ("Failure minimum", "Flag a recipe with at least this many failed jobs today. Default 10"),
    "fail_rate_pct": ("Failure rate (%)", "Or with this share of its jobs failing (and fail_min jobs). Default 25"),
    "genie_spike_ratio": ("Genie spike ratio", "A genie's skill calls at this many times its usual day. Default 3"),
    "genie_min_calls": ("Genie spike minimum", "Ignore genie spikes under this many calls. Default 20"),
    "credit_warn_pct": ("Credit pace warning (%)", "Warn when the projection passes this share of purchased credits. "
                                                   "Default 90"),
    "idle_days": ("Idle after (days)", "A running recipe with no run for this long counts as idle. Default 30"),
    "subject_format": ("Subject format", "Placeholders: {icon} {title} {date} {status} {critical} {warnings} "
                                         "{prod_tasks} {dev_tasks} {credits}"),
    "skip_if_clear": ("Skip if all clear", "send_email = false when nothing is flagged. Default no"),
    "to_email": ("To email", "Passed through to the to_email output (blank = alert_email)"),
    "alert_email": ("Alert email", "Team address for the footer Email link"),
    "brand_color": ("Brand color", "Default #0056D2"),
    "banner_style": ("Banner style", "light (default): pale slate gradient banners with dark text. dark = blue to violet gradient banners with white text"),
    "max_width": ("Max width (px)", "Default 680 (narrow keeps the email short and readable on a phone)"),
    "logo_url": ("Logo URL", "Shown at the top. Blank = the word coursera"),
    "team_logo_url": ("Team logo URL", "Shown in the footer"),
    "team_name": ("Team name", "Default IT Integration Solutions"),
    "servicenow_url": ("ServiceNow URL", "Footer link"),
    "slack_url": ("Slack URL", "Footer link"),
    "charter_url": ("Team charter URL", "Footer link"),
    "dashboard_url": ("Dashboard URL", "Workato dashboard link"),
    "billing_url": ("Billing page URL", "Link from the credits section"),
    "mask_emails": ("Mask emails", "Take email addresses out of error samples. Default yes"),
    "time_budget": ("Time budget (s)", "All lookups share it. Default 80"),
    "http_timeout": ("HTTP timeout (s)", "Default 25"),
    "parallel": ("Parallel calls", "Default 4"),
    "html_limit_kb": ("HTML limit (KB)", "Gmail clips mail over ~102 KB: lists get shorter, then sections drop. "
                                         "0 = no limit"),
    "config_json": ("Config JSON", "Any setting above as a JSON object, plus recipe_owners, ignore_recipes, "
                                   "environment_names"),
    "now": ("Now (testing)", "ISO time to build the report as. Leave blank"),
}

OUTPUT_DEFAULTS = (
    ("ok", False), ("error", ""), ("warnings", []), ("version", VERSION),
    ("html", ""), ("html_full", ""), ("subject", ""), ("preheader", ""), ("text_body", ""), ("slack_text", ""),
    ("send_email", False), ("to_email", ""), ("status", ""),
    ("anomaly_count", 0), ("critical_count", 0), ("warning_count", 0), ("anomalies", []),
    ("prod_tasks_today", None), ("dev_tasks_today", None), ("prod_tasks_usual", None), ("dev_tasks_usual", None),
    ("prod_failed_jobs_today", None), ("dev_failed_jobs_today", None),
    ("credits_used", None), ("credits_purchased", None), ("credits_used_pct", None), ("credits_projected", None),
    ("credits_yesterday", None), ("credits_available", False),
    ("genie_calls_today", None), ("top_recipes", []), ("genies", []), ("declutter_count", 0), ("declutter", []),
    ("declutter_owners_cached", 0), ("declutter_owner_calls_made", 0),
    ("genie_conversations_24h", None),
    # the old step 36 outputs, kept so the old lookup-table step still maps
    ("report_date", ""), ("dev_lifetime_task_count", 0), ("prod_lifetime_task_count", 0), ("dev_recipe_count", 0),
    ("prod_recipe_count", 0), ("dev_daily_task_usage", 0), ("prod_daily_task_usage", 0),
    ("snapshot_saved", False), ("snapshot_rows_written", 0), ("daily_usage_saved", False), ("history_days", 0), ("baseline_source", ""),
    ("api_calls", 0), ("data_complete", True), ("sections_rendered", []), ("html_bytes", 0), ("elapsed_ms", 0),
    ("summary_json", ""),
)

# ------------------------------------------------------------------------------ look

FONT = "-apple-system,'Segoe UI',Helvetica,Arial,sans-serif"
INK, TEXT, MUTED, FAINT = "#0F172A", "#334155", "#64748B", "#94A3B8"
LINE, SOFT, PANEL, PAGE = "#E2E8F0", "#F8FAFC", "#F1F5F9", "#F3F5F9"
BLUE, BLUE_SOFT, HEAD = "#0056D2", "#E6F0FA", "#F2F2F2"
GOOD, GOOD_SOFT, BAD, BAD_SOFT = "#15803D", "#F0FDF4", "#B91C1C", "#FEF2F2"
WARN, WARN_SOFT, INFO, INFO_SOFT = "#B45309", "#FFFBEB", "#1D4ED8", "#EFF6FF"
ENV_COLORS = {"prod": "#5B7FDB", "dev": "#8FB3E8"}
SEVERITY = {"critical": (0, "Critical", BAD, BAD_SOFT), "warning": (1, "Warning", WARN, WARN_SOFT),
            "info": (2, "Info", INFO, INFO_SOFT)}

# ------------------------------------------------------------------------- basics


def text_of(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list, tuple)):
        try:
            return json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def truthy(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if not text:
        return default
    return text in ("1", "true", "yes", "y", "on", "t")


def to_int(value, default=None):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return default if math.isnan(value) or math.isinf(value) else int(value)
    text = text_of(value).strip().replace(",", "")
    if not text:
        return default
    try:
        return int(float(text))
    except ValueError:
        return default


def to_float(value, default=None):
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return default if isinstance(value, float) and (math.isnan(value) or math.isinf(value)) else float(value)
    text = text_of(value).strip().replace(",", "")
    try:
        return float(text) if text else default
    except ValueError:
        return default


def esc(value):
    return htmllib.escape(text_of(value), quote=True)


def clip(value, limit):
    text = text_of(value)
    if limit and len(text) > limit:
        return text[: max(0, limit - 1)].rstrip() + "…"
    return text


def fmt_int(value):
    try:
        return "{:,}".format(int(round(value)))
    except (TypeError, ValueError):
        return "–"


def fmt_compact(value):
    if value is None:
        return "–"
    n = float(value)
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= size:
            text = "{:.1f}".format(n / size).rstrip("0").rstrip(".")
            return text + suffix
    return fmt_int(n)


def change_pct(cur, prev):
    """Percent change, the old report's way: from 0 to something is +100%, 0 to 0 is 0%."""
    if cur is None or prev is None:
        return None
    if prev == 0:
        return 100.0 if cur > 0 else 0.0
    return round((cur - prev) * 100.0 / prev, 1)


def fmt_change(value):
    if value is None:
        return "–"
    if value > 0:
        return "{}%↑".format(fmt_num(value))
    if value < 0:
        return "{}%↓".format(fmt_num(value))
    return "0%"


def fmt_num(value):
    if value is None:
        return "–"
    if abs(value) >= 100:
        return fmt_int(value)
    return ("{:.1f}".format(value)).rstrip("0").rstrip(".")


def plural(count, word, many=None):
    return "{} {}".format(fmt_int(count), word if count == 1 else (many or word + "s"))


def median(values):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return float(vals[mid]) if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def mean(values):
    vals = [v for v in values if v is not None]
    return sum(vals) / float(len(vals)) if vals else None


def robust_sd(values):
    """1.4826 x the median absolute deviation; never below 1 so a flat series still has a scale."""
    med = median(values)
    if med is None:
        return None
    mad = median([abs(v - med) for v in values if v is not None])
    return max(1.0, 1.4826 * (mad or 0.0))


def split_list(value):
    if isinstance(value, (list, tuple)):
        return [text_of(v).strip() for v in value if text_of(v).strip()]
    return [p.strip() for p in re.split(r"[,;\n]+", text_of(value)) if p.strip()]


def safe_url(value):
    text = text_of(value).strip()
    return text if re.match(r"^(https?://|mailto:)", text, re.I) else ""


def css_color(value):
    text = text_of(value).strip()
    return text if re.match(r"^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$", text) else ""


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SECRET_RE = re.compile(r"(?i)(bearer\s+|(?:token|api[_-]?key|password|secret)[\"']?\s*[=:]\s*[\"']?)[^\s\"',;]+")


def scrub(text, mask=True):
    text = SECRET_RE.sub(r"\1•••", text_of(text))
    return EMAIL_RE.sub("[email]", text) if mask else text


# --------------------------------------------------------------------------- time


def get_tz(name):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001 - unknown name, missing tzdata
            pass
    fixed = {"asia/kolkata": 330, "asia/calcutta": 330, "utc": 0, "etc/utc": 0}
    return timezone(timedelta(minutes=fixed.get(text_of(name).lower(), 0)))


_ISO_FRACTION = re.compile(r"^(.*\.)(\d+)(Z|[+-]\d{2}:?\d{2})?$")


def parse_dt(value):
    """An aware datetime from Workato's ISO strings (2026-12-03T05:01:19.709-08:00, ...Z), or None."""
    text = text_of(value).strip()
    if not text:
        return None
    text = text.replace(" ", "T", 1) if re.match(r"^\d{4}-\d{2}-\d{2} \d", text) else text
    match = _ISO_FRACTION.match(text)
    if match:
        text = match.group(1) + (match.group(2) + "000000")[:6] + (match.group(3) or "")
    text = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_date(value):
    text = text_of(value).strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def iso_day(d):
    return d.strftime("%Y-%m-%d")


def short_day(d):
    return "{}{}".format(d.day, d.strftime("%b"))


def long_day(d):
    return "{} {} {}".format(d.strftime("%a"), d.day, d.strftime("%b %Y"))


def stamp(dt, tz):
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M") if dt else "–"


# ----------------------------------------------------------------------- settings


def settings(inp):
    """Inputs over config_json over defaults. Returns (cfg, warnings)."""
    warnings, extra = [], {}
    raw = inp.get("config_json")
    if isinstance(raw, dict):
        extra = raw
    elif text_of(raw).strip():
        try:
            extra = json.loads(text_of(raw))
        except ValueError:
            extra = None
        if not isinstance(extra, dict):
            warnings.append("config_json is not a JSON object, so it was ignored")
            extra = {}
    cfg = {}
    for spec in SETTINGS:
        name, kind, default = spec[0], spec[1], spec[2]
        value = inp.get(name)
        for alias in INPUT_ALIASES.get(name, ()):
            if value is None or (isinstance(value, str) and not value.strip()):
                value = inp.get(alias)
        if value is None or (isinstance(value, str) and not value.strip()):
            value = extra.get(name)
        if kind in ("str", "secret"):
            text = text_of(value).strip()
            cfg[name] = text if text else default
        elif kind == "bool":
            cfg[name] = truthy(value, default)
        else:
            number = (to_int if kind == "int" else to_float)(value, None)
            cfg[name] = default if number is None else max(spec[3], min(spec[4], number))
    for name, options in CHOICES.items():
        default = next(s[2] for s in SETTINGS if s[0] == name)
        word = cfg[name].strip().lower()
        word = {"production": "prod", "development": "dev"}.get(word, word)
        if word not in options:
            warnings.append("{} '{}' is not one of {}, so {} was used".format(name, cfg[name], ", ".join(options),
                                                                             default))
            word = default
        cfg[name] = word
    cfg["brand_color"] = css_color(cfg["brand_color"]) or BLUE
    envs = []
    for word in split_list(cfg["envs"].lower()):
        word = {"production": "prod", "development": "dev"}.get(word, word)
        if word in ENVS and word not in envs:
            envs.append(word)
    cfg["env_list"] = envs or list(ENVS)
    cfg["changes_env_list"] = [e for e in (split_list(cfg["changes_envs"].lower()) or ["prod"]) if e in ENVS]
    cfg["extra"] = extra
    # the old step's baseline inputs (used only when no snapshot exists)
    cfg["legacy_yesterday"] = {"dev": to_int(inp.get("yesterday_dev_lifetime_task_count")),
                               "prod": to_int(inp.get("yesterday_prod_lifetime_task_count"))}
    return cfg, warnings


def resolve_sections(cfg, warnings):
    def names(text):
        out = []
        for part in re.split(r"[,\s;|]+", text_of(text).lower()):
            if part:
                out.append(SECTION_ALIASES.get(part, part))
        return out
    explicit, added, hidden = names(cfg["sections"]), names(cfg["show_sections"]), names(cfg["hide_sections"])
    if explicit:
        wanted = explicit + [n for n in added if n not in explicit]
    else:
        wanted = [n for n in DEFAULT_SECTIONS if n in DETAIL_PRESETS[cfg["detail"]] or n in added]
    unknown = [n for n in explicit + added + hidden if n not in DEFAULT_SECTIONS and n not in RETIRED_SECTIONS]
    if unknown:
        warnings.append("unknown sections ignored: {}".format(", ".join(sorted(set(unknown)))))
    order = []
    for name in wanted:
        if name in DEFAULT_SECTIONS and name not in hidden and name not in order:
            order.append(name)
    return order


# ------------------------------------------------------------------------- http


class FetchError(Exception):
    pass


def http_call(method, url, headers, payload=None, timeout=20):
    """(body, error, status). Never raises on an HTTP or network failure. Tests replace this function."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib_request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib_request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib_error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            detail = ""
        return None, "{} {}: {}".format(urllib_parse.urlsplit(url).path, exc.code, clip(detail, 300)), exc.code
    except Exception as exc:  # noqa: BLE001 - timeouts, DNS, TLS
        return None, "{}: {}: {}".format(urllib_parse.urlsplit(url).path, type(exc).__name__, clip(str(exc), 200)), 0
    if not raw.strip():
        return {}, None, status
    try:
        return json.loads(raw), None, status
    except ValueError:
        return None, "{}: response is not JSON".format(urllib_parse.urlsplit(url).path), status


def items_of(body):
    """The list in a Workato list response: a bare list, or items / data / result.items."""
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("items", "data", "records"):
            if isinstance(body.get(key), list):
                return body[key]
        result = body.get("result")
        if isinstance(result, dict) and isinstance(result.get("items"), list):
            return result["items"]
    return []


class Api:
    """One workspace's Developer API, sharing the run's deadline and call counter."""

    def __init__(self, ctx, env, token):
        self.ctx, self.env, self.token = ctx, env, token
        self.base = ctx.cfg["workato_api_base"].rstrip("/")
        self.headers = {"Authorization": "Bearer " + token, "Accept": "application/json",
                        "Content-Type": "application/json"}

    def call(self, method, url, payload=None):
        left = self.ctx.deadline - time.time()
        if left < 1:
            return None, "time budget used up", 0
        with self.ctx.lock:
            self.ctx.api_calls += 1
        return http_call(method, url, self.headers, payload, max(1, min(self.ctx.cfg["http_timeout"], left)))

    def get(self, path, params=None):
        url = self.base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib_parse.urlencode(params, doseq=True)
        return self.call("GET", url)

    def post(self, path, payload):
        return self.call("POST", self.base + path, payload)

    def pages(self, path, params, per_page, max_pages=60):
        """Every item of a paged list, a few pages at a time. (items, error): error only when page 1 failed."""
        items, page, parallel = [], 1, max(1, self.ctx.cfg["parallel"])
        with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as pool:
            while page <= max_pages:
                batch = list(range(page, min(max_pages, page + parallel - 1) + 1))
                futures = [pool.submit(self.get, path, dict(params, page=n, per_page=per_page)) for n in batch]
                done = False
                for n, future in zip(batch, futures):
                    body, err, _status = future.result()
                    if err:
                        if n == 1:
                            return [], err
                        self.ctx.warn("{} {}: page {} failed, so the list may be short: {}".format(
                            self.env, path, n, clip(err, 160)))
                        self.ctx.data_complete = False
                        done = True
                        break
                    got = items_of(body)
                    items.extend(got)
                    if len(got) < per_page:
                        done = True
                        break
                if done:
                    break
                page = batch[-1] + 1
        return items, None


# ----------------------------------------------------------------- the workspaces


def norm_recipe(item, env):
    return {
        "id": to_int(item.get("id")), "name": text_of(item.get("name")).strip() or "(no name)", "env": env,
        "running": truthy(item.get("running")), "tasks": to_int(item.get("lifetime_task_count"), 0),
        "ok": to_int(item.get("job_succeeded_count"), 0), "fail": to_int(item.get("job_failed_count"), 0),
        "last_run": parse_dt(item.get("last_run_at")), "created": parse_dt(item.get("created_at")),
        "updated": parse_dt(item.get("updated_at")), "version": to_int(item.get("version_no"), 0),
        "author": text_of(item.get("version_author_name")), "comment": text_of(item.get("version_comment")),
        "author_email": text_of(item.get("version_author_email")).strip().lower(),
        "stop_cause": text_of(item.get("stop_cause")), "stopped_at": parse_dt(item.get("stopped_at")),
        "project_id": to_int(item.get("project_id")), "folder_id": to_int(item.get("folder_id")),
        "trigger": text_of(item.get("trigger_application")),
    }


def fetch_env(ctx, env, token):
    """Everything one workspace says about itself. Lookups that fail leave a warning and an empty list."""
    api = Api(ctx, env, token)
    cfg = ctx.cfg
    jobs = {"me": lambda: api.get("/users/me"),
            "recipes": lambda: api.pages("/recipes", {"exclude_code": "true"}, 100)}
    if cfg["include_genies"] and (env != "dev" or cfg["dev_genies"]):
        jobs["genies"] = lambda: api.pages("/agentic/genies", {}, 50, 20)
        jobs["skills"] = lambda: api.pages("/agentic/skills", {}, 50, 40)
    if cfg["include_connections"]:
        jobs["connections"] = lambda: api.get("/connections")
    jobs["projects"] = lambda: api.pages("/projects", {}, 100, 10)
    out = SimpleNamespace(env=env, api=api, me={}, recipes=[], genies=[], skills=[], connections=[], projects={},
                          project_roots={}, ok=False, error="")
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        for name, future in futures.items():
            result = future.result()
            body, err = (result[0], result[1])
            if err:
                if name == "recipes":
                    out.error = err
                else:
                    ctx.warn("{} {}: {}".format(env, name, clip(err, 200)))
                continue
            if name == "me":
                out.me = body if isinstance(body, dict) else {}
            elif name == "recipes":
                out.recipes = [norm_recipe(i, env) for i in body if isinstance(i, dict) and i.get("id") is not None]
                out.ok = True
            elif name == "connections":
                out.connections = [c for c in items_of(body) if isinstance(c, dict)]
            elif name == "projects":
                out.projects = {to_int(p.get("id")): text_of(p.get("name")) for p in body if isinstance(p, dict)}
                out.project_roots = {to_int(p.get("id")): to_int(p.get("folder_id")) for p in body
                                     if isinstance(p, dict)}
            else:
                setattr(out, name, [x for x in body if isinstance(x, dict)])
    if out.error:
        ctx.warn("{}: the recipes could not be read, so {} is left out: {}".format(env, ENV_LABELS[env],
                                                                                 clip(out.error, 200)))
        ctx.data_complete = False
    return out


def fetch_error_samples(ctx, ws, recipes):
    """The latest failed job's error of each recipe given ({recipe id: {error, at, job_id}})."""
    out = {}
    if not recipes:
        return out

    def one(rec):
        body, err, _ = ws.api.get("/recipes/{}/jobs".format(rec["id"]), {"status": "failed"})
        if err:
            return rec["id"], None
        for job in items_of(body):
            text = text_of(job.get("error")) or text_of((job.get("error_parts") or {}).get("message"))
            if text:
                return rec["id"], {"error": clip(scrub(text, ctx.cfg["mask_emails"]), 300),
                                   "at": parse_dt(job.get("started_at") or job.get("completed_at")),
                                   "job_id": text_of(job.get("id"))}
        return rec["id"], None
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, ctx.cfg["parallel"])) as pool:
        for rid, sample in pool.map(one, recipes):
            if sample:
                out[rid] = sample
    return out


# ---------------------------------------------------------------- snapshot store


def decode_rows(body):
    """Rows of a data table query as {column name: value}. The API sends `schema` (meta fields, then fields) and
    `data` as positional arrays in the same groups; records as objects are read too."""
    if not isinstance(body, dict):
        return []
    data = body.get("data") or body.get("records") or []
    if not isinstance(data, list):
        return []
    if data and isinstance(data[0], dict):
        return [row.get("document") if isinstance(row.get("document"), dict) else row for row in data]
    columns = [f.get("name") for group in body.get("schema", []) or [] for f in
               (group if isinstance(group, list) else [group]) if isinstance(f, dict)]
    rows = []
    for row in data:
        values = [v for group in row for v in (group if isinstance(group, list) else [group])] \
            if isinstance(row, list) else []
        rows.append(dict(zip(columns, values)))
    return rows


class Store:
    """The snapshot data table: read yesterday's counters, write today's."""

    def __init__(self, ctx, api, table_id):
        self.ctx, self.api, self.table_id = ctx, api, table_id
        base = ctx.cfg["data_tables_base"].rstrip("/") + "/" + urllib_parse.quote(table_id)
        self.query_url, self.records_url = base + "/query", base + "/records"
        self.fields, self.ok, self.written, self.deleted = {}, False, 0, 0

    def open(self):
        body, err, _ = self.api.get("/data_tables/{}".format(urllib_parse.quote(self.table_id)))
        if err:
            self.ctx.warn("snapshot table {}: {}".format(self.table_id, clip(err, 200)))
            return False
        data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else body
        schema = (data or {}).get("schema") or []
        self.fields = {text_of(f.get("name")): text_of(f.get("field_id") or f.get("id")) for f in schema
                       if isinstance(f, dict)}
        self.cell = self.ctx.cfg["payload_chars"]
        missing = [c for c in STORE_COLUMNS if not self.fields.get(c)]
        if missing:
            self.ctx.warn("snapshot table {} has no column {}, so no history is kept".format(
                self.table_id, ", ".join(missing)))
            return False
        self.ok = True
        return True

    def query(self, where, cap=4000):
        rows, token = [], ""
        while len(rows) < cap:
            payload = {"where": where, "limit": 200}
            if token:
                payload["continuation_token"] = token
            body, err, _ = self.api.call("POST", self.query_url, payload)
            if err:
                self.ctx.warn("snapshot table read: " + clip(err, 200))
                self.ctx.data_complete = False
                return rows
            page = decode_rows(body)
            rows.extend(page)
            token = text_of((body or {}).get("continuation_token") or (body or {}).get("next_continuation_token"))
            if not token or not page:
                break
        return rows

    def snapshots(self, kind, since, until=None):
        """{(env, date): payload} for one kind of snapshot between two dates, the latest of a day when there are
        several, only those with every part."""
        where = [{"kind": {"$eq": kind}}, {"snapshot_date": {"$gte": iso_day(since)}}]
        if until:
            where.append({"snapshot_date": {"$lte": iso_day(until)}})
        groups = {}
        for row in self.query({"$and": where}):
            day = parse_date(row.get("snapshot_date"))
            if day is None:
                continue
            key = (text_of(row.get("env")), day, text_of(row.get("taken_at")))
            groups.setdefault(key, []).append(row)
        best = {}
        for (env, day, taken), rows in groups.items():
            parts = to_int(rows[0].get("parts"), 1) or 1
            by_part = {to_int(r.get("part"), 1): text_of(r.get("payload")) for r in rows}
            if len(by_part) < parts:
                self.ctx.warn("{} {} snapshot of {} is missing parts, so it was skipped".format(env, kind, day))
                continue
            try:
                payload = json.loads("".join(by_part[i] for i in range(1, parts + 1)))
            except (ValueError, KeyError):
                self.ctx.warn("{} {} snapshot of {} could not be read, so it was skipped".format(env, kind, day))
                continue
            if (env, day) not in best or taken > best[(env, day)][0]:
                best[(env, day)] = (taken, payload)
        return {k: v[1] for k, v in best.items()}

    def write(self, day, env, kind, payload, taken_at):
        """Replace the day's rows of this env and kind with the payload, in parts. True when every part is saved."""
        old = self.query({"$and": [{"kind": {"$eq": kind}}, {"env": {"$eq": env}},
                                   {"snapshot_date": {"$eq": iso_day(day)}}]}, cap=400)
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=True, default=str)
        chunks = [text[i:i + self.cell] for i in range(0, len(text), self.cell)] or [""]
        f = self.fields
        documents = [self.document(day, env, kind, n, len(chunks), chunk, taken_at)
                     for n, chunk in enumerate(chunks, 1)]
        errors = self.insert(documents)
        if errors:
            self.ctx.warn("{} {} snapshot not fully saved: {}".format(env, kind, clip(errors[0], 200)))
            return False
        self.delete_rows(old)
        return True

    def document(self, day, env, kind, part, parts, chunk, taken_at):
        """One row, keyed by field id. record_type is filled when the table has that column."""
        f = self.fields
        doc = {"$" + f["snapshot_date"]: iso_day(day), "$" + f["env"]: env, "$" + f["kind"]: kind,
               "$" + f["part"]: part, "$" + f["parts"]: parts, "$" + f["payload"]: chunk,
               "$" + f["taken_at"]: taken_at}
        if f.get(RECORD_TYPE_COLUMN):
            doc["$" + f[RECORD_TYPE_COLUMN]] = RECORD_TYPES.get(kind, kind)
        key_col = next((c for c in RECORD_ID_COLUMNS if f.get(c)), "")
        if key_col:
            doc["$" + f[key_col]] = "{}:{}:{}:{}".format(RECORD_TYPES.get(kind, kind), env, iso_day(day), part)
        return doc

    def insert(self, documents):
        """Add rows, a few at a time. The errors (empty when every row was saved)."""
        def post(doc):
            return self.api.call("POST", self.records_url, {"document": doc})[1]
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, self.ctx.cfg["parallel"])) as pool:
            errors = [e for e in pool.map(post, documents) if e]
        self.written += len(documents) - len(errors)
        return errors

    def delete_rows(self, rows):
        ids = [text_of(r.get("$record_id") or r.get("record_id")) for r in rows]
        ids = [i for i in ids if i]

        def drop(record_id):
            return self.api.call("DELETE", self.records_url + "/" + urllib_parse.quote(record_id))[1]
        if not ids:
            return
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, self.ctx.cfg["parallel"])) as pool:
            errors = [e for e in pool.map(drop, ids) if e]
        self.deleted += len(ids) - len(errors)
        if errors:
            self.ctx.warn("old snapshot rows not deleted: " + clip(errors[0], 200))

    def latest(self, env, kind):
        """The newest payload of one env and kind, or None."""
        snaps = self.snapshots(kind, date(2000, 1, 1))
        days = [d for (e, d) in snaps if e == env]
        return snaps[(env, max(days))] if days else None

    def replace_all(self, day, env, kind, payload, taken_at):
        """Write today's payload of this env and kind, then delete every older one: one row set is kept."""
        if not self.write(day, env, kind, payload, taken_at):
            return False
        self.delete_rows(self.query({"$and": [{"kind": {"$eq": kind}}, {"env": {"$eq": env}},
                                              {"snapshot_date": {"$lt": iso_day(day)}}]}, cap=400))
        return True

    def prune(self, before, limit):
        """Delete up to `limit` recipe / genie snapshot rows dated before `before`. Totals rows are kept."""
        if limit <= 0:
            return
        rows = []
        for kind in ("recipes", "genies"):
            rows += self.query({"$and": [{"kind": {"$eq": kind}}, {"snapshot_date": {"$lt": iso_day(before)}}]},
                               cap=limit)
        self.delete_rows(rows[:limit])


# ------------------------------------------------------------ the day's usage rows


def usage_daily(payloads):
    """{env: {date: tasks that day}} from daily_task_usage payloads. The recorded dev/prod_daily_task_usage of a date
    wins (a recorded 0 included). A date without one falls back to its lifetime total minus the day before's (only
    for back-to-back dates; a drop from deleted recipes counts as 0)."""
    totals = {"dev": {}, "prod": {}}
    recorded = {"dev": {}, "prod": {}}
    for p in payloads:
        day = parse_date(p.get("date"))
        if day is None:
            continue
        for env in ("dev", "prod"):
            value = to_int(p.get(env + "_lifetime_task_count"))
            if value:
                totals[env][day] = max(value, totals[env].get(day, 0))
            daily = to_int(p.get(env + "_daily_task_usage"))
            if daily is not None and daily >= 0:
                recorded[env][day] = max(daily, recorded[env].get(day, 0))
    out = {"dev": {}, "prod": {}}
    for env, series in totals.items():
        for day in sorted(series):
            before = series.get(day - timedelta(days=1))
            if before is not None:
                out[env][day] = max(0, series[day] - before)
        out[env].update(recorded[env])
    return out


# -------------------------------------------------------------------- usage api


def usage_pages(ctx, api, payload):
    """Every row of a usage query, following the cursor. (rows, error)."""
    rows, cursor = [], None
    for _ in range(ctx.cfg["usage_max_pages"]):
        body = dict(payload)
        if cursor:
            body["cursor"] = cursor
        data, err, status = api.post("/v2/usage/metrics_metered", body)
        if err:
            return rows, (status, err)
        rows.extend(items_of(data))
        cursor = ((data or {}).get("pagination") or {}).get("next_cursor")
        if not cursor:
            return rows, None
    ctx.warn("usage: more than {} pages of per-asset credits, so the list is cut".format(ctx.cfg["usage_max_pages"]))
    return rows, None


def utc_midnight(d):
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def zstamp(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_usage(ctx, workspaces):
    """Credits from the Usage API, tried with usage_env's token first. None when no token may read it."""
    cfg = ctx.cfg
    order = [cfg["usage_env"]] + [e for e in ENVS if e != cfg["usage_env"]]
    errors = []
    for env in order:
        ws = workspaces.get(env)
        if ws is None or not ws.api.token:
            continue
        api = ws.api
        periods, err, status = api.post("/v2/usage/billing_periods", {})
        if err:
            errors.append("{}: {}".format(env, usage_reason(status, err)))
            continue
        period = next((p for p in items_of(periods) if p.get("is_current")), None) or \
            (items_of(periods)[0] if items_of(periods) else {})
        total, err, status = api.post("/v2/usage/total", {})
        if err:
            errors.append("{}: {}".format(env, usage_reason(status, err)))
            continue
        out = SimpleNamespace(env=env, period=period, total=(items_of(total) or [{}])[0], daily=[], assets=[],
                              error="")
        start = parse_dt(period.get("starts_at")) or utc_midnight(ctx.today - timedelta(days=cfg["trend_days"]))
        today0 = utc_midnight(ctx.now.astimezone(timezone.utc).date())
        frm = max(start, today0 - timedelta(days=cfg["trend_days"]))
        daily, err = usage_pages(ctx, api, {"group_by": "ENVIRONMENT", "granularity": "DAY", "limit": 1000,
                                            "timeframe": {"from": zstamp(frm), "to": zstamp(ctx.now)}})
        if err:
            ctx.warn("usage per day: " + usage_reason(*err))
        out.daily = daily
        afrom = max(start, today0 - timedelta(days=cfg["usage_asset_days"]))
        assets, err = usage_pages(ctx, api, {"group_by": "ASSET", "granularity": "DAY", "limit": 1000,
                                             "timeframe": {"from": zstamp(afrom), "to": zstamp(today0)}})
        if err:
            ctx.warn("usage per asset: " + usage_reason(*err))
        out.assets = assets
        return out
    if errors:
        ctx.usage_error = "; ".join(errors)
        ctx.warn("credits not read: " + ctx.usage_error)
    return None


def usage_reason(status, err):
    if status in (401, 403) and ("privilege" in err or "Unauthorized" in err):
        return "the API client has no usage privilege (add it to the client's role)"
    if "NOT_CREDIT_BASED_PLAN" in err:
        return "this workspace is not on a credit plan"
    return clip(err, 200)


# ------------------------------------------------------------------------ context


class Ctx:
    def __init__(self, cfg, tz, now):
        self.cfg, self.extra, self.tz, self.now = cfg, cfg["extra"], tz, now
        self.today = parse_date(cfg["report_date"]) or now.astimezone(tz).date()
        self.lock = threading.Lock()
        self.warnings, self.api_calls, self.data_complete = [], 0, True
        self.deadline = time.time() + cfg["time_budget"]
        self.usage_error = ""
        self.owner_stats = None
        self.app = cfg["app_host"].rstrip("/")

    def warn(self, text):
        with self.lock:
            if text not in self.warnings:
                self.warnings.append(text)

    def recipe_url(self, rid):
        return "{}/recipes/{}".format(self.app, rid)

    def genie_url(self, gid):
        return "{}/genies/{}/overview".format(self.app, gid)


# ------------------------------------------------------------------------ history


def compact(recipes, taken_at):
    return {"v": 1, "taken_at": taken_at,
            "r": {str(r["id"]): [r["tasks"], r["ok"], r["fail"], 1 if r["running"] else 0, r["version"],
                                 clip(r["name"], 80)] for r in recipes}}


def per_day_deltas(snaps, field=0):
    """{recipe id: [(date, per-day delta)]} from snapshots {date: payload}, oldest first. A gap of n days counts as
    n days (the delta is divided). Negative deltas (counters reset) count as 0."""
    days = sorted(snaps)
    out = {}
    for before, after in zip(days, days[1:]):
        span = max(1, (after - before).days)
        old, new = snaps[before].get("r") or {}, snaps[after].get("r") or {}
        for rid, row in new.items():
            prev = old.get(rid)
            if prev is None or prev[field] is None or row[field] is None:
                continue
            out.setdefault(rid, []).append((after, max(0, row[field] - prev[field]) / float(span)))
    return out


def gather_history(ctx, workspaces, store):
    """What the past says: snapshots per env and date, daily totals per env, where the baseline came from."""
    cfg = ctx.cfg
    hist = SimpleNamespace(recipes={e: {} for e in ENVS}, month={e: None for e in ENVS}, genies={e: {} for e in ENVS},
                           daily={e: {} for e in ENVS}, source="none", last_totals={e: None for e in ENVS})
    since = ctx.today - timedelta(days=cfg["baseline_days"] + 2)
    month_start = ctx.today.replace(day=1)
    if store is not None and store.ok:
        for (env, day), payload in store.snapshots("recipes", min(since, month_start), ctx.today - timedelta(days=1)).items():
            if env in hist.recipes:
                if day >= since:
                    hist.recipes[env][day] = payload
                if day >= month_start and (hist.month[env] is None or day < hist.month[env][0]):
                    hist.month[env] = (day, payload)
        for (env, day), payload in store.snapshots("genies", since, ctx.today - timedelta(days=1)).items():
            if env in hist.genies:
                hist.genies[env][day] = payload
        for (env, day), payload in store.snapshots("totals", ctx.today - timedelta(days=cfg["trend_days"] + 1),
                                                   ctx.today - timedelta(days=1)).items():
            if env in hist.daily and payload.get("tasks_day") is not None:
                hist.daily[env][day] = payload["tasks_day"]
            if env in hist.last_totals and (hist.last_totals[env] is None or day > hist.last_totals[env][0]):
                hist.last_totals[env] = (day, payload)
        if any(hist.recipes.values()):
            hist.source = "snapshot table"
        # daily_task_usage rows fill the days the env totals do not have (all of them before 2026-12-04)
        start = ctx.today - timedelta(days=cfg["trend_days"] + 1)
        usage = store.snapshots("daily_task_usage", start, ctx.today - timedelta(days=1))
        days = usage_daily(usage.values())
        for env in ENVS:
            for day, value in days[env].items():
                if day not in hist.daily[env]:
                    hist.daily[env][day] = value
    return hist


# ----------------------------------------------------------------------- analysis


def env_analysis(ctx, ws, hist):
    """Every recipe of one workspace with today's numbers, and the workspace's totals."""
    cfg, env = ctx.cfg, ws.env
    snaps = hist.recipes[env]
    prev_day = max(snaps) if snaps else None
    prev = (snaps[prev_day].get("r") or {}) if prev_day else {}
    prev_taken = parse_dt(snaps[prev_day].get("taken_at")) if prev_day else None
    source = "snapshot" if prev_day else ""
    span = max(1, (ctx.today - prev_day).days) if prev_day else 1
    deltas = per_day_deltas(snaps)
    fail_deltas = per_day_deltas(snaps, 2)
    month = hist.month[env]
    month_r = (month[1].get("r") or {}) if month else None
    month_from = parse_dt(month[1].get("taken_at")) if month else None
    day_ago = ctx.now - timedelta(days=1)
    rows = []
    for r in ws.recipes:
        rid = str(r["id"])
        p = prev.get(rid)
        e = dict(r)
        e.update(today=None, yesterday=None, usual=None, failed_today=None, jobs_today=None, new=False,
                 series=[v for _, v in deltas.get(rid, [])], month=None)
        is_new = r["created"] is not None and (r["created"] >= prev_taken if prev_taken else r["created"] >= day_ago)
        if p is not None:
            e["today"] = max(0, r["tasks"] - (p[0] or 0))
            e["failed_today"] = max(0, r["fail"] - (p[2] or 0))
            if p[1] is not None:
                e["jobs_today"] = max(0, r["ok"] - p[1]) + e["failed_today"]
            if len(p) > 6 and p[6] is not None:
                e["yesterday"] = max(0, p[6])
        elif prev and is_new:
            e.update(today=r["tasks"], failed_today=r["fail"], jobs_today=r["ok"] + r["fail"], new=True)
        if e["series"]:
            e["yesterday"] = e["series"][-1]
            e["usual"] = median(e["series"][-cfg["baseline_days"]:])
            e["fail_usual"] = median([v for _, v in fail_deltas.get(rid, [])][-cfg["baseline_days"]:])
        elif e["yesterday"] is not None:
            e["usual"] = e["yesterday"]
        if month_r is not None:
            m = month_r.get(rid)
            if m is not None:
                e["month"] = max(0, r["tasks"] - (m[0] or 0))
            elif r["created"] and month_from and r["created"] >= month_from:
                e["month"] = r["tasks"]
        e["change"] = change_pct(e["today"], e["yesterday"])
        e["project"] = ws.projects.get(r["project_id"], "")
        rows.append(e)
    current = {str(r["id"]) for r in ws.recipes}
    deleted = [{"id": rid, "name": (p[5] if len(p) > 5 else "") or "(unknown)", "env": env, "tasks": p[0]}
               for rid, p in prev.items() if rid not in current] if source == "snapshot" else []
    known = [e for e in rows if e["today"] is not None]
    tasks_today = sum(e["today"] for e in known) if known else None
    if tasks_today is None and cfg["legacy_yesterday"].get(env):
        tasks_today = max(0, sum(r["tasks"] for r in ws.recipes) - cfg["legacy_yesterday"][env])
        source = source or "old step input"
    daily = dict(hist.daily[env])
    if tasks_today is not None:
        daily[ctx.today] = tasks_today
    before = [daily[d] for d in sorted(daily) if d < ctx.today][-cfg["baseline_days"]:]
    out = SimpleNamespace(
        env=env, label=ENV_LABELS[env], rows=rows, by_id={str(e["id"]): e for e in rows}, deleted=deleted,
        prev_day=prev_day, prev_taken=prev_taken, span=span, source=source,
        tasks_total=sum(r["tasks"] for r in ws.recipes), tasks_today=tasks_today,
        tasks_usual=median(before), tasks_avg=mean(before), tasks_yesterday=before[-1] if before else None,
        failed_today=sum(e["failed_today"] or 0 for e in known) if known else None,
        jobs_today=sum(e["jobs_today"] or 0 for e in known if e["jobs_today"] is not None) if known else None,
        daily=daily, recipes=len(ws.recipes), running=sum(1 for r in ws.recipes if r["running"]),
        ran_today=sum(1 for r in ws.recipes if r["last_run"] and r["last_run"] >= day_ago),
        idle=[e for e in rows if e["running"] and (e["last_run"] is None or
                                                   e["last_run"] < ctx.now - timedelta(days=cfg["idle_days"]))],
        prev_bad_connections=set(hist.last_totals[env][1].get("bad_connections") or [])
        if hist.last_totals[env] and "bad_connections" in hist.last_totals[env][1] else None,
        month_from=month[0] if month else None, me=ws.me, connections=ws.connections, ws=ws, prev_map=prev)
    out.stopped = out.recipes - out.running
    return out


def lifecycle(ctx, a):
    """Recipes stopped, started, created, deleted since the last snapshot (or the last day)."""
    snaps_prev = a.prev_map if a.source == "snapshot" else {}
    stopped, started = [], []
    for e in a.rows:
        p = snaps_prev.get(str(e["id"]))
        if p is None or p[3] is None:
            continue
        if p[3] == 1 and not e["running"]:
            stopped.append(e)
        elif p[3] == 0 and e["running"]:
            started.append(e)
    created = [e for e in a.rows if e["new"] or (not snaps_prev and e["created"] and
                                                   e["created"] >= ctx.now - timedelta(days=1))]
    quota = [e for e in a.rows if not e["running"] and e["stop_cause"] in STOP_ERRORS and
             e["stopped_at"] and e["stopped_at"] >= ctx.now - timedelta(days=max(1, a.span))]
    return SimpleNamespace(stopped=stopped, started=started, created=created, deleted=a.deleted, quota=quota)


def changes(ctx, a):
    since = a.prev_taken if a.prev_taken and a.prev_taken < ctx.now else ctx.now - timedelta(days=1)
    since = min(since, ctx.now - timedelta(days=1))
    rows = [e for e in a.rows if e["updated"] and e["updated"] >= since]
    return sorted(rows, key=lambda e: e["updated"], reverse=True)


def fetch_conversations(ctx, ws, genies):
    """{genie id: (conversations in the last 24 h, in the 24 h before, more_than_counted)} read from Workato's
    conversation list, newest first, 50 a page. Test conversations (the builder's own) are left out. A genie whose list
    cannot be read is missing from the answer."""
    out = {}
    if not genies:
        return out
    now_cut, prev_cut = ctx.now - timedelta(hours=24), ctx.now - timedelta(hours=48)

    def one(g):
        recent = before = 0
        cursor, more = None, False
        for page in range(ctx.cfg["conversation_pages"]):
            params = {"per_page": 50}
            if cursor:
                params["cursor"] = cursor
            body, err, _ = ws.api.get("/agentic/genies/{}/conversations".format(urllib_parse.quote(g["id"])), params)
            if err:
                return g["id"], None
            items = items_of(body)
            done = not items
            for c in items:
                when = c.get("created_at")
                when = datetime.fromtimestamp(when / 1000.0, timezone.utc) if isinstance(when, (int, float)) \
                    else parse_dt(when)
                if when is None or when < prev_cut:
                    done = True
                    break
                if truthy(c.get("test_conversation")):
                    continue
                if when >= now_cut:
                    recent += 1
                else:
                    before += 1
            cursor = body.get("next_cursor") if isinstance(body, dict) else None
            if done or not cursor:
                break
            if page == ctx.cfg["conversation_pages"] - 1:
                more = True
        return g["id"], (recent, before, more)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, ctx.cfg["parallel"])) as pool:
        for gid, result in pool.map(one, genies):
            if result is not None:
                out[gid] = result
            else:
                ctx.warn("{} genie conversations could not be read for {}".format(ws.env, gid))
    return out


def genie_analysis(ctx, ws, a, hist, credits_by_asset):
    """Each genie of a workspace: state, skills, skill calls and tasks today (from its skill recipes), credits."""
    if not ws.genies:
        return []
    skills_of = {}
    for s in ws.skills:
        rid = to_int(s.get("provider_id")) if text_of(s.get("provider_type")).lower() in ("recipe", "") else None
        for g in s.get("genies") or []:
            gid = text_of(g.get("id") if isinstance(g, dict) else g)
            skills_of.setdefault(gid, []).append({"id": text_of(s.get("id")), "name": text_of(s.get("name")),
                                                  "recipe_id": rid, "running": truthy(s.get("running"))})
    prev_snaps = hist.genies[a.env]
    prev_day = max(prev_snaps) if prev_snaps else None
    prev = (prev_snaps[prev_day].get("g") or {}) if prev_day else {}
    out = []
    for g in ws.genies:
        gid = text_of(g.get("id"))
        skills = skills_of.get(gid, [])
        calls = tasks = None
        recipe_rows = [a.by_id.get(str(s["recipe_id"])) for s in skills if s["recipe_id"]]
        recipe_rows = [r for r in recipe_rows if r]
        if any(r["jobs_today"] is not None for r in recipe_rows):
            calls = sum(r["jobs_today"] or 0 for r in recipe_rows)
        if any(r["today"] is not None for r in recipe_rows):
            tasks = sum(r["today"] or 0 for r in recipe_rows)
        series = [((prev_snaps[d].get("g") or {}).get(gid) or [None] * 5)[2] for d in sorted(prev_snaps)]
        series = [v for v in series if v is not None]
        credits = credits_by_asset.get(gid)
        skill_credits = [credits_by_asset.get(str(s["recipe_id"])) for s in skills if s["recipe_id"]]
        skill_credits = [c for c in skill_credits if c]
        p = prev.get(gid)
        out.append({
            "id": gid, "name": text_of(g.get("name")), "env": a.env, "state": text_of(g.get("state")),
            "prev_state": p[0] if p else None, "skills": to_int(g.get("skills_count"), len(skills)),
            "inactive_skills": to_int(g.get("inactive_skills_count"), 0), "model": text_of(g.get("ai_model")),
            "provider": text_of(g.get("ai_provider")), "calls_today": calls, "tasks_today": tasks,
            "calls_usual": median(series[-ctx.cfg["baseline_days"]:]) if series else None,
            "credits_yesterday": credits["yesterday"] if credits else None,
            "credits_usual": credits["usual"] if credits else None,
            "skill_credits_yesterday": sum(c["yesterday"] for c in skill_credits) if skill_credits else None,
            "conv_now": None, "conv_prev": None, "conv_more": False,
            "updated": parse_dt(g.get("updated_at")), "kb": to_int(g.get("knowledge_bases_count"), 0),
            "top_skills": sorted(((r["name"], r["jobs_today"] or 0) for r in recipe_rows), key=lambda x: -x[1])[:3],
        })
    out.sort(key=lambda g: (-(g["credits_yesterday"] or 0), -(g["calls_today"] or 0), g["name"].lower()))
    return out


def usage_analysis(ctx, usage, analyses, genies):
    """The billing pool, credits per day and week by usage type, and per asset yesterday."""
    if usage is None:
        return None
    cfg = ctx.cfg
    period, total = usage.period or {}, usage.total or {}
    used = to_float(total.get("credits"))
    metered = total.get("metrics_metered") or {}
    by_type = {m: to_float((v or {}).get("credits"), 0.0) for m, v in metered.items()}
    qty_by_type = {m: to_int((v or {}).get("quantity"), 0) for m, v in metered.items()}
    prepaid = sum(to_float((v or {}).get("credits"), 0.0) for v in (total.get("metrics_prepaid") or {}).values())
    limit = cfg["credit_limit"] or to_int(period.get("credit_limit"))
    start, end = parse_dt(period.get("starts_at")), parse_dt(period.get("ends_at"))
    me = next((a.me for a in analyses.values() if a.me), {})
    start = start or parse_dt(me.get("current_billing_period_start"))
    end = end or parse_dt(me.get("current_billing_period_end"))
    daily, env_ids = {}, set()
    for row in usage.daily:
        day = parse_date(((row.get("interval") or {}).get("from")))
        if day is None:
            continue
        env_ids.add(text_of(row.get("environment_id")))
        slot = daily.setdefault(day, {})
        for m, v in (row.get("metrics") or {}).items():
            slot[m] = slot.get(m, 0.0) + to_float((v or {}).get("credits"), 0.0)
    last_full = ctx.now.astimezone(timezone.utc).date() - timedelta(days=1)
    days = sorted(d for d in daily if d <= last_full)
    day_totals = {d: sum(daily[d].values()) for d in days}
    recent = [day_totals[d] for d in days[-28:]]
    avg28 = mean(recent)
    week_days = [day_totals[d] for d in days[-8:-1]]
    yesterday = day_totals.get(last_full)
    elapsed = remaining_days = None
    projected = None
    if start and end and end > start:
        whole = (end - start).total_seconds()
        elapsed = max(0.0, min(1.0, (ctx.now - start).total_seconds() / whole))
        remaining_days = max(0.0, (end - ctx.now).total_seconds() / 86400.0)
        if used is not None:
            projected = used + (avg28 or 0.0) * remaining_days if avg28 is not None else \
                (used / elapsed if elapsed else None)
    weeks = {}
    for d in days:
        monday = d - timedelta(days=d.weekday())
        slot = weeks.setdefault(monday, {})
        for m, v in daily[d].items():
            slot[m] = slot.get(m, 0.0) + v
    # per asset: yesterday and the usual day
    names = {}
    for a in analyses.values():
        for e in a.rows:
            names[str(e["id"])] = (e["name"], a.env, "recipe")
    for g in genies:
        names[g["id"]] = (g["name"], g["env"], "genie")
    per_asset = {}
    for row in usage.assets:
        asset = row.get("asset") or {}
        aid = text_of(asset.get("id"))
        day = parse_date(((row.get("interval") or {}).get("from")))
        if not aid or day is None:
            continue
        slot = per_asset.setdefault(aid, {"type": text_of(asset.get("type")), "days": {}, "metrics": {}})
        slot["days"][day] = slot["days"].get(day, 0.0) + to_float(row.get("credits"), 0.0)
        if day == last_full:
            for m, v in (row.get("metrics") or {}).items():
                slot["metrics"][m] = slot["metrics"].get(m, 0.0) + to_float((v or {}).get("credits"), 0.0)
    assets = {}
    for aid, slot in per_asset.items():
        before = [v for d, v in sorted(slot["days"].items()) if d < last_full]
        name, env, kind = names.get(aid, ("{} {}".format(slot["type"] or "asset", aid), "", slot["type"]))
        assets[aid] = {"id": aid, "type": slot["type"] or kind, "name": name, "env": env,
                       "yesterday": slot["days"].get(last_full, 0.0), "usual": median(before[-cfg["baseline_days"]:]),
                       "metrics": slot["metrics"]}
    return SimpleNamespace(used=used, limit=limit, by_type=by_type, qty_by_type=qty_by_type, prepaid=prepaid,
                           start=start, end=end, elapsed=elapsed, remaining_days=remaining_days, projected=projected,
                           avg28=avg28, week_avg=mean(week_days), yesterday=yesterday, last_full=last_full,
                           daily=daily, day_totals=day_totals, weeks=weeks, assets=assets, env=usage.env,
                           plan=text_of(period.get("plan_name")) or text_of(me.get("plan_id")),
                           used_pct=(used * 100.0 / limit) if (used is not None and limit) else None)


# --------------------------------------------------------------------- declutter


def folder_paths(ctx, api, roots, budget):
    """{folder id: 'parent / child'} for every folder under the given project root folders (a root itself is ''). Reads
    one level at a time; budget["left"] is the number of folder lookups still allowed, shared by every call."""
    paths = {r: "" for r in roots if r}
    level = [r for r in paths]
    for _depth in range(6):
        level = level[: max(0, budget["left"])]
        if not level:
            break
        budget["left"] -= len(level)

        def children(parent):
            items, err = api.pages("/folders", {"parent_id": parent}, 100, 3)
            return parent, ([i for i in items if isinstance(i, dict)] if not err else None)
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, ctx.cfg["parallel"])) as pool:
            results = list(pool.map(children, level))
        level = []
        for parent, kids in results:
            if kids is None:
                continue
            for kid in kids:
                fid = to_int(kid.get("id"))
                if fid is None or fid in paths:
                    continue
                name = text_of(kid.get("name")).strip()
                paths[fid] = (paths[parent] + " / " + name) if paths[parent] else name
                level.append(fid)
    return paths


WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def declutter_due(ctx):
    """True when the report date falls on one of the declutter_on weekdays (names or 3-letter forms, comma separated),
    or declutter_on says daily / every day / always."""
    words = [w for w in re.split(r"[,\s;|]+", text_of(ctx.cfg["declutter_on"]).lower()) if w]
    if not words:
        return False
    if any(w in ("daily", "every", "everyday", "always", "all", "day") for w in words):
        return True
    return WEEKDAYS[ctx.today.weekday()] in {w[:3] for w in words}


def declutter_scan(ctx, workspaces, store=None):
    """Stopped development recipes with no twin in production that have been idle for declutter_days.
    A twin = the same project name, the same folder path inside it, the same recipe name (all compared ignoring case).
    Returns [{project, folder, name, id, url, last_run, running}], oldest first within a project, or None when it
    cannot be done (production or development was not read)."""
    cfg = ctx.cfg
    dev, prod = workspaces.get("dev"), workspaces.get("prod")
    if dev is None or prod is None:
        ctx.warn("declutter needs both environments, so it was skipped")
        return None
    cutoff = ctx.now - timedelta(days=cfg["declutter_days"])
    norm = lambda text: re.sub(r"\s+", " ", text_of(text)).strip().lower()           # noqa: E731
    old = lambda moment: moment is None or moment < cutoff                           # noqa: E731
    # Only STOPPED recipes. Workato's own "last run" date misses runs started by a Slack button or another trigger of the
    # same kind (a running recipe with jobs yesterday showed a run from two months ago), so a running recipe is never
    # listed. A stopped one counts when it was not run, stopped, edited or created in the last declutter_days.
    cands = [r for r in dev.recipes if not r["running"] and old(r["last_run"]) and old(r["stopped_at"]) and
             old(r["updated"]) and old(r["created"])]
    if not cands:
        return []
    dev_name = {pid: norm(n) for pid, n in dev.projects.items()}
    prod_by_name = {}
    for pid, n in prod.projects.items():
        prod_by_name.setdefault(norm(n), []).append(pid)
    budget = {"left": cfg["declutter_max_calls"]}
    # which project roots need their folder names read: dev projects holding candidates in sub-folders, and the prod
    # projects of the same name
    dev_roots, prod_roots = set(), set()
    for r in cands:
        root = dev.project_roots.get(r["project_id"])
        if r["folder_id"] is not None and root and r["folder_id"] != root:
            dev_roots.add(root)
            for ppid in prod_by_name.get(dev_name.get(r["project_id"], ""), []):
                if prod.project_roots.get(ppid):
                    prod_roots.add(prod.project_roots[ppid])
    dev_paths = folder_paths(ctx, dev.api, dev_roots, budget) if dev_roots else {}
    prod_paths = folder_paths(ctx, prod.api, prod_roots, budget) if prod_roots else {}
    if dev_roots and budget["left"] <= 0:
        ctx.warn("declutter: the folder lookup limit ({}) was reached, so some recipes are compared by project and "
                 "recipe name only".format(cfg["declutter_max_calls"]))

    def where(ws, paths, rec):
        """The folder path of a recipe inside its project, '' for the project's top level, None when unknown."""
        root = ws.project_roots.get(rec["project_id"])
        if rec["folder_id"] is not None and root and rec["folder_id"] == root:
            return ""
        return paths.get(rec["folder_id"])
    exact, loose = set(), set()               # exact: (project, folder, name). loose: (project, name), any folder
    twin_projects = {pid for pids in prod_by_name.values() for pid in pids}
    for r in prod.recipes:
        if r["project_id"] not in twin_projects:
            continue
        pname = norm(prod.projects.get(r["project_id"], ""))
        loose.add((pname, norm(r["name"])))
        path = where(prod, prod_paths, r)
        if path is not None:
            exact.add((pname, norm(path), norm(r["name"])))
    out = []
    for r in cands:
        pname = dev_name.get(r["project_id"], "")
        key_loose = (pname, norm(r["name"]))
        path = where(dev, dev_paths, r)
        if path is None:
            twin = key_loose in loose             # folder unknown: be kind, a name match in the project counts
        else:
            twin = (pname, norm(path), norm(r["name"])) in exact
        if twin:
            continue
        root = dev.project_roots.get(r["project_id"])
        out.append({"project": dev.projects.get(r["project_id"]) or "(no project)",
                    "folder": path if path else "", "name": r["name"], "id": r["id"],
                    "url": ctx.recipe_url(r["id"]), "last_run": r["last_run"], "created": r["created"],
                    "running": r["running"],
                    "project_url": "{}/recipes?fid={}".format(ctx.app, root) if root else "",
                    "folder_url": "{}/recipes?fid={}".format(ctx.app, r["folder_id"])
                    if path and r["folder_id"] is not None else ""})
    out.sort(key=lambda x: (x["project"].lower(), x["folder"].lower(), x["last_run"] or datetime(1970, 1, 1,
                                                                                                  tzinfo=timezone.utc)))
    if cfg["declutter_owner"]:
        declutter_owners(ctx, dev, out, cfg["declutter_n"], store)
    return out




def owner_domain(ctx):
    domain = text_of(ctx.cfg["owner_email_domain"]).strip().lower().lstrip("@")
    return "" if domain in ("none", "any", "anyone", "*", "-") else domain


def find_owner(ctx, api, rec, budget, start=1):
    """(owner, checked). The owner is the author of the recipe's FIRST version written by an owner_email_domain address
    (error_notification.py's find_developer rule; Workato has no owner field): versions are read from `start` (1, or
    where an earlier run stopped) upward until one is found or the newest is reached. The newest version's author comes
    free with the recipe list; a missing version (404) is skipped.
    checked = the newest version decided on: the newest one when nobody was found, or the last one read when the call
    limit (budget) or an error stopped the walk, so the next run carries on from there instead of starting again.
    None = nothing was read at all."""
    domain = owner_domain(ctx)
    newest = rec.get("version") or 1
    first = max(1, start)
    for version_no in range(first, newest + 1):
        if version_no == newest and rec.get("author_email"):
            name, email = rec.get("author") or "", rec["author_email"]
        else:
            with ctx.lock:
                if budget["left"] <= 0:
                    budget["short"] = True
                    return None, (version_no - 1 if version_no > first else None)
                budget["left"] -= 1
                budget["used"] += 1
            body, err, status = api.get("/recipes/{}".format(rec["id"]), {"exclude_code": "yes",
                                                                         "version_no": version_no})
            if err:
                if status == 404:            # a gap in the version history
                    continue
                return None, (version_no - 1 if version_no > first else None)
            if isinstance(body, dict) and isinstance(body.get("result"), dict):
                body = body["result"]
            body = body if isinstance(body, dict) else {}
            name = text_of(body.get("version_author_name")).strip()
            email = text_of(body.get("version_author_email")).strip().lower()
        if email and (not domain or email.endswith("@" + domain)):
            return {"name": name, "email": email}, version_no
    return None, newest                      # none of them: look again only when the recipe gets new versions


UPDATER_MAX_VERSIONS = 10      # how far back from the current version the last updater is looked for


def other_updater(ctx, api, rec, owner_email, budget):
    """user, 2026-12-10: who last updated the recipe, when that is someone other than the owner, else "". Counted down
    from the current version to the newest one written by an owner_email_domain address; the current version's author
    comes free with the recipe. No owner = nobody from the domain ever saved it, so nothing is looked up."""
    owner_email = text_of(owner_email).strip().lower()
    if not (ctx.cfg["show_last_updater"] and owner_email):
        return ""
    domain = owner_domain(ctx)
    newest = to_int(rec.get("version"), 1) or 1
    for version_no in range(newest, max(newest - UPDATER_MAX_VERSIONS, 0), -1):
        name, email = rec.get("author"), rec.get("author_email")
        if version_no != newest or not email:
            with ctx.lock:
                if budget["left"] <= 0:
                    return ""
                budget["left"] -= 1
            body, err, status = api.get("/recipes/{}".format(rec["id"]),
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


def declutter_owners(ctx, dev, rows, limit, store=None):
    """Fills owner / owner_email on the declutter rows. Owners are remembered in the records table (record_type
    recipe_owner, one row per env, {recipe id: [name, email, version checked]}): a known owner costs nothing, a recipe
    with no owner yet is looked at again only from its next new version. The first `limit` rows (the shown ones) may be
    looked up, within declutter_owner_calls; the rest only get what is remembered."""
    by_id = {r["id"]: r for r in dev.recipes}
    budget = {"left": ctx.cfg["declutter_owner_calls"], "short": False, "used": 0}
    domain = owner_domain(ctx)
    cache = {}
    saved = store.latest("dev", "recipe_owners") if store is not None else None
    if saved and saved.get("domain", "") == domain:       # another domain: the old answers do not hold
        cache = {str(k): v for k, v in (saved.get("o") or {}).items() if isinstance(v, list) and len(v) == 3}
    hits = 0

    def known(row):
        entry = cache.get(str(row["id"]))
        rec = by_id.get(row["id"])
        if not entry or rec is None:
            return None
        if entry[1] or (to_int(entry[2], 0) >= (rec.get("version") or 1)):
            return entry                     # an owner, or no owner and no version since
        return None

    todo = []
    for n, row in enumerate(rows):
        entry = known(row)
        if entry:
            row["owner"], row["owner_email"] = entry[0], entry[1]
            hits += 1
        else:
            row["owner"], row["owner_email"] = "", ""
            if n < limit and by_id.get(row["id"]):
                todo.append(row)

    def one(row):
        entry = cache.get(str(row["id"]))
        start = to_int(entry[2], 0) + 1 if entry and not entry[1] else 1
        return find_owner(ctx, dev.api, by_id[row["id"]], budget, start)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, ctx.cfg["parallel"])) as pool:
        found = list(pool.map(one, todo))
    changed = False
    for row, (owner, checked) in zip(todo, found):
        if owner:
            row["owner"], row["owner_email"] = owner["name"], owner["email"]
        if checked is not None:
            cache[str(row["id"])] = [row["owner"], row["owner_email"], checked]
            changed = True
    for row in rows[:limit]:                      # only the listed ones; shares the owner call limit
        if by_id.get(row["id"]):
            row["updater"] = other_updater(ctx, dev.api, by_id[row["id"]], row["owner_email"], budget)
    alive = {str(r["id"]) for r in dev.recipes}
    gone = [k for k in cache if k not in alive]          # deleted recipes leave the cache
    for k in gone:
        cache.pop(k)
    ctx.owner_stats = {"cached": hits, "looked_up": len(todo), "calls": budget["used"]}
    if budget["short"]:
        ctx.warn("declutter: the owner lookup limit ({}) was reached, so some owners are blank".format(
            ctx.cfg["declutter_owner_calls"]))
    if store is not None and ctx.cfg["save_snapshot"] and (changed or gone or not saved):
        taken = ctx.now.astimezone(timezone.utc).isoformat()
        if not store.replace_all(ctx.today, "dev", "recipe_owners", {"v": 1, "domain": domain, "o": cache}, taken):
            ctx.warn("declutter: the owners could not be remembered, so they are looked up again next time")


def spike(today, usual, series, ratio, minimum, z):
    """True when today is well above the usual day: over `minimum`, at least `ratio` times the usual day, and (with
    enough history) `z` robust deviations above it."""
    if today is None or today < minimum:
        return False
    if usual is None:
        return False
    if today < ratio * max(usual, 1.0):
        return False
    if len(series) >= 4:
        sd = robust_sd(series)
        return (today - median(series)) / sd >= z
    return True


def bad_connections(connections):
    """Connections that are not authorized, or were lost."""
    out = []
    for c in connections:
        status = text_of(c.get("authorization_status")).lower()
        lost, authorized = parse_dt(c.get("connection_lost_at")), parse_dt(c.get("authorized_at"))
        if (status and status not in ("success", "authorized")) or (lost and (authorized is None or lost > authorized)):
            out.append(c)
    return out


def find_anomalies(ctx, analyses, life, genies, credits, samples):
    cfg = ctx.cfg
    out = []

    def add(severity, kind, env, title, detail="", value=None, usual=None, url="", weight=0.0):
        out.append({"severity": severity, "kind": kind, "env": env, "title": title, "detail": detail,
                    "value": value, "usual": usual, "url": url, "weight": weight})

    for env, a in analyses.items():
        label = a.label
        # the whole environment
        if a.tasks_today is not None and a.tasks_usual:
            ratio = a.tasks_today / float(a.tasks_usual)
            if ratio >= cfg["total_spike_ratio"]:
                add("critical" if ratio >= 2 * cfg["total_spike_ratio"] else "warning", "env_spike", env,
                    "{} used {} tasks, {}x its usual day".format(label, fmt_int(a.tasks_today), fmt_num(ratio)),
                    "Usual day: {} (median of the last {} days)".format(fmt_int(a.tasks_usual), cfg["baseline_days"]),
                    a.tasks_today, a.tasks_usual, weight=ratio)
            elif ratio <= cfg["total_drop_ratio"] and a.tasks_usual >= 1000:
                add("warning", "env_drop", env,
                    "{} used only {} tasks, {}% of its usual day".format(label, fmt_int(a.tasks_today),
                                                                         fmt_num(ratio * 100)),
                    "A sharp drop can mean stopped schedules or a broken trigger. Usual day: {}".format(
                        fmt_int(a.tasks_usual)), a.tasks_today, a.tasks_usual, weight=1 / max(ratio, 0.01))
        top = sorted((e for e in a.rows if e["today"]), key=lambda e: -e["today"])[:3]
        most = "Most from: " + ", ".join("{} ({})".format(clip(e["name"], 50), fmt_int(e["today"])) for e in top)
        spiked = [x for x in out if x["env"] == env and x["kind"] == "env_spike"]
        if spiked and top:
            spiked[0]["detail"] += ". " + most
        elif env == "dev" and cfg["dev_task_alert"] and a.tasks_today is not None and \
                a.tasks_today >= cfg["dev_task_alert"]:
            add("warning", "dev_heavy", env, "Development used {} tasks today".format(fmt_int(a.tasks_today)),
                most, a.tasks_today, cfg["dev_task_alert"], weight=a.tasks_today / float(cfg["dev_task_alert"]))
        # each recipe
        minimum = cfg["spike_min_tasks"] if env == "prod" else cfg["dev_spike_min_tasks"]
        for e in a.rows:
            if e["today"] is None:
                continue
            per_day = e["today"] / float(a.span)
            if e["new"] and per_day >= minimum:
                add("warning", "new_recipe_heavy", env,
                    "New {} recipe used {} tasks: {}".format(env, fmt_int(e["today"]), clip(e["name"], 70)),
                    "Created {}".format(stamp(e["created"], ctx.tz)), e["today"], None, ctx.recipe_url(e["id"]),
                    weight=per_day / minimum)
            elif spike(per_day, e["usual"], e["series"][-cfg["baseline_days"]:], cfg["spike_ratio"], minimum,
                       cfg["spike_z"]):
                ratio = per_day / max(e["usual"], 1.0)
                add("critical" if ratio >= 3 * cfg["spike_ratio"] and per_day >= 5 * minimum else "warning",
                    "recipe_spike", env, "Task spike: {} used {} tasks ({}x usual)".format(
                        clip(e["name"], 70), fmt_int(e["today"]), fmt_num(ratio)),
                    "{} · usual day {} · yesterday {}".format(label, fmt_int(e["usual"]), fmt_int(e["yesterday"])),
                    e["today"], e["usual"], ctx.recipe_url(e["id"]), weight=ratio)
            failed, jobs = e["failed_today"] or 0, e["jobs_today"]
            rate = (failed * 100.0 / jobs) if jobs else None
            if failed >= cfg["fail_min"] or (rate is not None and rate >= cfg["fail_rate_pct"] and failed >= 3):
                usual_fail = e.get("fail_usual")
                if usual_fail is not None and failed <= max(2 * usual_fail, usual_fail + cfg["fail_min"]) \
                        and (rate is None or rate < cfg["fail_rate_pct"]):
                    continue        # failing as much as it always does: shown in the failures section only
                sample = samples.get(e["id"])
                add("critical" if env == "prod" and (failed >= 10 * cfg["fail_min"] or (rate or 0) >= 50) else
                    "warning", "failures", env,
                    "{} failed jobs: {}".format(fmt_int(failed), clip(e["name"], 70)),
                    "{}{}".format("{}% of {} jobs. ".format(fmt_num(rate), fmt_int(jobs)) if rate is not None else "",
                                  ("Latest error: " + clip(sample["error"], 160)) if sample else ""),
                    failed, usual_fail, ctx.recipe_url(e["id"]), weight=failed / float(cfg["fail_min"]))
        # recipes that stopped
        lc = life[env]
        for e in lc.quota:
            add("critical", "stopped_error", env, "Stopped by Workato ({}): {}".format(
                STOP_ERRORS.get(e["stop_cause"], e["stop_cause"]), clip(e["name"], 70)),
                "{} · stopped {}".format(label, stamp(e["stopped_at"], ctx.tz)), url=ctx.recipe_url(e["id"]),
                weight=10)
        quota_ids = {e["id"] for e in lc.quota}
        for e in lc.stopped:
            if e["id"] in quota_ids:
                continue
            add("warning" if env == "prod" else "info", "stopped", env, "Recipe stopped: " + clip(e["name"], 80),
                "{} · was running at the last snapshot".format(label), url=ctx.recipe_url(e["id"]), weight=2)
        for d in lc.deleted:
            if env == "prod":
                add("warning", "deleted", env, "Recipe deleted: " + clip(d["name"], 80),
                    "{} · id {} · it had used {} tasks".format(label, d["id"], fmt_int(d["tasks"])), weight=1)
        # connections: newly broken ones are flagged; ones already broken at the last snapshot are one info line
        known_bad = a.prev_bad_connections
        still = []
        for c in bad_connections(a.connections):
            if known_bad is not None and text_of(c.get("id")) in known_bad:
                still.append(c)
                continue
            lost = text_of(c.get("authorization_status")).lower() in ("success", "authorized", "")
            add(("critical" if env == "prod" else "warning") if known_bad is not None else "warning", "connection",
                env, "Connection {}: {} ({})".format("lost" if lost else "not authorized", clip(c.get("name"), 60),
                                                     text_of(c.get("application"))),
                clip(scrub(c.get("authorization_error") or c.get("connection_lost_reason") or "", True), 160),
                weight=5)
        if still:
            add("info", "connection_known", env, "{} still not authorized: {}".format(
                plural(len(still), "connection"), ", ".join(clip(c.get("name"), 40) for c in still[:5])),
                "{} · already broken at the last snapshot".format(label))
    # genies
    for g in genies:
        if g["prev_state"] and g["prev_state"] != g["state"] and g["state"] != "started":
            add("warning", "genie_stopped", g["env"], "Genie {}: {}".format(g["state"] or "changed", g["name"]),
                "{} · was {} at the last snapshot".format(ENV_LABELS[g["env"]], g["prev_state"]),
                url=ctx.genie_url(g["id"]), weight=2)
        if spike(g["calls_today"], g["calls_usual"], [], cfg["genie_spike_ratio"], cfg["genie_min_calls"], 0):
            add("warning", "genie_spike", g["env"],
                "Genie busy: {} had {} skill calls ({}x usual)".format(
                    g["name"], fmt_int(g["calls_today"]), fmt_num(g["calls_today"] / max(g["calls_usual"], 1.0))),
                "{} · usual day {}".format(ENV_LABELS[g["env"]], fmt_int(g["calls_usual"])), g["calls_today"],
                g["calls_usual"], ctx.genie_url(g["id"]), weight=g["calls_today"] / max(g["calls_usual"], 1.0))
        if g["credits_yesterday"] and spike(g["credits_yesterday"], g["credits_usual"], [], cfg["genie_spike_ratio"],
                                            cfg["genie_min_calls"], 0):
            add("warning", "genie_credits", g["env"], "Genie credits up: {} used {} credits ({}x usual)".format(
                g["name"], fmt_num(g["credits_yesterday"]),
                fmt_num(g["credits_yesterday"] / max(g["credits_usual"], 1.0))),
                url=ctx.genie_url(g["id"]), weight=3)
    # credits
    if credits is not None:
        if credits.limit and credits.projected is not None:
            share = credits.projected * 100.0 / credits.limit
            if share >= 100:
                add("critical", "credit_pace", "", "Credits will run out before the billing period ends",
                    "Projected {} of {} purchased ({}%) at the last 4 weeks' pace".format(
                        fmt_compact(credits.projected), fmt_compact(credits.limit), fmt_num(share)),
                    credits.projected, credits.limit, cfg["billing_url"], weight=share / 10)
            elif share >= cfg["credit_warn_pct"]:
                add("warning", "credit_pace", "", "Credits are on course for {}% of the purchase".format(fmt_num(share)),
                    "Projected {} of {} purchased".format(fmt_compact(credits.projected), fmt_compact(credits.limit)),
                    credits.projected, credits.limit, cfg["billing_url"], weight=share / 20)
        if credits.yesterday and credits.week_avg and credits.yesterday >= cfg["total_spike_ratio"] * credits.week_avg:
            add("warning", "credit_day", "", "{} credits used yesterday, {}x the 7-day average".format(
                fmt_int(credits.yesterday), fmt_num(credits.yesterday / credits.week_avg)),
                "7-day average: {}".format(fmt_int(credits.week_avg)), credits.yesterday, credits.week_avg,
                cfg["billing_url"], weight=credits.yesterday / credits.week_avg)
    if not cfg["dev_anomalies"]:
        out = [x for x in out if x["env"] != "dev"]         # dev_anomalies = no: nothing is flagged for dev
    ignore = [w.lower() for w in split_list(ctx.extra.get("ignore_recipes") or [])]
    if ignore:
        out = [x for x in out if not any(w in x["title"].lower() or w in x["url"] for w in ignore)]
    out.sort(key=lambda x: (SEVERITY[x["severity"]][0], -x["weight"]))
    return out


# ------------------------------------------------------------------------- render

# Layout: the account-wide part first (header, tiles, credits), then one block per environment, each opened by a
# coloured banner: everything about Production, then the Development banner and everything about Development.
# No table mixes the two. Every section has its own colour (heading band, table header, bars).

# One hue per category, and neighbours in the report are far apart on the colour wheel: rose, orange, teal, violet,
# blue, pink, gold, cyan, green.
SECTION_COLORS = {"anomalies": "#E11D48", "credits": "#9333EA", "trend": "#2563EB", "weekly": "#0891B2",
                  "changes": "#0D9488", "tasks": "#EA580C", "month": "#CA8A04", "genies": "#DB2777",
                  "failures": "#DC2626", "lifecycle": "#7C3AED", "connections": "#0284C7",
                  "inventory": "#059669", "assets": "#9333EA"}
ENV_THEME = {"prod": ("#0056D2", "#6D28D9"), "dev": ("#0F766E", "#0369A1")}     # banner gradient, from -> to
HERO_THEME = ("#0056D2", "#7C3AED")
# The banners (hero and environment) have their own colours so the charts and tags keep ENV_THEME.
# dark: a medium blue to violet (softer than the old 0056D2 to 6D28D9). light: a cool slate gradient, a hue none of the
# sections below use. Each is (from, to, small label, title, subtitle).
BANNER_DARK = {"hero": ("#2F6BDB", "#7A5AE0", "#DCE6FF", "#FFFFFF", "#E8EEFF"),
               "prod": ("#2F6BDB", "#7A5AE0", "#DCE6FF", "#FFFFFF", "#E8EEFF"),
               "dev": ("#2A8C84", "#2F7FB8", "#D5F0EC", "#FFFFFF", "#E3F5F2")}
BANNER_LIGHT = {"hero": ("#F1F3F8", "#DDE2EE", "#475569", "#1E293B", "#64748B"),
                "prod": ("#F1F3F8", "#DDE2EE", "#475569", "#1E293B", "#64748B"),
                "dev": ("#EEF4F3", "#D6E4E1", "#3F6560", "#1B3D39", "#5B7773")}


def banner_theme(cfg, env):
    return (BANNER_DARK if cfg["banner_style"] == "dark" else BANNER_LIGHT).get(env) or BANNER_LIGHT["hero"]


def banner_style(c1, c2):
    return "background:{c1};background-image:linear-gradient(120deg,{c1},{c2})".format(c1=c1, c2=c2)
PALETTE = ("#2563EB", "#7C3AED", "#DB2777", "#EA580C", "#0D9488", "#CA8A04", "#0891B2", "#9333EA", "#059669",
           "#E11D48")
SPIKE_BAR = "#F0A3AE"          # a soft rose: a spike day should catch the eye without shouting


def mix(c1, c2, t):
    """c1 moved t of the way to c2 (both #RRGGBB)."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02X}{:02X}{:02X}".format(*[int(round(x + (y - x) * t)) for x, y in zip(a, b)])


def tint(color, t=0.9):
    return mix(color, "#FFFFFF", t)


def shade(color, t=0.35):
    return mix(color, "#000000", t)


def chart_tones(env):
    """The soft tones of a daily chart: (over the average, under it, today, panel behind). All pastel except today,
    so the bars read as one calm shape with the odd day a little deeper."""
    c1 = ENV_THEME[env][0]
    return tint(c1, 0.45), tint(c1, 0.72), mix(c1, "#FFFFFF", 0.1), tint(c1, 0.94)


def chart_css():
    """Bar tones of the daily charts as classes (u = over the average, d = under, t = today), one set per
    environment, so a 120-day chart stays small."""
    out = []
    for env in ENV_THEME:
        k = env[0]
        u, d, t, _ = chart_tones(env)
        out.append(".{k}u{{background:{u}}}.{k}d{{background:{d}}}.{k}t{{background:{t}}}".format(k=k, u=u, d=d, t=t))
    out.append(".xs{background:%s}" % SPIKE_BAR)
    return "".join(out)


CSS = """
body{margin:0;padding:0;background:%(page)s}
table{border-collapse:collapse}
td,th,div{font-family:%(font)s}
.bar{font-size:0;line-height:0}
.g th{font-size:10px;font-weight:800;letter-spacing:.03em;text-transform:uppercase;padding:8px;text-align:center}
.g td{font-size:12px;color:%(ink)s;padding:6px 7px;border-bottom:1px solid #EEF2F6;vertical-align:middle}
.g tr:nth-child(even) td{background:#FAFBFD}
.n{text-align:right;white-space:nowrap}
.c{text-align:center}
.mut{color:%(muted)s;font-size:11px}
a{color:%(blue)s;text-decoration:none}
.v{padding:0 1px 0 0;vertical-align:bottom}
.s,.k{font-size:0;line-height:0}
.k{border-radius:2px 2px 0 0}
.pl{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;white-space:nowrap}
.sq{display:inline-block;width:10px;height:10px;border-radius:3px;vertical-align:middle}
""" % {"page": PAGE, "font": FONT, "ink": INK, "muted": MUTED, "blue": BLUE} + chart_css()


def table(inner, style="", attrs=""):
    return '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"{}{}>{}</table>'.format(
        ' style="{}"'.format(style) if style else "", attrs, inner)


def pill(text, fg, bg):
    return '<span class="pl" style="background:{};color:{}">{}</span>'.format(bg, fg, esc(text))


def link(label, url, color=""):
    url = safe_url(url)
    if not url:
        return esc(label)
    return '<a href="{}"{}>{}</a>'.format(esc(url), ' style="color:{}"'.format(color) if color else "", esc(label))


def env_tag(env):
    c1 = ENV_THEME.get(env, (MUTED,))[0]
    return pill(env.upper(), "#FFFFFF", c1) if env else ""


def box(color, inner, plain=False):
    """A light container for one category: a pale tint of its colour, a hairline in a deeper tint, rounded.
    plain = no fill (the hairline stays)."""
    return ('<div style="background:{bg};border:1px solid {bd};border-radius:12px;padding:6px">{inner}</div>'
            ).format(bg="#FFFFFF" if plain else tint(color, 0.94), bd=tint(color, 0.8), inner=inner)


def section(title, body, right="", color=BLUE, env=None, plain=False):
    """A category in its own light container: a slim heading band on ONE line (the title in the colour, its small
    note beside it in brackets, the environment tag at the far right), then the body."""
    note = ' <span style="font-size:11px;font-weight:400;color:#475569">({})</span>'.format(right) if right else ""
    head = table('<tr><td style="background:{t};border-radius:8px;padding:7px 12px">'
                 '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                 '<td style="font-size:14px;font-weight:700;color:{d}">{title}{note}</td>'
                 '<td align="right" valign="middle" style="white-space:nowrap;padding-left:8px">{tag}</td></tr></table>'
                 '</td></tr>'.format(t=tint(color, 0.8), d=shade(color, 0.3), title=esc(title), note=note,
                                     tag=env_tag(env)))
    return '<tr><td style="padding:10px 0 0 0">{}</td></tr>'.format(
        box(color, head + '<div style="height:6px;font-size:0;line-height:0">&nbsp;</div>' + body, plain))


GRID_LINE = "#EEF2F6"                     # the very light line between cells, and under each row
HEAD_DEEPER = 0.10                        # header separators: the header colour, this much deeper (never black)


def edge(cell, css):
    """The same <td> or <th> with css put first in its style (inline, so it survives a client that drops <style>)."""
    m = re.match(r"<(td|th)\b([^>]*)>", cell)
    if not m:
        return cell
    attrs = m.group(2)
    if 'style="' in attrs:
        attrs = attrs.replace('style="', 'style="' + css, 1)
    else:
        attrs += ' style="{}"'.format(css)
    return "<{}{}>{}".format(m.group(1), attrs, cell[m.end():])


CORNER = 9           # px: the table's own radius (10) less its 1px border, so the corner cells follow the frame


def grid(headers, rows, widths=None, color=BLUE):
    """A table with a coloured header row, hairlines between the columns, and rounded corners like the box around it.
    Gmail ignores border-radius on a table with collapsed borders, so the table uses separate borders and the four
    corner cells carry their own radius."""
    widths = widths or [""] * len(headers)
    style = ' style="background:{};color:{}"'.format(tint(color, 0.82), shade(color, 0.4))
    head_line = shade(tint(color, 0.82), HEAD_DEEPER)
    last_h = len(headers) - 1
    head = "".join(edge('<th{}{}>{}</th>'.format(' width="{}%"'.format(w) if w else "", style, h),
                        ("border-left:1px solid {};".format(head_line) if i else "") +
                        ("border-top-left-radius:{}px;".format(CORNER) if i == 0 else "") +
                        ("border-top-right-radius:{}px;".format(CORNER) if i == last_h else ""))
                   for i, (h, w) in enumerate(zip(headers, widths)))
    out = []
    for n, r in enumerate(rows):
        last_row, cells = n == len(rows) - 1, []
        for j, cell in enumerate(r):
            css = "border-left:1px solid {};".format(GRID_LINE) if j else ""
            if last_row:
                css += "border-bottom:0;"
                css += "border-bottom-left-radius:{}px;".format(CORNER) if j == 0 else ""
                css += "border-bottom-right-radius:{}px;".format(CORNER) if j == len(r) - 1 else ""
            cells.append(edge(cell, css) if css else cell)
        out.append("<tr>{}</tr>".format("".join(cells)))
    return ('<table role="presentation" class="g" width="100%" cellpadding="0" cellspacing="0" style="background:#FFFFFF;'
            'border:1px solid {};border-radius:10px;border-collapse:separate;border-spacing:0"><tr>{}</tr>{}</table>'
            ).format(tint(color, 0.75), head, "".join(out))


def td(html, cls="", style=""):
    return '<td{}{}>{}</td>'.format(' class="{}"'.format(cls) if cls else "",
                                     ' style="{}"'.format(style) if style else "", html)


def note_box(text, fg=MUTED, bg=SOFT):
    return table('<tr><td style="background:{};border-radius:10px;padding:10px 12px;font-size:12px;color:{}">{}'
                 '</td></tr>'.format(bg, fg, text))


def change_pill(value):
    """Tasks up a lot = red, down = green, small moves grey."""
    if value is None:
        return '<span class="mut">–</span>'
    if abs(value) < 0.5:
        return pill("0%", MUTED, PANEL)
    up = value > 0
    text = "{} {}%".format("▲" if up else "▼", ">999" if abs(value) > 999 else fmt_num(abs(value)))
    if up and value > 10:
        return pill(text, BAD, BAD_SOFT)
    if up:
        return pill(text, WARN, WARN_SOFT)
    return pill(text, GOOD, GOOD_SOFT)


def change_cell(value):
    return td(change_pill(value), "n")


def legend(items):
    return '<div style="text-align:center;padding-top:4px">{}</div>'.format("&nbsp;&nbsp;&nbsp;".join(
        '<span class="sq" style="background:{}"></span> <span class="mut">{}</span>'.format(c, esc(label))
        for c, label in items))


LONG_CHART = 120     # a daily chart with more days than this is drawn lean (see vchart)
LOG_RATIO = 15       # the top day at this many times the median day switches the chart to a log scale


def needs_log(values):
    """True when the biggest day is so far over the typical day that a straight scale flattens every other bar."""
    known = [v for v in values if v]
    if len(known) < 3:
        return False
    return max(known) >= LOG_RATIO * max(1.0, median(known))


def vchart(points, height, env, avg=None, highlight=None, label_every=7, spike=None, log=False, span=820,
           panel=None):
    """Column chart as table cells: points = [(date, value)], span = px across. Bars over the average are in full
    colour, under it lighter, today darkest, and days over spike x the average in red. log = a log scale.
    Lean on purpose: one cell and one div a bar (the colour already says over or under the average, so there is no
    dashed line), so 120 days cost ~10 KB and the email stays under
    Gmail's ~102 KB clip."""
    if not points:
        return ""
    k = env[0]
    peak = max([v or 0 for _, v in points] + [avg or 0, 1])

    def px(v):
        v = max(0.0, v or 0.0)
        if log:
            return int(round(math.log10(1 + v) * height / math.log10(1 + peak)))
        return int(round(v * height / peak))
    n = len(points)
    est = span / float(n)                   # about how many px a bar gets: only used to space the date labels
    label_every = max(label_every, int(math.ceil(46.0 / max(1.0, est))))     # a date label needs ~46px
    if n > LONG_CHART:
        label_every = max(label_every, 28 if n > 200 else 14)
    pct = "{:.3f}".format(100.0 / n)
    # The table is as wide as its panel and every bar is an equal share of it, so the bars fill the whole panel on any
    # screen; a 1px right padding is the gap between bars.
    cells = []
    for day, value in points:
        bar = px(value)
        bar = max(bar, 1) if value else 0
        if day == highlight:
            tone = k + "t"
        elif avg and spike and value and value >= spike * avg:
            tone = "xs"
        elif avg and value and value >= avg:
            tone = k + "u"
        else:
            tone = k + "d"
        cells.append('<td width="{}%" valign="bottom" style="padding:0 1px 0 0" title="{}: {}">{}</td>'.format(
            pct, iso_day(day), fmt_int(value) if value is not None else "no record",
            '<div class="k {}" style="height:{}px"></div>'.format(tone, bar) if bar else ""))
    labels = []
    for i, (day, _) in enumerate(points):
        if i % label_every == 0:
            labels.append('<td colspan="{}" class="mut" style="font-size:9px;padding-top:3px;white-space:nowrap;'
                          'overflow:hidden">{}</td>'.format(min(label_every, n - i), esc(short_day(day))))
    over_c, under_c, today_c, own_panel = chart_tones(env)
    panel = panel or own_panel
    keys = [(over_c, "over the average"), (under_c, "under it"), (today_c, "today")]
    if spike and avg:
        keys.append((SPIKE_BAR, "over {}x".format(fmt_num(spike))))
    return ('<div style="background:{p};border-radius:10px;padding:8px 10px 4px"><table role="presentation" '
            'width="100%" cellpadding="0" cellspacing="0" style="table-layout:fixed;width:100%"><tr>{c}</tr><tr>{l}'
            '</tr></table></div>{k}').format(p=panel, c="".join(cells), l="".join(labels), k=legend(keys))


def stacked_chart(columns, height, order, colors, labels, value_on_top=False):
    """Stacked columns: columns = [(label, {key: value})]."""
    if not columns:
        return note_box("No data yet.")
    peak = max([sum(v.values()) for _, v in columns] + [1])
    width = max(6, min(34, int(560 / max(1, len(columns))) - 4))
    cells = []
    for label, values in columns:
        total = sum(values.values())
        top = ('<div style="font-size:9px;font-weight:700;color:#475569;text-align:center;white-space:nowrap">{}</div>'
               .format(fmt_compact(total)) if value_on_top and total else "")
        parts = [top, '<div style="height:{}px;font-size:0;line-height:0"></div>'.format(
            height - int(round(total * height / peak)))]
        for key in order:
            h = int(round(values.get(key, 0) * height / peak))
            if h > 0:
                parts.append('<div style="height:{}px;background:{};border-radius:3px 3px 0 0;font-size:0;'
                             'line-height:0"></div>'.format(h, colors[key]))
        cells.append('<td valign="bottom" title="{}: {}" style="padding:0 2px;width:{}px">{}</td>'.format(
            esc(label), fmt_int(total), width, "".join(parts)))
    every = max(1, len(columns) // 8)
    lab = []
    for i, (label, _) in enumerate(columns):
        if i % every == 0:
            lab.append('<td colspan="{}" class="mut" style="font-size:10px;padding-top:3px;white-space:nowrap">{}'
                       '</td>'.format(min(every, len(columns) - i), esc(label)))
    keys = legend([(colors[k], labels.get(k, k)) for k in order]) if len(order) > 1 else ""
    return ('<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 auto"><tr>{}</tr><tr>{}</tr>'
            '</table>{}').format("".join(cells), "".join(lab), keys)


def hbar(share, color, width=120, height=8):
    """A thin bar: one div, inline styles only (Gmail may drop the <style> block, and a cell holding &nbsp; then
    grows to a full text line). No empty track behind it; a value too small to see still gets 2px."""
    share = max(0.0, min(1.0, share or 0.0))
    fill = int(round(share * width))
    if share > 0:
        fill = max(fill, 2)
    if not fill:
        return ""
    return ('<div style="width:{}px;height:{}px;background:{};border-radius:2px;font-size:0;line-height:0">'
            '</div>').format(fill, height, color)


def spark(values, color, track, height=26):
    """Little bars for a tile: the last value in full colour."""
    peak = max([v or 0 for v in values] + [1])
    cells = []
    for i, v in enumerate(values):
        h = max(2, int(round(height * (v or 0) / float(peak)))) if v else 1
        c = (color if i == len(values) - 1 else mix(color, track, 0.45)) if v else track
        cells.append('<td valign="bottom" style="padding:0 1px"><div style="width:5px;height:{}px;font-size:0;'
                     'line-height:0;background:{};border-radius:1px"></div></td>'.format(h, c))
    return ('<table role="presentation" cellpadding="0" cellspacing="0" style="margin-top:6px;height:{}px"><tr>{}'
            '</tr></table>').format(height, "".join(cells))


def tile(label, value, sub, color, extra="", width=25):
    return ('<td valign="top" width="{w}%" style="padding:5px">{inner}</td>').format(w=width, inner=table(
        '<tr><td style="background:{t};border-top:4px solid {c};border-radius:12px;padding:12px 14px">'
        '<div style="font-size:11px;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:{d}">{label}'
        '</div><div style="font-size:21px;font-weight:800;color:{d};padding:3px 0 1px">{value}</div>'
        '<div style="font-size:12px;color:#475569">{sub}</div>{extra}</td></tr>'.format(
            t=tint(color, 0.9), c=color, d=shade(color, 0.35), label=esc(label), value=value, sub=sub, extra=extra)))


def tile_rows(tiles, per_row=4):
    rows = ["".join(tiles[i:i + per_row]) for i in range(0, len(tiles), per_row)]
    return table("".join("<tr>{}</tr>".format(r) for r in rows))


def vs_usual(today, usual):
    if today is None:
        return "no baseline yet"
    if not usual:
        return "usual day not known yet"
    ratio = today / float(usual)
    tone = BAD if ratio >= 1.5 else (WARN if ratio >= 1.2 else (GOOD if ratio <= 0.8 else MUTED))
    return '<span style="color:{};font-weight:700">{}x</span> its usual {}'.format(tone, fmt_num(ratio), fmt_int(usual))


def rank(i, color):
    return ('<span style="display:inline-block;width:22px;height:22px;line-height:22px;border-radius:11px;'
            'background:{};color:#FFFFFF;font-size:11px;font-weight:800;text-align:center">{}</span>').format(color, i)


def app_pill(name):
    name = name or "–"
    color = PALETTE[sum(ord(ch) for ch in name) % len(PALETTE)]
    return pill(clip(name, 28), shade(color, 0.3), tint(color, 0.86))


def env_anomalies(m, env):
    if env is None:
        return [x for x in m.anomalies if not x["env"] or x["env"] not in m.analyses]
    return [x for x in m.anomalies if x["env"] == env]


BOX_COLORS = ("#2563EB", "#059669", "#D97706", "#9333EA")    # the light boxes in a banner: tasks, recipes, flags, genies


def env_banner(ctx, m, a):
    """The coloured bar that opens an environment's part: its name, the status badge, and light boxes, each in its own
    colour. A box with nothing to say is left out."""
    dark = ctx.cfg["banner_style"] == "dark"
    c1, c2, light, title_c, _ = banner_theme(ctx.cfg, a.env)
    flagged = env_anomalies(m, a.env)
    crit = sum(1 for x in flagged if x["severity"] == "critical")
    warn = sum(1 for x in flagged if x["severity"] == "warning")
    pbg = "#FFFFFF" if dark else None
    badge = (pill("{} critical".format(crit), BAD, pbg or BAD_SOFT) if crit else
             pill("{} to review".format(warn), WARN, pbg or WARN_SOFT) if warn else
             pill("All clear", GOOD, pbg or GOOD_SOFT))
    if a.env == "dev" and not ctx.cfg["dev_anomalies"]:
        badge = ""          # nothing is checked for dev, so "all clear" would say too much
    start = ctx.today - timedelta(days=13)
    last14 = [a.daily.get(start + timedelta(days=i)) for i in range(14)]

    def box(label, value, sub, color, extra=""):
        return ('<div style="font-size:10px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{d}">{l}'
                '</div><div style="font-size:18px;font-weight:800;color:{d};padding:2px 0">{v}</div>'
                '<div style="font-size:11px;color:#475569">{s}</div>{x}').format(
            d=shade(color, 0.35), l=esc(label), v=value, s=sub, x=extra), color

    def frame(content, color, stretch):
        """The first and the last box are cells themselves (colour, corners, padding), so they are as tall as the
        taller of the two. A box in between keeps its own height: a small box inside a plain cell."""
        bg = tint(color, 0.9) if dark else "#FFFFFF"
        if stretch:
            return '<td valign="top" style="background:{};border-radius:10px;padding:10px 12px">{}</td>'.format(
                bg, content)
        return '<td valign="top">{}</td>'.format(table(
            '<tr><td style="background:{};border-radius:10px;padding:10px 12px">{}</td></tr>'.format(bg, content)))
    boxes = []
    if a.tasks_today is not None:
        bits = []
        if a.tasks_yesterday is not None:
            bits.append("yesterday {}".format(fmt_int(a.tasks_yesterday)))
        if a.tasks_usual:
            bits.append("usual {}".format(fmt_int(a.tasks_usual)))
        boxes.append(box("Tasks today", fmt_int(a.tasks_today), esc(" · ".join(bits)), BOX_COLORS[0],
                         spark(last14, BOX_COLORS[0], tint(BOX_COLORS[0], 0.75), 22) if any(last14) else ""))
    boxes.append(box("Recipes running", fmt_int(a.running), "of {} · {} ran today".format(
        fmt_int(a.recipes), fmt_int(a.ran_today)), BOX_COLORS[1]))
    if flagged:
        boxes.append(box("Flagged", fmt_int(len(flagged)), "{} critical".format(crit) if crit else
                         plural(warn, "warning"), BOX_COLORS[2]))
    genies = [g for g in m.genies if g["env"] == a.env]
    counted = [g for g in genies if g["conv_now"] is not None]
    calls = [g["calls_today"] for g in genies if g["calls_today"] is not None]
    if counted:
        now_n, prev_n = sum(g["conv_now"] for g in counted), sum(g["conv_prev"] for g in counted)
        plus = "+" if any(g["conv_more"] for g in counted) else ""
        busiest = max(counted, key=lambda g: g["conv_now"])
        sub = "last 24 h · before {}".format(fmt_int(prev_n))
        if busiest["conv_now"]:
            sub += " · most: {} ({})".format(esc(clip(busiest["name"], 22)), fmt_int(busiest["conv_now"]))
        boxes.append(box("Genie conversations", fmt_int(now_n) + plus, sub, BOX_COLORS[3]))
    elif calls:
        boxes.append(box("Genie skill calls", fmt_int(sum(calls)), "{} genies".format(len(genies)), BOX_COLORS[3]))
    boxes = [frame(c, col, i in (0, len(boxes) - 1)) for i, (c, col) in enumerate(boxes)]
    width = 100 // len(boxes)
    boxes = [b.replace('<td valign="top" ', '<td valign="top" width="{}%" '.format(width), 1) for b in boxes]
    return ('<tr><td style="padding:20px 0 0 0">{}</td></tr>').format(table(
        '<tr><td style="padding:12px 18px 2px">{head}</td></tr><tr><td style="padding:0 8px 6px">{boxes}</td></tr>'
        .format(head=table('<tr><td><div style="font-size:11px;font-weight:700;letter-spacing:.22em;color:{l}">'
                           'ENVIRONMENT</div><div style="font-size:22px;font-weight:800;color:{w};letter-spacing:'
                           '-.5px">{n}</div></td><td align="right" valign="top">{b}</td></tr>'.format(
                               l=light, w=title_c, n=esc(a.label), b=badge)),
                boxes='<table role="presentation" width="100%" cellpadding="0" cellspacing="8" style="border-collapse:separate;'
                      'border-spacing:8px"><tr>{}</tr></table>'.format("".join(boxes))),
        style=banner_style(c1, c2) + ";border-radius:16px", attrs=' bgcolor="{}"'.format(c1)))


# --- sections. Each takes env: None for the account-wide part, else the environment whose part is being drawn.


def sec_hero(ctx, m, lim, env=None):
    """A thin banner: the logo, then one slim bar with the title and the status. No date and no summary sentence (the
    tiles and charts below say it). A greeting and an intro are drawn only when the inputs are filled."""
    if env is not None:
        return ""
    cfg = ctx.cfg
    crit = sum(1 for a in m.anomalies if a["severity"] == "critical")
    warn = sum(1 for a in m.anomalies if a["severity"] == "warning")
    dark = cfg["banner_style"] == "dark"
    if crit:
        badge = pill("{} critical · {} to review".format(crit, crit + warn), BAD, "#FFFFFF" if dark else BAD_SOFT)
    elif warn:
        badge = pill("{} to review".format(warn), WARN, "#FFFFFF" if dark else WARN_SOFT)
    else:
        badge = pill("All clear", GOOD, "#FFFFFF" if dark else GOOD_SOFT)
    logo = ('<img src="{}" alt="logo" height="36" style="display:block;margin:0 auto;border:0">'.format(
        esc(cfg["logo_url"])) if safe_url(cfg["logo_url"]) else
        '<div style="font-size:34px;font-weight:800;color:{};letter-spacing:-1px">coursera</div>'.format(BLUE))
    note = ('<div style="padding-top:12px">{}</div>'.format(note_box(cfg["note"], INFO, INFO_SOFT))
            if cfg["note"] else "")
    c1, c2, lab_c, title_c, sub_c = banner_theme(cfg, "hero")
    sub = '<div style="font-size:12px;color:{}">{}</div>'.format(sub_c, esc(cfg["subtitle"])) if cfg["subtitle"] else ""
    banner = table(
        '<tr><td style="padding:9px 16px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
        '<tr><td><div style="font-size:10px;font-weight:700;letter-spacing:.22em;color:{lab}">DAILY HEALTH REPORT'
        '</div><div style="font-size:18px;font-weight:800;color:{ttl};padding-top:1px">{t}</div>{s}</td>'
        '<td align="right" valign="middle">{b}</td></tr></table></td></tr>'.format(
            lab=lab_c, ttl=title_c, t=esc(cfg["title"]), s=sub, b=badge),
        style=banner_style(c1, c2) + ";border-radius:14px", attrs=' bgcolor="{}"'.format(c1))
    intro = ""
    if cfg["greeting"] or cfg["intro"]:
        intro = '<tr><td style="padding:12px 0 0 0">{}{}</td></tr>'.format(
            '<div style="font-size:13px;color:{}">{}</div>'.format(INK, esc(cfg["greeting"])) if cfg["greeting"] else "",
            '<div style="font-size:13px;color:{};padding-top:8px">{}</div>'.format(INK, esc(cfg["intro"]))
            if cfg["intro"] else "")
    return ('<tr><td style="text-align:center;padding:2px 0 0 0">{logo}</td></tr>{intro}'
            '<tr><td style="padding:8px 0 0 0">{banner}{note}</td></tr>').format(
        logo=logo, intro=intro, banner=banner, note=note)


def sec_kpis(ctx, m, lim, env=None):
    """Account-wide tiles. Each environment's own numbers are in its banner."""
    if env is not None:
        return ""
    crit = sum(1 for a in m.anomalies if a["severity"] == "critical")
    warn = sum(1 for a in m.anomalies if a["severity"] == "warning")
    info = len(m.anomalies) - crit - warn
    counts = " · ".join(plural(n, w) for n, w in ((crit, "critical"), (warn, "warning"), (info, "info")) if n)
    tiles = [tile("Flagged today", fmt_int(len(m.anomalies)), counts or "nothing unusual",
                  SECTION_COLORS["anomalies"] if m.anomalies else "#059669")]
    c = m.credits
    if c is not None and c.used is not None:
        tiles.append(tile("Credits used", fmt_compact(c.used), "{}% of {} purchased".format(
            fmt_num(c.used_pct), fmt_compact(c.limit)) if c.used_pct is not None else "this billing period",
            SECTION_COLORS["credits"], hbar(c.used_pct / 100.0 if c.used_pct else 0, SECTION_COLORS["credits"], 110)
            if c.used_pct is not None else ""))
        recent = [sum(v.values()) for _, v in sorted(c.weeks.items())][-8:] if c.weeks else []
        tiles.append(tile("Credits yesterday", fmt_compact(c.yesterday), vs_usual(c.yesterday, c.week_avg).replace(
            "its usual", "the 7-day avg"), SECTION_COLORS["weekly"],
            spark(recent, SECTION_COLORS["weekly"], LINE) if recent else ""))
    tiles.append(tile("Recipes", fmt_int(sum(a.recipes for a in m.analyses.values())), "{} running".format(
        fmt_int(sum(a.running for a in m.analyses.values()))), SECTION_COLORS["inventory"]))
    if m.genies:
        live = sum(1 for g in m.genies if g["state"] == "started")
        tiles.append(tile("Genies", fmt_int(len(m.genies)), "{} started · {} skills".format(
            live, fmt_int(sum(g["skills"] or 0 for g in m.genies))), SECTION_COLORS["genies"]))
    per_row = len(tiles) if len(tiles) <= 5 else 4         # one row: four or five tiles side by side
    tiles = [t.replace('width="25%"', 'width="{}%"'.format(100 // per_row), 1) for t in tiles]
    return ('<tr><td style="padding:10px 0 0 0"><div class="mut" style="padding:0 6px 2px;letter-spacing:.12em;'
            'text-transform:uppercase;font-size:10px">Both environments</div>{}</td></tr>').format(
        tile_rows(tiles, per_row))


def sec_anomalies(ctx, m, lim, env=None):
    color = SECTION_COLORS["anomalies"]
    pool = env_anomalies(m, env)
    if not pool:
        return ""
    items = pool[: lim or 60]
    counts = " · ".join(plural(n, SEVERITY[sev][1].lower()) for sev in ("critical", "warning", "info")
                        for n in [sum(1 for x in pool if x["severity"] == sev)] if n)
    rows = []
    for x in items:
        _, label, fg, bg = SEVERITY[x["severity"]]
        title = link(x["title"], x["url"]) if x["url"] else esc(x["title"])
        rows.append([td(pill(label, fg, bg), "c"),
                     td('<div style="font-weight:600">{}</div><div class="mut">{}</div>'.format(
                         title, esc(x["detail"])))])
    more = len(pool) - len(items)
    table_html = grid(["Severity", "What"], rows, ["13", ""], color)
    if env:                    # under an environment banner the table needs no heading of its own: the banner says it
        note = '<div class="mut" style="padding-top:4px">{} more in html_full</div>'.format(more) if more else ""
        return '<tr><td style="padding:12px 0 0 0">{}</td></tr>'.format(box(color, table_html + note))
    return section("Account-wide anomalies", table_html,
                   "{}{}".format(counts, " · {} more in the full report".format(more) if more else ""), color)


def sec_credits(ctx, m, lim, env=None):
    if env is not None:
        return ""
    color = SECTION_COLORS["credits"]
    c = m.credits
    if c is None:
        return ""           # not readable (no usage privilege, or usage_api = no): the reason is in warnings
    used_share = (c.used / c.limit) if c.used is not None and c.limit else None
    bar = ""
    if used_share is not None:
        fill = int(round(min(1.0, used_share) * 100))
        mark = int(round((c.elapsed or 0) * 100))
        bar = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:8px"><tr>'
               '<td class="bar" bgcolor="{c}" style="width:{f}%;height:12px;background:{c};background-image:'
               'linear-gradient(90deg,{c},#DB2777);border-radius:6px 0 0 6px">&nbsp;</td>'
               '<td class="bar" style="width:{r}%;height:12px;background:{panel};border-radius:0 6px 6px 0">&nbsp;</td>'
               '</tr></table><div class="mut" style="padding-top:4px">{u}% used · {e}% of the billing period gone'
               '</div>').format(f=max(1, fill), r=max(1, 100 - fill), c=color, panel=tint(color, 0.85),
                                u=fmt_num(used_share * 100), e=mark)
    over = c.limit and c.projected and c.projected > c.limit
    head = table(
        '<tr><td valign="top" width="50%" style="padding:4px 8px 4px 0">{left}</td>'
        '<td valign="top" width="50%" style="padding:4px 0 4px 8px">{right}</td></tr>'.format(
            left=table('<tr><td style="background:{t};border-radius:12px;padding:12px 14px">'
                       '<div style="font-size:11px;font-weight:800;letter-spacing:.06em;text-transform:uppercase;'
                       'color:{d}">Credits used</div><div style="font-size:26px;font-weight:800;color:{d}">{used} '
                       '<span style="font-size:14px;font-weight:400">of {limit}</span></div>{bar}</td></tr>'.format(
                           t=tint(color, 0.9), d=shade(color, 0.35), used=fmt_compact(c.used),
                           limit=fmt_compact(c.limit) if c.limit else "–", bar=bar)),
            right=table('<tr><td style="background:{t};border-radius:12px;padding:12px 14px">'
                        '<div style="font-size:11px;font-weight:800;letter-spacing:.06em;text-transform:uppercase;'
                        'color:{d}">{plan}</div><div class="mut" style="padding-top:6px">Billing period: {start} – {end}'
                        '</div><div style="font-size:13px;padding-top:4px">Projected at period end: <b style="color:{pc}">'
                        '{proj}</b>{days}</div><div class="mut" style="padding-top:4px">Yesterday: {yday} · 7-day '
                        'average: {wavg} · 4-week average: {avg}</div></td></tr>'.format(
                            t=tint("#DB2777", 0.92), d=shade("#DB2777", 0.35), plan=esc(c.plan or "Platform plan"),
                            start=esc(c.start.strftime("%b %d, %Y") if c.start else "–"),
                            end=esc(c.end.strftime("%b %d, %Y") if c.end else "–"), proj=fmt_compact(c.projected),
                            pc=BAD if over else INK,
                            days=" ({} days left)".format(int(c.remaining_days)) if c.remaining_days is not None
                            else "", yday=fmt_int(c.yesterday), wavg=fmt_int(c.week_avg), avg=fmt_int(c.avg28)))))
    total = sum(c.by_type.values()) or 0.0
    rows = []
    for metric, credits in sorted(c.by_type.items(), key=lambda kv: -kv[1]):
        if not credits and not c.qty_by_type.get(metric):
            continue
        share = credits / total if total else 0.0
        mc = METRIC_COLORS.get(metric, FAINT)
        rows.append([td('<span class="sq" style="background:{}"></span> <b>{}</b>'.format(
                        mc, esc(METRIC_LABELS.get(metric, metric)))),
                     td(table('<tr><td>{}</td><td class="mut" style="padding-left:6px">{}%</td></tr>'.format(
                         hbar(share, mc), fmt_num(share * 100)), style="width:auto")),
                     td(fmt_compact(credits), "n"), td(fmt_int(c.qty_by_type.get(metric)), "n")])
    body = head + ('<div style="height:10px"></div>' + grid(["Usage type", "Share of credits", "Credits used",
                                                             "Quantity"], rows, ["30", "35", "17", "18"], color)
                   if rows else "")
    if c.prepaid:
        body += '<div class="mut" style="padding-top:4px">Includes {} prepaid credits (seats, storage).</div>'.format(
            fmt_compact(c.prepaid))
    if ctx.cfg["billing_url"]:
        body += '<div style="padding-top:6px">{}</div>'.format(link("Open billing and usage", ctx.cfg["billing_url"]))
    return section("Credits · current billing period", body, "", color)


def sec_trend(ctx, m, lim, env=None):
    """The team's main metric: tasks per day for production and development in one light container, each chart under
    a one-line caption, on a white panel so the bars sit calmly on the container's tint."""
    if env is not None:
        return ""
    color = SECTION_COLORS["trend"]
    days = ctx.cfg["trend_days"]
    start = ctx.today - timedelta(days=days - 1)
    parts = []
    for e in [x for x in ctx.cfg["env_list"] if x in m.analyses]:
        a = m.analyses[e]
        points = [(start + timedelta(days=i), a.daily.get(start + timedelta(days=i))) for i in range(days)]
        known = [v for _, v in points if v is not None]
        if not known:
            continue
        avg = mean(known)
        log = needs_log(known)
        peak_day = max((p for p in points if p[1] is not None), key=lambda p: p[1])
        caption = "average {} a day · peak {} on {} {} · {} of {} days recorded{}".format(
            fmt_int(avg), fmt_int(peak_day[1]), peak_day[0].strftime("%b"), peak_day[0].day, len(known), len(points),
            " · log scale, so quiet days stay visible next to the peak" if log else "")
        parts.append('<div style="padding:{}px 0 0 0"><div style="padding:0 4px 4px 4px;line-height:1.5">{} <span '
                     'style="font-size:13px;font-weight:700;color:{}">{}</span> <span class="mut">{}</span></div>{}</div>'
                     .format(0 if not parts else 8, env_tag(e), shade(color, 0.3), esc(a.label), esc(caption),
                             vchart(points, 110, e, avg, ctx.today, spike=ctx.cfg["total_spike_ratio"], log=log,
                                    span=ctx.cfg["max_width"] - 90, panel="#FFFFFF")))
    if not parts:
        return ""
    body = "".join(parts)
    return section("Task consumption trend · last {} days".format(days), body, "", color)


def sec_weekly(ctx, m, lim, env=None):
    color = SECTION_COLORS["weekly"]
    c = m.credits
    if c is not None and c.weeks:
        if env is not None:
            return ""
        order = [k for k in USAGE_METRICS if any(w.get(k) for w in c.weeks.values())]
        columns = [(d.strftime("%b %d"), c.weeks[d]) for d in sorted(c.weeks)]
        avg = mean([sum(v.values()) for _, v in columns[:-1]])
        return section("Credit usage per week, by usage type", stacked_chart(
            columns, 100, order, METRIC_COLORS, METRIC_LABELS, True),
            "average {} a week (the current week is partial)".format(fmt_int(avg)), color)
    a = m.analyses.get(env) if env else None
    if a is None:
        return ""
    weeks = {}
    for d, v in a.daily.items():
        if v is not None:
            monday = d - timedelta(days=d.weekday())
            weeks[monday] = weeks.get(monday, 0) + v
    if not weeks:
        return ""
    columns = [(d.strftime("%b %d"), {env: weeks[d]}) for d in sorted(weeks)][-14:]
    avg = mean([v[env] for _, v in columns[:-1]])
    return section("Tasks per week", stacked_chart(columns, 80, [env], {env: color}, ENV_LABELS, True),
                   "average {} a week · the current week is partial".format(fmt_int(avg)), color, env)


def sec_changes(ctx, m, lim, env=None):
    a = m.analyses.get(env) if env else None
    if a is None or env not in ctx.cfg["changes_env_list"]:
        return ""
    color = SECTION_COLORS["changes"]
    rows_all = m.changes[env]
    if not rows_all:
        return ""
    rows = []
    for e in rows_all[: lim or ctx.cfg["changes_n"]]:
        age = (ctx.now - e["created"]).days if e["created"] else None
        new = " " + pill("new", shade(color, 0.3), tint(color, 0.85)) if age is not None and age <= 1 else ""
        comment = '<div class="mut">{}</div>'.format(esc(clip(e["comment"], 120))) if e["comment"] else ""
        who = '<div class="mut">{}</div>'.format(esc(e["author"])) if e["author"] else ""
        rows.append([td(link(e["name"], ctx.recipe_url(e["id"])) + new + comment),
                     td(esc(stamp(e["updated"], ctx.tz)), style="white-space:nowrap"),
                     td(esc(stamp(e["created"], ctx.tz)), "mut", "white-space:nowrap"),
                     td("v{}".format(esc(e["version"])) + who)])
    body = grid(["Recipe", "Deployed ↓", "First deployed", "Version"], rows, ["48", "17", "17", "18"], color)
    return section("Deployed in {} · last day".format(a.label), body, plural(len(rows_all), "recipe"), color, env)


BAR_W = 40           # the longest bar in the today-against-yesterday column, px: short, so the row stays narrow


def pair_bars(today, yesterday, top, color):
    """Today's bar (colour) over yesterday's (grey), on one scale for the whole table, each with its number."""
    def line(value, tone, label):
        bar = hbar((value or 0) / float(top or 1), tone, BAR_W, 3)
        return ('<tr><td width="{}" style="width:{}px;padding:0;vertical-align:middle">{}</td><td style="padding:0 0 '
                '0 6px;font-size:11px;line-height:14px;text-align:right;white-space:nowrap;color:{}">{}</td></tr>'
                ).format(BAR_W, BAR_W, bar, MUTED if label == "y" else INK, fmt_int(value))
    return table(line(today, color, "t") + (line(yesterday, "#94A3B8", "y") if yesterday is not None else ""),
                 style="width:auto")


def task_table(ctx, m, lim, env):
    a = m.analyses.get(env)
    if a is None or a.tasks_today is None:
        return ""
    color = SECTION_COLORS["tasks"]
    floor = ctx.cfg["min_tasks"] if env == "prod" else ctx.cfg["dev_min_tasks"]
    rows_all = sorted((e for e in a.rows if e["today"] is not None and e["today"] > floor),
                      key=lambda e: -e["today"])
    if not rows_all:
        return ""
    shown = rows_all[: lim or ctx.cfg["top_n"]]
    flagged = {x["url"] for x in m.anomalies if x["env"] == env}
    top = max([e["today"] for e in shown] + [e["yesterday"] or 0 for e in shown] + [1])
    jobs = any(e["jobs_today"] is not None for e in shown)
    rows = []
    for e in shown:
        flag = " " + pill("flag", BAD, BAD_SOFT) if ctx.recipe_url(e["id"]) in flagged else ""
        new = " " + pill("new", INFO, INFO_SOFT) if e["new"] else ""
        row = [td(link(e["name"], ctx.recipe_url(e["id"])) + new + flag),
               td(pair_bars(e["today"], e["yesterday"], top, color)),
               change_cell(e["change"]), td(fmt_int(e["usual"]), "n mut")]
        if jobs:
            row.append(td(fmt_int(e["jobs_today"]), "n"))
        rows.append(row)
    headers = ["Recipe", "Today / yesterday", "Change", "Usual day"] + (["Jobs today"] if jobs else [])
    widths = ["46", "26", "14", "14"] if not jobs else ["42", "24", "12", "11", "11"]
    span = " · today covers {} days".format(a.span) if a.span > 1 else ""
    return section("Task usage today · recipes over {} tasks".format(fmt_int(floor)),
                   grid(headers, rows, widths, color) + legend([(color, "today"), ("#94A3B8", "yesterday")]),
                   "{} · {} tasks in all{}".format(plural(len(rows_all), "recipe"), fmt_int(a.tasks_today), span),
                   color, env)


def sec_tasks_prod(ctx, m, lim, env=None):
    return task_table(ctx, m, lim, "prod") if env == "prod" else ""


def sec_tasks_dev(ctx, m, lim, env=None):
    return task_table(ctx, m, lim, "dev") if env == "dev" else ""


def sec_month(ctx, m, lim, env=None):
    a = m.analyses.get(env) if env else None
    if a is None:
        return ""
    color = SECTION_COLORS["month"]
    top = sorted((e for e in a.rows if e["month"]), key=lambda e: -e["month"])[: ctx.cfg["month_top_n"]]
    if a.month_from is None or not top:
        return ""
    else:
        total = sum(e["month"] for e in a.rows if e["month"]) or 1
        body = grid(["#", "Recipe Name", "Status", "Tasks this month ↓", "Share", "Today"], [
            [td(rank(i + 1, PALETTE[i % len(PALETTE)]), "c"), td(link(e["name"], ctx.recipe_url(e["id"]))),
             td(pill("Running", GOOD, GOOD_SOFT) if e["running"] else pill("Stopped", MUTED, PANEL), "c"),
             td(fmt_int(e["month"]), "n"),
             td(table('<tr><td>{}</td><td class="mut" style="padding-left:6px">{}%</td></tr>'.format(
                 hbar(e["month"] / float(total), PALETTE[i % len(PALETTE)], 80), fmt_num(e["month"] * 100.0 / total)),
                 style="width:auto")),
             td(fmt_int(e["today"]), "n")] for i, e in enumerate(top)], ["6", "42", "11", "14", "18", "9"], color)
    right = "since {}".format(a.month_from.strftime("%b %d")) if a.month_from else ""
    return section("Top {} recipes by tasks this month".format(ctx.cfg["month_top_n"]), body, right, color, env)


GENIE_TONES = ("#2563EB", "#059669", "#EA580C", "#7C3AED", "#0891B2", "#CA8A04", "#E11D48", "#0D9488", "#9333EA",
               "#0284C7")      # one very light tint per card; the name keeps the same link colour on every card


def sec_genies(ctx, m, lim, env=None):
    """One card per genie, busiest first (conversations in the last 24 h, then skill calls), the top genies_n of them.
    Each card has its own very light tint; the name is the same link colour on all. Pills: green = started, amber = not."""
    if env is None or not ctx.cfg["include_genies"] or env not in m.analyses:
        return ""
    color = SECTION_COLORS["genies"]
    mine = [g for g in m.genies if g["env"] == env]
    if not mine:
        return ""
    ranked = sorted(mine, key=lambda g: (-(g["conv_now"] if g["conv_now"] is not None else -1),
                                         -(g["calls_today"] or 0), g["name"].lower()))
    shown = ranked[: lim or ctx.cfg["genies_n"]]
    cards, heights = [], []
    for i, g in enumerate(shown):
        tone = GENIE_TONES[i % len(GENIE_TONES)]
        state = pill("Started", GOOD, "#FFFFFF") if g["state"] == "started" else \
            pill(g["state"] or "unknown", WARN, "#FFFFFF")
        model = pill(clip(g["model"] or g["provider"] or "model ?", 22), MUTED, "#FFFFFF")
        top = ", ".join("{} ({})".format(clip(n.split("·")[-1].strip(), 30), c) for n, c in g["top_skills"] if c)

        def stat(label, value):
            return ('<td valign="top" style="padding-right:16px"><div style="font-size:16px;font-weight:700;'
                    'color:{}">{}</div><div style="font-size:10px;letter-spacing:.05em;text-transform:uppercase;'
                    'color:{};white-space:nowrap">{}</div></td>').format(INK, value, MUTED, label)
        stats = [stat("skills", fmt_int(g["skills"]))]
        if g["conv_now"] is not None:
            stats.append(stat("chats 24h", fmt_int(g["conv_now"]) + ("+" if g["conv_more"] else "")))
        if g["calls_today"] is not None:
            stats.append(stat("calls", fmt_int(g["calls_today"])))
        if m.credits is not None and g["credits_yesterday"] is not None:
            stats.append(stat("credits yday", fmt_num(g["credits_yesterday"])))
        usual = '<div class="mut" style="padding-top:4px">usual day {} calls{}</div>'.format(
            fmt_int(g["calls_usual"]), " · {} skill tasks".format(fmt_int(g["tasks_today"]))
            if g["tasks_today"] else "") if g["calls_usual"] is not None else ""
        # the cell is the card, so the cards of a row are as tall as the tallest; a common minimum height makes the
        # rows match too (a name takes about 22 characters a line)
        lines = max(1, int(math.ceil(len(g["name"]) / 22.0)))
        heights.append(112 + 19 * (lines - 1) + (18 if usual else 0) + (18 if top else 0))
        cards.append('<td valign="top" width="33%" style="background:{bg};border:1px solid {line};border-radius:10px;'
                     'padding:10px 12px;height:{{h}}px"><div style="font-size:13px;font-weight:600">{name}</div>'
                     '<div style="padding-top:6px">{state} {model}</div><table role="presentation" cellpadding="0" '
                     'cellspacing="0" style="margin-top:8px"><tr>{stats}</tr></table>{usual}{top}</td>'.format(
                         bg=tint(tone, 0.93), line=tint(tone, 0.78), name=link(g["name"], ctx.genie_url(g["id"])),
                         state=state, model=model, stats="".join(stats), usual=usual,
                         top='<div class="mut" style="padding-top:4px">{}</div>'.format(esc(top)) if top else ""))
    tall = max(heights or [0])
    cards = [c.replace("height:{h}px", "height:{}px".format(tall)) for c in cards]
    while len(cards) % 3:
        cards.append('<td width="33%"></td>')
    body = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="8" style="border-collapse:separate;'
            'border-spacing:8px">{}</table>').format(
        "".join("<tr>{}</tr>".format("".join(cards[i:i + 3])) for i in range(0, len(cards), 3)))
    started = sum(1 for g in mine if g["state"] == "started")
    right = "{}{} of {} started · busiest first, by conversations in the last 24 h".format(
        "top {} shown · ".format(len(shown)) if len(shown) < len(mine) else "", started, len(mine))
    return section("Genies", body, right, color, env, plain=True)


def sec_lifecycle(ctx, m, lim, env=None):
    """One row per kind of change (stopped, started, created, deleted): the kind on the left, its count, and on the
    right a small table inside the cell with one recipe per line in small text, each a link. Empty kinds are left out."""
    a = m.analyses.get(env) if env else None
    if a is None:
        return ""
    color = SECTION_COLORS["lifecycle"]
    lc = m.life[env]
    groups = (("Stopped by Workato", lc.quota, BAD), ("Stopped", lc.stopped, WARN), ("Started", lc.started, GOOD),
              ("Created", lc.created, "#2563EB"), ("Deleted", lc.deleted, MUTED))
    limit = lim or 20
    rows = []
    for label, items, tone in groups:
        if not items:
            continue
        lines = "".join('<tr><td style="padding:1px 0;font-size:11px;line-height:14px">{}</td></tr>'.format(
            link(clip(e["name"], 110), ctx.recipe_url(e["id"])) if label != "Deleted" else esc(clip(e["name"], 110)))
            for e in items[:limit])
        if len(items) > limit:
            lines += '<tr><td class="mut" style="padding:1px 0">and {} more</td></tr>'.format(len(items) - limit)
        small = '<table role="presentation" cellpadding="0" cellspacing="0" width="100%">{}</table>'.format(lines)
        rows.append([td('<span style="color:{}">{}</span>'.format(tone, esc(label)), "c",
                        "background:{};vertical-align:top".format(tint(tone, 0.9))),
                     td(fmt_int(len(items)), "n", "vertical-align:top"), td(small, "", "vertical-align:top")])
    if not rows:
        return ""
    return section("Recipes started, stopped, created, deleted", grid(["What", "Count", "Recipes"], rows,
                                                                       ["18", "8", ""], color),
                   "since the last run", color, env)


def sec_connections(ctx, m, lim, env=None):
    a = m.analyses.get(env) if env else None
    if a is None or not ctx.cfg["include_connections"]:
        return ""
    if env == "dev" and not ctx.cfg["dev_anomalies"]:
        return ""           # broken dev connections are what dev_anomalies = no is meant to keep out
    color = SECTION_COLORS["connections"]
    bad = bad_connections(a.connections)
    total = len(a.connections)
    good = total - len(bad)
    rows = []
    for c in bad[: lim or 30]:
        status = text_of(c.get("authorization_status"))
        lost = status in ("success", "authorized")
        rows.append([td(esc(c.get("name"))), td(app_pill(c.get("application")), "c"),
                     td(pill("lost", WARN, WARN_SOFT) if lost else pill(status or "not authorized", BAD, BAD_SOFT),
                        "c"),
                     td(esc(clip(scrub(c.get("authorization_error") or c.get("connection_lost_reason") or "", True),
                                 160)), "mut")])
    if not rows:
        return ""
    return section("Connections that need attention", grid(["Connection", "App", "Status", "Error"], rows,
                                                           ["28", "20", "12", ""], color),
                   "{} of {} authorized".format(good, total), color, env)


def sec_inventory(ctx, m, lim, env=None):
    a = m.analyses.get(env) if env else None
    if a is None:
        return ""
    genies = [g for g in m.genies if g["env"] == env]
    items = [("Recipes", fmt_int(a.recipes)), ("Running", fmt_int(a.running)), ("Stopped", fmt_int(a.stopped)),
             ("Ran in the last day", fmt_int(a.ran_today)),
             ("Idle {}+ days".format(ctx.cfg["idle_days"]), fmt_int(len(a.idle))),
             ("Lifetime tasks", fmt_compact(a.tasks_total)),
             ("Genies started", "{} / {}".format(sum(1 for g in genies if g["state"] == "started"), len(genies))),
             ("Skills", fmt_int(len(a.ws.skills))), ("Connections", fmt_int(len(a.connections))),
             ("Projects", fmt_int(len(a.ws.projects)))]
    if env == "dev" and not ctx.cfg["dev_genies"]:
        items = [i for i in items if i[0] not in ("Genies started", "Skills")]
    tiles = []
    for i, (label, value) in enumerate(items):
        c = PALETTE[i % len(PALETTE)]
        tiles.append('<td valign="top" width="20%" style="padding:3px">{}</td>'.format(table(
            '<tr><td style="background:{};border-radius:8px;padding:6px 10px"><div style="font-size:9px;'
            'font-weight:800;letter-spacing:.05em;text-transform:uppercase;color:{}">{}</div>'
            '<div style="font-size:15px;font-weight:800;color:{}">{}</div></td></tr>'.format(
                tint(c, 0.88), shade(c, 0.25), esc(label), shade(c, 0.35), value))))
    return section("Inventory", tile_rows(tiles, 5), "history from: {}".format(esc(a.source or "none yet")),
                   SECTION_COLORS["inventory"], env)


def sec_assets(ctx, m, lim, env=None):
    c = m.credits
    if c is None or not c.assets:
        return ""
    if env is None:
        pool = [x for x in c.assets.values() if x["env"] not in m.analyses]
    else:
        pool = [x for x in c.assets.values() if x["env"] == env]
    if not pool:
        return ""
    color = SECTION_COLORS["assets"]
    top = sorted(pool, key=lambda x: -x["yesterday"])[: lim or 15]
    peak = top[0]["yesterday"] or 1
    rows = []
    for x in top:
        main = max(x["metrics"].items(), key=lambda kv: kv[1])[0] if x["metrics"] else ""
        url = ctx.recipe_url(x["id"]) if x["type"] == "recipe" else (ctx.genie_url(x["id"]) if x["id"].startswith(
            "gin-") else "")
        mc = METRIC_COLORS.get(main, color)
        rows.append([td(link(x["name"], url)), td(pill(x["type"], shade(color, 0.3), tint(color, 0.86)), "c"),
                     td(table('<tr><td class="n" style="font-weight:800;padding-bottom:3px">{}</td></tr><tr><td '
                              'align="right">{}</td></tr>'.format(fmt_num(x["yesterday"]),
                                                                  hbar(x["yesterday"] / float(peak), color, 70, 6))),
                        "n"),
                     td(fmt_num(x["usual"]), "n"), change_cell(change_pct(x["yesterday"], x["usual"])),
                     td('<span class="sq" style="background:{}"></span> {}'.format(
                         mc, esc(METRIC_LABELS.get(main, main))), "c")])
    return section("Top credit consumers on {}".format(c.last_full.strftime("%b %d")),
                   grid(["Asset", "Type", "Credits", "Usual day", "Change", "Mostly"], rows,
                        ["40", "10", "13", "11", "11", "15"], color), "UTC day, from the Usage API", color, env)


def sec_declutter(ctx, m, lim, env=None):
    """The end of the report: development recipes that nothing in production matches and that have sat idle. One row
    per recipe: project, folder, recipe, owner, last run. The project and folder are written once for a run of rows
    that share them. Only a suggestion: nothing is changed."""
    if env != "dev" or not ctx.cfg["declutter"] or not m.declutter:
        return ""
    color = "#64748B"
    limit = lim or ctx.cfg["declutter_n"]
    shown = m.declutter[:limit]
    owners = ctx.cfg["declutter_owner"]
    rows, before = [], None
    for x in shown:
        same_project = before is not None and before["project"] == x["project"]
        same_place = same_project and before["folder"] == x["folder"]
        project = "" if same_project else link(x["project"], x["project_url"])
        folder = "" if same_place else (link(x["folder"], x["folder_url"]) if x["folder"] else
                                        '<span class="mut">top level</span>')
        row = [td(project, "", "vertical-align:top"), td(folder, "", "vertical-align:top"),
               td(link(clip(x["name"], 100), x["url"]))]
        if owners:
            who = x.get("owner") or x.get("owner_email") or ""
            cell = esc(who) if who else '<span class="mut">unknown</span>'
            if x.get("updater"):
                cell += '<br><span class="mut">updated by {}</span>'.format(esc(x["updater"]))
            row.append(td(cell))
        row.append(td("never ran" if x["last_run"] is None else x["last_run"].astimezone(ctx.tz).strftime("%Y-%m-%d"),
                      "mut", "white-space:nowrap;text-align:right"))
        rows.append(row)
        before = x
    more = len(m.declutter) - len(shown)
    right = "{} stopped, no production twin, idle {}+ days{}".format(
        plural(len(m.declutter), "recipe"), ctx.cfg["declutter_days"],
        " · {} more not shown".format(more) if more > 0 else "")
    if owners:
        heads, widths = ["Project", "Folder", "Recipe", "Owner", "Last run"], ["18", "16", "34", "18", "14"]
    else:
        heads, widths = ["Project", "Folder", "Recipe", "Last run"], ["20", "18", "48", "14"]
    return section("Declutter · stopped development recipes to consider deleting",
                   grid(heads, rows, widths, color), right, color, env)


BUILDERS = {"hero": sec_hero, "kpis": sec_kpis, "anomalies": sec_anomalies, "credits": sec_credits,
            "trend": sec_trend, "weekly": sec_weekly, "changes": sec_changes, "tasks_prod": sec_tasks_prod,
            "tasks_dev": sec_tasks_dev, "month": sec_month, "genies": sec_genies,
            "lifecycle": sec_lifecycle, "connections": sec_connections, "inventory": sec_inventory,
            "assets": sec_assets, "declutter": sec_declutter}


def footer(ctx, m):
    cfg = ctx.cfg
    links = []
    if cfg["alert_email"]:
        links.append(link("Email", "mailto:" + cfg["alert_email"]))
    for label, key in (("Service Now", "servicenow_url"), ("Slack", "slack_url"), ("Team Charter", "charter_url"),
                       ("Workato dashboard", "dashboard_url")):
        if safe_url(cfg[key]):
            links.append(link(label, cfg[key]))
    logo = ('<img src="{}" alt="team" height="48" style="display:block;margin:0 auto 6px auto;border:0">'.format(
        esc(cfg["team_logo_url"])) if safe_url(cfg["team_logo_url"]) else "")
    notes = ""
    shown = [w for w in ctx.warnings if not w.startswith("credits not read")]
    if shown:
        notes = '<div class="mut" style="padding-top:8px;text-align:left">Data notes: {}</div>'.format(
            esc("; ".join(clip(w, 160) for w in shown[:6])))
    stripe = table("<tr>{}</tr>".format("".join('<td height="5" style="background:{};font-size:0;line-height:0">'
                                                '&nbsp;</td>'.format(c) for c in PALETTE)))
    return ('<tr><td style="padding:18px 0 0 0">{stripe}<div style="background:#F5F5F7;border-radius:0 0 12px 12px;'
            'padding:12px;text-align:center">{logo}<div style="font-size:18px;font-weight:700;color:#5B2C6F">{team}</div>'
            '<div class="mut" style="padding-top:6px">{links}</div>'
            '<div class="mut" style="padding-top:8px">Generated {when} · health_check {ver} · {calls} API calls</div>'
            '{notes}</div></td></tr>').format(stripe=stripe, logo=logo, team=esc(cfg["team_name"]),
                                             links=" | ".join(links), when=esc(stamp(ctx.now, ctx.tz)), ver=VERSION,
                                             calls=ctx.api_calls, notes=notes)


def render(ctx, m, sections, lim):
    """The account-wide part (env=None) in the order of sections, then for each environment its banner and its
    sections in the same order."""
    body, produced = [], set()

    def draw(name, env):
        try:
            part = BUILDERS[name](ctx, m, lim, env)
        except Exception as exc:  # noqa: BLE001 - one broken section must not lose the report
            ctx.warn("section {} could not be drawn: {}: {}".format(name, type(exc).__name__, clip(str(exc), 120)))
            return ""
        if part:
            produced.add(name)
        return part

    for name in sections:
        body.append(draw(name, None))
    for env in [e for e in ctx.cfg["env_list"] if e in m.analyses]:
        try:
            body.append(env_banner(ctx, m, m.analyses[env]))
        except Exception as exc:  # noqa: BLE001
            ctx.warn("the {} banner could not be drawn: {}: {}".format(env, type(exc).__name__, clip(str(exc), 120)))
        for name in sections:
            body.append(draw(name, env))
    rendered = [name for name in sections if name in produced]
    page = ('<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>{title}</title><style>{css}</style></head>'
            '<body style="margin:0;padding:0;background:{page}"><div style="display:none;max-height:0;overflow:hidden">'
            '{pre}</div><table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{page}">'
            '<tr><td align="center" style="padding:18px 10px"><table role="presentation" width="100%" cellpadding="0" '
            'cellspacing="0" style="max-width:{w}px;background:#FFFFFF;border-radius:18px;border:1px solid {line}">'
            '<tr><td style="padding:18px 22px 22px 22px"><table role="presentation" width="100%" cellpadding="0" '
            'cellspacing="0">{body}{footer}</table></td></tr></table></td></tr></table></body></html>').format(
        title=esc(ctx.cfg["title"]), css=CSS, page=PAGE, pre=esc(m.preheader), w=ctx.cfg["max_width"], line=LINE,
        body="".join(body), footer=footer(ctx, m))
    return page, rendered


def fit_size(ctx, m, sections):
    full, rendered = render(ctx, m, sections, None)
    limit = ctx.cfg["html_limit_kb"] * 1024
    if not limit or len(full.encode("utf-8")) <= limit:
        return full, rendered, full
    lim, keep = None, list(sections)
    for step in TRIM_ORDER:
        if step == "lists":
            lim = 10
        elif step in keep:
            keep.remove(step)
        html, rendered = render(ctx, m, keep, lim)
        if len(html.encode("utf-8")) <= limit:
            ctx.warn("the email was over {} KB, so it was shortened (html_full has everything)".format(
                ctx.cfg["html_limit_kb"]))
            return html, rendered, full
    ctx.warn("the email is still over {} KB after shortening".format(ctx.cfg["html_limit_kb"]))
    return html, rendered, full


# ----------------------------------------------------------------------- outputs


def headline(ctx, m):
    parts = []
    for env in ctx.cfg["env_list"]:
        a = m.analyses.get(env)
        if a is None or a.tasks_today is None:
            continue
        usual = " (usual {})".format(fmt_int(a.tasks_usual)) if a.tasks_usual else ""
        parts.append("{} used {} tasks{}".format(a.label, fmt_int(a.tasks_today), usual))
    crit = sum(1 for a in m.anomalies if a["severity"] == "critical")
    warn = sum(1 for a in m.anomalies if a["severity"] == "warning")
    text = "; ".join(parts) + "." if parts else "No earlier counters yet, so day-on-day numbers start after the " \
                                                 "first saved snapshot."
    if crit or warn:
        text += " {} to review{}.".format(crit + warn, " ({} critical)".format(crit) if crit else "")
    else:
        text += " Nothing unusual."
    return text


def status_word(m):
    crit = sum(1 for a in m.anomalies if a["severity"] == "critical")
    warn = sum(1 for a in m.anomalies if a["severity"] == "warning")
    if crit:
        return "🚨", "{} critical, {} to review".format(crit, crit + warn)
    if warn:
        return "🌳", "{} to review".format(warn)
    return "🌳", "all clear"


def build_subject(ctx, m):
    icon, status = status_word(m)
    values = {"icon": icon, "title": ctx.cfg["title"], "date": iso_day(ctx.today), "status": status,
              "critical": sum(1 for a in m.anomalies if a["severity"] == "critical"),
              "warnings": sum(1 for a in m.anomalies if a["severity"] == "warning"),
              "prod_tasks": fmt_int(getattr(m.analyses.get("prod"), "tasks_today", None)),
              "dev_tasks": fmt_int(getattr(m.analyses.get("dev"), "tasks_today", None)),
              "credits": fmt_compact(m.credits.yesterday) if m.credits else "–"}

    class Safe(dict):
        def __missing__(self, key):
            return "{" + key + "}"
    return re.sub(r"\s+", " ", ctx.cfg["subject_format"].format_map(Safe(values))).strip()


def build_text(ctx, m):
    lines = ["{} - {}".format(ctx.cfg["title"], iso_day(ctx.today)), m.headline, ""]
    for x in m.anomalies[:15]:
        lines.append("[{}] {}{}".format(x["severity"].upper(), x["title"], " - " + x["detail"] if x["detail"] else ""))
    if not m.anomalies:
        lines.append("Nothing unusual.")
    return "\n".join(lines)


def build_slack(ctx, m):
    icon, status = status_word(m)
    lines = ["{} *{}* · {} · {}".format(icon, ctx.cfg["title"], iso_day(ctx.today), status), m.headline]
    for x in m.anomalies[:8]:
        mark = {"critical": ":red_circle:", "warning": ":large_orange_circle:", "info": ":large_blue_circle:"}[
            x["severity"]]
        title = "<{}|{}>".format(x["url"], x["title"]) if x["url"] else x["title"]
        lines.append("{} {}".format(mark, title))
    if len(m.anomalies) > 8:
        lines.append("…and {} more in the email".format(len(m.anomalies) - 8))
    return "\n".join(lines)


def outputs(result, ctx, m):
    crit = sum(1 for a in m.anomalies if a["severity"] == "critical")
    warn = sum(1 for a in m.anomalies if a["severity"] == "warning")
    result.update({"anomaly_count": len(m.anomalies), "critical_count": crit, "warning_count": warn,
                   "status": status_word(m)[1],
                   "anomalies": [{k: x[k] for k in ("severity", "kind", "env", "title", "detail", "url")} for x in
                                 m.anomalies]})
    for env in ENVS:
        a = m.analyses.get(env)
        if a is None:
            continue
        result["{}_tasks_today".format(env)] = a.tasks_today
        result["{}_tasks_usual".format(env)] = int(a.tasks_usual) if a.tasks_usual is not None else None
        result["{}_failed_jobs_today".format(env)] = a.failed_today
        result["{}_lifetime_task_count".format(env)] = a.tasks_total
        result["{}_recipe_count".format(env)] = a.recipes
        result["{}_daily_task_usage".format(env)] = a.tasks_today or 0
    c = m.credits
    if c is not None:
        result.update({"credits_available": True, "credits_used": int(c.used) if c.used is not None else None,
                       "credits_purchased": c.limit, "credits_used_pct": round(c.used_pct, 1) if c.used_pct else None,
                       "credits_projected": int(c.projected) if c.projected is not None else None,
                       "credits_yesterday": int(c.yesterday) if c.yesterday is not None else None})
    calls = [g["calls_today"] for g in m.genies if g["calls_today"] is not None]
    result["genie_calls_today"] = sum(calls) if calls else None
    top = []
    for a in m.analyses.values():
        top += [e for e in a.rows if e["today"]]
    top.sort(key=lambda e: -e["today"])
    result["top_recipes"] = [{"id": str(e["id"]), "name": e["name"], "env": e["env"], "url": ctx.recipe_url(e["id"]),
                              "tasks_today": e["today"], "tasks_yesterday": e["yesterday"],
                              "tasks_usual": e["usual"], "change_pct": e["change"], "failed_today": e["failed_today"]}
                             for e in top[:20]]
    result["genies"] = [{"id": g["id"], "name": g["name"], "env": g["env"], "state": g["state"],
                         "skills": g["skills"], "calls_today": g["calls_today"], "tasks_today": g["tasks_today"],
                         "credits_yesterday": g["credits_yesterday"], "conversations_24h": g["conv_now"]}
                        for g in m.genies]
    counted = [g["conv_now"] for g in m.genies if g["conv_now"] is not None]
    result["genie_conversations_24h"] = sum(counted) if counted else None
    result["declutter_count"] = len(m.declutter)
    if ctx.owner_stats:
        result["declutter_owners_cached"] = ctx.owner_stats["cached"]
        result["declutter_owner_calls_made"] = ctx.owner_stats["calls"]
    result["declutter"] = [{"project": x["project"], "folder": x["folder"], "name": x["name"], "id": str(x["id"]),
                            "url": x["url"], "last_run": stamp(x["last_run"], ctx.tz) if x["last_run"] else "never",
                            "running": bool(x["running"]), "owner": x.get("owner", ""),
                            "owner_email": x.get("owner_email", "")} for x in m.declutter[:200]]
    result["report_date"] = iso_day(ctx.today)
    result["history_days"] = max([len(a.daily) for a in m.analyses.values()] + [0])
    result["baseline_source"] = ", ".join(sorted({a.source for a in m.analyses.values() if a.source})) or "none"
    result["summary_json"] = json.dumps({k: result[k] for k in (
        "report_date", "status", "anomaly_count", "critical_count", "prod_tasks_today", "dev_tasks_today",
        "prod_tasks_usual", "dev_tasks_usual", "prod_failed_jobs_today", "credits_used", "credits_purchased",
        "credits_projected", "credits_yesterday", "genie_calls_today")}, default=str)


def save_snapshots(ctx, store, m):
    cfg = ctx.cfg
    taken = ctx.now.astimezone(timezone.utc).isoformat()
    ok = True
    for env, a in m.analyses.items():
        ok &= store.write(ctx.today, env, "recipes", compact(a.ws.recipes, taken), taken)
        genies = {g["id"]: [g["state"], g["skills"], g["calls_today"], g["tasks_today"], clip(g["name"], 60)]
                  for g in m.genies if g["env"] == env}
        if genies:
            ok &= store.write(ctx.today, env, "genies", {"v": 1, "taken_at": taken, "g": genies}, taken)
        totals = {"v": 1, "taken_at": taken, "tasks_day": a.tasks_today, "jobs_day": a.jobs_today,
                  "failed_day": a.failed_today, "tasks_total": a.tasks_total, "recipes": a.recipes,
                  "running": a.running,
                  "bad_connections": [text_of(c.get("id")) for c in bad_connections(a.connections)]}
        if m.credits is not None and env == "prod":
            totals["credits_yesterday"] = m.credits.yesterday
            totals["credits_used"] = m.credits.used
        ok &= store.write(ctx.today, env, "totals", totals, taken)
    store.prune(ctx.today - timedelta(days=cfg["keep_days"]), cfg["prune_max"])
    return ok


def save_daily_usage(ctx, store, result):
    """The day's account-wide task usage as one record_type daily_task_usage row (env "all") in the records table
    (the row lookup table 3970630 used to get). A re-run on the same day replaces it. True when saved."""
    payload = {"v": 1, "date": result.get("report_date")}
    payload.update({key: result.get(key) for key in USAGE_KEYS})
    taken = ctx.now.astimezone(timezone.utc).isoformat()
    return store.write(ctx.today, "all", "daily_task_usage", payload, taken)


def error_html(title, message):
    return ('<!DOCTYPE html><html><body style="font-family:Arial,sans-serif;background:#F3F5F9;padding:24px">'
            '<div style="max-width:640px;margin:0 auto;background:#FFFFFF;border:1px solid #FECACA;border-radius:12px;'
            'padding:20px 22px"><div style="font-size:18px;font-weight:800;color:#991B1B">{}</div>'
            '<p style="font-size:14px;color:#334155">The daily health report could not be built:</p>'
            '<pre style="white-space:pre-wrap;font-size:12px;color:#0F172A;background:#F1F5F9;padding:10px;'
            'border-radius:8px">{}</pre></div></body></html>').format(esc(title), esc(message))


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    started = time.time()
    result = {k: (list(v) if isinstance(v, list) else v) for k, v in OUTPUT_DEFAULTS}
    inp = input if isinstance(input, dict) else {}
    cfg, ctx = None, None
    try:
        cfg, warnings = settings(inp)
        tz = get_tz(cfg["timezone"])
        now = parse_dt(cfg["now"]) or datetime.now(timezone.utc)
        ctx = Ctx(cfg, tz, now)
        for w in warnings:
            ctx.warn(w)
        sections = resolve_sections(cfg, ctx.warnings)
        tokens = {"dev": cfg["workato_dev_api_token"], "prod": cfg["workato_prod_api_token"]}
        envs = [e for e in cfg["env_list"] if tokens[e]]
        for e in cfg["env_list"]:
            if not tokens[e]:
                ctx.warn("no {} token, so {} is left out".format(e, ENV_LABELS[e]))
        if not envs:
            raise ValueError("give workato_prod_api_token and/or workato_dev_api_token")
        result["to_email"] = cfg["to_email"] or cfg["alert_email"]
        write_reserve = 14 if (cfg["save_snapshot"] and cfg["snapshot_table_id"]) else 0
        ctx.deadline = started + cfg["time_budget"] - write_reserve

        # 1. read: the workspaces, the history, the credits, all at once
        store_api = Api(ctx, cfg["store_env"], tokens[cfg["store_env"]]) if tokens[cfg["store_env"]] else None
        table_id = "" if cfg["snapshot_table_id"].lower() in ("none", "off", "no") else cfg["snapshot_table_id"]
        store = Store(ctx, store_api, table_id) if (store_api and table_id) else None
        if table_id and store is None:
            ctx.warn("no {} token for the snapshot table, so no history is kept".format(cfg["store_env"]))
        light = {e: SimpleNamespace(api=Api(ctx, e, tokens[e])) for e in ENVS if tokens[e]}
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            ws_f = {e: pool.submit(fetch_env, ctx, e, tokens[e]) for e in envs}
            hist_f = pool.submit(lambda: gather_history(ctx, light, store if store and store.open() else None))
            usage_f = pool.submit(fetch_usage, ctx, light) if cfg["usage_api"] else None
            workspaces = {e: f.result() for e, f in ws_f.items()}
            hist = hist_f.result()
            usage = usage_f.result() if usage_f else None
        workspaces = {e: w for e, w in workspaces.items() if w.ok}
        if not workspaces:
            raise ValueError("no workspace could be read: " + "; ".join(ctx.warnings[-2:]))
        ctx.deadline = started + cfg["time_budget"]

        # 2. the numbers
        analyses = {e: env_analysis(ctx, workspaces[e], hist) for e in ENVS if e in workspaces}
        names = [g for ws in workspaces.values() for g in ws.genies]
        pre_genies = [{"id": text_of(g.get("id")), "name": text_of(g.get("name")), "env": e}
                      for e, ws in workspaces.items() for g in ws.genies]
        credits = usage_analysis(ctx, usage, analyses, pre_genies) if usage else None
        del names
        assets = credits.assets if credits else {}
        genies = []
        for e, ws in workspaces.items():
            genies += genie_analysis(ctx, ws, analyses[e], hist, assets)
        if cfg["genie_conversations"] and genies:
            try:
                for e, ws in workspaces.items():
                    mine = [g for g in genies if g["env"] == e]
                    counts = fetch_conversations(ctx, ws, mine)
                    for g in mine:
                        if g["id"] in counts:
                            g["conv_now"], g["conv_prev"], g["conv_more"] = counts[g["id"]]
            except Exception as exc:  # noqa: BLE001 - a nice-to-have number must not lose the report
                ctx.warn("genie conversations could not be counted: {}: {}".format(type(exc).__name__,
                                                                                  clip(str(exc), 120)))
        failing = sorted((x for a in analyses.values() for x in a.rows if x["failed_today"]),
                         key=lambda x: (x["env"] != "prod", -x["failed_today"]))[: cfg["error_samples"]]
        samples = {}
        for e, ws in workspaces.items():
            samples.update(fetch_error_samples(ctx, ws, [x for x in failing if x["env"] == e]))
        declutter = []
        if cfg["declutter"] and "declutter" in sections and declutter_due(ctx):
            try:
                declutter = declutter_scan(ctx, workspaces, store if store is not None and store.ok else None) or []
            except Exception as exc:  # noqa: BLE001 - a side list must not lose the report
                ctx.warn("declutter could not be built: {}: {}".format(type(exc).__name__, clip(str(exc), 120)))
        life = {e: lifecycle(ctx, a) for e, a in analyses.items()}
        m = SimpleNamespace(analyses=analyses, credits=credits, genies=genies, samples=samples, life=life,
                            declutter=declutter, changes={e: changes(ctx, a) for e, a in analyses.items()})
        m.anomalies = find_anomalies(ctx, analyses, life, genies, credits, samples)
        m.headline = headline(ctx, m)
        m.preheader = clip(m.headline, 140)

        # 3. tomorrow's baseline
        if store is not None and store.ok and cfg["save_snapshot"]:
            result["snapshot_saved"] = save_snapshots(ctx, store, m)
            result["snapshot_rows_written"] = store.written

        # 4. the report
        html, rendered, full = fit_size(ctx, m, sections)
        result.update({"html": html, "html_full": full, "sections_rendered": rendered,
                       "subject": build_subject(ctx, m), "preheader": m.preheader, "text_body": build_text(ctx, m),
                       "slack_text": build_slack(ctx, m), "ok": True})
        outputs(result, ctx, m)
        if store is not None and store.ok and cfg["save_snapshot"] and cfg["daily_usage_record"]:
            ctx.deadline = max(ctx.deadline, time.time() + 5)
            result["daily_usage_saved"] = save_daily_usage(ctx, store, result)
            result["snapshot_rows_written"] = store.written
        result["send_email"] = not (cfg["skip_if_clear"] and not m.anomalies)
    except Exception as exc:  # noqa: BLE001 - the recipe gets an answer it can branch on
        result["ok"] = False
        result["error"] = "{}: {}".format(type(exc).__name__, clip(str(exc), 400))
        result["send_email"] = False
        title = (cfg or {}).get("title") or "Workato health"
        result["subject"] = "🌳 {}: the report could not be built".format(title)
        result["html"] = error_html(title, result["error"])
        result["text_body"] = result["error"]
    if ctx is not None:
        result["warnings"] = list(ctx.warnings)
        result["api_calls"] = ctx.api_calls
        result["data_complete"] = ctx.data_complete
    result["html_bytes"] = len(result["html"].encode("utf-8"))
    result["elapsed_ms"] = int((time.time() - started) * 1000)
    return result


# ------------------------------------------------------------- schemas and CLI


INT_OUTPUTS = {"anomaly_count", "critical_count", "warning_count", "prod_tasks_today", "dev_tasks_today",
               "prod_tasks_usual", "dev_tasks_usual", "prod_failed_jobs_today", "dev_failed_jobs_today",
               "credits_used", "credits_purchased", "credits_projected", "credits_yesterday", "genie_calls_today",
               "dev_lifetime_task_count", "prod_lifetime_task_count", "dev_recipe_count", "prod_recipe_count",
               "dev_daily_task_usage", "prod_daily_task_usage", "snapshot_rows_written", "history_days", "api_calls",
               "html_bytes", "elapsed_ms", "declutter_count",
               "declutter_owners_cached", "declutter_owner_calls_made", "genie_conversations_24h"}


def input_schema():
    names = ", ".join(n for n, _ in SECTION_HELP)
    fields = []
    for spec in SETTINGS:
        name, kind = spec[0], spec[1]
        if name in CONFIG_ONLY:
            continue
        label, hint = INPUT_HELP.get(name, (name.replace("_", " ").capitalize(), ""))
        if name == "sections":
            hint += names
        field = {"control_type": "text", "label": label, "name": name, "type": "string", "optional": True}
        if kind == "secret":
            field["control_type"] = "password"
        if name in ("config_json", "note"):
            field["control_type"] = "text-area"
        if kind in ("int", "float"):
            field["hint"] = "{} ({} to {})".format(hint, spec[3], spec[4]) if hint else "{} to {}".format(spec[3],
                                                                                                         spec[4])
        elif kind == "bool":
            field["hint"] = hint if re.search(r"\byes\b", hint) else "{} yes or no. Blank = {}".format(
                hint + "." if hint else "", "yes" if spec[2] else "no").strip()
        elif hint:
            field["hint"] = hint
        fields.append(field)
    return fields


def output_schema():
    def label(name):
        return name.replace("_", " ").capitalize().replace("Html", "HTML").replace("Pct", "%").replace("json", "JSON")

    def kind(name, value):
        if isinstance(value, bool):
            return {"control_type": "checkbox", "label": label(name), "name": name, "type": "boolean",
                    "optional": True, "render_input": "boolean_conversion", "parse_output": "boolean_conversion"}
        if name in INT_OUTPUTS:
            return {"control_type": "integer", "label": label(name), "name": name, "type": "integer",
                    "optional": True, "parse_output": "integer_conversion"}
        if name == "credits_used_pct":
            return {"control_type": "number", "label": label(name), "name": name, "type": "number",
                    "optional": True, "parse_output": "float_conversion"}
        if name in ("warnings", "sections_rendered"):
            return {"name": name, "label": label(name), "type": "array", "of": "string", "optional": True}
        props = {"anomalies": [("severity", "string"), ("kind", "string"), ("env", "string"), ("title", "string"),
                               ("detail", "string"), ("url", "string")],
                 "top_recipes": [("id", "string"), ("name", "string"), ("env", "string"), ("url", "string"),
                                 ("tasks_today", "integer"), ("tasks_yesterday", "number"), ("tasks_usual", "number"),
                                 ("change_pct", "number"), ("failed_today", "integer")],
                 "genies": [("id", "string"), ("name", "string"), ("env", "string"), ("state", "string"),
                            ("skills", "integer"), ("calls_today", "integer"), ("tasks_today", "integer"),
                            ("credits_yesterday", "number"), ("conversations_24h", "integer")],
                 "declutter": [("project", "string"), ("folder", "string"), ("name", "string"), ("id", "string"),
                               ("url", "string"), ("last_run", "string"), ("running", "boolean"),
                               ("owner", "string"), ("owner_email", "string")]}.get(name)
        if props:
            return {"name": name, "label": label(name), "type": "array", "of": "object", "optional": True,
                    "properties": [{"name": n, "label": label(n), "type": t, "optional": True} for n, t in props]}
        return {"control_type": "text", "label": label(name), "name": name, "type": "string", "optional": True}
    return [kind(name, value) for name, value in OUTPUT_DEFAULTS]


if __name__ == "__main__":
    import argparse
    import os

    parser = argparse.ArgumentParser(description="Build the daily Workato health report locally.")
    parser.add_argument("input_json", nargs="?", help="a JSON file with the step's inputs")
    parser.add_argument("--out", help="where to write the html")
    parser.add_argument("--set", action="append", default=[], help="override an input: name=value")
    parser.add_argument("--write-schemas", action="store_true", help="write the input and output schema files")
    args = parser.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    if args.write_schemas:
        for fname, schema in (("health_check_input_schema.json", input_schema()),
                              ("health_check_output_schema.json", output_schema())):
            with open(os.path.join(here, fname), "w", encoding="utf-8") as handle:
                json.dump(schema, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            print("wrote", fname)
        sys.exit(0)
    data = {}
    if args.input_json:
        with open(args.input_json, encoding="utf-8") as handle:
            data = json.load(handle)
    for item in args.set:
        key, _, value = item.partition("=")
        data[key] = value
    for key, env_name in (("workato_prod_api_token", "WORKATO_PROD_API_TOKEN"),
                          ("workato_dev_api_token", "WORKATO_DEV_API_TOKEN")):
        if not data.get(key) and os.environ.get(env_name):
            data[key] = os.environ[env_name]
    output = main(data)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(output["html_full"] or output["html"])
    summary = {k: v for k, v in output.items() if k not in ("html", "html_full", "text_body", "summary_json",
                                                            "slack_text", "top_recipes", "genies")}
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False, default=str)
    sys.stdout.write("\n")
