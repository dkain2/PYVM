"""
error_notification.py -- the Workato Python step that builds the recipe error alert email.

Every recipe that fails calls the error recipe with the parameters in email_input_schema.json.
This step takes those same parameters, plus two keys:

    workato_api_token   reads the error log data table ("Error Notification - TBL") and the
                        failing job and recipe through the Workato API
    azure_api_key       writes the plain-language and technical explanation (OpenAI)

and returns `html` (the email body) and `subject`. Everything else is optional and has a
default. Any setting can also be given in `config_json`; a filled-in input wins over it.

THREE LOOKS (input `look`). new (also called detailed) is the default, described under WHAT THE EMAIL SHOWS; calm is a
quieter one-column email (below); old is the email of the old recipe. All three read the same lookups, so the logged row,
the retry and alert_json (the Slack step's input) do not depend on the look.

AI ON / OFF (input `ai`, near the top of the inputs). Blank or on: OpenAI writes the explanation and decides whether a
re-run would help (it needs azure_api_key). off: no AI at all. Azure is never called, the email and the Slack alert are still
written in full from the built-in playbook, and the error's own words decide the retry (RETRY KEYWORDS, below).

RETRY KEYWORDS (user, 2026-12-02; see RETRY_SIGNALS). With AI off, or reprocess_policy = rules, the error text (the message, the
job's own error from Workato, the error column of the failed records) is matched against a catalogue of about 800 patterns:
timeouts, rate limits and throttling, concurrency and record or row locks, deadlocks, server errors and 5xx codes, service
unavailable or maintenance, network and DNS and TLS-handshake failures, busy or starting databases and warehouses, "not ready
yet", vendor wording (Salesforce, NetSuite, AWS, Google, Azure, OpenAI, Snowflake ...) say "retry"; duplicates, validation, missing
data, field and mapping errors, bad references, access and authentication, not found, bad requests, recipe logic, code errors,
too much data, quotas that stay used up and certificate problems say "fix". Temporary only: retried (confidence from the
strongest hit, one up when two kinds agree, one down when the same error keeps coming back). Both: the fix wins unless the
temporary hint is stronger. Neither: not retried. The input `retry_keywords` adds the caller's own words (comma separated, any
capitals): one in the error means retry, with high confidence, whatever else matched. The same guards as for AI apply (see below).

    calm   one quiet column, about 640 px: slate text, one blue for actions, one muted red for the error, on very light
           surfaces; no emoji, pills, banners, tiles, charts or hover effects. Top to bottom:
             environment · kind of error · priority
             the failure as a big headline ("57 Customer Pulse records failed to sync to SFDC Enterprise"), the recipe under it
             whether the run completed with record errors or stopped (and where)
             the error: the real code (from the failed rows, else the error file's text, else the message) with how often it
               appears, what it means, one example; the recipe's own wrapper message moves to the technical details
             Records 9,894 attempted · 9,837 succeeded · 57 failed / Impact / Auto retry / Owner / Occurred
             the next step, then View failed job, Failed records (or Error file), Troubleshooting guide (or Open recipe)
             ---- below, smaller ----
             History (one sentence: this recipe, this kind of error, 7 and 90 days, counting this one)
             Suggested cause · from AI, not verified (or the playbook's common causes) and up to three checks
             Failed records table, Technical details (one column), a one-line footer
           Owner, Respond within, Business impact and Integration name are optional inputs, or per recipe in config_json
           "recipes"; left out when blank (an owner is never guessed). hide_sections takes error, actions, history, story,
           records, details. Subject: [PROD][Action required] <headline>. text_body follows the same order.

WHAT THE EMAIL SHOWS (look = new). Each part is a section; `sections` sets the order, `hide_sections`
drops some.
    hero      severity, recipe, a one-line headline, pills for category, recurrence, impact
    error     the error message, right under the greeting; "Label : value" lines become a fact grid (with the error-first
              header its first line is the title, so the box keeps only the facts)
    records   the failed records table (dataArray), right under the error, with error-code counts
    status    "At a glance": the pills, small, on one line above the error card (glance = top, the default since
              2026-12-14; pills that do not fit give way from the end). glance = below = the old place: after the table
    kpis      the four number boxes are off since 2026-12-15 (kpi_tiles = on brings them back); the one-line summary
              under the error is off too (summary_line = on); the recipe name is the last row of the technical
              details (recipe_line = details, the default; after_records / top = the old places)
    flow size flow_size = small (default since 2026-12-14) draws low Source / Workato / Target boxes; large = the old size
    history   "Recent similar failures" is hidden by default since 2026-12-14 (the chart stays); show_sections =
              history.recent or all brings it back
    flow      source -> Workato step -> target, with the hop that failed marked (from ErroredApp; a REST / HTTP
              step, or no ErroredApp, is read from the error text: a call to a third-party system is never Workato's)
    kpis      up to four thin tiles right under it: records processed, failed, then how the recipe is doing:
              retries, runs with errors (from the error log: the error handler makes Workato call a handled
              error a success), retry success; if there is room: times seen before, success rate, and failed at
              (only when `flow` is not shown)
    story     "In plain words" (for the business) and "Under the hood" (for engineers),
              likely causes and next steps. From OpenAI, or the built-in playbook.
    signals   things worth knowing: repeated IDs in the failed rows, recurrence, the same
              error in other recipes, recipe edited recently, recent runs with errors, past fixes
    history   this recipe's failures in the error log table: same type vs other errors,
              trend, a 30-day bar chart, recent similar failures, the most common errors
    job       the Workato job and recipe from the API: failing line, error type, duration,
              recipe state and version, the last N jobs as coloured squares
    details   the technical key/value table (the old "Technical Details")
    actions   buttons: View job, Open recipe, Error file, Runbook, Error log

    look = old  renders the current email (current_email.html + moustache_template.md).
    hero_layout = error (the default since 2.1.0): the error comes first, as a card that reads as an error: a tinted box
    with a thick bar down its left side, a "!" badge and "Error message", the codes, the message in 17px semibold (its
    Salesforce ids, codes and job ids in small monospace tags; cut at a word at 400 characters, the whole text then in a
    grey box below) and, under a thin line, its facts (Total Records, ...). The recipe name sits under the card in grey;
    the pills come later, in the `status` section ("At a glance"), after the error and the failed records.
    palette = blue (the default since 2.1.0): only Coursera blue, light blue and grey. Red, orange, yellow and purple turn
    blue, green turns grey, keeping how light they were (blue_shade). palette = severity keeps the 2.0 colours.
    hero_layout = pills + palette = severity is the 2.0 email exactly.
    max_width blank = the card is 800 px, and wider (920, 1,040) when the failed-records table has four or five columns, whose
    cells keep a minimum width; a number fixes it. The card is fluid, so a phone shows it at full width.
    error_banner = yes (the default) puts a red strip, a cross and "Error alert", at the very top of the email.
    hero_layout = classic  keeps the previous header (priority as plain text, pills under the headline, one logo).
    hero_layout = pills (2.0 called it new): logos, then one row of pills (priority, retry verdict, category, repeats,
    records, time), then the recipe name as the title.

RUN MODES (input `run_mode`, user 2026-12-01). The scheduler recipes call the same error recipe, and this step does their
whole job; see SCHEDULED RUNS near the end.
    alert    (blank, the default) one error, everything below. Every recipe that calls the error recipe today gets this.
    summary  the daily summary ('Email Notification Summary- SCH' and '- Func'): the logged, never-emailed errors, grouped by
             recipe, one violet summary email per recipient in output `emails` (the recipe sends each), rows marked Notified.
    repeat   the rerun sweep ('Failure Jobs Repeater - SCH'): reruns the jobs flagged for reprocessing, marks them Reprocessed.
summary and repeat write no error row, never call Azure, return html empty, and change nothing with dry_run = yes.

FREQUENCY AND ERROR LIMIT. A caller that sets `frequency` (in days) and/or `error_limit` is saying "don't email me
for every error": the step only LOGS it (Status Created, the two numbers stored in the row) and sends nothing, whatever
the other switches say. It does not count errors or watch the calendar; run_mode = summary does (called daily by
'Email Notification Summary- SCH'), and emails one summary when more than `error_limit` errors have piled up (default 20)
or the oldest is older than `frequency` days (default 7). Because these are the recipes that fail most, such a call also skips the
lookups and the html only the email needs: html is then empty and look_used is 'log_only' (always_render=yes
builds them anyway). The reprocess decision and the master job id are still worked out for the logged row. Slack gets no
alert either (user, 2026-12-02: "if frequency and threshold is set, no Slack alert"): alert_json only says the call was deferred,
so the Slack step skips it (an empty alert_json made it post its bare fallback alert). No Jira ticket or button either.

AZURE DECIDES WHAT IS RETRIED (unless AI is off: then the keywords above do). For every error Azure says whether a re-run would help (a timeout, a rate limit, a network
error, a 5xx, a record lock: yes; data, mapping, access or configuration problems, a stop on purpose, an ambiguous
match: no). Only Azure decides: the caller's `reprocess` input is ignored (callers do not have to pass anything), and if
Azure gives no answer (no key, the call failed) the job is NOT retried and the error is emailed. When Azure says
yes the step repeats the master job through the Workato API (auto_reprocess, YES by default; set it to no to stop all
retries and the decision with them). The loop guards: a job is repeated at most max_auto_repeats times (default 1), never
when the run is itself a retry, and only when the decision (Azure's, or the keywords') is at least reprocess_min_confidence sure (default medium). A retried
error is only logged (Status Reprocessed); an error that is NOT retried is emailed: Azure said no, a guard stopped it, the
repeat call failed, or the retry itself failed again.

JIRA TICKET (user, 2026-12-02; see "the Jira ticket" near alert_facts). The Slack alert HAS the "Create Jira ticket" button by
default (user, 2026-12-09); allowed_jira_ticket_creation = no or jira_ticket_via_slack = no hides it. allowed_jira_ticket_creation = yes puts a "Create Jira
ticket" button on the Slack alert (error_slack.py handles the click; the recipe's Jira step creates the task and the ticket is
posted in the alert's thread with who asked). auto_create_jira_ticket = yes creates one for every notified error instead, with no
button: output jira_create is true and the recipe's Jira step after this one creates it. jira_ticket_via_slack = yes shows the
button as well; = no takes it off Slack only. The fields (jira_summary, jira_description, jira_business_value, jira_impact, jira_priority, jira_labels)
come from what the alert already knows (the Azure story, else the playbook): no second AI call.

THE STEP WRITES THE ERROR LOG ROW. As soon as the row is known (after the reprocess decision and the master job id, before
the email is built) the step upserts it into "Error Notification - TBL", keyed on Master Job ID like the old recipe's two
upserts: a job that is run again and fails again updates its row, a new master job adds one. It is done for every call,
also for a deferred one (frequency / error_limit), whose html is empty. The recipe needs no data table step. It needs the
workato_api_token and a token that may write data table records. `row_logged`, `row_action` (inserted, updated or
failed) and `row_error` say what happened; a failed write never stops the email. log_row = no turns it off (the row is
still returned in `table_row`). Nothing is written without a token, or when history_rows_json is set (a test run).

NOTHING HERE MAY FAIL THE ERROR RECIPE. Every lookup is optional, has a timeout and shares
one time budget, and a failure only adds a line to `warnings`. That includes Azure: if the call fails for any reason the
email is still built and sent from the built-in playbook, `ai_error` says why and the story section says the AI analysis
was unavailable (the reprocess decision falls back to the rules). If building the new email
throws, the old look is returned and `error` says why.

Run it locally (no Workato needed):
    python3 error_notification.py testdata/sample_input.json --out /tmp/alert.html
    python3 error_notification.py testdata/sample_input.json \
        --history-csv ../data_table_error_notification_tbl.csv --out /tmp/alert.html
    python3 error_notification.py testdata/sample_input.json --set run_mode=summary --set summary_send_all=yes \
        --history-csv ../data_table_error_notification_tbl.csv --out /tmp/summary.html     (the first summary email; no writes)
"""

import colorsys
import concurrent.futures
import csv
import difflib
import hashlib
import html as htmllib
import io
import json
import math
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone, tzinfo
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

VERSION = "2.2.5"

# The model call goes to OpenAI's Responses API. The inputs keep their old Azure names (azure_api_key now carries the
# OpenAI key, azure_url the endpoint) so no recipe has to change.
OPENAI_URL = "https://api.openai.com/v1/responses"
OPENAI_MODEL = "gpt-5.4-mini"
OPENAI_EXACT_EFFORT = "low"          # temperature <= 0.3: the answer is JSON that must be exact, so a little reasoning
OPENAI_PROSE_EFFORT = "none"         # a warmer temperature: no reasoning, so temperature works
OPENAI_REASONING_ROOM = 500          # reasoning tokens count against max_output_tokens: room on top of the answer
OPENAI_EXACT_MAX_TEMPERATURE = 0.3
OPENAI_RETRY_MIN_SECONDS = 3         # no plain-shape retry with less time than this left
AZURE_URL = OPENAI_URL               # old name, kept
WORKATO_API = "https://www.workato.com/api"
DATA_TABLES_API = "https://data-tables.workato.com/api/v1/tables"
ERROR_TABLE_ID = "c1444a9a-03a7-4c82-8618-7796b7384b37"      # Error Notification - TBL
TEAM_CHARTER_URL = "https://coursera.atlassian.net/wiki/spaces/MUL/pages/2573336865/Team+Charter"

DEFAULT_SECTIONS = ("hero", "error", "records", "status", "flow", "kpis", "story", "signals",
                    "history", "job", "details", "actions")
# user, 2026-12-07: these stay out of every detail level unless show_sections (or sections) names them; show_sections = all
# brings every one back (the old full email). story is also left out whenever ai is off: it is the AI's write-up.
HIDDEN_BY_DEFAULT = ("story", "signals", "job")
# user, 2026-12-14: the failure history shows the chart, not the "Recent similar failures" list. show_sections =
# history.recent (or all) brings the list back; hide_sections can still hide any part.
HIDDEN_PARTS_BY_DEFAULT = ("history.recent",)
# How much each email shows (input `detail`). `sections` replaces the list, `show_sections` adds to it, `hide_sections`
# takes away from it. The recipe can pick a level per call, for example full for Critical and brief for Medium.
DETAIL_PRESETS = {
    "brief": ("hero", "error", "records", "status", "actions"),
    "standard": ("hero", "error", "records", "status", "story", "signals", "history", "actions"),
    "full": DEFAULT_SECTIONS,
}
# Every section name, what it shows, and the parts of it that can be hidden on their own (hide_sections takes
# "section.part"). The hints of the sections / show_sections / hide_sections inputs are written from these.
SECTION_HELP = (
    ("hero", "header: priority, recipe name, one-line headline, pills, greeting"),
    ("error", "the error message (facts such as Total Records are laid out as a small table)"),
    ("records", "the failed records table, with error-code counts"),
    ("status", "at a glance: the pills (priority, retry, kind of error, repeats, records, time); only with header layout error"),
    ("flow", "Source > Workato step > Target, with the failing hop marked"),
    ("kpis", "thin number tiles under it: records processed, failed, success rate, retries, runs with errors, retry success"),
    ("story", "what happened: in plain words, under the hood, likely cause, next steps"),
    ("signals", "things worth knowing: reprocessable?, retry result, recipe changed recently, same error elsewhere"),
    ("history", "failure history of this recipe: trend, 30-day chart, recent similar failures, most common errors"),
    ("job", "Workato job and recipe: status, duration, slowest step, recipe state, last jobs"),
    ("details", "technical details: failure, Workato ids (links), systems, handling"),
    ("actions", "buttons: view job, open recipe, error file, runbook, error log"),
)
SUBSECTIONS = ("story.causes", "story.steps", "history.chart", "history.recent", "history.common", "job.recent",
               "details.failure", "details.workato", "details.systems", "details.handling")
SECTION_ALIASES = {"header": "hero", "tiles": "kpis", "pipeline": "flow", "summary": "story", "pills": "status",
                   "glance": "status",
                   "explanation": "story", "insights": "signals", "message": "error",
                   "table": "records", "rows": "records", "trend": "history",
                   "workato": "job", "technical": "details", "tech": "details",
                   "buttons": "actions", "links": "actions"}

# The parameters the error recipe already passes (email_input_schema.json).
BASE_INPUTS = (
    "to_email_address", "subject", "mail_msg", "job_url", "recipe_name", "error_details",
    "priority", "sourceSystem", "targetSystem", "sourceObject", "targetObject", "ErroredApp",
    "ErroredAction", "stepNumber", "retry_count", "file_name", "file_content",
    "column1Name", "column1Width", "column2Name", "column2Width", "column3Name",
    "column3Width", "column4Name", "column4Width", "column5Name", "column5Width",
    "frequency", "error_limit", "dataArray", "sch_run", "reprocess",      # `reprocess` is kept for the callers that pass it, and ignored
    "calling_master_job_id", "is_Repeated",
)

# Every setting: (name, kind, default[, min, max]). Kinds: str, secret, bool, int, float,
# color. Each one is an input of the step AND a key of config_json, except those in
# CONFIG_ONLY. A blank input falls back to config_json, then to the default.
SUBJECT_FORMAT = "{emoji} {env} | {subject}"
SETTINGS = (
    ("workato_api_token", "secret", ""),
    ("azure_api_key", "secret", ""),
    ("ai", "bool", False),                      # user, 2026-12-07: off by default. On = Azure writes the story (what happened)
    ("ai_reprocess", "bool", True),             # user, 2026-12-07: on by default. Azure decides only "would a re-run help?" (short call)
    ("recipe_line", "str", "details"),           # user, 2026-12-15: details = the recipe name is the last row of the technical details (the subject has it); after_records = under the failed records (2026-12-07); top = under the error card (old)
    ("kpi_tiles", "bool", False),               # user, 2026-12-15: off = no Records processed / Failed / Runs with errors / Success rate boxes (the numbers are in the error card and the pills); on = the old boxes
    ("summary_line", "bool", False),            # user, 2026-12-15: off = no one-line summary such as "59 of 10,499 records failed to reach X" under the error; on = the old line
    ("notify_via", "str", "both"),              # user, 2026-12-07: both (default) | email | slack: where the alert goes
    ("run_mode", "str", "alert"),               # user, 2026-12-01: alert | summary (daily digest) | repeat (rerun sweep)
    ("look", "str", "new"),
    ("integration_name", "str", ""),
    ("owner", "str", ""),
    ("respond_within", "str", ""),
    ("business_impact", "str", ""),
    ("hero_layout", "str", "error"),
    ("glance", "str", "top"),                   # user, 2026-12-14: top = small pills on one line above the error card; below = old
    ("spacing", "str", "tight"),                # user, 2026-12-15: tight = less space between the sections; normal = old
    ("records_attached", "bool", True),         # user, 2026-12-15: the failed records table sits right under the error card, no heading or count; off = old
    ("history_facts", "bool", False),           # user, 2026-12-15: off = the failure history says only "failed N times in D days, M the same kind of error"; on = old extras (first/last seen, 7 days, exact message, reprocessed)
    ("flow_size", "str", "small"),              # user, 2026-12-14: small = low Source / Workato / Target boxes; large = old
    ("palette", "str", "blue"),
    ("error_banner", "bool", True),
    ("hover_effects", "bool", True),
    ("hover_row_color", "color", "#EEF4FF"),
    ("detail", "str", "standard"),
    ("env", "str", ""),
    ("sections", "str", ""),
    ("show_sections", "str", ""),
    ("hide_sections", "str", ""),
    ("subject_format", "str", SUBJECT_FORMAT),
    ("show_intro", "bool", False),
    ("greeting", "str", "Hi Team,"),
    ("timezone", "str", "America/Los_Angeles"),
    ("brand_color", "color", "#0056D2"),
    ("max_width", "int", 0, 0, 1200),            # 0 = auto, see card_width
    ("logo_url", "str", ""),
    ("team_logo_url", "str", ""),
    ("team_name", "str", ""),
    ("alert_email", "str", ""),
    ("servicenow_url", "str", ""),
    ("slack_url", "str", ""),
    ("charter_url", "str", TEAM_CHARTER_URL),
    ("runbook_url", "str", ""),
    ("error_file_url", "str", ""),
    ("error_time", "str", ""),
    ("recipe_id", "str", ""),
    ("history", "bool", True),
    ("history_days", "int", 90, 1, 400),
    ("chart_days", "int", 30, 7, 60),
    ("similar_limit", "int", 5, 0, 20),
    ("cross_recipe_days", "int", 7, 0, 60),
    ("similarity", "float", 0.6, 0.3, 1.0),
    ("data_table_id", "str", ERROR_TABLE_ID),
    ("history_rows_json", "str", ""),
    ("mask_history_pii", "bool", True),
    ("job_context", "bool", True),
    ("recent_jobs", "int", 20, 0, 100),
    ("workato_api_base", "str", WORKATO_API),
    ("show_editor", "bool", False),
    ("show_developer", "bool", False),
    ("show_last_updater", "bool", True),
    ("details_layout", "str", "compact"),
    ("azure_url", "str", AZURE_URL),
    ("ai_temperature", "float", 0.2, 0.0, 1.0),
    ("ai_max_tokens", "int", 900, 200, 2000),
    ("ai_redact", "bool", True),
    ("ai_instructions", "str", ""),
    ("auto_escalate", "bool", False),
    ("escalate_after", "int", 5, 2, 100),
    ("log_row", "bool", True),
    ("reprocess_policy", "str", "ai"),
    ("reprocess_min_confidence", "str", "medium"),
    ("retry_keywords", "str", ""),               # user, 2026-12-02: extra words (comma separated) that make an error worth a re-run, see rules_decision
    ("auto_reprocess", "bool", True),
    ("max_auto_repeats", "int", 1, 0, 10),
    ("email_when_reprocessable", "bool", False),
    ("notify_on_repeat_failure", "bool", True),
    ("reprocess_via_slack", "bool", True),       # user, 2026-12-01: false = no Reprocess button on the Slack alert (rides in alert_json)
    ("allowed_jira_ticket_creation", "bool", True),    # user, 2026-12-09: blank = the "Create Jira ticket" button shows; false hides it
    ("auto_create_jira_ticket", "bool", False),        # true = a Jira ticket for every notified error, no button (jira_create)
    ("jira_ticket_via_slack", "bool", True),           # true = the button too (as allowed does); false = no button in Slack
    ("jira_labels", "str", "workato-error"),           # the ticket's labels; the kind of error is added
    ("summary_to", "str", ""),                   # run_mode = summary: one address for the whole summary (blank = each row's Email)
    ("summary_statuses", "str", "Created, Failed Again"),
    ("summary_default_frequency", "int", 7, 1, 365),
    ("summary_default_error_limit", "int", 20, 0, 1000000),
    ("summary_send_all", "bool", False),
    ("summary_mark_notified", "bool", True),
    ("summary_recent_rows", "int", 5, 0, 25),
    ("summary_show_pending", "bool", True),
    ("summary_show_systems", "bool", False),     # user, 2026-12-02: the source/object lines under a recipe were noise
    ("summary_subject_format", "str", ""),
    ("summary_read_limit", "int", 5000, 200, 20000),
    ("slack_channel_id", "str", ""),             # alert: stored on the row, so the summary knows where this recipe's errors go
    ("summary_slack", "bool", True),             # run_mode = summary: build one Slack message + CSV per recipe and channel
    ("summary_fetch_files", "bool", True),       # ... and copy each run's error file (failed records) into that CSV
    ("allowed_jira_user_ids", "str", ""),        # alert: extra Slack ids (comma list) who may create a ticket from the summary
    ("repeat_limit", "int", 10, 1, 100),         # run_mode = repeat
    ("repeat_max_count", "int", 3, 1, 20),
    ("repeat_max_age_days", "int", 3, 1, 90),
    ("dry_run", "bool", False),
    ("max_table_rows", "int", 25, 1, 500),
    ("max_error_chars", "int", 3000, 200, 20000),
    ("max_signals", "int", 6, 0, 12),
    ("time_budget", "int", 45, 5, 85),
    ("http_timeout", "int", 12, 3, 60),
    ("html_limit_kb", "int", 100, 20, 2000),
    ("always_render", "bool", False),
    ("config_json", "str", ""),
    ("now", "str", ""),
    ("data_tables_base", "str", DATA_TABLES_API),
)
CONFIG_ONLY = {"data_tables_base", "show_last_updater", "details_layout"}
# run_mode: alert (default: one error, as the error recipe has always been called) | summary | repeat. The scheduler recipes
# call the same error recipe with summary (daily) or repeat (every 3 hours); see SCHEDULED RUNS below.
RUN_MODES = ("alert", "summary", "repeat")
RUN_MODE_ALIASES = {"": "alert", "error": "alert", "notify": "alert", "notification": "alert", "digest": "summary",
                    "summarise": "summary", "summarize": "summary", "rerun": "repeat", "repeater": "repeat",
                    "reprocess": "repeat", "retry": "repeat"}
# look: new (default) | calm | old. "detailed" is another name for new.
LOOK_ALIASES = {"detailed": "new", "rich": "new"}
# hero_layout: error (default: the main error is the title) | pills (the 2.0 header: pills, then the recipe name; "new"
# was its name in 2.0, so a recipe that passes new keeps it) | classic.
HERO_ALIASES = {"new": "pills", "error_first": "error"}
# palette: blue (default: Coursera blue, light blue, grey) | severity (the 2.0 colours).
PALETTE_ALIASES = {"coursera": "blue", "colour": "severity", "color": "severity", "colours": "severity",
                   "colors": "severity", "full": "severity"}
# What the old recipe read from its trigger's context and from its file steps. The new
# recipe maps them in: the callable trigger's calling recipe / job, and the outputs of
# "Create file" and "Generate shareable file link" (Python can't use Workato file storage).
EXTRA_INPUTS = ("calling_recipe_id", "calling_job_id", "error_file_path", "error_file_expires_in")
INPUT_NAMES = tuple(BASE_INPUTS) + EXTRA_INPUTS + tuple(s[0] for s in SETTINGS if s[0] not in CONFIG_ONLY)

# Errors that usually clear up when the same job simply runs again.
TRANSIENT = {"timeout", "rate_limit", "network", "server_error", "record_lock"}
# How the reprocess decision is named in the email.
# Workato has no owner field. Only authors at this domain count (versions by contractors or service accounts are skipped):
# the owner (output developer_*) wrote the first such version, the last updater wrote the newest such one. The same rules
# as the genie console's responder; at most this many versions are walked from each end. show_last_updater = no (config_json)
# shows the owner only.
DEVELOPER_EMAIL_DOMAIN = "coursera.org"
DEVELOPER_MAX_VERSIONS = 30
DECISION_SOURCES = {"ai": "AI", "ai+rules": "AI + rules", "rules": "rules", "input": "caller"}
CONFIDENCE = {"": 0, "low": 1, "medium": 2, "high": 3}

# The error log row, in the data table's own column names (the old recipe's two upserts).
TABLE_ROW_KEYS = (
    ("job_url", "Job URL"), ("date", "Date"), ("error_message", "Error Message"),
    ("frequency", "Frequency"), ("recipe_name", "Recipe Name"), ("error_limit", "Error Limit"),
    ("error_timestamp", "Error TimeStamp"), ("email", "Email"), ("source_system", "Source System"),
    ("target_system", "Target System"), ("source_object", "Source Object"),
    ("target_object", "Target Object"), ("status", "Status"), ("recipe_id", "Recipie Id"),
    ("job_id", "Job Id"), ("master_job_id", "Master Job ID"), ("reprocess_count", "Reprocess Count"),
    ("reprocess_flag", "Reprocess_Flag"), ("error_file_path", "Error File Path"),
    ("error_file_sharable_url", "Error File Sharable URL"),
    ("sharable_link_expires_on", "Sharable Link Expires on"),
)

# What the daily summary needs to know about the call that logged the row (user, 2026-12-02: one Slack message per recipe, in
# the recipe's own channel, with a Create Jira ticket button). Written only for a call with a slack_channel_id, and dropped
# when the table does not have the columns yet, so logging never depends on them.
ALERT_COLUMNS = (("alert_slack_channel", "Alert Slack Channel"), ("alert_jira", "Alert Jira Allowed"),
                 ("alert_jira_users", "Alert Jira Users"))

OUTPUT_DEFAULTS = (
    ("ok", False), ("error", ""), ("warnings", []),
    ("action", "notify"), ("send_email", True), ("to_email", ""),
    ("html", ""), ("subject", ""), ("preheader", ""), ("text_body", ""),
    ("reprocessable", False), ("reprocess_source", ""), ("reprocess_reason", ""),
    ("reprocess_confidence", ""), ("reprocess_attempted", False), ("reprocess_enqueued", False),
    ("reprocess_job_id", ""), ("reprocess_error", ""), ("master_job_id", ""),
    ("table_row", {}), ("table_row_json", ""),
    ("row_logged", False), ("row_action", ""), ("row_record_id", ""), ("row_error", ""),
    ("look_used", ""), ("sections_rendered", []),
    ("priority", ""), ("priority_escalated", False), ("severity_color", ""), ("env", ""),
    ("error_category", ""), ("error_category_label", ""), ("error_signature", ""),
    ("headline", ""), ("is_batch", False), ("records_total", 0), ("records_failed", 0),
    ("success_rate", ""),
    ("explanation_source", ""), ("ai_error", ""), ("functional_summary", ""), ("technical_summary", ""),
    ("likely_causes", []), ("next_steps", []),
    ("history_used", False), ("history_total", 0), ("history_same_type", 0),
    ("history_7d", 0), ("history_trend", ""), ("first_seen", ""), ("last_seen", ""),
    ("is_recurring", False), ("other_recipes_affected", 0),
    ("job_context_used", False), ("recipe_running", ""), ("developer_name", ""), ("developer_email", ""),
    ("last_updater_name", ""), ("last_updater_email", ""),
    ("recent_jobs_checked", 0),
    ("recent_jobs_failed", 0),
    ("signals", []), ("html_bytes", 0), ("elapsed_ms", 0),
    ("alert_json", ""),
    ("email_skipped", ""),                  # why no email html was made on purpose (notify_via = slack), else blank
    ("jira_create", False), ("jira_button", False), ("jira_summary", ""), ("jira_description", ""),
    ("jira_business_value", ""), ("jira_impact", ""), ("jira_priority", ""), ("jira_labels", ""),
    ("run_mode", "alert"), ("run_note", ""), ("emails", []), ("slack_summaries", []),
    ("summary_groups", 0), ("summary_due", 0), ("summary_errors", 0), ("rows_marked", 0), ("rows_mark_failed", 0),
    ("repeat_checked", 0), ("repeat_enqueued", 0), ("repeat_failed", 0), ("repeat_results", []),
)

# ------------------------------------------------------------------------------ look

FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
MONO = "'SFMono-Regular',Consolas,'Liberation Mono',Menlo,monospace"
INK, TEXT, MUTED, FAINT = "#0F172A", "#334155", "#64748B", "#94A3B8"
LINE, SOFT, PANEL = "#E2E8F0", "#F8FAFC", "#F1F5F9"
GOOD, GOOD_SOFT, BAD, BAD_SOFT = "#15803D", "#F0FDF4", "#B91C1C", "#FEF2F2"
WARN, WARN_SOFT, INFO, INFO_SOFT = "#B45309", "#FFFBEB", "#1D4ED8", "#EFF6FF"

SEVERITY = {
    "CRITICAL": {"label": "Critical", "emoji": "🚨", "color": "#DC2626", "soft": "#FEF2F2",
                 "ink": "#991B1B", "line": "#FECACA"},
    "HIGH": {"label": "High", "emoji": "❗", "color": "#EA580C", "soft": "#FFF7ED",
             "ink": "#9A3412", "line": "#FED7AA"},
    "MEDIUM": {"label": "Medium", "emoji": "⚠️", "color": "#D97706", "soft": "#FFFBEB",
               "ink": "#92400E", "line": "#FDE68A"},
    "LOW": {"label": "Low", "emoji": "ℹ️", "color": "#2563EB", "soft": "#EFF6FF",
            "ink": "#1E40AF", "line": "#BFDBFE"},
    # user, 2026-12-07: a fifth, lowest level, for alerts that are only for information
    "INFO": {"label": "Info", "emoji": "🟢", "color": "#16A34A", "soft": "#F0FDF4",
             "ink": "#166534", "line": "#BBF7D0"},
}
PRIORITY_ALIASES = {"P1": "CRITICAL", "SEV1": "CRITICAL", "URGENT": "CRITICAL", "BLOCKER": "CRITICAL",
                    "P2": "HIGH", "SEV2": "HIGH", "MAJOR": "HIGH", "P3": "MEDIUM", "SEV3": "MEDIUM",
                    "NORMAL": "MEDIUM", "MODERATE": "MEDIUM", "P4": "LOW", "SEV4": "LOW",
                    "MINOR": "LOW", "INFO": "INFO", "INFORMATION": "INFO", "INFORMATIONAL": "INFO",
                    "FYI": "INFO", "NOTICE": "INFO", "P5": "INFO", "SEV5": "INFO"}
PRIORITY_ORDER = ("INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL")

# The frame colours are the current email's env_color values, so both looks match.
ENVIRONMENTS = {
    "PROD": {"label": "Production", "frame": "#EEF1F4", "chip": "#0F172A", "chip_text": "#FFFFFF"},
    "DEV": {"label": "Development", "frame": "#D1FAE5", "chip": "#047857", "chip_text": "#FFFFFF"},
    "_": {"label": "", "frame": "#FFF8E1", "chip": "#B45309", "chip_text": "#FFFFFF"},
}
ENV_ALIASES = {"PRODUCTION": "PROD", "PRD": "PROD", "DEVELOPMENT": "DEV"}

TITLES = {
    "kpis": "", "flow": "Where it broke", "story": "What happened", "signals": "Signals worth knowing",
    "error": "Error message", "records": "Failed records", "history": "Failure history",
    "job": "Workato job & recipe", "details": "Technical details", "actions": "",
    "functional": "In plain words", "technical": "Under the hood", "causes": "Likely cause",
    "steps": "Next steps", "status": "At a glance", "error_details": "Error details", "error_full": "Full error message",
}
ICONS = {"flow": "🧭", "story": "🧠", "signals": "💡", "error": "🧯", "records": "🧾",
         "history": "📈", "job": "⚙️", "details": "🔧", "functional": "👥", "technical": "🛠️",
         "causes": "🎯", "steps": "✅"}

APP_NAMES = {"salesforce": "Salesforce", "netsuite": "NetSuite", "misc": "Workato",
             "misc_dsl": "Workato", "workato_recipe_function": "Workato",
             "workato_variable": "Workato", "workato_webhooks": "Workato webhooks",
             "workato_data_table": "Data tables", "workato_template": "Templates",
             "python": "Python", "ruby": "Ruby", "rest": "HTTP", "http": "HTTP",
             "slack": "Slack", "slack_bot": "Slack", "airtable": "Airtable",
             "service_now": "ServiceNow", "servicenow": "ServiceNow",
             "google_sheets": "Google Sheets", "aws_s3": "Amazon S3", "s3": "Amazon S3",
             "databricks": "Databricks", "snowflake": "Snowflake", "open_ai": "OpenAI",
             "openai": "OpenAI", "jira": "Jira", "email": "Email", "logger": "Logger",
             "lookup_table": "Lookup tables", "variables": "Variables", "list": "Lists"}
# Errors raised by these apps happen inside Workato itself, not at the source or target.
INTERNAL_APPS = {"misc", "miscdsl", "workatorecipefunction", "workatovariable", "python",
                 "ruby", "logger", "variables", "list", "lookuptable", "workatotemplate",
                 "workatodatatable", "workato", "utility", "jsonparser", "csvparser",
                 "workatofiles"}
SYSTEM_SYNONYMS = (("saleforce", "salesforce"), ("sfdc", "salesforce"), ("ns", "netsuite"),
                   ("snow", "servicenow"), ("amazons3", "s3"), ("awss3", "s3"))
# Connectors that only call some third-party system over HTTP. An error from one of them is that system's answer, so it is
# never Workato's own (see failing_node).
GENERIC_CALL_APPS = {"rest", "http", "httpclient", "restapi", "restclient", "soap", "graphql", "openapi"}
# Kinds of error that only another system can give, whichever connector made the call.
REMOTE_CATEGORIES = {"duplicate", "converted_lead", "record_lock", "rate_limit", "auth", "permission", "field_access",
                     "invalid_reference", "server_error", "bad_request", "network"}
# Kinds that come from Workato's own logic or formulas.
INTERNAL_CATEGORIES = {"formula", "missing_input", "stopped_recipe", "stop_job"}
# Words in a system name that say nothing about which system it is.
GENERIC_NAME_WORDS = {"service", "services", "system", "systems", "api", "app", "application", "prod", "production",
                      "sandbox", "sb", "uat", "dev", "test", "the"}

# ------------------------------------------------------------------- classification

# (key, label, icon, patterns). The first category with a matching pattern wins, so the
# specific ones come first. config_json "category_rules" adds rules in front of these.
CATEGORIES = (
    ("duplicate", "Duplicate record", "👯",
     (r"DUPLICATE_VALUE", r"duplicate (external )?id", r"duplicate value", r"DUPLICATES_DETECTED",
      r"duplicate key", r"already exists", r"duplicate record")),
    ("converted_lead", "Converted lead", "🔒", (r"CANNOT_UPDATE_CONVERTED_LEAD", r"converted lead")),
    ("record_lock", "Record locked", "⏳", (r"UNABLE_TO_LOCK_ROW", r"record currently unavailable")),
    ("stopped_recipe", "Called recipe is stopped", "⏹️",
     (r"call a stopped recipe", r"recipe is stopped", r"recipe is not running")),
    ("rate_limit", "Rate / concurrency limit", "🚦",
     (r"too many requests", r"rate.?limit", r"limit exceeded", r"REQUEST_LIMIT_EXCEEDED",
      r"concurren(t|cy) (request )?limit", r"throttl", r"quota exceeded", r"status\W{0,3}429")),
    ("auth", "Authentication / connection", "🔑",
     (r"unauthori[sz]ed", r"invalid_grant", r"access_denied", r"INVALID_SESSION_ID",
      r"connection is broken", r"please (re)?connect", r"token (has )?expired", r"expired token",
      r"authentication (failed|failure|error)", r"invalid (api )?key", r"invalid_client",
      r"invalid credentials", r"status\W{0,3}401")),
    ("permission", "Permission denied", "🚫",
     (r"forbidden", r"INSUFFICIENT_ACCESS", r"insufficient (access|privileges)",
      r"not authori[sz]ed to", r"permission denied", r"status\W{0,3}403")),
    ("timeout", "Timeout", "⏱️",
     (r"time(d)?[ -]?out", r"no activity within", r"exceeded \d+ seconds", r"execution expired",
      r"deadline exceeded")),
    ("field_access", "Field access / mapping", "🧩",
     (r"unable to create/update fields", r"INVALID_FIELD_FOR_INSERT_UPDATE", r"INVALID_FIELD\b",
      r"no such column", r"not (writeable|editable|insertable|updateable)")),
    ("invalid_reference", "Invalid reference value", "🔗",
     (r"INVALID_CROSS_REFERENCE_KEY", r"invalid cross reference", r"INVALID_ID_FIELD",
      r"invalid value for the resource or sub-resource field", r"ENTITY_IS_DELETED", r"MALFORMED_ID",
      r"invalid reference")),
    ("validation", "Data validation", "📋",
     (r"FIELD_CUSTOM_VALIDATION_EXCEPTION", r"REQUIRED_FIELD_MISSING", r"STRING_TOO_LONG",
      r"INVALID_EMAIL_ADDRESS", r"restricted picklist", r"incorrect format", r"invalid format",
      r"not valid json", r"FIELD_INTEGRITY_EXCEPTION", r"INVALID_TYPE_ON_FIELD",
      r"NUMBER_OUTSIDE_VALID_RANGE", r"invalid (date|number|email)", r"data value too large")),
    ("missing_input", "Missing required input", "❔",
     (r"must be present", r"is required", r"missing required", r"can'?t be blank",
      r"cannot be blank")),
    ("formula", "Formula / data shape", "🧮",
     (r"error calculating input", r"no method", r"undefined method", r"for nil\b", r"nil:NilClass",
      r"missing field value", r"NoMethodError", r"TypeError", r"KeyError")),
    ("not_found", "Not found", "🔍",
     (r"not found", r"\bno \w[\w ]{0,60}? found", r"does not exist", r"NOT_FOUND", r"failed to retrieve",
      r"status\W{0,3}404")),
    ("network", "Network / connectivity", "📡",
     (r"connectionerror", r"connection (refused|reset)", r"failed to open tcp", r"getaddrinfo",
      r"\bssl\b", r"econnreset", r"httpsconnectionpool", r"could not connect",
      r"name or service not known")),
    ("server_error", "Upstream service error", "🔥",
     (r"internal (server )?error", r"service unavailable", r"bad gateway", r"thrift server",
      r"unexpected error", r"server error", r"status\W{0,3}5\d\d")),
    ("bad_request", "Request rejected", "⛔",
     (r"bad request", r"invalid request", r"malformed", r"unprocessable", r"status\W{0,3}4\d\d")),
    ("partial_batch", "Partial batch failure", "📦",
     (r"records? failed", r"failed to synchroni[sz]e", r"total records", r"however,? it failed",
      r"partially (failed|processed)")),
)
# Messages seen in the error log that the rules above leave unclassified. They go in FRONT of CATEGORIES; a rule with no label
# takes the label and icon of the category of the same key. error_dashboard.py has the same list (test_error_dashboard checks
# they stay equal), so an error has the same category in the alert and on the dashboard.
EXTRA_RULES = (
    ("multi_match", "Ambiguous match", "🎯",
     (r"more than \d+ records? matched", r"matched more than one record", r"multiple records? (matched|found)")),
    ("rate_limit", "", "", (r"exceeded your limit of", r"requests per (second|minute|three seconds)")),
    ("missing_input", "", "", (r"please enter value\(?s?\)? for",)),
    ("invalid_reference", "", "", (r"invalid [\w ]{0,30}reference key", r"is not a valid salesforce id")),
    ("partial_batch", "", "", (r"error occ?u?r+ed while processing [\w ]{1,60} records",)),
    ("validation", "", "", (r"input data too big", r"not a valid email", r"more than the maximum number",
                            r"data validation error", r"maximum (length|number of characters)")),
    ("bad_request", "", "", (r"request header fields too large", r"bad uri")),
)
UNKNOWN = ("unknown", "Unclassified error", "❓")
STOP_JOB = ("stop_job", "Stopped by recipe logic", "🛑")
# Categories where the same error in other recipes points at one shared cause.
SYSTEMIC = {"auth", "permission", "rate_limit", "timeout", "network", "server_error",
            "stopped_recipe", "record_lock"}

# What each category means, in plain words and for an engineer, with likely causes and
# steps. {target} {source} {object} {app} {step} are filled in. config_json "playbook"
# overrides any field of any category, and "runbooks" maps a category to a link.
PLAYBOOK = {
    "duplicate": {
        "functional": "{target} refused them because another record already uses the same unique key, or the same record appears more than once in the load.",
        "technical": "{target} rejected the write with a duplicate-key error (such as `DUPLICATE_VALUE`) on an external ID or unique field. In a bulk upsert, two rows with the same external ID in one batch cause this too.",
        "causes": ["The same key appears more than once in the source file or batch",
                   "A record with this key already exists, created by another process",
                   "The key is formatted differently (case, padding, suffix), so the upsert found no match and tried to insert"],
        "steps": ["Check the source for repeated keys and de-duplicate before the upsert",
                  "Search {target} for the key to see which record already holds it",
                  "Merge or skip true duplicates, then reprocess only the failed rows"]},
    "converted_lead": {
        "functional": "Those leads were already converted into contacts or accounts, and converted leads can't be changed.",
        "technical": "Salesforce returned `CANNOT_UPDATE_CONVERTED_LEAD`: the Lead has `IsConverted = true` and is read-only through the API.",
        "causes": ["The lead was converted after the source event was created",
                   "The lookup matches leads without filtering out converted ones"],
        "steps": ["Filter on `IsConverted = false` in the lead lookup, or update the converted Contact/Account instead",
                  "If no business data is lost, treat this error as expected and stop alerting on it"]},
    "record_lock": {
        "functional": "{target} was busy updating the same record for another process, so this update was refused. A retry usually works.",
        "technical": "Row lock contention (`UNABLE_TO_LOCK_ROW`): another transaction holds a lock on the record or its parent.",
        "causes": ["Several jobs updating the same parent record at once",
                   "A bulk load running at the same time as the recipe"],
        "steps": ["Retry with back-off", "Lower the recipe's concurrency or group updates by parent record",
                  "Look for other integrations or bulk jobs running at the same time"]},
    "stopped_recipe": {
        "functional": "This recipe hands work to another recipe that is switched off, so that part of the work didn't happen.",
        "technical": "A callable recipe or function was called while stopped (\"Can't call a stopped recipe\").",
        "causes": ["The called recipe was stopped for maintenance or after an error",
                   "A deployment stopped it and it wasn't started again"],
        "steps": ["Find out why the called recipe stopped, then start it",
                  "Rerun the failed jobs once it is running"]},
    "rate_limit": {
        "functional": "{app} asked Workato to slow down because too many requests arrived at once. The data is delayed, not lost, if the job is retried.",
        "technical": "A rate or concurrency limit was hit (HTTP 429, \"limit exceeded\", or a concurrent request limit), so the platform throttled the call.",
        "causes": ["Many jobs ran at the same time", "The daily API allowance is nearly used up",
                   "Another integration uses the same quota"],
        "steps": ["Retry with exponential back-off", "Lower recipe concurrency or send more records per call",
                  "Check API usage in {app}"]},
    "auth": {
        "functional": "Workato couldn't sign in to {app}, so nothing moved in this step. Anything else that uses this connection is probably affected until it's fixed.",
        "technical": "Authentication failed (401, invalid session, or a broken connection): the connection's token or credentials are expired, revoked or wrong.",
        "causes": ["The OAuth token expired or was revoked", "The password, API key or integration user changed",
                   "The integration user was frozen or lost its licence"],
        "steps": ["Reconnect the {app} connection in Workato", "Check that the integration user is active and its credentials are current",
                  "Rerun the failed jobs after reconnecting"]},
    "permission": {
        "functional": "Workato reached {app}, but the integration account isn't allowed to do this, so the change wasn't made.",
        "technical": "Access was denied (403 or insufficient access): the connection's user lacks permission on the object, field or record.",
        "causes": ["The integration user is missing an object or field permission",
                   "Sharing rules hide the target record", "A permission set was removed in a recent change"],
        "steps": ["Check the integration user's profile and permission sets", "Confirm it can see the specific record",
                  "Rerun the job once access is granted"]},
    "timeout": {
        "functional": "A step took too long and was stopped, so this run didn't finish. It may work if retried when systems are less busy.",
        "technical": "The step went over its time limit (connector timeout, code step timeout, or no activity within the window).",
        "causes": ["Too much data handled in one call", "The external system answered slowly",
                   "A slow loop or query in the recipe"],
        "steps": ["Find the slowest step in the job and check how much data it handled",
                  "Split the work into smaller batches or pages", "Retry; if it repeats, optimise the query or raise the timeout"]},
    "field_access": {
        "functional": "{target} wouldn't accept values for some fields, so those records weren't fully updated.",
        "technical": "The integration user can't write the listed fields: field-level security, a read-only or formula field, or a field missing from the object.",
        "causes": ["Field-level security doesn't give the integration profile edit access",
                   "A field was renamed, deleted or made read-only", "The mapping writes to a field on the wrong object"],
        "steps": ["Check field-level security for the fields named in the error",
                  "Confirm the fields exist and can be edited", "Fix or remove the mapping, then reprocess"]},
    "invalid_reference": {
        "functional": "Some records point to something that doesn't exist or isn't allowed in {target}, such as an owner, account or picklist value, so they weren't saved.",
        "technical": "A lookup or reference field holds an ID or value {target} doesn't accept (`INVALID_CROSS_REFERENCE_KEY`, or an invalid sub-resource value).",
        "causes": ["The referenced record was deleted or never synced",
                   "An ID from another environment (sandbox vs production)", "The value isn't a valid option for that field"],
        "steps": ["Look up the value named in the error in {target}",
                  "Sync the referenced record first, or map a valid default", "Reprocess the failed records"]},
    "validation": {
        "functional": "Some data didn't meet {target}'s rules (format, required value or allowed list), so it was rejected.",
        "technical": "A validation rule, data type or format check failed when writing to {target}.",
        "causes": ["Source data is empty or in an unexpected format", "A validation rule was added or changed in {target}",
                   "A picklist or allowed value changed"],
        "steps": ["Compare the failing value with the field's rules in {target}",
                  "Add a clean-up or formatting step to the recipe", "Reprocess once the data or the rule is fixed"]},
    "missing_input": {
        "functional": "The recipe was missing a value it needs, so this run stopped.",
        "technical": "A required input was blank at run time (\"must be present\" or \"is required\").",
        "causes": ["An earlier step returned an empty value", "A datapill mapped here is optional and wasn't filled"],
        "steps": ["Open the job and check the input of step {step}", "Add a default value or a condition that skips blanks"]},
    "formula": {
        "functional": "The recipe met data it didn't expect, such as an empty or differently shaped value, so a calculation failed and the run stopped.",
        "technical": "A formula failed at run time: a nil value, a missing field or the wrong type (for example \"no method ... for nil\").",
        "causes": ["An optional field was empty for this record", "The upstream response changed shape",
                   "Text, number and list types were mixed"],
        "steps": ["Open the job and check the inputs of step {step}", "Guard the formula with `.present?` or a default",
                  "Add a test case with empty values"]},
    "not_found": {
        "functional": "Workato looked for a record or resource that wasn't there, so this item couldn't be processed.",
        "technical": "A lookup came back empty or the API answered 404 Not Found.",
        "causes": ["The record was deleted or hasn't been created yet", "The wrong ID or key is mapped",
                   "The step points at the wrong environment or endpoint"],
        "steps": ["Search for the key in the system named in the error", "Check the ID mapping in step {step}",
                  "Decide whether missing records should be created or skipped"]},
    "network": {
        "functional": "Workato couldn't reach {app} because of a network problem. This is usually temporary.",
        "technical": "The connection failed before any answer came back (DNS, TLS, connection refused or reset).",
        "causes": ["A temporary network or DNS problem", "The service or on-prem agent is down",
                   "A certificate or firewall change"],
        "steps": ["Check the system's status page or the on-prem agent", "Retry the job",
                  "If it continues, check certificates and allow-lists"]},
    "server_error": {
        "functional": "{app} had an internal problem while handling the request. The problem is on their side and often clears up by itself.",
        "technical": "The upstream service answered with a 5xx or internal error.",
        "causes": ["An outage or slowdown at the provider", "A request that hits a bug or limit at the provider"],
        "steps": ["Check the provider's status page", "Retry the job",
                  "If the same record keeps failing, capture the request and raise it with the provider"]},
    "bad_request": {
        "functional": "{app} refused the request as invalid, so the data wasn't sent.",
        "technical": "The API answered 4xx (Bad Request): the payload or parameters don't match what it expects.",
        "causes": ["A required parameter is missing or empty", "The payload format or API version changed"],
        "steps": ["Inspect the request in step {step}", "Compare it with the API documentation", "Fix the mapping and rerun"]},
    "multi_match": {
        "functional": "{target} found more than one record that fits, so it could not tell which one to change and left the change undone.",
        "technical": "A lookup or update matched several records (\"More than 1 record matched the given criteria\"): the condition does not identify a single record.",
        "causes": ["Duplicate records in {target} share the value the recipe searches on",
                   "The search condition is too loose (a name or a partial key instead of a unique id)"],
        "steps": ["Find the records that match in {target} and merge or remove the duplicates",
                  "Make the lookup unique: search on an external id or add another condition",
                  "Reprocess once the match is unique"]},
    "partial_batch": {
        "functional": "Most records went through, but some didn't. The failed ones are listed in this email.",
        "technical": "A batch or bulk operation finished with record-level failures.",
        "causes": ["Data problems in the failed rows (see the error column of each)"],
        "steps": ["Group the failed rows by error message", "Fix the data for each group",
                  "Reprocess only the failed rows"]},
    "stop_job": {
        "functional": "The recipe stopped this run on purpose because a business check failed, usually missing or unexpected data.",
        "technical": "A Stop job step ended the job with an error.",
        "causes": ["The record didn't meet a condition the recipe requires"],
        "steps": ["Read the stop reason in the error message", "Fix the source data or adjust the condition"]},
    "unknown": {
        "functional": "Something went wrong in this run. The details in this email show where and what.",
        "technical": "The error didn't match a known pattern; check the failing step and the raw message.",
        "causes": ["See the raw error message in this email"],
        "steps": ["Open the job and check the failing step's input and output",
                  "Search earlier alerts for the same message"]},
}

AI_SYSTEM = (
    "You explain Workato integration failures for Coursera's IT Integrations team inside an "
    "alert email. Readers are the engineers who will fix it and the business owners who need "
    "to know the impact. Use ONLY the facts in the JSON you are given. Never invent record "
    "counts, names, IDs, dates, or system behaviour the facts don't support, and don't present "
    "a guess as certain: when unsure, say what to check. Plain, specific, calm language; no "
    "emoji, no hype, no apologies. Wrap field names, identifiers and error codes in backticks.\n"
    "Return a JSON object with exactly these keys:\n"
    "headline: one sentence, at most 16 words: what failed and the impact.\n"
    "functional_summary: 1-3 sentences, at most 60 words, for a non-technical reader: which "
    "data or process was affected and what it means for the business. No error codes.\n"
    "technical_summary: 1-3 sentences, at most 70 words, for an engineer: where it failed "
    "(system, step), the error code or mechanism, and the most likely reason.\n"
    "likely_causes: array of 1-3 short strings, most likely first.\n"
    "next_steps: array of 2-4 short imperative steps an engineer can take now, most useful "
    "first. Suggest reprocessing only after the fix.\n"
    "confidence: low, medium or high: how well the facts support your explanation.\n"
    "reprocessable: yes or no. Workato may re-run this whole job unchanged, with the same "
    "trigger data, if you say yes. Say yes ONLY when the cause is transient and a re-run is both "
    "likely to succeed and safe: a timeout, a rate or concurrency limit, a network error, a 5xx "
    "from the provider, a record lock, or an outage that has cleared. Say no when data, mapping, "
    "configuration, permissions or credentials must be fixed first, when the recipe stopped the "
    "job on purpose, when the same error has already come back after a reprocess, or when a "
    "re-run could create duplicates or write the same records twice. When unsure, say no.\n"
    "reprocess_reason: one sentence, at most 30 words, explaining the reprocessable answer."
)

# user, 2026-12-07: ai = off but ai_reprocess = on asks Azure only this, with a small answer (fewer tokens than the full story).
AI_REPROCESS_SYSTEM = (
    "You decide whether a failed Workato integration job should be re-run unchanged. Use ONLY the facts in the JSON "
    "you are given.\n"
    "Return a JSON object with exactly these keys:\n"
    "reprocessable: yes or no. Workato may re-run this whole job unchanged, with the same trigger data, if you say yes. "
    "Say yes ONLY when the cause is transient and a re-run is both likely to succeed and safe: a timeout, a rate or "
    "concurrency limit, a network error, a 5xx from the provider, a record lock, or an outage that has cleared. Say no "
    "when data, mapping, configuration, permissions or credentials must be fixed first, when the recipe stopped the job "
    "on purpose, when the same error has already come back after a reprocess, or when a re-run could create duplicates "
    "or write the same records twice. When unsure, say no.\n"
    "reprocess_reason: one sentence, at most 30 words, explaining the answer, in plain words.\n"
    "confidence: low, medium or high."
)
AI_REPROCESS_MAX_TOKENS = 150

HISTORY_COLUMNS = ("Date", "Status", "Reprocess Count", "Error TimeStamp", "Recipe Name",
                   "Error Message", "Recipie Id", "Job URL", "Job Id", "Master Job ID",
                   "Source System", "Target System")
HISTORY_FIELDS = {  # normalised column name(s) for each field a history row needs
    "date": ("date",), "ts": ("error_timestamp", "error_time", "timestamp"),
    "recipe_id": ("recipie_id", "recipe_id"), "recipe_name": ("recipe_name",),
    "message": ("error_message", "message", "error_details"), "status": ("status",),
    "job_id": ("job_id",), "master_job_id": ("master_job_id",), "job_url": ("job_url",),
    "reprocess_count": ("reprocess_count",), "target": ("target_system", "targetsystem"),
    "source": ("source_system", "sourcesystem"),
}

# ------------------------------------------------------------------- small helpers


def text_of(value):
    """Any input as text: None is '', lists and dicts are JSON."""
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
        return default if math.isnan(value) else int(value)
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
        return default if isinstance(value, float) and math.isnan(value) else float(value)
    text = text_of(value).strip().replace(",", "")
    try:
        return float(text) if text else default
    except ValueError:
        return default


def first(mapping, *keys):
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ""):
            return value
    return None


def esc(value):
    return htmllib.escape(text_of(value), quote=True)


def clip(value, limit):
    text = text_of(value)
    if limit and len(text) > limit:
        return text[: max(0, limit - 1)].rstrip() + "…"
    return text


def fmt_int(value):
    try:
        return "{:,}".format(int(value))
    except (TypeError, ValueError):
        return text_of(value)


def fmt_pct(rate, failed=0):
    if rate is None:
        return ""
    if failed and rate >= 99.995:                      # never round a failure up to 100%
        return "{:.2f}%".format(math.floor(rate * 100) / 100.0)
    if rate >= 99:
        return "{:.2f}%".format(rate)
    return "{:.1f}%".format(rate)


def plural(count, word, many=None):
    return "{} {}".format(fmt_int(count), word if count == 1 else (many or word + "s"))


def ordinal(n):
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return "{}{}".format(n, suffix)


def css_color(value):
    text = text_of(value).strip()
    if re.match(r"^#?[0-9A-Fa-f]{3}([0-9A-Fa-f]{3})?$", text):
        return text if text.startswith("#") else "#" + text
    if re.match(r"^[A-Za-z]{3,20}$", text):
        return text
    return ""


def safe_url(value):
    url = text_of(value).strip()
    return url if re.match(r"(?i)^(https?://|mailto:)", url) else ""


def pretty_name(value):
    """'SFDC_Services' -> 'SFDC Services'; app ids through APP_NAMES."""
    text = text_of(value).strip()
    if not text:
        return ""
    key = text.lower()
    if key in APP_NAMES:
        return APP_NAMES[key]
    return re.sub(r"[_]+", " ", text).strip()


def app_label(value, app_names=None):
    key = text_of(value).strip().lower()
    names = dict(APP_NAMES)
    names.update(app_names or {})
    if key in names:
        return names[key]
    return " ".join(w.capitalize() for w in re.split(r"[_\s]+", key) if w)


def norm_system(value):
    text = re.sub(r"[^a-z0-9]+", "", text_of(value).lower())
    for old, new in SYSTEM_SYNONYMS:
        if text.startswith(old):
            text = new + text[len(old):]
    return text


def norm_key(name):
    return re.sub(r"[^a-z0-9]+", "_", text_of(name).lower()).strip("_")


class SafeDict(dict):
    def __missing__(self, key):
        return ""


def fill(template, values):
    try:
        return text_of(template).format_map(SafeDict(values))
    except (ValueError, IndexError, KeyError):
        return text_of(template)


# ----------------------------------------------------------------- html and text

_BREAKS = re.compile(r"(?i)<\s*(br|/p|/div|/li|/tr|/h[1-6]|/table|hr)\b[^>]*>")
_OPENERS = re.compile(r"(?i)<\s*(p|div|li|tr|h[1-6])\b[^>]*>")
_TAG = re.compile(r"<[^>]+>")


def html_to_lines(value):
    """The visible text of an HTML fragment, one entry per paragraph or line."""
    text = text_of(value)
    text = re.sub(r"(?is)<(script|style|head|title)\b[^>]*>.*?</\1\s*>", " ", text)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = _BREAKS.sub("\n", text)
    text = _OPENERS.sub("\n", text)
    text = _TAG.sub("", text)
    text = htmllib.unescape(text).replace("\xa0", " ")
    lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n"))
    return [line for line in lines if line]


def plain(value):
    return " ".join(html_to_lines(value))


class _Sanitizer(HTMLParser):
    """Keeps simple formatting from error messages and drops everything risky."""
    ALLOWED = {"p", "br", "b", "strong", "i", "em", "u", "a", "ul", "ol", "li", "span", "code",
               "pre", "div", "small", "sub", "sup", "hr", "table", "thead", "tbody", "tr", "td",
               "th", "h4", "h5", "h6"}
    VOID = {"br", "hr"}
    DROP = {"script", "style", "head", "title", "iframe", "object", "embed", "noscript",
            "template", "svg", "math", "form", "textarea", "select", "button"}
    STYLE_PROPS = {"color", "font-weight", "font-style", "text-decoration", "background-color"}

    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.out, self.stack, self.dropping = [], [], 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self.DROP:
            self.dropping += 1
            return
        if self.dropping or tag not in self.ALLOWED:
            return
        kept = []
        for name, value in attrs:
            name, value = (name or "").lower(), (value or "").strip()
            if tag == "a" and name == "href" and safe_url(value):
                kept.append('href="{}"'.format(esc(value)))
            elif name == "style":
                good = []
                for decl in value.split(";"):
                    prop, _, val = decl.partition(":")
                    prop, val = prop.strip().lower(), val.strip()
                    if (prop in self.STYLE_PROPS and re.match(r"^[#\w\s.,%()-]{1,40}$", val)
                            and not re.search(r"(?i)url|expression|javascript", val)):
                        good.append("{}:{}".format(prop, val))
                if good:
                    kept.append('style="{}"'.format(esc(";".join(good))))
        if tag == "a":
            kept.append('target="_blank"')
        self.out.append("<{}{}>".format(tag, "".join(" " + a for a in kept)))
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self.DROP:
            self.dropping = max(0, self.dropping - 1)
            return
        if self.dropping or tag not in self.ALLOWED or tag in self.VOID or tag not in self.stack:
            return
        while self.stack:
            top = self.stack.pop()
            self.out.append("</{}>".format(top))
            if top == tag:
                break

    def handle_data(self, data):
        if not self.dropping:
            self.out.append(esc(data))

    def result(self):
        while self.stack:
            self.out.append("</{}>".format(self.stack.pop()))
        return "".join(self.out)


def sanitize_html(value):
    parser = _Sanitizer()
    try:
        parser.feed(text_of(value))
        parser.close()
        return parser.result()
    except Exception:  # noqa: BLE001 - a broken fragment still gets shown, as text
        return esc(plain(value))


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL_RE = re.compile(r"https?://[^\s<>\"']+")


def redact(text):
    """For anything sent to Azure: no emails, URLs, Salesforce ids or long numbers."""
    text = EMAIL_RE.sub("<email>", text_of(text))
    text = URL_RE.sub(lambda m: "<url:{}>".format(urllib_parse.urlsplit(m.group()).netloc), text)
    text = re.sub(r"\b(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?\b",
                  "<id>", text)
    return re.sub(r"\d{6,}", "<num>", text)


def mask_emails(text):
    return EMAIL_RE.sub(lambda m: "•••@" + m.group().split("@", 1)[1], text_of(text))


def fingerprint_text(value):
    """The error with the variable parts taken out, so the same error matches across runs."""
    t = plain(value).lower()
    t = EMAIL_RE.sub("<email>", t)
    t = URL_RE.sub("<url>", t)
    t = re.sub(r"\bj-[a-z0-9-]{6,}", "<job>", t)
    t = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "<uuid>", t)
    t = re.sub(r"\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(z|[+-]\d{2}:?\d{2})?", "<ts>", t)
    t = re.sub(r"\b(?=[a-z0-9]*\d)(?=[a-z0-9]*[a-z])[a-z0-9]{15,18}\b", "<id>", t)
    t = re.sub(r"\d+(\.\d+)?", "#", t)
    return re.sub(r"\s+", " ", t).strip()[:300]


def signature(fingerprint):
    return hashlib.sha1(fingerprint.encode("utf-8")).hexdigest()[:8]


def similar(a, b, threshold):
    if not a or not b:
        return False
    if a == b:
        return True
    matcher = difflib.SequenceMatcher(None, a[:200], b[:200], autojunk=False)
    return (matcher.real_quick_ratio() >= threshold and matcher.quick_ratio() >= threshold
            and matcher.ratio() >= threshold)


CODE_RE = re.compile(r"\b[A-Z][A-Z]{2,}(?:_[A-Z]{2,})+\b")
HTTP_RE = re.compile(r"\b([45]\d\d)\s+(Bad Request|Unauthorized|Forbidden|Not Found|Conflict|"
                     r"Too Many Requests|Internal Server Error|Bad Gateway|Service Unavailable|"
                     r"Gateway Time-?out|Unprocessable Entity|Request Timeout|Method Not Allowed)\b",
                     re.I)


def error_codes(value):
    text = plain(value)
    codes = CODE_RE.findall(text)
    codes += ["HTTP {}".format(m.group(1)) for m in HTTP_RE.finditer(text)]
    seen, out = set(), []
    for code in codes:
        if code not in seen:
            seen.add(code)
            out.append(code)
    return out


def category_rules(extra):
    rules = []
    for rule in (extra.get("category_rules") or []):
        if isinstance(rule, dict) and rule.get("key") and rule.get("patterns"):
            rules.append((text_of(rule["key"]), text_of(rule.get("label") or rule["key"]),
                          text_of(rule.get("icon") or "❓"), tuple(rule["patterns"])))
    labels = {key: (label, icon) for key, label, icon, _ in CATEGORIES}
    labels.update({key: (label, icon) for key, label, icon, _ in EXTRA_RULES if label})
    extras = tuple((key, labels[key][0], labels[key][1], patterns) for key, _, _, patterns in EXTRA_RULES)
    compiled = []
    for key, label, icon, patterns in tuple(rules) + extras + CATEGORIES:
        regs = []
        for pattern in patterns:
            try:
                regs.append(re.compile(pattern, re.I))
            except re.error:
                continue
        compiled.append((key, label, icon, regs))
    return compiled


def classify(value, rules):
    text = plain(value)
    if not text:
        return "unknown"
    for key, _, _, regs in rules:
        for reg in regs:
            if reg.search(text):
                return key
    return "unknown"


def category_info(key, rules):
    for k, label, icon, _ in rules:
        if k == key:
            return label, icon
    if key == STOP_JOB[0]:
        return STOP_JOB[1], STOP_JOB[2]
    return UNKNOWN[1], UNKNOWN[2]


# ------------------------------------------------------------------ time and dates


class _USPacific(tzinfo):
    """America/Los_Angeles for a Python without zoneinfo data."""

    @staticmethod
    def _window(year):
        march8 = datetime(year, 3, 8, 2)
        nov1 = datetime(year, 11, 1, 2)
        return (march8 + timedelta(days=(6 - march8.weekday()) % 7),
                nov1 + timedelta(days=(6 - nov1.weekday()) % 7))

    def dst(self, dt):
        if dt is None:
            return timedelta(0)
        start, end = self._window(dt.year)
        return timedelta(hours=1) if start <= dt.replace(tzinfo=None) < end else timedelta(0)

    def utcoffset(self, dt):
        return timedelta(hours=-8) + self.dst(dt)

    def tzname(self, dt):
        return "PDT" if self.dst(dt) else "PST"

    def fromutc(self, dt):
        std = dt.replace(tzinfo=None) - timedelta(hours=8)
        start, end = self._window(std.year)
        if start <= std < end - timedelta(hours=1):
            std += timedelta(hours=1)
        return std.replace(tzinfo=self)


PACIFIC = _USPacific()


def get_tz(name):
    name = text_of(name).strip() or "America/Los_Angeles"
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001 - no tz data, or an unknown name
            pass
    if name in ("America/Los_Angeles", "US/Pacific", "PST8PDT", "PST", "PDT"):
        return PACIFIC
    match = re.match(r"^(?:UTC|GMT)?\s*([+-])(\d{1,2})(?::?(\d{2}))?$", name)
    if match:
        minutes = int(match.group(2)) * 60 + int(match.group(3) or 0)
        return timezone(timedelta(minutes=minutes if match.group(1) == "+" else -minutes))
    return timezone.utc


def parse_dt(value, tz):
    """A datetime from ISO text, 'YYYY-MM-DD HH:MM:SS.fff', epoch seconds or a datetime."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = float(value) / (1000.0 if value > 1e11 else 1.0)
        dt = datetime.fromtimestamp(stamp, timezone.utc)
    else:
        text = text_of(value).strip().replace("Z", "+00:00")
        text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
        text = re.sub(r"(\.\d{6})\d+", r"\1", text)
        match = re.match(r"^(.*\.)(\d{1,5})([+-]\d{2}:\d{2})?$", text)
        if match:  # pad fractions to 6 digits for older fromisoformat
            text = match.group(1) + match.group(2).ljust(6, "0") + (match.group(3) or "")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz) if not isinstance(tz, _USPacific) else PACIFIC.fromutc(
            (dt - PACIFIC.utcoffset(dt)).replace(tzinfo=PACIFIC))
    return dt.astimezone(tz)


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    match = re.match(r"^\s*(\d{4})-(\d{2})-(\d{2})", text_of(value))
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def tz_label(dt):
    name = dt.tzname() or ""
    if re.match(r"^[A-Z]{2,5}$", name):
        return name
    offset = dt.utcoffset() or timedelta(0)
    minutes = int(offset.total_seconds() // 60)
    return "UTC{}{:02d}:{:02d}".format("+" if minutes >= 0 else "-", abs(minutes) // 60, abs(minutes) % 60)


def clock(dt):
    hour = dt.hour % 12 or 12
    return "{}:{:02d} {}".format(hour, dt.minute, "AM" if dt.hour < 12 else "PM")


def long_when(dt):
    return "{}, {} {} {} {} {}".format(dt.strftime("%A"), dt.day, dt.strftime("%B"), dt.year,
                                       clock(dt), tz_label(dt))


def short_when(dt):
    return "{} {} {} · {} {}".format(dt.strftime("%a"), dt.day, dt.strftime("%b"), clock(dt), tz_label(dt))


def pill_when(dt):
    """19 Nov · 11:42 PM PST: the shortest label, so the time pill fits on the row of pills with the others."""
    return "{} {} · {} {}".format(dt.day, dt.strftime("%b"), clock(dt), tz_label(dt))


def compact_when(dt):
    """19 Nov 2026 · 11:10 AM PST: short enough for one line in a tile."""
    return "{} {} {} · {} {}".format(dt.day, dt.strftime("%b"), dt.year, clock(dt), tz_label(dt))


def short_day(d):
    return "{} {}".format(d.day, d.strftime("%b"))


def rel_day(d, today):
    days = (today - d).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 14:
        return "{} days ago".format(days)
    return "on {}".format(short_day(d) + ("" if d.year == today.year else " {}".format(d.year)))


def rel_age(then, now):
    seconds = (now - then).total_seconds()
    if seconds < 3600:
        return "{} min ago".format(max(1, int(seconds // 60)))
    if seconds < 48 * 3600:
        return "{} h ago".format(int(seconds // 3600))
    return "{} days ago".format(int(seconds // 86400))


def duration(seconds):
    if seconds is None:
        return ""
    if seconds < 1:
        return "{:.2f} s".format(seconds)
    if seconds < 90:
        return "{:.1f} s".format(seconds)
    if seconds < 5400:
        return "{} min {} s".format(int(seconds // 60), int(seconds % 60))
    return "{:.1f} h".format(seconds / 3600.0)


# ---------------------------------------------------------------------- settings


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
        if value is None or (isinstance(value, str) and not value.strip()):
            value = extra.get(name)
        if kind in ("str", "secret"):
            text = text_of(value).strip()
            cfg[name] = text if text else default
        elif kind == "bool":
            cfg[name] = truthy(value, default)
        elif kind == "color":
            cfg[name] = css_color(value) or default
        else:
            number = (to_int if kind == "int" else to_float)(value, None)
            if number is None:
                number = default
            cfg[name] = max(spec[3], min(spec[4], number))
    mode = cfg["run_mode"].lower()
    mode = RUN_MODE_ALIASES.get(mode, mode)
    if mode not in RUN_MODES:
        warnings.append("run_mode '{}' is not alert, summary or repeat, so alert was used".format(cfg["run_mode"]))
        mode = "alert"
    cfg["run_mode"] = mode
    look = cfg["look"].lower()
    look = LOOK_ALIASES.get(look, look)
    if look not in ("calm", "new", "old"):
        warnings.append("look '{}' is not new, calm or old, so the new look was used".format(cfg["look"]))
        look = "new"
    cfg["look"] = look
    via = re.sub(r"[^a-z]", "", text_of(cfg["notify_via"]).lower())
    via = {"": "both", "all": "both", "emailandslack": "both", "slackandemail": "both", "mail": "email", "emailonly": "email",
           "mailonly": "email", "slackonly": "slack"}.get(via, via)
    if via not in ("both", "email", "slack"):
        warnings.append("notify_via '{}' is not both, email or slack, so both was used".format(cfg["notify_via"]))
        via = "both"
    if via == "slack" and not text_of(cfg["slack_channel_id"]).strip():
        warnings.append("notify_via is slack but there is no slack_channel_id, so the email was sent (an alert is never dropped)")
        via = "both"
    cfg["notify_via"] = via
    if 0 < cfg["max_width"] < 480:                      # an explicit width is at least 480; 0 means "fit the table"
        cfg["max_width"] = 480
    layout = cfg["hero_layout"].lower()
    layout = HERO_ALIASES.get(layout, layout)
    if layout not in ("error", "pills", "classic"):
        warnings.append("hero_layout '{}' is not error, pills or classic, so the error-first header was used".format(
            cfg["hero_layout"]))
        layout = "error"
    cfg["hero_layout"] = layout
    palette = cfg["palette"].lower()
    palette = PALETTE_ALIASES.get(palette, palette)
    layout = text_of(cfg["details_layout"]).strip().lower()
    layout = {"": "compact", "old": "columns", "wide": "columns"}.get(layout, layout)
    if layout not in ("compact", "columns"):
        warnings.append("details_layout '{}' is not compact or columns, so compact was used".format(cfg["details_layout"]))
        layout = "compact"
    cfg["details_layout"] = layout
    glance = text_of(cfg["glance"]).strip().lower() or "top"
    glance = {"old": "below", "after_records": "below", "new": "top", "above": "top"}.get(glance, glance)
    if glance not in ("top", "below"):
        warnings.append("glance '{}' is not top or below, so top was used".format(cfg["glance"]))
        glance = "top"
    cfg["glance"] = glance
    space = text_of(cfg["spacing"]).strip().lower() or "tight"
    space = {"old": "normal", "wide": "normal", "new": "tight", "compact": "tight"}.get(space, space)
    if space not in ("tight", "normal"):
        warnings.append("spacing '{}' is not tight or normal, so tight was used".format(cfg["spacing"]))
        space = "tight"
    cfg["spacing"] = space
    size = text_of(cfg["flow_size"]).strip().lower() or "small"
    size = {"old": "large", "big": "large", "new": "small", "compact": "small"}.get(size, size)
    if size not in ("small", "large"):
        warnings.append("flow_size '{}' is not small or large, so small was used".format(cfg["flow_size"]))
        size = "small"
    cfg["flow_size"] = size
    if palette not in ("blue", "severity"):
        warnings.append("palette '{}' is not blue or severity, so blue was used".format(cfg["palette"]))
        palette = "blue"
    cfg["palette"] = palette
    cfg["extra"] = extra
    return cfg, warnings


def resolve_sections(cfg, warnings):
    def names(text):
        out = []
        for part in re.split(r"[,\s;|]+", text_of(text).lower()):
            if part:
                head, dot, tail = part.partition(".")
                out.append(SECTION_ALIASES.get(head, head) + dot + tail)
        return out
    detail = cfg["detail"].lower()
    if detail not in DETAIL_PRESETS:
        warnings.append("detail '{}' is not brief, standard or full, so standard was used".format(detail))
        detail = "standard"
    explicit, added = names(cfg["sections"]), names(cfg["show_sections"])
    unhide = "all" in added                         # every section of the detail level, the hidden-by-default ones too
    added = [n for n in added if n != "all"]
    shown_parts = {n for n in added if n in SUBSECTIONS}          # show_sections = history.recent: the part, and its section
    added = [n.partition(".")[0] if n in SUBSECTIONS else n for n in added]
    if explicit:
        wanted = explicit + [n for n in added if n not in explicit]
    else:
        wanted = [n for n in DEFAULT_SECTIONS
                  if (n in DETAIL_PRESETS[detail] and (unhide or n not in HIDDEN_BY_DEFAULT)) or n in added]
    unknown = [n for n in explicit + added if n not in DEFAULT_SECTIONS]
    if unknown:
        warnings.append("unknown sections ignored: {}".format(", ".join(unknown)))
    hide_all = names(cfg["hide_sections"])
    cfg["hide_subs"] = {h for h in hide_all if h in SUBSECTIONS} | {
        p for p in HIDDEN_PARTS_BY_DEFAULT if not unhide and p not in shown_parts}
    bad = [h for h in hide_all if h not in DEFAULT_SECTIONS and h not in SUBSECTIONS]
    if bad:
        warnings.append("unknown names in hide_sections ignored: {}".format(", ".join(bad)))
    hidden = set(hide_all)
    if not cfg["ai"]:                               # user, 2026-12-07: with AI off, the AI's sections go
        if "story" in wanted and "story" not in hidden and ("story" in explicit or "story" in added):
            warnings.append("story (what happened) is written by the AI, so it was left out: ai is off")
        hidden.add("story")
    seen, order = set(), []
    for name in wanted:
        if name in DEFAULT_SECTIONS and name not in hidden and name not in seen:
            seen.add(name)
            order.append(name)
    return order


# ---------------------------------------------------------------------- the inputs

FACT_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 ._()/#'&-]{1,48}?)\s*:\s*(.+)$")
NUMBER_RE = re.compile(r"^\s*(-?\d[\d,]*(?:\.\d+)?)\s*(%|records?|rows?|items?)?\s*$", re.I)


def parse_details(value):
    """Split an error message into a headline, 'Label : value' facts and batch numbers."""
    lines = html_to_lines(value)
    out = {"headline": lines[0] if lines else "", "facts": [], "extra": [], "metrics": {},
           "processing": {}}
    for line in lines[1:]:
        match = FACT_RE.match(line)
        if match and not CODE_RE.match(match.group(1).strip()):
            label = match.group(1).strip()
            val = re.sub(r"\s+\.$", "", match.group(2).strip()) or match.group(2).strip()
            out["facts"].append((label, val))
        else:
            out["extra"].append(line)
    metrics = out["metrics"]
    for label, val in out["facts"]:
        number = NUMBER_RE.match(val)
        if not number:
            continue
        amount = to_int(number.group(1))
        low = label.lower()
        if "total" in low and "total" not in metrics:
            metrics["total"] = amount
        elif re.search(r"fail|error|reject|skip", low) and "failed" not in metrics:
            metrics["failed"] = amount
        elif re.search(r"succe|processed|synced|created|updated|inserted|upserted|passed", low) \
                and "succeeded" not in metrics:
            metrics["succeeded"] = amount
    whole = " ".join(lines)
    sync = re.search(r"retrieved\s+(\d[\d,]*)\s+([A-Za-z]\w*)\b.*?failed\s+to\s+synchroni[sz]e"
                     r"(?:\s+(\d[\d,]*))?", whole, re.I)
    if sync:
        metrics.setdefault("total", to_int(sync.group(1)))
        if sync.group(3):
            metrics.setdefault("failed", to_int(sync.group(3)))
        out["processing"].setdefault("object", sync.group(2))
    if lines:
        proc = re.search(r"processing\s+(.+?)\s+records?\s+from\s+(.+?)\s+to\s+(.+?)\s*[.!]?$",
                         lines[0], re.I)
        if proc:
            out["processing"].update({"object": proc.group(1).strip(), "source": proc.group(2).strip(),
                                      "target": proc.group(3).strip()})
    if "total" in metrics and "failed" not in metrics and "succeeded" in metrics:
        metrics["failed"] = max(0, metrics["total"] - metrics["succeeded"])
    return out


def read_records(inp):
    """The failed-records table: the column headers and the rows of dataArray."""
    cols = []
    for i in range(1, 6):
        name = text_of(inp.get("column{}Name".format(i))).strip()
        if name:
            cols.append({"i": i, "name": name, "width": to_int(inp.get("column{}Width".format(i)))})
    raw = inp.get("dataArray")
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = []
    if isinstance(raw, dict):
        raw = [raw]
    rows = []
    for item in raw if isinstance(raw, (list, tuple)) else []:
        if not isinstance(item, dict) or not text_of(item.get("value1")).strip():
            continue  # the moustache template shows a row only when value1 is there
        row = {}
        for i in range(1, 6):
            row[i] = {"value": text_of(item.get("value{}".format(i))),
                      "url": text_of(item.get("url{}".format(i))).strip(),
                      "bold": text_of(first(item, "column{}_bold".format(i), "column{}Bold".format(i))).strip(),
                      "color": text_of(first(item, "column{}_color".format(i), "column{}Color".format(i))).strip()}
        rows.append(row)
    return cols, rows


MESSAGE_WORDS = re.compile(r"message|description|detail|reason|exception|cause|failure", re.I)
ERROR_WORDS = re.compile(r"error|fail|issue|problem", re.I)
ID_NAME = re.compile(r"(^|[\s_-])(id|ids|key|keys|number|no|ref|reference|uuid|guid|sku|external|primary)($|[\s_-])", re.I)


def avg_len(rows, i):
    values = [r[i]["value"] for r in rows[:200] if r[i]["value"]]
    return sum(len(v) for v in values) / float(len(values)) if values else 0.0


def pick_error_column(cols, rows):
    """The column that holds the error text. A name that says message / reason / detail beats one that only says
    'error' (so an 'Error Date' or an 'Errors' count is not taken for it); the longer text wins a tie."""
    scored = []
    for c in cols:
        score = 2 if MESSAGE_WORDS.search(c["name"]) else (1 if ERROR_WORDS.search(c["name"]) else 0)
        if score:
            scored.append((score, avg_len(rows, c["i"]), -c["i"], c["i"]))
    if scored:
        return max(scored)[3]
    return cols[-1]["i"] if len(cols) > 1 else None


def looks_like_id(col, rows):
    """A column of ids or keys: named like one, or values that are single tokens with digits (not dates)."""
    if ID_NAME.search(col["name"]):
        return True
    values = [r[col["i"]]["value"].strip() for r in rows[:200] if r[col["i"]]["value"].strip()]
    if len(values) < 2:
        return False
    tokens = sum(1 for v in values if " " not in v and re.search(r"\d", v) and len(v) >= 6
                 and not re.match(r"^\d{4}-\d{2}-\d{2}", v))
    return tokens >= 0.8 * len(values)


def analyze_records(cols, rows, rules):
    out = {"count": len(rows), "err_col": None, "id_cols": [], "codes": Counter(),
           "categories": Counter(), "distinct_errors": 0, "duplicates": {}, "dup_rows": 0}
    if not cols or not rows:
        return out
    err_col = pick_error_column(cols, rows)
    out["err_col"] = err_col
    out["id_cols"] = [c["i"] for c in cols if c["i"] != err_col and looks_like_id(c, rows)][:2]
    distinct = set()
    for row in rows:
        message = row[err_col]["value"] if err_col else ""
        if message.strip():
            out["codes"].update(error_codes(message))
            out["categories"][classify(message, rules)] += 1
            distinct.add(fingerprint_text(message))
    out["distinct_errors"] = len(distinct)
    for i in out["id_cols"]:
        counts = Counter(r[i]["value"].strip() for r in rows if r[i]["value"].strip())
        dups = {v: n for v, n in counts.items() if n > 1}
        if dups:
            out["duplicates"][i] = dups
    if out["duplicates"]:
        first_col = sorted(out["duplicates"])[0]
        out["dup_rows"] = sum(out["duplicates"][first_col].values())
    return out


def parse_job_url(url):
    text = text_of(url).strip()
    match = re.search(r"/recipes/(\d+)[^/]*/job/([^/?#]+)", text)
    query = urllib_parse.parse_qs(urllib_parse.urlsplit(text).query) if text else {}
    child = (query.get("child_job_id") or [""])[0]
    host = ""
    if text:
        parts = urllib_parse.urlsplit(text)
        if parts.scheme and parts.netloc:
            host = "{}://{}".format(parts.scheme, parts.netloc)
    return (match.group(1) if match else "", match.group(2) if match else "", child, host)


def normalize_priority(value):
    key = re.sub(r"[^A-Z0-9]", "", text_of(value).upper())
    key = PRIORITY_ALIASES.get(key, key)
    return key if key in SEVERITY else "MEDIUM"


def severity_for(key, extra):
    sev = dict(SEVERITY[key])
    custom = (extra.get("severity") or {}).get(key) or (extra.get("severity") or {}).get(key.lower())
    if isinstance(custom, dict):
        for k, v in custom.items():
            if k in ("color", "soft", "ink", "line"):
                v = css_color(v)
            if v:
                sev[k] = v
    sev["key"] = key
    return sev


def env_for(value, extra):
    raw = text_of(value).strip()
    key = ENV_ALIASES.get(raw.upper(), raw.upper())
    base = dict(ENVIRONMENTS.get(key, ENVIRONMENTS["_"]))
    if not base["label"]:
        base["label"] = raw.title() if raw else ""
    custom = (extra.get("env_colors") or {}).get(key) or (extra.get("env_colors") or {}).get(raw.lower())
    if isinstance(custom, dict):
        for k in ("frame", "chip", "chip_text"):
            if css_color(custom.get(k)):
                base[k] = css_color(custom[k])
        if custom.get("label"):
            base["label"] = text_of(custom["label"])
    base["key"], base["raw"] = key, raw
    return base


def build_context(inp, cfg, now):
    extra = cfg["extra"]
    rules = category_rules(extra)
    rid, handle, child, host = parse_job_url(inp.get("job_url"))
    ctx = SimpleNamespace()
    ctx.inp, ctx.cfg, ctx.rules, ctx.extra = inp, cfg, rules, extra
    ctx.tz, ctx.now, ctx.today = now.tzinfo, now, now.date()
    ctx.recipe_name = text_of(inp.get("recipe_name")).strip() or "Unnamed recipe"
    ctx.subject_in = text_of(inp.get("subject")).strip() or "Error in " + ctx.recipe_name
    ctx.mail_msg = text_of(inp.get("mail_msg")).strip()
    ctx.job_url = safe_url(inp.get("job_url"))
    ctx.job_url_base = ctx.job_url.split("?", 1)[0]
    # The old recipe took these from its trigger's context; the job URL is the fallback.
    ctx.recipe_id = (re.sub(r"\D", "", cfg["recipe_id"]) or re.sub(r"\D", "", text_of(inp.get("calling_recipe_id")))
                     or rid)
    ctx.url_job_handle, ctx.child_job_id = handle, child
    ctx.job_handle = text_of(inp.get("calling_job_id")).strip() or child or handle
    ctx.to_email = text_of(inp.get("to_email_address")).strip() or cfg["alert_email"]
    ctx.error_file_path = text_of(inp.get("error_file_path")).strip()
    ctx.error_file_expires_in = to_int(inp.get("error_file_expires_in"))
    ctx.app_host = host if "workato" in host else "https://app.workato.com"
    ctx.recipe_url = "{}/recipes/{}".format(ctx.app_host, ctx.recipe_id) if ctx.recipe_id else ""
    ctx.error_raw = text_of(inp.get("error_details"))
    ctx.error_plain = plain(ctx.error_raw)
    ctx.details = parse_details(ctx.error_raw)
    ctx.priority_raw = text_of(inp.get("priority")).strip()
    ctx.priority = normalize_priority(ctx.priority_raw)
    ctx.priority_in = ctx.priority
    ctx.escalation = ""
    ctx.sev = severity_for(ctx.priority, extra)
    ctx.env = env_for(cfg["env"], extra)
    ctx.source = text_of(inp.get("sourceSystem")).strip()
    ctx.target = text_of(inp.get("targetSystem")).strip()
    ctx.source_obj = text_of(inp.get("sourceObject")).strip()
    ctx.target_obj = text_of(inp.get("targetObject")).strip()
    ctx.errored_app = text_of(inp.get("ErroredApp")).strip()
    ctx.errored_action = text_of(inp.get("ErroredAction")).strip()
    ctx.step = text_of(inp.get("stepNumber")).strip()
    ctx.retry_count = to_int(inp.get("retry_count"))
    ctx.file_name = text_of(inp.get("file_name")).strip()
    ctx.error_file_url = safe_url(cfg["error_file_url"])
    ctx.frequency = to_int(inp.get("frequency"))
    ctx.error_limit = to_int(inp.get("error_limit"))
    ctx.sch_run = truthy(inp.get("sch_run"))
    ctx.is_repeated = truthy(inp.get("is_Repeated"))
    ctx.master_job_id = text_of(inp.get("calling_master_job_id")).strip()
    ctx.error_time = cfg["error_time"] or compact_when(now)

    ctx.cols, ctx.rows = read_records(inp)
    ctx.rec = analyze_records(ctx.cols, ctx.rows, rules)

    proc = ctx.details["processing"]
    ctx.source_label = pretty_name(ctx.source) or proc.get("source", "")
    ctx.target_label = pretty_name(ctx.target) or proc.get("target", "")
    ctx.object_label = proc.get("object") or ctx.target_obj or ctx.source_obj
    ctx.app_label = (app_label(ctx.errored_app, extra.get("app_names"))
                     if ctx.errored_app and norm_system(ctx.errored_app) not in INTERNAL_APPS
                     else "") or ctx.target_label or "the connected app"

    metrics = dict(ctx.details["metrics"])
    if "failed" not in metrics and ctx.rec["count"] and "total" in metrics:
        metrics["failed"] = ctx.rec["count"]
    ctx.total, ctx.failed = metrics.get("total"), metrics.get("failed")
    ctx.rate = None
    if ctx.total and ctx.failed is not None and ctx.total >= ctx.failed:
        ctx.rate = 100.0 * (ctx.total - ctx.failed) / ctx.total
    ctx.is_batch = bool(ctx.total is not None or ctx.failed is not None or ctx.rec["count"])

    ctx.message_category = classify(ctx.error_raw, rules)
    row_cat = ""
    if ctx.rec["categories"]:
        row_cat = ctx.rec["categories"].most_common(1)[0][0]
    category = ctx.message_category
    if row_cat and row_cat != "unknown" and category in ("partial_batch", "unknown"):
        category = row_cat
    if category == "unknown" and ctx.errored_action.lower() in ("stop", "stop_job"):
        category = STOP_JOB[0]
    ctx.category = category
    ctx.match_categories = {category, ctx.message_category} - {"unknown"}
    ctx.fp = fingerprint_text(ctx.error_raw or " ".join(r[ctx.rec["err_col"]]["value"]
                                                       for r in ctx.rows[:1] if ctx.rec["err_col"]))
    ctx.signature = signature(ctx.fp or ctx.recipe_name)
    ctx.codes = Counter(error_codes(ctx.error_raw))
    ctx.codes.update(ctx.rec["codes"])

    ctx.history = None
    ctx.cross = None
    ctx.recipe_info = ctx.job_info = ctx.jobs_info = None
    ctx.developer = ctx.last_updater = None
    ctx.hide_subs = set()
    ctx.history_rows = None
    ctx.cross_rows = None
    ctx.decision = {"reprocessable": False, "source": "", "reason": "", "confidence": ""}
    ctx.repeat = {"attempted": False, "enqueued": False, "job_id": "", "error": "", "skipped": ""}
    ctx.master = ""
    ctx.action, ctx.send_email = "notify", True
    ctx.table_row = {}
    ctx.ai_error = ""                     # why Azure gave no answer, when it was asked (see ai_story)
    ctx.ai_verdict = None                 # the AI's re-run answer from the short reprocess-only call (ai off, ai_reprocess on)
    ctx.row_tried = False
    ctx.signals, ctx.tiles = [], []
    return ctx


# ------------------------------------------------------------------------- http


class FetchError(Exception):
    pass


def http_json(method, url, headers, payload=None, timeout=12):
    """(body, error). Never raises on an HTTP or network failure."""
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib_request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib_request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib_error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            detail = ""
        return None, "{} {}: {}".format(urllib_parse.urlsplit(url).netloc, exc.code, clip(detail, 300))
    except Exception as exc:  # noqa: BLE001 - timeouts, DNS, TLS
        return None, "{}: {}: {}".format(urllib_parse.urlsplit(url).netloc, type(exc).__name__,
                                         clip(str(exc), 200))
    if not raw.strip():
        return {}, None
    try:
        return json.loads(raw), None
    except ValueError:
        return None, "{}: response is not JSON".format(urllib_parse.urlsplit(url).netloc)


def remaining(deadline):
    return deadline - time.time()


def call_timeout(cfg, deadline):
    left = remaining(deadline)
    if left < 1:
        raise FetchError("time budget used up")
    return max(1, min(cfg["http_timeout"], left))


def decode_rows(body):
    """The data table query endpoint returns schema and data as arrays of arrays."""
    if not isinstance(body, dict):
        return []
    data = body.get("data") or body.get("records") or []
    if data and isinstance(data[0], dict):
        return [row.get("document") if isinstance(row.get("document"), dict) else row for row in data]
    columns = [f.get("name") for group in body.get("schema", []) for f in
               (group if isinstance(group, list) else [group]) if isinstance(f, dict)]
    rows = []
    for row in data:
        values = [v for group in row for v in (group if isinstance(group, list) else [group])] \
            if isinstance(row, list) else []
        rows.append(dict(zip(columns, values)))
    return rows


class Rows(list):
    """The rows read from the data table. `cut` is True when the row cap stopped the reading before the end."""
    cut = False


def fetch_table(cfg, where, deadline, max_rows=2400):
    """Newest rows first, so that if the cap cuts the list it cuts the oldest rows, not today's. If the table API
    refuses the `order` the rows are read without it (and the warning about a cut list says they may be any rows)."""
    url = "{}/{}/query".format(cfg["data_tables_base"].rstrip("/"), cfg["data_table_id"])
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Content-Type": "application/json"}
    columns = list((cfg["extra"].get("table_columns") or {}).values()) or list(HISTORY_COLUMNS)
    rows, token = Rows(), None
    order = {"by": "$created_at", "direction": "desc"}
    pages_left = max_rows // 200 + 1
    while pages_left > 0:
        payload = {"select": columns, "where": where, "limit": 200}
        if order:
            payload["order"] = order
        if token:
            payload["continuation_token"] = token
        body, err = http_json("POST", url, headers, payload, call_timeout(cfg, deadline))
        if err and order and not token and re.search(r" 4(00|22): ", err):     # the order was refused: ask again without
            order = None
            continue
        if err:
            raise FetchError(err)
        pages_left -= 1
        rows.extend(decode_rows(body))
        token = body.get("continuation_token") if isinstance(body, dict) else None
        if not token or len(rows) >= max_rows:
            break
    rows.cut = bool(token)
    return rows


def table_column(cfg, field, default):
    return (cfg["extra"].get("table_columns") or {}).get(field) or default


def fetch_history(cfg, ctx, deadline):
    since = (ctx.today - timedelta(days=cfg["history_days"] - 1)).isoformat()
    if ctx.recipe_id:
        who = {table_column(cfg, "recipe_id", "Recipie Id"): {"$eq": ctx.recipe_id}}
    else:
        who = {table_column(cfg, "recipe_name", "Recipe Name"): {"$eq": ctx.recipe_name}}
    when = {table_column(cfg, "date", "Date"): {"$gte": since}}
    try:
        return fetch_table(cfg, {"$and": [who, when]}, deadline)
    except FetchError as exc:
        if re.search(r" 4(00|22): ", str(exc)):     # the date filter was refused: filter here
            return fetch_table(cfg, who, deadline)
        raise


def fetch_cross(cfg, ctx, deadline):
    since = (ctx.today - timedelta(days=cfg["cross_recipe_days"] - 1)).isoformat()
    return fetch_table(cfg, {table_column(cfg, "date", "Date"): {"$gte": since}}, deadline, max_rows=1000)


def workato_get(cfg, path, deadline):
    url = cfg["workato_api_base"].rstrip("/") + path
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Accept": "application/json"}
    body, err = http_json("GET", url, headers, None, call_timeout(cfg, deadline))
    if err:
        raise FetchError(err)
    if isinstance(body, dict) and isinstance(body.get("result"), dict):
        return body["result"]
    return body if isinstance(body, dict) else {}


def find_developer(cfg, ctx, deadline):
    """(owner, last updater, why one of them is missing). Each person is {name, email} or None, and only
    DEVELOPER_EMAIL_DOMAIN authors count: the owner is the author of the first such version (counting up from 1), the
    last updater the author of the newest such one (counting down from the current version). No version is read twice;
    usually one or two calls."""
    rid = urllib_parse.quote(ctx.recipe_id)
    latest = workato_get(cfg, "/recipes/{}?exclude_code=yes".format(rid), deadline)
    newest = to_int(latest.get("version_no"), 1) or 1
    read = {newest: latest}

    def company_author(numbers):
        for version_no in numbers:
            if version_no not in read:
                try:
                    read[version_no] = workato_get(cfg, "/recipes/{}?exclude_code=yes&version_no={}".format(
                        rid, version_no), deadline)
                except FetchError as exc:
                    if " 404:" not in str(exc):
                        raise
                    read[version_no] = {}            # a gap in the version history
            email = text_of(read[version_no].get("version_author_email")).strip().lower()
            if email.endswith("@" + DEVELOPER_EMAIL_DOMAIN):
                return {"name": text_of(read[version_no].get("version_author_name")).strip(), "email": email}
        return None

    walks = [range(1, min(newest, DEVELOPER_MAX_VERSIONS) + 1)]
    if cfg["show_last_updater"]:
        walks.append(range(newest, max(newest - DEVELOPER_MAX_VERSIONS, 0), -1))
    people, failed = [None, None], ""
    for i, numbers in enumerate(walks):
        try:
            people[i] = company_author(numbers)
        except FetchError as exc:
            failed = str(exc)
    if failed and not any(people):
        raise FetchError(failed)
    return people[0], people[1], failed


def find_step(code, number):
    """The step with this line number in the recipe's code."""
    wanted = to_int(number)
    if wanted is None or not code:
        return None
    if isinstance(code, str):
        try:
            code = json.loads(code)
        except ValueError:
            return None
    stack = [code]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if to_int(node.get("number")) == wanted and ("provider" in node or "keyword" in node):
                return {"provider": text_of(node.get("provider")), "name": text_of(node.get("name")),
                        "keyword": text_of(node.get("keyword")),
                        "title": clip(plain(node.get("title") or node.get("description") or ""), 120),
                        "comment": clip(plain(node.get("comment") or ""), 200)}
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
        elif isinstance(node, list):
            stack.extend(node)
    return None


def parse_recipe(body, ctx):
    apps = body.get("action_applications")
    return {"name": text_of(body.get("name")), "running": body.get("running"),
            "version": to_int(body.get("version_no")),
            "updated_at": parse_dt(body.get("updated_at"), ctx.tz),
            "last_run_at": parse_dt(body.get("last_run_at"), ctx.tz),
            "succeeded": to_int(body.get("job_succeeded_count")),
            "failed": to_int(body.get("job_failed_count")),
            "trigger": text_of(body.get("trigger_application")),
            "apps": [text_of(a) for a in apps] if isinstance(apps, list) else [],
            "stop_cause": text_of(body.get("stop_cause")),
            "editor": text_of(body.get("version_author_name")) if ctx.cfg["show_editor"] else "",
            "step": find_step(body.get("code"), ctx.step)}


def parse_job(body, ctx):
    lines = body.get("lines") if isinstance(body.get("lines"), list) else []
    info = {"status": text_of(body.get("status")).lower() or ("failed" if body.get("is_error") else ""),
            "started_at": parse_dt(body.get("started_at"), ctx.tz),
            "completed_at": parse_dt(body.get("completed_at"), ctx.tz),
            "error": clip(plain(body.get("error")), 300), "lines": len(lines),
            "failed_line": None, "slowest": None, "error_type": "", "error_message": "",
            "retry_count": None, "error_at": None, "duration": None,
            "is_repeat": truthy(body.get("is_repeat")),
            "master_job_id": text_of(body.get("master_job_id") or body.get("master_job_handle")).strip()}
    for line in lines:
        if not isinstance(line, dict):
            continue
        number = to_int(first(line, "recipe_line_number", "line_number", "number"))
        adapter = text_of(first(line, "adapter_name", "adapter", "provider"))
        operation = text_of(first(line, "adapter_operation", "operation", "name"))
        stat = line.get("line_stat") if isinstance(line.get("line_stat"), dict) else {}
        seconds = to_float(stat.get("total"))
        if seconds is not None and (info["slowest"] is None or seconds > info["slowest"]["seconds"]):
            info["slowest"] = {"number": number, "adapter": adapter, "action": operation, "seconds": seconds}
        err = None
        output = line.get("output")
        if isinstance(output, dict) and isinstance(output.get("error"), dict) \
                and (output["error"].get("message") or output["error"].get("type")):
            err = output["error"]
        elif line.get("error"):
            err = line["error"] if isinstance(line["error"], dict) else {"message": line["error"]}
        if err:
            info["failed_line"] = {"number": to_int(err.get("line_number"), number),
                                   "adapter": text_of(err.get("adapter") or adapter),
                                   "action": text_of(err.get("action") or operation)}
            info["error_type"] = text_of(err.get("type"))
            info["error_message"] = clip(plain(err.get("message")), 300)
            info["retry_count"] = to_int(err.get("retry_count"))
            info["error_at"] = parse_dt(err.get("error_at"), ctx.tz)
    end = info["error_at"] or info["completed_at"]
    if info["started_at"] and end and end >= info["started_at"]:
        info["duration"] = (end - info["started_at"]).total_seconds()
    return info


def parse_jobs(body, ctx):
    items = body.get("jobs") or body.get("items") or body.get("data") or []
    jobs = []
    for job in items[: ctx.cfg["recent_jobs"]] if isinstance(items, list) else []:
        if not isinstance(job, dict):
            continue
        status = text_of(job.get("status")).lower()
        if status in ("succeeded", "success", "completed", "ok"):
            state = "ok"
        elif status in ("failed", "error", "errored") or job.get("is_error") is True:
            state = "fail"
        else:
            state = "pending"
        jobs.append({"state": state, "started_at": parse_dt(job.get("started_at") or job.get("created_at"), ctx.tz),
                     "id": text_of(first(job, "id", "handle", "job_id")).strip(), "why": ""})
    counts = Counter(j["state"] for j in jobs)
    return {"jobs": jobs, "ok": counts["ok"], "fail": counts["fail"], "pending": counts["pending"],
            "known": False, "errors": counts["fail"], "clean": counts["ok"], "others": counts["fail"],
            "counted": counts["ok"] + counts["fail"]}


def mark_failed_runs(ctx):
    """Which of the recent jobs really hit an error.

    These recipes catch their errors with an error handler that sends this alert, so Workato calls the job succeeded and
    its own status can never show a failure. The error log table can: it holds the job id of every error. A recent job
    whose id is in the log (or is this very run) is marked as having an error. Without the log, or without job ids in
    the jobs list, nothing is marked and `known` stays False (the tile and the signal then keep out of it)."""
    jobs, h = ctx.jobs_info, ctx.history
    if not (jobs and jobs["jobs"]):
        return
    here = {j.lower() for j in (ctx.job_handle, ctx.url_job_handle, ctx.child_job_id, ctx.master_job_id) if j}
    logged = set(h["logged_jobs"]) if h else set()
    if not (h and any(j["id"] for j in jobs["jobs"])):
        return
    since = h["since"]
    errors = clean = running = others = 0
    for job in jobs["jobs"]:
        ident = job["id"].lower()
        if job["started_at"] and job["started_at"].date() < since:
            job["why"] = "older than the {} days of the error log, so its result is not known".format(h["days"])
            continue
        mine = bool(ident) and ident in here
        if bool(ident) and (ident in logged or mine):
            job["state"], job["why"] = "fail", ("this run: error alert sent" if mine else "an error was logged for this run")
            errors += 1
            others += 0 if mine else 1
        elif job["state"] == "fail":
            job["why"] = "failed in Workato"
            errors += 1
            others += 1
        elif job["state"] == "ok":
            job["why"] = "ran clean: no error logged"
            clean += 1
        else:
            job["why"] = "still running"
            running += 1
    jobs.update({"known": True, "errors": errors, "clean": clean, "pending": running, "others": others,
                 "counted": errors + clean, "fail": errors, "ok": clean})


def load_rows_json(text):
    data = text
    if isinstance(text, str):
        try:
            data = json.loads(text)
        except ValueError:
            return None
    if isinstance(data, dict):
        data = data.get("rows") or data.get("records") or data.get("data") or []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else None


def gather(ctx, deadline, warnings, need_history, need_job=False):
    """History rows, other recipes' rows, the recipe, the job and recent jobs, in parallel.

    need_job: the job is needed for its master job id or its is_repeat flag, even when no
    section shows job details."""
    cfg = ctx.cfg
    token = cfg["workato_api_token"]
    tasks = {}
    if need_history:
        given = cfg["history_rows_json"]
        if given:
            rows = load_rows_json(given)
            if rows is None:
                warnings.append("history_rows_json is not a JSON list of rows, so history was skipped")
            else:
                ctx.history_rows = ctx.cross_rows = rows
        elif token:
            tasks["history"] = lambda: fetch_history(cfg, ctx, deadline)
            if cfg["cross_recipe_days"] and {"signals", "hero"} & ctx.sections_wanted:     # a logged-only call needs no cross-recipe view
                tasks["cross"] = lambda: fetch_cross(cfg, ctx, deadline)
        else:
            warnings.append("history skipped: no workato_api_token")
    want_context = cfg["job_context"] and bool({"job", "signals", "kpis", "flow"} & ctx.sections_wanted)
    if want_context or need_job:
        if not token:
            warnings.append("job context skipped: no workato_api_token")
        elif not ctx.recipe_id:
            warnings.append("job context skipped: no recipe id in job_url or calling_recipe_id")
        else:
            rid = urllib_parse.quote(ctx.recipe_id)
            if want_context:
                tasks["recipe"] = lambda: workato_get(cfg, "/recipes/{}".format(rid), deadline)
            if ctx.job_handle:
                handle = urllib_parse.quote(ctx.job_handle)
                tasks["job"] = lambda: workato_get(cfg, "/recipes/{}/jobs/{}".format(rid, handle), deadline)
            if want_context and cfg["recent_jobs"]:
                tasks["jobs"] = lambda: workato_get(cfg, "/recipes/{}/jobs".format(rid), deadline)
    if cfg["show_developer"] and "details" in ctx.sections_wanted:
        if not token:
            warnings.append("developer skipped: no workato_api_token")
        elif not ctx.recipe_id:
            warnings.append("developer skipped: no recipe id")
        else:
            tasks["developer"] = lambda: find_developer(cfg, ctx, deadline)
    if not tasks:
        return
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(tasks))
    futures = {name: pool.submit(fn) for name, fn in tasks.items()}
    concurrent.futures.wait(list(futures.values()), timeout=max(0.5, remaining(deadline)))
    for name, future in futures.items():
        if not future.done():
            warnings.append("{} lookup timed out".format(name))
            continue
        try:
            body = future.result()
        except Exception as exc:  # noqa: BLE001
            warnings.append("{} lookup failed: {}".format(name, clip(str(exc), 240)))
            continue
        try:
            if name == "history":
                ctx.history_rows = body
                if getattr(body, "cut", False):
                    warnings.append("history: this recipe has more rows in the last {} days than the {} the step reads, "
                                    "so the repeat counts can be low".format(cfg["history_days"], len(body)))
            elif name == "cross":
                ctx.cross_rows = body
            elif name == "recipe":
                ctx.recipe_info = parse_recipe(body, ctx)
            elif name == "job":
                ctx.job_info = parse_job(body, ctx)
            elif name == "jobs":
                ctx.jobs_info = parse_jobs(body, ctx)
            elif name == "developer":
                ctx.developer, ctx.last_updater, failed = body
                if failed:
                    warnings.append("developer: " + clip(failed, 200))
                elif not (ctx.developer or ctx.last_updater):
                    warnings.append("developer: no version of the recipe was written by a @{} address".format(
                        DEVELOPER_EMAIL_DOMAIN))
        except Exception as exc:  # noqa: BLE001
            warnings.append("{} response not understood: {}".format(name, clip(str(exc), 200)))
    pool.shutdown(wait=False)


# ---------------------------------------------------------------------- history


def normalize_history(raw_rows, ctx):
    columns = {k: norm_key(v) for k, v in (ctx.extra.get("table_columns") or {}).items()}
    out = []
    for raw in raw_rows or []:
        if not isinstance(raw, dict):
            continue
        row = {norm_key(k): v for k, v in raw.items()}

        def get(field):
            keys = ((columns[field],) if field in columns else ()) + HISTORY_FIELDS[field]
            for key in keys:
                if row.get(key) not in (None, ""):
                    return row[key]
            return ""
        ts = parse_dt(get("ts"), ctx.tz)
        day = parse_date(get("date")) or (ts.date() if ts else None)
        if day is None:
            continue
        message = text_of(get("message"))
        out.append({"date": day, "ts": ts, "recipe_id": text_of(get("recipe_id")).strip(),
                    "recipe_name": text_of(get("recipe_name")).strip(), "message": message,
                    "status": text_of(get("status")).strip(), "job_id": text_of(get("job_id")).strip(),
                    "master_job_id": text_of(get("master_job_id")).strip(),
                    "job_url": safe_url(get("job_url")),
                    "reprocess_count": to_int(get("reprocess_count"), 0),
                    "target": text_of(get("target")).strip(),
                    "category": classify(message, ctx.rules), "fp": fingerprint_text(message)})
    return out


def same_recipe(row, ctx):
    if ctx.recipe_id and row["recipe_id"]:
        return row["recipe_id"] == ctx.recipe_id
    return row["recipe_name"].lower() == ctx.recipe_name.lower()


def is_current(row, ctx):
    if ctx.job_handle and row["job_id"] == ctx.job_handle:
        return True
    return bool(ctx.job_url_base and row["job_url"] and row["job_url"].split("?", 1)[0] == ctx.job_url_base)


def is_same_type(row, ctx, threshold):
    if row["category"] in ctx.match_categories:
        return True
    return similar(row["fp"], ctx.fp, threshold)


def analyze_history(ctx):
    cfg = ctx.cfg
    rows = normalize_history(ctx.history_rows, ctx)
    today, days = ctx.today, cfg["history_days"]
    since = today - timedelta(days=days - 1)
    mine = [r for r in rows if same_recipe(r, ctx) and since <= r["date"] <= today and not is_current(r, ctx)]
    same = [r for r in mine if is_same_type(r, ctx, cfg["similarity"])]
    exact = sum(1 for r in same if r["fp"] == ctx.fp)
    week = sum(1 for r in same if r["date"] >= today - timedelta(days=6))
    prev_week = sum(1 for r in same if today - timedelta(days=13) <= r["date"] <= today - timedelta(days=7))
    month = sum(1 for r in same if r["date"] >= today - timedelta(days=29))
    week_total = week + 1                                      # this alert counts too
    first_seen = min((r["date"] for r in same), default=None)
    last_seen = max((r["date"] for r in same), default=None)
    gap = (today - last_seen).days if last_seen else None
    if not same:
        trend = "new"
    elif gap is not None and gap >= 30:
        trend = "returning"
    elif week_total >= 3 and week_total > 1.5 * prev_week:
        trend = "rising"
    elif week_total < prev_week:
        trend = "easing"
    else:
        trend = "steady"
    statuses = Counter(r["status"] for r in same if r["status"])
    reprocessed = [r for r in same if r["status"].lower() == "reprocessed"]
    chart = []
    for offset in range(cfg["chart_days"] - 1, -1, -1):
        day = today - timedelta(days=offset)
        s = sum(1 for r in same if r["date"] == day) + (1 if offset == 0 else 0)
        o = sum(1 for r in mine if r["date"] == day) - (s - (1 if offset == 0 else 0))
        chart.append((day, s, max(0, o), offset == 0))
    top = Counter(r["category"] for r in mine).most_common(4)
    # Every job this recipe logged an error for (the job itself, and the original when this one was a retry). The error
    # handler hides these failures from Workato, which marks the job succeeded, so the log is the only record of them.
    logged_jobs = set()
    for r in rows:
        if same_recipe(r, ctx) and since <= r["date"] <= today:
            logged_jobs.update(j.lower() for j in (r["job_id"], r["master_job_id"]) if j)

    def when(r):
        return r["ts"] or datetime(r["date"].year, r["date"].month, r["date"].day, tzinfo=ctx.tz)
    recent = sorted(same, key=when, reverse=True)[: cfg["similar_limit"]]
    hours = [r["ts"].hour for r in same if r["ts"]]
    hour_window = None
    if len(hours) >= 4:
        best = max(range(24), key=lambda h: hours.count(h) + hours.count((h + 1) % 24))
        share = (hours.count(best) + hours.count((best + 1) % 24)) / float(len(hours))
        if share >= 0.6:
            hour_window = (best, share)
    return {"days": days, "total": len(mine), "same": len(same), "exact": exact, "week": week,
            "week_total": week_total, "prev_week": prev_week, "month": month,
            "first_seen": first_seen, "last_seen": last_seen, "gap": gap, "trend": trend,
            "statuses": statuses, "reprocessed": len(reprocessed),
            "last_reprocessed": max((r["date"] for r in reprocessed), default=None),
            "failed_again": statuses.get("Failed Again", 0) + statuses.get("Failed again", 0),
            "chart": chart, "top": top, "recent": recent, "hour_window": hour_window,
            "occurrence": len(same) + 1, "logged_jobs": logged_jobs, "since": since}


def analyze_cross(ctx):
    cfg = ctx.cfg
    rows = normalize_history(ctx.cross_rows, ctx)
    since = ctx.today - timedelta(days=max(1, cfg["cross_recipe_days"]) - 1)
    cats = ctx.match_categories - {"partial_batch", STOP_JOB[0]}
    target = norm_system(ctx.target)
    hits = Counter()
    for row in rows:
        if row["date"] < since or row["date"] > ctx.today or same_recipe(row, ctx):
            continue
        same_target = target and norm_system(row["target"]) == target
        if row["category"] in cats and (same_target or (row["category"] in SYSTEMIC and not
                                                        (target and row["target"]))):
            hits[row["recipe_name"] or row["recipe_id"]] += 1
        elif similar(row["fp"], ctx.fp, max(0.8, cfg["similarity"])):
            hits[row["recipe_name"] or row["recipe_id"]] += 1
    return hits


# ------------------------------------------------------------------- the reading


def system_in_text(system, text):
    """Does the text name this system? 'SFDC_Services' is found as 'Salesforce' or 'SFDC', 'SalesforceService' as
    'Salesforce', 'Braze' as 'Braze'. Words like 'Services' alone never count."""
    def split(value):         # SalesforceService -> salesforce service
        return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text_of(value)).lower()
    # the text as written ('NetSuite') and with camelCase words apart ('SalesforceService' -> 'salesforce service')
    haystacks = [h for h in (text_of(text).lower(), split(text)) if h.strip()]
    for token in re.split(r"[^a-z0-9]+", split(system)):
        if not token or token in GENERIC_NAME_WORDS:
            continue
        candidates = {token} if len(token) >= 3 else set()
        candidates.update(new for old, new in SYSTEM_SYNONYMS if token == old)
        # a whole word, with an optional plural or 's: 'Braze' is in "Braze's API" but not in "Brazen"
        if any(re.search(r"(?<![a-z0-9])" + re.escape(c) + r"(?:'s|s)?(?![a-z0-9])", h)
               for c in candidates for h in haystacks):
            return True
    return False


def failing_node(ctx):
    """Which box of 'Where it broke' failed: source, workato or target.
    - ErroredApp that belongs to Workato itself (Python, variables, ...): workato.
    - ErroredApp that is the target or the source system: that one.
    - No ErroredApp, or a generic REST / HTTP connector (a call to some third-party system, never Workato's own): the
      evidence decides. The error text, the action or the step's title names the target (then target) or only the source
      (then source). Without a name, a REST step, a batch error or a kind of error only another system gives
      (rate limit, authentication, permission, 5xx, ...) points at the target when there is one.
    - Anything else stays workato."""
    app = norm_system(ctx.errored_app)
    if app in INTERNAL_APPS:
        return "workato"
    if app and app not in GENERIC_CALL_APPS:
        if ctx.target and (app in norm_system(ctx.target) or norm_system(ctx.target) in app):
            return "target"
        if ctx.source and (app in norm_system(ctx.source) or norm_system(ctx.source) in app):
            return "source"
        return "workato"
    if not app and ctx.category in INTERNAL_CATEGORIES:
        return "workato"
    step = ctx.recipe_info["step"] if ctx.recipe_info and ctx.recipe_info.get("step") else {}
    evidence = " ".join(x for x in (clip(ctx.error_plain, 4000), ctx.errored_action, step.get("title", ""),
                                    step.get("comment", ""),
                                    ctx.job_info["error_message"] if ctx.job_info else "") if x)
    if ctx.target and system_in_text(ctx.target, evidence):
        return "target"
    if ctx.source and system_in_text(ctx.source, evidence):
        return "source"
    if app in GENERIC_CALL_APPS or ctx.is_batch or ctx.category in REMOTE_CATEGORIES:
        if ctx.target_label:
            return "target"
        if app in GENERIC_CALL_APPS and ctx.source_label:
            return "source"
    return "workato"


def rule_headline(ctx):
    label, _ = category_info(ctx.category, ctx.rules)
    obj = (ctx.object_label + " ") if ctx.object_label else ""
    target = ctx.target_label or "the target system"
    if ctx.failed is not None and ctx.total:
        text = "{} of {} {}records failed to reach {}".format(fmt_int(ctx.failed), fmt_int(ctx.total), obj, target)
    elif ctx.rec["count"]:
        text = "{} {}{} failed to reach {}".format(fmt_int(ctx.rec["count"]), obj,
                                                    "record" if ctx.rec["count"] == 1 else "records", target)
    else:
        first_line = ctx.details["headline"] or "The recipe stopped with an error"
        sentence = re.split(r"(?<=[.!?])\s", first_line, maxsplit=1)[0]
        return clip(sentence, 140)
    if ctx.category not in ("unknown", "partial_batch"):
        text += " · " + label.lower()
    return text


def build_signals(ctx):
    cfg, out = ctx.cfg, []
    h, rec = ctx.history, ctx.rec
    shown = set(ctx.sections)

    def add(icon, html, tone="info"):
        out.append({"icon": icon, "html": html, "tone": tone})

    if ctx.escalation:
        add("⬆️", ctx.escalation, "bad")
    d, rep = ctx.decision, ctx.repeat
    who = DECISION_SOURCES.get(d["source"], "")
    why = esc(d["reason"]) if d["reason"] else ""
    if rep["enqueued"]:
        add("♻️", "<b>Auto-retry queued.</b> Workato is repeating master job {}{}. {}".format(
            mono(ctx.master), " as job " + mono(rep["job_id"]) if rep["job_id"] else "", why), "good")
    elif rep["attempted"]:
        add("❌", "<b>Auto-retry failed</b>: {}. Re-run the job by hand once the cause is fixed.".format(
            esc(rep["error"])), "bad")
    elif d["reprocessable"]:
        note = ""
        if rep["skipped"] and rep["skipped"] not in ("auto_reprocess is off", "not reprocessable"):
            note = " Not repeated automatically: {}.".format(esc(rep["skipped"]))
        add("♻️", "<b>Reprocessable</b> ({}{}): {}{}".format(
            who, ", " + d["confidence"] if d["confidence"] and d["source"] != "input" else "", why, note), "info")
    elif d["source"] not in NO_DECISION:
        add("✋", "<b>Fix before re-running</b> ({}): {}".format(who, why), "warn")
    if rec["duplicates"]:
        col = sorted(rec["duplicates"])[0]
        name = next((c["name"] for c in ctx.cols if c["i"] == col), "ID")
        dups = rec["duplicates"][col]
        text = "<b>{}</b> {} more than once in the failed records ({} rows).".format(
            plural(len(dups), esc(name) + " value"), "appears" if len(dups) == 1 else "appear",
            fmt_int(sum(dups.values())))
        if ctx.category == "duplicate":
            text += " If the source file repeats them too, that alone triggers a duplicate error in a bulk upsert."
        add("👯", text, "warn")
    if h:
        label, _ = category_info(ctx.category, ctx.rules)
        if "history" in shown:
            pass                              # the history section says it
        elif h["trend"] == "new":
            add("✨", "First time this kind of error ({}) has hit this recipe in {} days. Look at what changed: "
                "the data, a deployment, or the connected app.".format(esc(label.lower()), h["days"]), "info")
        elif h["trend"] == "returning":
            add("↩️", "Back after <b>{} days</b>: last seen {}.".format(h["gap"], short_day(h["last_seen"])), "warn")
        elif h["trend"] == "rising":
            add("📈", "<b>{} times in the last 7 days</b>, up from {} the week before.".format(
                h["week_total"], h["prev_week"]), "bad")
        else:
            add("🔁", "The <b>{}</b> time in {} days (first seen {}).".format(
                ordinal(h["occurrence"]), h["days"], short_day(h["first_seen"])), "warn")
        if h["reprocessed"] and "history" not in shown:
            add("🩹", "{} fixed by reprocessing (last on {}).".format(
                plural(h["reprocessed"], "earlier occurrence was", "earlier occurrences were"),
                short_day(h["last_reprocessed"])), "good")
        if h["failed_again"] and "history" not in shown:
            add("⚠️", "Reprocessing didn't help {} before. Fix the data before retrying.".format(
                plural(h["failed_again"], "time")), "warn")
        if h["hour_window"]:
            start = h["hour_window"][0]
            add("🕑", "Tends to happen between {} and {} {} ({}% of similar failures).".format(
                clock(datetime(2000, 1, 1, start)), clock(datetime(2000, 1, 1, (start + 2) % 24)),
                tz_label(ctx.now), int(round(h["hour_window"][1] * 100))), "info")
    if ctx.cross:
        names = ", ".join("{} ({})".format(esc(clip(n, 60)), c) for n, c in ctx.cross.most_common(3))
        more = len(ctx.cross) - 3
        systemic = ctx.category in SYSTEMIC
        add("🌐", "The same error hit <b>{}</b> in the last {} days: {}{}.{}".format(
            plural(len(ctx.cross), "other recipe"), cfg["cross_recipe_days"], names,
            " and {} more".format(more) if more > 0 else "",
            " Likely a shared cause (connection, limit or outage) rather than this recipe." if systemic else ""),
            "bad" if systemic else "warn")
    recipe = ctx.recipe_info
    if recipe:
        if recipe["running"] is False:
            add("⏹️", "The recipe is <b>stopped</b> right now{}.".format(
                ": " + esc(recipe["stop_cause"]) if recipe["stop_cause"] else ""), "bad")
        updated = recipe["updated_at"]
        if updated and timedelta(0) <= ctx.now - updated <= timedelta(hours=72):
            add("🛠️", "The recipe was changed <b>{}</b>{}. A new error right after a change is often caused by it.".format(
                rel_age(updated, ctx.now), " (version {})".format(recipe["version"]) if recipe["version"] else ""),
                "warn")
    jobs = ctx.jobs_info
    if jobs and jobs["jobs"]:
        done = jobs["counted"]
        if jobs["known"]:
            # The error handler makes Workato call a handled error a success, so the error log decides (mark_failed_runs).
            if jobs["errors"] >= 2 and done and jobs["errors"] / float(done) >= 0.2:
                add("📉", "<b>{} of the last {} runs</b> hit an error ({} besides this one). Workato counts those as "
                          "successful because the recipe's error handler catches them.".format(
                              jobs["errors"], done, jobs["others"]), "bad")
            elif done >= 5 and jobs["errors"] <= 1:
                add("🟢", "Otherwise healthy: {} of the last {} runs ran clean (no error logged).".format(
                    jobs["clean"], done), "good")
        elif jobs["fail"] >= 2 and done and jobs["fail"] / float(done) >= 0.2:
            add("📉", "<b>Workato shows {} of the last {} finished jobs</b> as failed.".format(jobs["fail"], done), "bad")
    if ctx.retry_count and ctx.retry_count >= 3:
        add("🔂", "Already retried {} before this alert.".format(plural(ctx.retry_count, "time")), "warn")
    job = ctx.job_info
    if job and job["slowest"] and ctx.category == "timeout":
        slow = job["slowest"]
        add("🐢", "Slowest step: line {} ({} › {}) took {}.".format(
            slow["number"], esc(app_label(slow["adapter"])), esc(slow["action"]), duration(slow["seconds"])), "warn")
    if ctx.is_repeated:
        add("🔔", "Repeated alert: this error was already reported for this job.", "info")
    return out[: cfg["max_signals"]]


def maybe_escalate(ctx):
    cfg, h = ctx.cfg, ctx.history
    if not cfg["auto_escalate"] or ctx.priority == "CRITICAL":
        return
    reasons = []
    if h and h["week_total"] >= cfg["escalate_after"]:
        reasons.append("{} times in 7 days".format(h["week_total"]))
    if ctx.cross and len(ctx.cross) >= 3 and ctx.category in SYSTEMIC:
        reasons.append("the same error in {} other recipes".format(len(ctx.cross)))
    if reasons:
        before = ctx.priority
        ctx.priority = PRIORITY_ORDER[min(len(PRIORITY_ORDER) - 1, PRIORITY_ORDER.index(before) + 1)]
        ctx.sev = severity_for(ctx.priority, ctx.extra)
        ctx.escalation = "Priority raised from {} to <b>{}</b>: {}.".format(
            SEVERITY[before]["label"], ctx.sev["label"], " and ".join(reasons))


TILE_LIMIT = 4


def build_tiles(ctx):
    tiles, sev = [], ctx.sev
    if not ctx.cfg["kpi_tiles"]:           # user, 2026-12-15: the four boxes repeat the error card and the pills
        return tiles
    if ctx.total is not None:
        tiles.append({"label": "Records processed", "value": fmt_int(ctx.total), "sub": "in this run"})
    if ctx.failed is not None:
        tiles.append({"label": "Failed", "value": fmt_int(ctx.failed), "color": sev["color"],
                      "sub": "{} listed".format(plural(ctx.rec["count"], "row")) if ctx.rec["count"] else "records"})
    elif ctx.rec["count"]:
        tiles.append({"label": "Failed records", "value": fmt_int(ctx.rec["count"]), "color": sev["color"],
                      "sub": plural(max(1, ctx.rec["distinct_errors"]), "distinct error")})
    h = ctx.history
    # What tells the reader how this recipe is doing. Workato's own job status is no help (the error handler makes a
    # handled error a success), so: how often this alert's job was retried, how many recent runs logged an error, and
    # how often an automatic retry has worked before.
    retries = ctx.retry_count if ctx.retry_count is not None else (ctx.job_info or {}).get("retry_count")
    if retries is not None:
        tiles.append({"label": "Retries", "value": fmt_int(retries), "color": WARN if retries >= 3 else None,
                      "sub": "before this alert"})
    jobs = ctx.jobs_info
    if jobs and jobs["jobs"] and jobs["known"] and jobs["counted"]:
        others = jobs["others"]
        color = BAD if others / float(jobs["counted"]) >= 0.3 else (WARN if others else GOOD)
        only_this = jobs["errors"] == 1 and not others
        tiles.append({"label": "Runs with errors", "value": "{}/{}".format(jobs["errors"], jobs["counted"]),
                      "sub": "only this one" if only_this else "of the last {}".format(jobs["counted"]), "color": color})
    if h and h["reprocessed"] + h["failed_again"]:
        tried = h["reprocessed"] + h["failed_again"]
        pct = 100.0 * h["reprocessed"] / tried
        tiles.append({"label": "Retry success", "value": "{}%".format(int(round(pct))),
                      "sub": "{} of {} retried".format(h["reprocessed"], tried),
                      "color": GOOD if pct >= 80 else (WARN if pct >= 50 else BAD)})
    if h and "history" not in set(ctx.sections):
        if h["same"]:
            tiles.append({"label": "Seen before", "value": fmt_int(h["same"]),
                          "sub": "{} this week · {} days".format(h["week"], h["days"])})
        else:
            tiles.append({"label": "Seen before", "value": "New", "color": INFO,
                          "sub": "nothing similar in {} days".format(h["days"])})
    # the header already shows the success rate and how often this was seen, so those two give way
    if ctx.rate is not None:
        color = GOOD if ctx.rate >= 99 else (WARN if ctx.rate >= 90 else BAD)
        tiles.append({"label": "Success rate", "value": fmt_pct(ctx.rate, ctx.failed), "color": color,
                      "sub": "{} OK".format(fmt_int(ctx.total - ctx.failed))})
    if ctx.step and "flow" not in set(ctx.sections):          # "Where it broke" already names the app and the action
        tiles.append({"label": "Failed at", "value": "Step " + clip(ctx.step, 6),
                      "sub": " › ".join(x for x in (app_label(ctx.errored_app) if ctx.errored_app else "",
                                                     ctx.errored_action) if x) or "see details"})
    return tiles[:TILE_LIMIT]


# --------------------------------------------------------------------------- AI


def playbook_entry(ctx, category=None):
    category = category or ctx.category
    base = dict(PLAYBOOK.get(category) or PLAYBOOK["unknown"])
    custom = (ctx.extra.get("playbook") or {}).get(category)
    if isinstance(custom, dict):
        for key in ("functional", "technical", "causes", "steps"):
            if custom.get(key):
                base[key] = custom[key]
    return base


def fill_values(ctx):
    return {"target": ctx.target_label or "the target system", "source": ctx.source_label or "the source",
            "object": ctx.object_label or "records", "app": ctx.app_label, "step": ctx.step or "?",
            "recipe": ctx.recipe_name}


def impact_sentence(ctx):
    obj = (ctx.object_label + " ") if ctx.object_label else ""
    target = ctx.target_label or "the target system"
    if ctx.failed is not None and ctx.total:
        return "{} of {} {}records didn't reach {}; the other {} went through.".format(
            fmt_int(ctx.failed), fmt_int(ctx.total), obj, target, fmt_int(ctx.total - ctx.failed))
    if ctx.rec["count"]:
        return "{} {}didn't reach {}.".format(plural(ctx.rec["count"], obj + "record"), "", target).replace("  ", " ")
    return ""


def playbook_story(ctx, category=None):
    entry, values = playbook_entry(ctx, category), fill_values(ctx)
    functional = fill(entry["functional"], values)
    functional = functional[:1].upper() + functional[1:]
    return {"source": "playbook", "headline": rule_headline(ctx), "functional": functional,
            "technical": fill(entry["technical"], values),
            "causes": [fill(c, values) for c in entry["causes"]][:3],
            "steps": [fill(s, values) for s in entry["steps"]][:4], "confidence": ""}


def ai_facts(ctx):
    r = redact if ctx.cfg["ai_redact"] else text_of
    label, _ = category_info(ctx.category, ctx.rules)
    facts = {
        "recipe": ctx.recipe_name, "environment": ctx.env["label"], "priority": ctx.sev["label"],
        "source": {"system": ctx.source_label, "object": ctx.source_obj},
        "target": {"system": ctx.target_label, "object": ctx.target_obj},
        "failed_step": {"line": ctx.step, "app": ctx.errored_app, "action": ctx.errored_action},
        "error_message": r(clip(ctx.error_plain, 2000)),
        "rule_based_category": label,
        "retry_count": ctx.retry_count,
    }
    if ctx.is_batch:
        facts["batch"] = {"total_records": ctx.total, "failed_records": ctx.failed,
                          "success_rate_percent": round(ctx.rate, 3) if ctx.rate is not None else None}
    if ctx.rec["count"]:
        err_col = ctx.rec["err_col"]
        samples = []
        for row in ctx.rows:
            message = row[err_col]["value"] if err_col else ""
            if message and r(clip(message, 240)) not in samples:
                samples.append(r(clip(message, 240)))
            if len(samples) >= 5:
                break
        facts["failed_rows"] = {"count": ctx.rec["count"], "error_codes": dict(ctx.rec["codes"].most_common(8)),
                                "distinct_errors": ctx.rec["distinct_errors"], "sample_errors": samples,
                                "ids_repeated_in_failed_rows": sum(len(d) for d in ctx.rec["duplicates"].values())}
    h = ctx.history
    if h:
        facts["history"] = {"window_days": h["days"], "failures_of_this_recipe": h["total"],
                            "same_type_failures": h["same"], "identical_message": h["exact"],
                            "same_type_last_7_days_including_now": h["week_total"],
                            "first_seen": h["first_seen"].isoformat() if h["first_seen"] else None,
                            "last_seen": h["last_seen"].isoformat() if h["last_seen"] else None,
                            "trend": h["trend"], "outcomes": dict(h["statuses"])}
    if ctx.cross:
        facts["same_error_in_other_recipes"] = [{"recipe": n, "count": c} for n, c in ctx.cross.most_common(5)]
    if ctx.job_info:
        j = ctx.job_info
        facts["job"] = {"error_type": j["error_type"], "failed_line": j["failed_line"],
                        "duration_seconds": j["duration"], "lines_run": j["lines"]}
    if ctx.recipe_info:
        rec = ctx.recipe_info
        facts["recipe_info"] = {"running": rec["running"], "version": rec["version"],
                                "hours_since_last_change": round((ctx.now - rec["updated_at"]).total_seconds() / 3600, 1)
                                if rec["updated_at"] else None,
                                "failing_step": rec["step"]}
    if ctx.jobs_info and ctx.jobs_info["jobs"]:
        facts["recent_jobs"] = {"checked": len(ctx.jobs_info["jobs"]), "failed": ctx.jobs_info["fail"]}
    entry = playbook_entry(ctx)
    facts["playbook_hints"] = {"causes": entry["causes"], "steps": entry["steps"]}
    facts["reprocess_context"] = {
        "this_run_is_already_a_repeat": bool(ctx.is_repeated or ctx.child_job_id or
                                             (ctx.job_info and ctx.job_info["is_repeat"])),
        "rule_based_answer": "yes" if ctx.category in TRANSIENT else "no",
        "frequency": ctx.frequency, "error_limit": ctx.error_limit,
    }
    file_text = text_of(ctx.inp.get("file_content")).strip()
    if file_text:   # Genie got the error file too; Azure gets the start of it
        facts["error_file_excerpt"] = r(clip(file_text, 1500))
    return facts


def parse_ai_json(content):
    text = text_of(content).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            return None
        try:
            data = json.loads(match.group())
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def ai_verdict(story):
    """The AI's re-run answer {reprocessable, reason, confidence} from a full story or a reprocess-only answer, or None."""
    if not story or story.get("source") not in ("ai", "ai_reprocess") or not story.get("reprocess"):
        return None
    return dict(story["reprocess"], confidence=story.get("confidence", ""))


def ai_story(ctx, deadline, warnings, reprocess_only=False):
    """Azure's explanation, or None. A failed call (no answer, an HTTP error, a timeout, an answer that is not the JSON
    asked for, or anything raised while building the request) never stops the email: it is written to ctx.ai_error and to
    `warnings`, and explain() falls back to the built-in playbook. The email goes out either way."""
    def fail(text):
        ctx.ai_error = clip(text, 300)
        warnings.append(ctx.ai_error)
        return None
    try:
        return ai_story_call(ctx, deadline, fail, reprocess_only)
    except Exception as exc:  # noqa: BLE001 - Azure must never be the reason an alert is not sent
        return fail("openai: {}: {}".format(type(exc).__name__, clip(str(exc), 200)))


def openai_payload(cfg, system, user, max_tokens, plain=False):
    """The Responses API request. exact (temperature <= 0.3, the normal case) = low reasoning, no temperature, room for the
    reasoning tokens; otherwise no reasoning and the temperature. plain = the exact shape whatever the temperature."""
    temperature = float(cfg["ai_temperature"])
    exact = plain or temperature <= OPENAI_EXACT_MAX_TEMPERATURE
    if "json" not in user.lower():
        user += "\n\nReturn JSON only."              # JSON mode refuses a prompt that never says the word
    payload = {"model": OPENAI_MODEL, "instructions": system, "input": user, "store": False}
    if exact:
        payload["reasoning"] = {"effort": OPENAI_EXACT_EFFORT}
        payload["max_output_tokens"] = max_tokens + OPENAI_REASONING_ROOM
    else:
        payload["reasoning"] = {"effort": OPENAI_PROSE_EFFORT}
        payload["temperature"] = temperature
        payload["max_output_tokens"] = max(16, max_tokens)
    payload["text"] = {"format": {"type": "json_object"}}
    return payload


def openai_text(body):
    """The answer's text: every output_text part of every message item, joined."""
    if isinstance(body.get("output_text"), str) and body["output_text"]:
        return body["output_text"]
    parts = []
    for item in body.get("output") or []:
        if isinstance(item, dict) and item.get("type") == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "output_text":
                    parts.append(part.get("text") or "")
    return "".join(parts)


def is_http_400(err):
    """http_json words a 400 as '<host> 400: ...'."""
    return bool(re.match(r"(?:HTTP|\S+) 400\b", err or ""))


def openai_responses(cfg, system, user, max_tokens, deadline, http=None):
    """(text, error) from one OpenAI Responses call. error is '' or 'openai: ...'. A 400 (most likely a parameter the model
    does not take) is retried once in the plain shape (low reasoning, no temperature) and remembered in cfg for the rest
    of the run; the retry is skipped when the time budget is nearly gone."""
    http = http or http_json
    key = text_of(cfg.get("azure_api_key")).strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()                        # accept the key pasted with its "Bearer " prefix
    url = text_of(cfg.get("azure_url")).strip()
    if not url or "azure" in url.lower():            # a recipe may still hold the dead Azure url
        url = OPENAI_URL
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}

    def post(plain):
        left = remaining(deadline)
        return http("POST", url, headers, openai_payload(cfg, system, user, max_tokens, plain), max(3, min(30, left)))
    body, err = post(bool(cfg.get("openai_plain")))
    if err and is_http_400(err) and not cfg.get("openai_plain") and remaining(deadline) >= OPENAI_RETRY_MIN_SECONDS:
        cfg["openai_plain"] = True                   # once, and for the rest of the run
        body, err = post(True)
    if err:
        return None, "openai: " + err
    if not isinstance(body, dict):
        return None, "openai: unexpected response shape"
    if body.get("error"):
        return None, "openai: " + clip(text_of(body["error"]), 200)
    text = openai_text(body)
    if not text:
        if "output" not in body and "output_text" not in body:
            return None, "openai: unexpected response shape"
        why = (body.get("incomplete_details") or {}).get("reason") or body.get("status")
        return None, "openai: no text in the response ({})".format(why)
    return text, ""


def ai_story_call(ctx, deadline, fail, reprocess_only=False):
    cfg = ctx.cfg
    left = remaining(deadline)
    if left < 4:
        return fail("openai skipped: time budget used up")
    system = AI_REPROCESS_SYSTEM if reprocess_only else AI_SYSTEM
    if cfg["ai_instructions"]:
        system += "\nTeam notes (follow them): " + clip(cfg["ai_instructions"], 1500)
    facts = ai_facts(ctx)
    if reprocess_only:
        facts.pop("playbook_hints", None)           # the causes / steps hints only help the full write-up
    text, err = openai_responses(cfg, system, json.dumps(facts, default=str, ensure_ascii=False),
                                 AI_REPROCESS_MAX_TOKENS if reprocess_only else cfg["ai_max_tokens"], deadline)
    if err:
        return fail(err)
    content = text
    data = parse_ai_json(content)
    if not data:
        return fail("openai: the answer was not JSON")
    if reprocess_only:
        answer = text_of(data.get("reprocessable")).strip().lower()
        if answer not in ("yes", "true", "y", "no", "false", "n"):
            return fail("openai: the re-run answer was neither yes nor no")
        confidence = text_of(data.get("confidence")).strip().lower()
        return {"source": "ai_reprocess", "confidence": confidence if confidence in ("low", "medium", "high") else "",
                "reprocess": {"reprocessable": answer in ("yes", "true", "y"),
                              "reason": clip(text_of(data.get("reprocess_reason")).strip(), 300)}}

    def items(value, limit):
        if isinstance(value, str):
            value = [value]
        return [clip(text_of(v).strip(), 240) for v in (value or []) if text_of(v).strip()][:limit]
    story = {"source": "ai", "headline": clip(text_of(data.get("headline")).strip(), 160),
             "functional": clip(text_of(data.get("functional_summary")).strip(), 700),
             "technical": clip(text_of(data.get("technical_summary")).strip(), 800),
             "causes": items(data.get("likely_causes"), 3), "steps": items(data.get("next_steps"), 4),
             "confidence": text_of(data.get("confidence")).strip().lower()}
    if story["confidence"] not in ("low", "medium", "high"):
        story["confidence"] = ""
    answer = text_of(data.get("reprocessable")).strip().lower()
    if answer in ("yes", "true", "y", "no", "false", "n"):
        story["reprocess"] = {"reprocessable": answer in ("yes", "true", "y"),
                              "reason": clip(text_of(data.get("reprocess_reason")).strip(), 300)}
    return story


def explain(ctx, deadline, warnings):
    base = playbook_story(ctx)
    cfg = ctx.cfg
    if not cfg["ai"] or not cfg["azure_api_key"]:
        return base
    story = ai_story(ctx, deadline, warnings)
    if not story:
        return base
    for key in ("headline", "functional", "technical", "causes", "steps"):
        if not story.get(key):
            story[key] = base[key]
    return story


# ------------------------------------------------- the old recipe's logic, in Python
#
# Notify Via Email - Callable v2 (recipe 44908641) did this after its file steps:
#   1. reprocess blank -> ask Workato Genie "reprocessable? + explanation"   (now: Azure)
#   2. frequency or error_limit present, or reprocess true, or reprocessable
#          -> upsert the error log row with Status "Created" and send NO email
#      else -> build and send the email, upsert the row with Status "Notified"
#   3. Status is "Failed Again" when is_Repeated is true or the job URL has child_job_id
#   4. Master Job ID: calling_master_job_id, else the job API's master_job_id, else the
#      job handle in the job URL
#   5. a reprocess branch after the email, switched off (skip), that only fetched the
#      master job id. This step can now really repeat the job (auto_reprocess).


# ------------------------------------------------------------ retry keywords (the decision when the AI is off)
#
# user, 2026-12-02: "if AI is off, match the error against a comprehensive list of keywords (timeout, concurrency, server ...) and
# work out whether it needs a re-run; be as deep as possible", and "an input like retry_keywords where I can add extra keywords".
# Every entry is (key, verdict, weight, label, patterns):
#   verdict  "retry": the cause is usually temporary and clears up when the same job runs again
#            "fix":   a re-run would fail the same way (data, mapping, access, configuration, a limit that stays used up)
#   weight   3 = decisive on its own, 2 = strong, 1 = a hint that only counts together with others
# The text searched is the error message, the job's own error from the Workato API and the error column of the failed records
# (see retry_text). All patterns are case-insensitive and bounded (no open-ended nesting), so a long error cannot slow them down.
# How the hits become a yes or a no is rules_decision below.
HTTP_WORD = r"(?:status(?:[ _]?code)?|http|code|error|response|returned|received|failed with|got)"


def http_code(codes):
    """A status code that is a status code: after a word like status / HTTP / error, and not the start of a longer number or a count
    ("Error: 503 records failed")."""
    return HTTP_WORD + r"\W{0,12}(?:" + codes + r")\b(?![,.]?\d)(?!\s*(?:records?|rows?|items?|jobs?|files?|errors?))"


RETRY_SIGNALS = (
    # ---- timeouts: the other side was slow, so the same call may be fast next time
    ("timeout", "retry", 3, "timeout", (
        r"read[ _-]?timed?[ _-]?out", r"connect(?:ion)?[ _-]?timed?[ _-]?out", r"ETIMEDOUT", r"ReadTimeout", r"ConnectTimeout",
        r"gateway time-?out", r"request time[ds]?[ -]?out", r"operation timed[ -]?out", r"timed[ -]?out (?:while|after|waiting|when)",
        r"deadline[ _]exceeded", r"QUERY_TIMEOUT", r"SSS_CONNECTION_TIME_OUT", r"statement[ _]time-?out", r"execution expired",
        r"socket[ _]?time-?out", r"Net::(?:Read|Open|Write)Timeout", r"Timeout::Error", r"TimeoutError", r"TimeoutException",
        r"timeout (?:error|exceeded|expired|reached|occurred|was reached|has been reached)",
        r"exceeded (?:the )?(?:maximum )?(?:wait )?(?:time|timeout)\b", r"took too long", r"no activity within",
        r"(?:did not|didn'?t|failed to|not|never) respond", r"no response (?:from|within|received)", r"not responding",
        r"REQUEST_RUNNING_TOO_LONG", r"request (?:was )?running too long", r"sql execution canceled", r"query (?:was )?cancel+ed",
        r"lock wait timeout", r"lock request time out", r"transaction (?:timed out|timeout)", r"session timed out")),
    ("timeout", "retry", 2, "timeout", (r"time[ds]?[ -]?out", r"timing out", r"too slow", r"taking too long", r"slow response")),
    # ---- rate limits and throttling: wait, then it goes through
    ("rate_limit", "retry", 3, "rate limit", (
        r"too many requests", r"rate[ -]?limit(?:s|ed|ing)?\b", r"ratelimit(?:ed|exceeded)", r"request rate (?:is )?too (?:high|large)",
        r"throttl(?:e|ed|es|ing)\b", r"ThrottlingException", r"TooManyRequests", r"\bSlowDown\b", r"reduce your request rate",
        r"ProvisionedThroughputExceeded", r"RequestLimitExceeded", r"RequestThrottled", r"exceeded your limit of",
        r"requests? per (?:second|minute|hour|three seconds|10 seconds)", r"slow down", r"calls? per (?:second|minute)",
        r"userRateLimitExceeded", r"rateLimitExceeded", r"Exceeded rate limits", r"Service invoked too many times in a short time",
        r"\bratelimited\b", r"Rate limit reached", r"retry[- ]after", r"back ?off", r"limit exceeded for (?:the )?(?:last|this) (?:second|minute|hour)",
        http_code(r"429"), r"\b429\b[ :-]{0,3}too many")),
    # ---- concurrency and locks: someone else had the record or the slot at that moment
    ("concurrency", "retry", 3, "concurrency / lock", (
        r"UNABLE_TO_LOCK_ROW", r"unable to (?:obtain|get|acquire) (?:an )?(?:exclusive )?(?:access|lock)", r"record currently unavailable",
        r"could not (?:obtain|acquire|get) (?:a |the )?lock", r"concurrent (?:api )?request limit", r"ConcurrentPerOrgLongTxn",
        r"concurrent (?:requests?|connections?|sessions?|jobs?|executions?|calls?|users?|updates?|modifications?|writes?|access)",
        r"concurrency (?:limit|conflict|error|exceeded|violation)", r"too many concurrent", r"max(?:imum)? (?:number of )?concurrent",
        r"ConcurrentModification", r"WS_CONCUR_SESSION_DISALLWD", r"SSS_REQUEST_LIMIT_EXCEEDED", r"optimistic[ -]?lock",
        r"StaleObjectState", r"stale (?:object|data|record|state)", r"was modified by another", r"updated or deleted by another",
        r"deadlock", r"ORA-00060", r"ORA-00054", r"could not serialize access", r"SQLSTATE[ =:]*(?:40001|40P01)", r"serializ(?:ation|able) (?:failure|error|conflict)",
        r"tuple concurrently updated", r"database is locked", r"table is locked", r"lock (?:wait|timeout|timed out|contention|conflict)",
        r"locked by another", r"(?:being|is being) (?:updated|edited|processed|modified|used) by another", r"resource busy",
        r"another (?:process|job|session|transaction|user|request|instance) (?:is|has|was|holds|already)")),
    ("concurrency", "retry", 2, "concurrency / lock", (
        r"already (?:running|in progress|being processed|processing|executing)", r"in use by", r"currently (?:running|in use|processing|busy)",
        r"concurren(?:t|cy)", r"lock(?:ed)? (?:on|for|by) ", r"mutex", r"semaphore", r"contention")),
    # ---- the other system or the network in between is down or busy
    ("server_error", "retry", 3, "server error / unavailable", (
        r"internal server error", r"InternalServerError", r"InternalFailure", r"ServiceFailure", r"\bInternalError\b",
        r"we encountered an internal error", r"server[ _](?:is )?(?:busy|overloaded|unavailable|not available|too busy|down|temporarily)",
        r"SERVER_UNAVAILABLE", r"service[ _](?:is )?(?:unavailable|temporarily|not available|down|overloaded|busy)", r"SERVICE_UNAVAILABLE",
        r"ServiceUnavailable", r"temporarily unavailable", r"temporarily (?:down|offline|overloaded|unable|not available)",
        r"temporary (?:error|failure|problem|issue|outage|glitch|network|server)", r"bad gateway", r"gateway (?:error|timeout|time-out)",
        r"UNKNOWN_EXCEPTION", r"please include this errorid", r"upstream (?:connect|request|server|error|timeout|service)",
        r"backend (?:error|unavailable|failed|not available)", r"\bbackendError\b", r"jobBackendError", r"origin (?:error|server|is unreachable)",
        r"web server (?:is )?(?:down|returned)", r"(?:server|service) (?:encountered|had|returned) (?:an? )?(?:unexpected |internal )?error",
        r"server had an error while processing your request", r"\binternal_error\b", r"\bfatal_error\b", r"\bservice_unavailable\b",
        r"\brequest_timeout\b", r"TEMPORARILY_UNAVAILABLE", r"(?:under|scheduled|planned|ongoing|undergoing) maintenance", r"maintenance (?:window|mode)",
        r"down for maintenance", r"overloaded", r"over capacity", r"at capacity", r"high (?:load|traffic|demand|volume of requests)",
        r"(?:try|retry) (?:the request |your request |the operation )?again(?: later| in| after|\.|$)", r"please (?:try|retry) (?:again|later)",
        r"retry (?:later|after|in)\b", r"transient", r"(?:request|call|operation) (?:may|might|can) be retried", r"is retryable", r"retryable",
        http_code(r"502|503|504|52[0-4]|529|59[89]"),
        r"\b(?:502|503|504|52[0-4]|529)\b[ :-]{0,3}(?:bad gateway|service|gateway|server|timeout|origin|web server|a timeout|site is overloaded|overloaded)",
        r"\b5xx\b", r"HTTP/[0-9.]+ 5\d\d")),
    ("server_error", "retry", 2, "server error / unavailable", (
        http_code(r"500"), r"\b500\b[ :-]{0,3}internal", r"unexpected error", r"UNEXPECTED_ERROR", r"unknown error",
        r"an error occurred while processing your request", r"server (?:error|side|failure|fault|exception)", r"internal (?:error|failure|exception)",
        r"workato (?:internal|platform|server) (?:error|issue)", r"(?:service|server|system|platform|api) (?:issue|outage|incident|degraded|degradation)",
        r"degraded", r"outage", r"thrift server", r"proxy error", r"load balancer", r"service (?:error|failure)")),
    ("server_error", "retry", 1, "server wording", (r"\bserver\b", r"\bservice\b", r"\bunexpected\b", r"something went wrong", r"\bglitch\b", r"\bintermittent", r"\bupstream\b", r"\bgateway\b")),
    ("network", "retry", 3, "network / connection", (
        r"connection (?:was )?(?:reset|aborted|closed|lost|dropped|terminated|broken)", r"connection reset by peer", r"ECONNRESET", r"ECONNABORTED",
        r"ENOTFOUND", r"EAI_AGAIN", r"\bEPIPE\b", r"ENETUNREACH", r"EHOSTUNREACH", r"EHOSTDOWN", r"ENETDOWN", r"ECONNREFUSED",
        r"broken pipe", r"remote end closed connection", r"remote host (?:closed|terminated)", r"(?:server|peer|host) (?:closed|disconnected|hung up|dropped|reset) (?:the )?connection",
        r"unexpected eof", r"EOFError", r"premature end", r"IncompleteRead", r"ChunkedEncodingError", r"ProtocolError",
        r"socket (?:hang up|error|closed|exception|is closed)", r"SocketException", r"SocketTimeoutException", r"UnknownHostException",
        r"NoRouteToHostException", r"ConnectException", r"ConnectionError", r"ConnectionResetError", r"ConnectionRefusedError",
        r"no route to host", r"network (?:is )?(?:unreachable|error|down|failure|issue|problem|timeout|connectivity)", r"temporary failure in name resolution",
        r"name or service not known", r"getaddrinfo", r"could not resolve host", r"unable to resolve", r"dns (?:error|failure|lookup|resolution|timeout)",
        r"failed to (?:connect|establish)", r"unable to (?:connect|reach)", r"could not (?:connect|reach)", r"can'?t connect", r"cannot connect",
        r"host (?:is )?unreachable", r"connection (?:to .{1,60} )?failed", r"connection refused", r"failed to open tcp", r"httpsconnectionpool",
        r"ssl: ?.{0,40}eof", r"ssl (?:handshake|syscall)", r"SSL_ERROR_SYSCALL", r"SSLEOFError", r"tls handshake", r"handshake (?:timeout|timed out|failed|failure)",
        r"transport[- ]level error", r"agent (?:is )?(?:not connected|offline|disconnected|unavailable)", r"on-?prem(?:ise)? (?:agent|connection)",
        r"SFTP.{0,40}(?:connection|channel) (?:closed|lost|timed out)", r"ssh[_ ]?(?:exception|timeout)", r"connection.{0,20}timed? ?out")),
    ("network", "retry", 1, "network wording", (r"\bnetwork\b", r"\bsocket\b", r"\bconnection\b", r"\bdns\b", r"\bproxy\b", r"unreachable", r"\bpeer\b")),
    # ---- databases and warehouses that are busy, starting or failing over
    ("database_busy", "retry", 3, "database / warehouse busy", (
        r"too many connections", r"connection pool (?:exhausted|timeout|is full|timed out)", r"pool timeout", r"max_user_connections",
        r"remaining connection slots", r"too many clients", r"database (?:is )?(?:starting up|unavailable|busy|in recovery|not available)",
        r"database system is (?:starting up|in recovery|shutting down)", r"server is in recovery", r"fail-?over", r"read-only (?:mode|replica)",
        r"lost connection to (?:mysql|database|server)", r"mysql server has gone away", r"SQLSTATE\[HY000\] \[2002\]", r"ORA-(?:12541|03113|03135|12170|12514|12537)",
        r"TNS:", r"login timeout", r"Statement reached its statement or warehouse timeout", r"warehouse .{0,40}(?:suspended|resuming|starting|is not running)",
        r"(?:snowflake|warehouse|cluster) (?:is )?(?:busy|unavailable|overloaded|queued|starting|pending|terminating|not ready)",
        r"cluster .{0,60}(?:starting|pending|terminating|not ready|being created)", r"serverless .{0,30}(?:cold|starting)", r"too many (?:open )?(?:files|sessions|cursors)",
        r"snapshot too old", r"resource (?:limit|pool) (?:reached|exceeded)", r"queue (?:is )?full")),
    # ---- not ready yet
    ("not_ready", "retry", 2, "not ready yet", (
        r"still (?:processing|running|in progress|being processed|pending|queued)", r"not yet (?:ready|available|complete[d]?|finished|processed)", r"\bnot ready\b",
        r"(?:job|batch|operation|export|report|file|task) (?:is )?(?:still )?(?:queued|in ?progress|processing|pending|running)",
        r"\bInProgress\b", r"result (?:is )?not (?:yet )?available", r"eventual consistency", r"eventually consistent", r"replication lag",
        r"try again after", r"check back", r"come back later", r"Batch is not yet complete")),
    # ---- platform and file hiccups
    ("platform", "retry", 2, "platform / system hiccup", (
        r"resource temporarily unavailable", r"\bEAGAIN\b", r"\bEWOULDBLOCK\b", r"\bEBUSY\b", r"text file busy", r"sharing violation",
        r"file (?:is )?(?:in use|locked|being (?:used|written|modified|processed))", r"being used by another process",
        r"(?:job|recipe|run) (?:was )?(?:cancel+ed|aborted|interrupted|terminated|killed) (?:by|due to|because of) (?:the )?(?:system|platform|deployment|upgrade|maintenance|restart)",
        r"worker (?:crash(?:ed)?|died|terminated|restart(?:ed)?)", r"(?:recipe|job) (?:was )?restart(?:ed)?", r"workato (?:is )?(?:experiencing|having)",
        r"(?:421|450|451|452)\b.{0,40}(?:service|requested|action|closing|try again|insufficient|local error)", r"mailbox (?:busy|temporarily)",
        r"greylist", r"deferred", r"queued for (?:retry|delivery)")),
    # ---- the HTTP status codes that mean 'later'
    ("http_status", "retry", 3, "HTTP status that means try later", (http_code(r"408|423|425|509"),)),
    # ======================================================= a re-run would fail the same way
    ("duplicate", "fix", 3, "duplicate record", (
        r"DUPLICATE_VALUE", r"DUPLICATES_DETECTED", r"duplicate (?:external )?id", r"duplicate value", r"duplicate key", r"duplicate record",
        r"duplicate entry", r"already exists", r"unique (?:constraint|key|index)", r"violates unique", r"UNIQUE_VIOLATION", r"ORA-00001",
        r"primary key (?:violation|constraint)", r"ConditionalCheckFailed", r"EntityAlreadyExists", r"BucketAlreadyExists", r"is already (?:taken|in use|used|registered)")),
    ("validation", "fix", 3, "data validation", (
        r"FIELD_CUSTOM_VALIDATION_EXCEPTION", r"REQUIRED_FIELD_MISSING", r"STRING_TOO_LONG", r"INVALID_EMAIL_ADDRESS", r"restricted picklist",
        r"INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST", r"FIELD_INTEGRITY_EXCEPTION", r"INVALID_TYPE_ON_FIELD", r"NUMBER_OUTSIDE_VALID_RANGE",
        r"invalid (?:date|number|email|format|value|input|type|enum|json|xml|uuid|character|encoding|byte|phone|zip|postal|country|state)",
        r"not a valid", r"must be (?:a|an|one of|greater|less|between|unique|positive|numeric|at least|at most)", r"validation (?:error|failed|failure|exception|rule)",
        r"constraint (?:violation|failed)", r"violates (?:not-null|check|foreign key|constraint)", r"foreign key constraint", r"ORA-(?:02291|01400|12899|01722|01843)",
        r"incorrect (?:string|integer|date|datetime|decimal) value", r"data truncat(?:ed|ion)", r"value too long", r"too long for", r"exceeds (?:the )?(?:maximum )?(?:length|size) of",
        r"cannot be null", r"null value in column", r"not null constraint", r"data value too large", r"input data too big", r"maximum (?:length|number of characters)",
        r"incorrect format", r"wrong number of (?:columns|fields)", r"unexpected (?:number of )?(?:columns|fields)", r"column count", r"header (?:mismatch|missing)",
        r"JSONDecodeError", r"json (?:parse|decode) error", r"Unexpected token", r"Unterminated string", r"malformed (?:json|xml|csv|payload|input|data|record)",
        r"UnicodeDecodeError", r"codec can'?t (?:decode|encode)", r"not valid json", r"schema (?:mismatch|validation)", r"does not match (?:the )?schema")),
    ("missing_input", "fix", 3, "missing required value", (
        r"must be present", r"\bis required\b", r"missing required", r"missing (?:mandatory|field value)", r"mandatory field", r"is mandatory",
        r"can'?t be (?:blank|empty)", r"cannot be (?:blank|empty)", r"must not be (?:empty|null|blank)", r"please enter value", r"was not provided",
        r"not provided", r"no value (?:provided|specified|given)", r"required (?:field|property|parameter|attribute|column|value|header)",
        r"value is missing", r"is missing")),
    ("field_mapping", "fix", 3, "field / mapping problem", (
        r"INVALID_FIELD", r"unable to create/update fields", r"no such column", r"not (?:writeable|writable|editable|insertable|updateable|updatable)",
        r"INVALID_TYPE\b", r"sObject type .{0,60}not supported", r"INVALID_QUERY_FILTER_OPERATOR", r"MALFORMED_QUERY", r"invalid (?:soql|sql|query)",
        r"INVALID_QUERY_LOCATOR", r"syntax error", r"parse error", r"ORA-(?:00904|00942)", r"invalid (?:column|object) name", r"relation .{0,60} does not exist",
        r"no such table", r"unknown (?:field|column|property|attribute|parameter)", r"unrecognized (?:field|column|parameter)", r"invalid identifier")),
    ("invalid_reference", "fix", 3, "invalid reference", (
        r"INVALID_CROSS_REFERENCE_KEY", r"invalid cross reference", r"INVALID_ID_FIELD", r"ENTITY_IS_DELETED", r"ENTITY_IS_ARCHIVED", r"MALFORMED_ID",
        r"invalid reference", r"is not a valid (?:salesforce )?id", r"reference (?:key )?(?:not found|invalid)", r"no (?:matching )?parent",
        r"invalid (?:parent|owner|lookup|record ?type|picklist)", r"INVALID_STATUS", r"CIRCULAR_DEPENDENCY", r"DELETE_FAILED", r"DEPENDENCY_EXISTS",
        r"CANNOT_UPDATE_CONVERTED_LEAD", r"converted lead", r"ALL_OR_NONE_OPERATION_ROLLED_BACK", r"PROCESSING_HALTED", r"OPERATION_TOO_LARGE")),
    ("record_state", "fix", 3, "record is locked or closed for a reason", (
        r"ENTITY_IS_LOCKED", r"this record is locked", r"contact your (?:system )?admin", r"locked (?:for editing|in approval|pending approval)", r"approval process",
        r"CANNOT_INSERT_UPDATE_ACTIVATE_ENTITY", r"read-only (?:field|record|object)", r"cannot be (?:changed|updated|deleted|modified)", r"(?:is )?not allowed to", r"is not permitted")),
    ("auth", "fix", 3, "authentication / access", (
        r"unauthori[sz]ed", r"invalid_grant", r"invalid_client", r"invalid_token", r"access_denied", r"INVALID_SESSION_ID",
        r"connection is broken", r"please (?:re)?connect", r"re-?authori[sz]e", r"re-?authenticate", r"token (?:has )?(?:expired|been revoked)", r"expired token",
        r"refresh token", r"authentication (?:failed|failure|error|required)", r"invalid (?:api )?key", r"invalid credentials", r"incorrect (?:username|password)",
        r"login (?:failed|denied)", r"LOGIN_MUST_USE_SECURITY_TOKEN", r"API_DISABLED_FOR_ORG", r"api (?:is )?not enabled", r"password (?:expired|incorrect|invalid|has expired)",
        r"account (?:is )?(?:locked|disabled|suspended|inactive|deactivated)", r"user (?:is )?(?:inactive|disabled|deactivated|locked)", r"IP (?:is )?(?:restricted|not allowed|blocked)",
        r"AccessDenied", r"SignatureDoesNotMatch", r"InvalidAccessKeyId", r"ExpiredToken", r"InvalidClientTokenId", r"UnrecognizedClientException", r"AuthFailure",
        http_code(r"401"))),
    ("permission", "fix", 3, "permission denied", (
        r"forbidden", r"INSUFFICIENT_ACCESS", r"insufficient (?:access|privileges?|permissions?|scope|rights)", r"not authori[sz]ed to", r"permission denied",
        r"access (?:is )?(?:denied|blocked|restricted)", r"not (?:permitted|entitled|licensed)", r"license (?:expired|invalid|limit)",
        r"subscription (?:is )?(?:inactive|expired|cancel+ed)", r"TRANSFER_REQUIRES_READ", http_code(r"403"))),
    ("not_found", "fix", 2, "not found", (
        r"not found", r"does not exist", r"doesn'?t exist", r"no such (?:file|key|bucket|object|record|entity|resource|user|folder|directory)", r"NoSuchKey", r"NoSuchBucket",
        r"RESOURCE_NOT_FOUND", r"NOT_FOUND", r"\bENOENT\b", r"FileNotFound", r"unknown (?:record|entity|user|resource)", r"(?:could|can)(?:n'?t| not) find",
        r"unable to find", r"no records? (?:found|matched|exist)", r"(?:was|been|is) deleted", http_code(r"404|410"))),
    ("bad_request", "fix", 3, "request rejected", (
        r"bad request", r"invalid request", r"malformed", r"unprocessable", r"unsupported media type", r"method not allowed", r"not acceptable",
        http_code(r"400|405|406|411|414|415|422|431"))),
    ("workato_logic", "fix", 3, "recipe logic or configuration", (
        r"call a stopped recipe", r"recipe is stopped", r"recipe is not running", r"recipe was stopped", r"callable recipe .{0,60}(?:stopped|not found|deleted)",
        r"no connection", r"connection .{0,40}(?:not (?:set|selected|configured)|deleted|removed|not found|invalid|disconnected)",
        r"please (?:select|choose|set|configure) a connection", r"stop job", r"stopped by (?:the )?(?:recipe|user|admin|logic)",
        r"not configured", r"misconfigured")),
    ("configuration", "fix", 2, "configuration / unsupported", (
        r"invalid (?:configuration|setting|config|parameter|argument|option)", r"unsupported", r"not supported",
        r"no longer (?:supported|available|exists)", r"has been (?:removed|retired|discontinued)", r"deprecated")),
    ("code_error", "fix", 3, "formula or code error", (
        r"undefined method", r"NoMethodError", r"for nil\b", r"nil:NilClass", r"TypeError", r"KeyError", r"AttributeError", r"NameError", r"ValueError",
        r"IndexError", r"ZeroDivisionError", r"ArgumentError", r"SyntaxError", r"IndentationError", r"ModuleNotFoundError", r"ImportError", r"Traceback \(most recent",
        r"NullPointerException", r"ClassCastException", r"formula (?:error|failed)", r"error calculating input", r"invalid formula",
        r"undefined (?:local )?variable", r"cannot read propert(?:y|ies) of (?:undefined|null)", r"is not a function", r"is not defined")),
    ("size_limit", "fix", 2, "too much data for one call", (
        r"payload too large", r"request entity too large", r"response (?:is )?too large", r"exceed(?:s|ed)? (?:the )?(?:maximum )?(?:size|payload|row|record) (?:limit|of)",
        r"too (?:big|large) to", r"out of memory", r"OutOfMemory", r"MemoryError", r"memory limit", r"heap space", r"limit of \d+ ?(?:mb|kb|gb)\b",
        r"System\.LimitException", r"Apex CPU time limit", r"Too many (?:SOQL|DML|query rows)", r"governor limit", http_code(r"413"),
        r"exceeded the maximum (?:job )?(?:run ?time|duration|execution time)", r"max(?:imum)? (?:job )?execution time", r"job (?:is )?(?:taking|ran) too long")),
    ("quota_used_up", "fix", 3, "a quota that stays used up", (
        r"TotalRequests Limit exceeded", r"quota (?:has been )?exceeded", r"exceeded (?:your |the )?(?:daily|monthly|hourly|annual) (?:quota|limit|allowance)",
        r"daily (?:api )?(?:request )?limit", r"dailyLimitExceeded", r"STORAGE_LIMIT_EXCEEDED", r"storage limit", r"usage limit", r"insufficient (?:quota|credits|funds)",
        r"credit balance", r"payment required", http_code(r"402"), r"out of (?:credits|quota)")),
    ("tls_certificate", "fix", 3, "certificate problem", (
        r"certificate verify failed", r"certificate (?:has )?expired", r"self[- ]signed certificate", r"unable to get local issuer", r"hostname .{0,60}doesn'?t match",
        r"CERTIFICATE_VERIFY_FAILED", r"certificate (?:is )?(?:not trusted|invalid|revoked)", r"unknown ca", r"unable to verify the first certificate")),
    ("file_problem", "fix", 2, "file problem", (
        r"file (?:is )?(?:empty|corrupt|corrupted|damaged|truncated|too large|not a valid)", r"empty file", r"no data (?:in|found in) (?:the )?file",
        r"invalid (?:file|csv|excel|xlsx|zip|gzip|pdf)", r"bad zip", r"not a zip", r"encrypted file", r"password[- ]protected", r"unsupported (?:file|format|encoding|charset)")),
    # ---- more of the same, by system: the vendor's own wording for "busy / later" and for "this will never work"
    ("vendor_busy", "retry", 3, "vendor says busy / try later", (
        # Salesforce, NetSuite, ServiceNow, Workday, Jira, Slack, Google, AWS, Azure, OpenAI, Databricks, Snowflake, Okta, Zendesk, Stripe
        r"SERVER_UNAVAILABLE", r"EXCEEDED_ID_LIMIT", r"API_CURRENTLY_DISABLED", r"INVALID_QUERY_LOCATOR", r"query timeout", r"SOQL.{0,30}timed? ?out",
        r"bulk api.{0,40}(?:busy|queued|not available)", r"org (?:is )?(?:locked|in maintenance|being (?:upgraded|migrated|refreshed))", r"sandbox (?:refresh|is being)",
        r"SSS_(?:USAGE_LIMIT_EXCEEDED|TIME_LIMIT_EXCEEDED|REQUEST_LIMIT_EXCEEDED)", r"netsuite.{0,40}(?:busy|unavailable|concurrency)", r"UNEXPECTED_ERROR.{0,60}netsuite",
        r"transaction (?:is )?(?:in progress|pending) (?:on|for)", r"instance (?:is )?(?:hibernating|waking|starting|unavailable)", r"hibernat",
        r"servicenow.{0,40}(?:unavailable|busy|wake)", r"ACCESS_DENIED.{0,30}(?:rate|throttl)", r"workday.{0,40}(?:unavailable|busy|maintenance)",
        r"jira.{0,40}(?:unavailable|busy|temporarily)", r"slack.{0,20}(?:ratelimited|service_unavailable|internal_error|fatal_error)", r"message_limit_exceeded",
        r"googleapi.{0,30}(?:backendError|rateLimitExceeded|userRateLimitExceeded|503|500)", r"Service Unavailable.{0,20}google", r"\bbackend_error\b",
        r"RequestTimeout", r"RequestTimeTooSkewed", r"ServiceUnavailableException", r"InternalServiceError", r"InternalServerException", r"TooManyRequestsException",
        r"LimitExceededException", r"ThrottledException", r"RequestLimitExceeded", r"EC2ThrottledException", r"TransactionInProgressException", r"ProvisionedThroughputExceededException",
        r"ServerBusy", r"The server is busy", r"OperationTimedOut", r"ServerTimeout", r"InternalError", r"GatewayTimeout", r"BadGateway",
        r"azure.{0,40}(?:throttl|busy|unavailable|overloaded)", r"The model is overloaded", r"model (?:is )?(?:currently )?overloaded", r"engine is currently overloaded",
        r"Rate limit reached for", r"You exceeded your current quota.{0,40}(?:rate|minute)", r"server_error", r"service_unavailable_error", r"overloaded_error",
        r"databricks.{0,40}(?:TEMPORARILY_UNAVAILABLE|cluster|warehouse).{0,30}(?:starting|pending|unavailable)", r"REQUEST_LIMIT_EXCEEDED.{0,40}concurrent",
        r"snowflake.{0,40}(?:warehouse|queue|busy|unavailable)", r"okta.{0,30}(?:rate|429|too many)", r"zendesk.{0,30}(?:rate|429|too many|unavailable)",
        r"stripe.{0,30}(?:rate_limit|lock_timeout|api_connection_error)", r"lock_timeout", r"api_connection_error", r"idempotency.{0,40}(?:in progress|still)",
        r"hubspot.{0,30}(?:TOO_MANY|RATE_LIMIT|429)", r"RATE_LIMIT", r"TOO_MANY_REQUESTS", r"EXCEEDED_RATE_LIMIT", r"QUOTA_EXCEEDED.{0,40}(?:per|rate)",
        r"temporarily blocked", r"temporarily (?:throttled|rejected|disabled|locked)", r"try after (?:some|a few) (?:time|minutes|seconds)", r"wait (?:a )?(?:few|some|\d+) (?:seconds|minutes)",
        r"please wait", r"in a moment", r"later (?:time|date)", r"next (?:window|slot)", r"come back (?:in|after)", r"cooldown", r"cool[- ]?down")),
    ("transient_runtime", "retry", 3, "temporary runtime / infrastructure error", (
        r"java\.net\.(?:SocketTimeout|ConnectException|SocketException|UnknownHost|NoRouteToHost)", r"java\.io\.IOException: (?:Broken pipe|Connection reset|Stream closed)",
        r"javax\.net\.ssl\.SSLHandshakeException: (?:Remote host|Connection)", r"org\.apache\.http\.(?:NoHttpResponse|conn\.ConnectTimeout)", r"NoHttpResponseException",
        r"requests\.exceptions\.(?:ConnectionError|Timeout|ReadTimeout|ConnectTimeout|ChunkedEncodingError)", r"urllib3\.exceptions\.(?:ReadTimeoutError|ProtocolError|MaxRetryError|NewConnectionError)",
        r"MaxRetryError", r"NewConnectionError", r"RemoteDisconnected", r"BrokenPipeError", r"ConnectionAbortedError", r"asyncio\.TimeoutError", r"socket\.(?:timeout|gaierror|herror)",
        r"Errno (?:104|110|111|113|32|11)\b", r"\[Errno (?:-2|-3)\]", r"Net::HTTPServiceUnavailable", r"Net::HTTPGatewayTimeOut", r"Net::HTTPBadGateway", r"Faraday::(?:ConnectionFailed|TimeoutError)",
        r"OpenSSL::SSL::SSLError.{0,40}(?:eof|reset|timeout)", r"Errno::(?:ECONNRESET|ETIMEDOUT|ECONNREFUSED|EPIPE|EHOSTUNREACH)", r"EOFError", r"Timeout::ExitException",
        r"Connection pool", r"PG::(?:ConnectionBad|TRSerializationFailure|TRDeadlockDetected|AdminShutdown)", r"Mysql2::Error::(?:ConnectionError|TimeoutError)", r"ActiveRecord::(?:Deadlocked|LockWaitTimeout|ConnectionTimeoutError)",
        r"SQLTimeoutException", r"SQLTransientException", r"SQLTransientConnectionException", r"CommunicationsException", r"RecoverableException", r"TransientException", r"TransientFailure",
        r"CannotAcquireLockException", r"LockAcquisitionException", r"PessimisticLockException", r"OptimisticLockException", r"InterruptedException", r"CancellationException.{0,30}timeout",
        r"\bUNAVAILABLE\b", r"\bABORTED\b.{0,30}(?:retry|transaction|conflict)", r"RESOURCE_EXHAUSTED.{0,40}(?:rate|quota per|retry)", r"grpc.{0,30}(?:UNAVAILABLE|DEADLINE)",
        r"status\W{0,3}(?:UNAVAILABLE|DEADLINE_EXCEEDED|ABORTED)", r"stream (?:was )?(?:reset|closed) (?:by|unexpectedly)", r"RST_STREAM", r"GOAWAY", r"http2.{0,30}(?:reset|error|goaway)",
        r"no healthy upstream", r"upstream connect error", r"disconnect/reset before headers", r"connection termination", r"delayed connect error", r"context deadline exceeded",
        r"i/o timeout", r"dial tcp.{0,60}(?:timeout|refused|reset)", r"EOF$", r"unexpected end of (?:stream|file|json input)", r"truncated (?:response|body|stream)", r"incomplete (?:response|read|body)")),
    ("permanent_vendor", "fix", 3, "vendor says this will not work", (
        r"INVALID_SESSION_ID.{0,40}(?:expired|invalid)", r"INVALID_AUTH_HEADER", r"INVALID_LOGIN", r"LOGIN_ERROR", r"INACTIVE_OWNER_OR_USER", r"INACTIVE_PORTAL", r"INVALID_OPERATION",
        r"INVALID_EMAIL", r"INVALID_BATCH_OPERATION", r"INVALID_LICENSE", r"INVALID_ACCESS_LEVEL", r"INVALID_FIELD_WHEN_USING_TEMPLATE", r"INVALID_ASSIGNMENT_RULE", r"INVALID_PARTNER_NETWORK_STATUS",
        r"CANNOT_DISABLE_LAST_ADMIN", r"CANNOT_INSERT_UPDATE_ACTIVATE", r"UNSUPPORTED_APEX_TRIGGER_OPERATION", r"SELF_REFERENCE_FROM_TRIGGER", r"TRIGGER_BAD_REQUEST", r"FIELD_FILTER_VALIDATION_EXCEPTION",
        r"CUSTOM_ENTITY_OR_FIELD_LIMIT", r"MAX_ENTITY_LIMIT", r"TOO_MANY_ENUM_VALUE", r"INSUFFICIENT_ACCESS_ON_CROSS_REFERENCE_ENTITY", r"UNAUTHORIZED_CLIENT", r"INVALID_CLIENT_ID",
        r"INVALID_SEARCH", r"INVALID_SORT_OPTION", r"INVALID_SUBSCRIPTION", r"INVALID_TYPE_FOR_OPERATION", r"NOT_FOUND\b", r"NO_SUCH_RECORD", r"REQUIRED_FIELD", r"INVALID_ARGUMENT", r"FAILED_PRECONDITION",
        r"ValidationException", r"InvalidParameterException", r"InvalidParameterValue", r"InvalidRequestException", r"MissingParameter", r"MissingRequiredParameter", r"NoSuchEntity", r"ResourceNotFoundException",
        r"AccessDeniedException", r"UnauthorizedOperation", r"InvalidClientTokenId", r"NotAuthorizedException", r"UserNotFoundException", r"EntityNotFound", r"ConflictException.{0,30}(?:already|exists)",
        r"invalid_request_error", r"invalid_api_key", r"insufficient_quota", r"context_length_exceeded", r"content_filter", r"ResponsibleAIPolicyViolation", r"maximum context length", r"unsupported_country",
        r"InvalidCharacterError", r"InvalidDataException", r"IllegalArgumentException", r"IllegalStateException", r"NumberFormatException", r"ParseException", r"JsonParseException", r"JsonMappingException",
        r"UnrecognizedPropertyException", r"MismatchedInputException", r"SAXParseException", r"XMLSyntaxError", r"ParserError", r"CsvException", r"ArrayIndexOutOfBounds", r"IndexOutOfBounds",
        r"AssertionError", r"NotImplementedError", r"RecursionError", r"stack ?overflow", r"UnboundLocalError", r"LookupError", r"OverflowError", r"UnicodeEncodeError", r"binascii\.Error", r"InvalidToken",
        r"Invalid (?:URL|URI|host|port|scheme|path|header|signature|timestamp|nonce|checksum|MD5|ETag|cron|regex|pattern|expression|credentials format)", r"URL (?:is )?(?:malformed|invalid)", r"No host specified",
        r"MissingSchema", r"InvalidSchema", r"No connection adapters", r"unknown url type", r"checksum (?:mismatch|failed|error)", r"signature (?:mismatch|invalid|verification failed)",
        r"hash (?:mismatch|does not match)", r"ETag mismatch", r"version (?:mismatch|conflict).{0,30}(?:schema|api)", r"API version .{0,30}(?:not supported|retired|deprecated)",
        r"(?:field|column|property|attribute) .{0,60}(?:does not exist|doesn'?t exist|not found|is unknown)", r"table .{0,60}(?:does not exist|doesn'?t exist|not found)",
        r"(?:index|key|constraint) .{0,60}(?:does not exist|already exists)", r"invalid (?:state|status) transition", r"illegal (?:state|operation|argument)",
        r"cannot (?:be|find|create|update|delete|insert|access|open|read|write|parse|convert|cast|decode|serialize|deserialize|evaluate|resolve|determine|process)\b.{0,40}(?:because|as|since|invalid|unknown)",
        r"failed to (?:parse|convert|cast|decode|deserialize|serialize|validate|evaluate|resolve)", r"could not (?:parse|convert|cast|decode|deserialize|validate|evaluate)", r"unable to (?:parse|convert|cast|decode|deserialize|validate|evaluate|map)")),
)
PERSISTENT_AFTER = 5            # the same kind of error this many times in 7 days (this one counts): not a blip, so a re-run is trusted less
RETRY_EVIDENCE_ROWS = 40        # distinct error texts from the failed records that are searched
RETRY_EVIDENCE_CHARS = 6000
RETRY_LEVEL = {1: "low", 2: "medium", 3: "high"}


def retry_signals():
    """RETRY_SIGNALS compiled once: [(key, verdict, weight, label, [regex])]."""
    cached = getattr(retry_signals, "cache", None)
    if cached is None:
        cached = []
        for key, verdict, weight, label, patterns in RETRY_SIGNALS:
            regs = []
            for pattern in patterns:
                try:
                    regs.append(re.compile(pattern, re.I))
                except re.error:
                    continue
            cached.append((key, verdict, weight, label, regs))
        retry_signals.cache = cached
    return cached


def parse_keywords(value):
    """The extra words of retry_keywords: text split at commas, semicolons and line breaks, or a list; blanks and repeats dropped."""
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,;\n]+", text_of(value))
    seen, out = set(), []
    for item in items:
        word = re.sub(r"\s+", " ", text_of(item)).strip()
        if len(word) > 2 and word[0] == word[-1] and word[0] in "\"'":          # "quoted" as a whole: the quotes are not part of the word
            word = word[1:-1].strip()
        if word and word.lower() not in seen:
            seen.add(word.lower())
            out.append(word)
    return out


def retry_text(ctx):
    """What is searched for retry keywords: the error message, the job's own error (Workato API), and the distinct error texts
    of the failed records. Tags are removed (plain), capped."""
    parts = [plain(ctx.error_raw)]
    job = ctx.job_info or {}
    parts += [plain(job.get(k)) for k in ("error", "error_type", "error_message")]
    err_col = ctx.rec.get("err_col") if isinstance(ctx.rec, dict) else None
    if err_col and ctx.rows:
        seen = set()
        for row in ctx.rows:
            text = text_of(row[err_col]["value"]).strip()
            key = fingerprint_text(text)
            if text and key not in seen:
                seen.add(key)
                parts.append(plain(text))
                if len(seen) >= RETRY_EVIDENCE_ROWS:
                    break
    return clip("\n".join(p for p in parts if p), RETRY_EVIDENCE_CHARS)


def keyword_hits(text, extra_words=()):
    """[{key, verdict, weight, label, hit}] for every signal that matches `text` (one per key and verdict, its strongest), and the
    list of the caller's own words that matched."""
    found = {}
    for key, verdict, weight, label, regs in retry_signals():
        for reg in regs:
            match = reg.search(text)
            if match:
                current = found.get((key, verdict))
                if current is None or weight > current["weight"]:
                    found[(key, verdict)] = {"key": key, "verdict": verdict, "weight": weight, "label": label,
                                             "hit": clip(re.sub(r"\s+", " ", match.group(0)).strip(), 40)}
                break
    own = [w for w in extra_words if re.search(r"\s*".join(re.escape(p) for p in w.split(" ")), text, re.I)]
    return list(found.values()), own


def said(hits, limit=3):
    """'timeout ("read timed out"), rate limit ("429 too many")': the strongest hits first. A weight-1 hint (a bare word such as
    "server") is only named when nothing stronger matched."""
    strong = [h for h in hits if h["weight"] >= 2]
    ordered = sorted(strong or hits, key=lambda h: (-h["weight"], h["label"]))
    return ", ".join('{} ("{}")'.format(h["label"], h["hit"]) for h in ordered[:limit])


def rules_decision(ctx):
    """Would a re-run help, from the error's own words (no AI). The text is matched against RETRY_SIGNALS and the caller's
    retry_keywords:
      - a word from retry_keywords: retry, high confidence, whatever else matched (the caller knows their systems)
      - temporary-looking hits only: retry; confidence = the strongest hit (3 high, 2 medium, 1 low), one level up when two
        different kinds agree, one level down when the same kind of error keeps coming back (PERSISTENT_AFTER in 7 days)
      - 'a re-run will fail the same way' hits only: no
      - both: no when the fix is decisive (weight 3) or at least as strong as the retry hint (fixing first, then re-running);
        otherwise retry with one level less confidence
      - nothing matched: no ("not a known temporary cause")
    Returns the decision dict (reprocessable, source = rules, reason, confidence) plus `matched`: what it matched on."""
    cfg = ctx.cfg
    text = retry_text(ctx)
    hits, own = keyword_hits(text, parse_keywords(cfg.get("retry_keywords")))
    # The error rules (ctx.category, which also knows the caller's own category_rules) back the keywords up: only when the words found
    # nothing of that kind, so the same cause is not counted twice.
    category = getattr(ctx, "category", "unknown")
    label, _ = category_info(category, ctx.rules)
    if category in TRANSIENT and not any(h["verdict"] == "retry" for h in hits):
        hits.append({"key": category, "verdict": "retry", "weight": 2, "label": label.lower(), "hit": "error type"})
    elif category == STOP_JOB[0] or (category not in TRANSIENT and category not in ("unknown", "partial_batch")
                                      and not any(h["verdict"] == "fix" for h in hits)):
        hits.append({"key": category, "verdict": "fix", "weight": 3 if category == STOP_JOB[0] else 2, "label": label.lower(),
                     "hit": "error type"})
    retry = [h for h in hits if h["verdict"] == "retry"]
    fix = [h for h in hits if h["verdict"] == "fix"]
    top_retry, top_fix = max((h["weight"] for h in retry), default=0), max((h["weight"] for h in fix), default=0)
    out = {"source": "rules", "matched": [h["label"] + ": " + h["hit"] for h in sorted(hits, key=lambda h: -h["weight"])][:6] + ["your keyword: " + w for w in own]}
    if own:
        out.update({"reprocessable": True, "confidence": "high",
                    "reason": "The error contains your retry keyword ({}), so a re-run is expected to work.".format(", ".join('"{}"'.format(w) for w in own[:3]))})
        return out
    if not hits:
        out.update({"reprocessable": False, "confidence": "medium",
                    "reason": "The error didn't match a known temporary cause (timeout, rate limit, lock or concurrency, server or network error), so it isn't retried automatically."})
        return out
    if fix and (top_fix >= 3 or top_fix >= top_retry):
        soft = [h for h in retry if h["weight"] >= 2]
        mixed = " It also mentions {}, but that would not outweigh it.".format(said(soft, 2)) if soft else ""
        out.update({"reprocessable": False, "confidence": "medium",
                    "reason": "The error points to {}: a re-run would fail the same way until that is fixed.{}".format(said(fix), mixed)})
        return out
    if not retry:
        out.update({"reprocessable": False, "confidence": "medium",
                    "reason": "The error points to {}: that needs a fix before a re-run can work.".format(said(fix))})
        return out
    level = top_retry
    if len({h["key"] for h in retry}) >= 2:
        level += 1
    notes = ""
    if fix:
        level -= 1
        notes = " It also mentions {}, which counts against it.".format(said(fix, 2))
    if top_retry == 1:
        notes += " Only general wording matched, not a specific error code."
    h = getattr(ctx, "history", None)
    if h and (h.get("week_total") or 0) >= PERSISTENT_AFTER:
        level -= 1
        notes += " It has happened {} times in 7 days, so it may not be a one-off.".format(h["week_total"])
    level = max(1, min(3, level))
    out.update({"reprocessable": True, "confidence": RETRY_LEVEL[level],
                "reason": "The error points to {}: these are usually temporary, so running the same job again is likely to work.{}".format(said(retry), notes)})
    return out


NO_DECISION = ("", "off", "none")          # decision sources that are not an answer to "would a re-run help?"


def decide_reprocess(ctx, warnings):
    """Would a re-run help? Azure says, unless AI is off. auto_reprocess off: nothing is retried and nobody is asked. On: Azure's
    answer (reprocessable yes or no, with its confidence) is the answer; no answer (no key, the call failed, an answer that is
    neither yes nor no) means No, so the error is emailed. AI off (user, 2026-12-02) or reprocess_policy = rules: the error's
    own words decide (rules_decision, with the caller's retry_keywords). reprocess_policy = both: Azure and the rules must agree."""
    cfg = ctx.cfg
    if not cfg["auto_reprocess"]:
        return {"reprocessable": False, "source": "off", "reason": "", "confidence": ""}
    rules = rules_decision(ctx)
    policy = cfg["reprocess_policy"].lower()
    if policy == "rules" or not cfg["ai_reprocess"]:   # AI re-run check off (user, 2026-12-07; was ai): the error's own words decide
        return rules
    ai = getattr(ctx, "ai_verdict", None) or ai_verdict(ctx.story)
    if ai is None:
        if not cfg["azure_api_key"]:
            why = "Azure is not set up (no key), so nothing is retried automatically."
        else:
            why = "Azure gave no answer, so nothing is retried automatically."
            warnings.append("reprocess decision: Azure gave no yes or no, so the job is not retried")
        return {"reprocessable": False, "source": "none", "reason": why, "confidence": ""}
    decision = {"reprocessable": ai["reprocessable"], "source": "ai",
                "reason": ai["reason"] or rules["reason"], "confidence": ai.get("confidence", "")}
    if policy in ("both", "ai_and_rules", "ai+rules"):
        decision["source"] = "ai+rules"
        if ai["reprocessable"] and not rules["reprocessable"]:
            decision.update({"reprocessable": False,
                             "reason": "The AI said yes, but the rules don't treat this error as temporary. " + rules["reason"]})
    return decision


def resolve_master(ctx):
    """The old recipe's Master Job ID formula."""
    if ctx.master_job_id:
        return ctx.master_job_id
    if ctx.job_info and ctx.job_info["master_job_id"]:
        return ctx.job_info["master_job_id"]
    return ctx.url_job_handle


def prior_repeats(ctx):
    """How often this master job was already reprocessed, from the error log rows."""
    count = 0
    for row in normalize_history(ctx.history_rows, ctx) if ctx.history_rows else []:
        if ctx.master and row.get("master_job_id") == ctx.master:
            count = max(count, row["reprocess_count"] or 0,
                        1 if row["status"].lower() in ("reprocessed", "failed again") else 0)
    return count


def repeat_blocker(ctx):
    """Why the job must not be repeated now, or '' when it may be."""
    cfg, d = ctx.cfg, ctx.decision
    if not cfg["auto_reprocess"]:
        return "auto_reprocess is off"
    if not d["reprocessable"]:
        return "not reprocessable"
    if d["source"] in ("ai", "ai+rules", "rules") and CONFIDENCE.get(d["confidence"], 0) < \
            CONFIDENCE.get(cfg["reprocess_min_confidence"].lower(), 2):
        return "{} confidence ({}) is below reprocess_min_confidence".format("AI" if d["source"] != "rules" else "Keyword", d["confidence"] or "none")
    if ctx.is_repeated or ctx.child_job_id or (ctx.job_info and ctx.job_info["is_repeat"]):
        return "this run is already a repeat, so it isn't repeated again"
    if cfg["max_auto_repeats"] < 1:
        return "max_auto_repeats is 0"
    done = prior_repeats(ctx)
    if done >= cfg["max_auto_repeats"]:
        return "already repeated {} before (max_auto_repeats is {})".format(plural(done, "time"), cfg["max_auto_repeats"])
    if not cfg["workato_api_token"]:
        return "no workato_api_token"
    if not ctx.recipe_id or not ctx.master:
        return "no recipe id or master job id"
    return ""


def repeat_job(ctx, deadline):
    """POST /api/recipes/:recipe_id/repeat_jobs with the master job id."""
    cfg = ctx.cfg
    out = {"attempted": True, "enqueued": False, "job_id": "", "error": "", "skipped": ""}
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        out.update({"attempted": False, "skipped": str(exc)})
        return out
    url = "{}/recipes/{}/repeat_jobs".format(cfg["workato_api_base"].rstrip("/"), urllib_parse.quote(ctx.recipe_id))
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Content-Type": "application/json",
               "Accept": "application/json"}
    body, err = http_json("POST", url, headers, {"job_ids": [ctx.master]}, timeout)
    if err:
        out["error"] = err
        return out
    body = body if isinstance(body, dict) else {}
    results = body.get("results") if isinstance(body.get("results"), list) else []
    first_result = results[0] if results and isinstance(results[0], dict) else {}
    job = first_result.get("job") if isinstance(first_result.get("job"), dict) else {}
    summary = body.get("summary") if isinstance(body.get("summary"), dict) else {}
    status = text_of(first_result.get("status")).lower()
    out["job_id"] = text_of(job.get("id") or job.get("handle"))
    out["enqueued"] = (to_int(summary.get("total_enqueued"), 0) or 0) > 0 or status in (
        "enqueued", "queued", "success", "succeeded", "ok", "repeated")
    if not out["enqueued"]:
        out["error"] = clip(text_of(first_result.get("error") or status or "Workato did not enqueue the repeat"), 300)
    return out


def is_deferred(ctx):
    """The caller set frequency and/or error_limit. It does not want an email for every error: the error is logged,
    and the daily summary recipe emails once every `frequency` days or when more than `error_limit` have piled up
    (that rule lives in 'Email Notification Summary- SCH', not in this step)."""
    return ctx.frequency is not None or ctx.error_limit is not None


def route(ctx):
    """Notify now, or only log the error (the old recipe's step 12).
    A retryable error is only logged while it is being taken care of: flagged for the scheduled repeater, or rerun by this
    step (auto_reprocess). It is emailed as soon as nobody is taking care of it: auto_reprocess is on but the step did not
    rerun it (a guard stopped it, or the repeat call failed), or this run is already a retry that failed again."""
    cfg = ctx.cfg
    if is_deferred(ctx):        # never an email from here, whatever the optional switches below say
        return "log_only", False
    log_only = ctx.decision["reprocessable"]
    send = not log_only
    if ctx.decision["reprocessable"] and cfg["email_when_reprocessable"]:
        send = True
    if ctx.repeat["attempted"] and not ctx.repeat["enqueued"] and cfg["notify_on_repeat_failure"]:
        send = True
    if cfg["auto_reprocess"] and ctx.decision["reprocessable"] and not ctx.repeat["enqueued"]:
        send = True                                     # the step was to rerun it and did not: a person has to look
    if ctx.is_repeated or ctx.child_job_id:
        send = True                                     # already a retry, and it failed again
    return ("notify" if send else "log_only"), send


def build_table_row(ctx):
    """The error log row, exactly as the old recipe's upserts filled it."""
    repeated = ctx.is_repeated or bool(ctx.child_job_id)
    if repeated:
        status = "Failed Again"
    elif ctx.repeat["enqueued"]:
        status = "Reprocessed"
    else:
        status = "Notified" if ctx.send_email else "Created"
    if repeated:
        count = None                                   # skip: keep the count already stored
    elif ctx.repeat["enqueued"]:
        count = prior_repeats(ctx) + 1
    else:
        count = 0
    flag = False if ctx.is_repeated else bool(ctx.decision["reprocessable"])
    expires = None
    if ctx.error_file_expires_in:
        expires = int(ctx.now.timestamp()) + ctx.error_file_expires_in
    inp = ctx.inp
    return {
        "job_url": text_of(inp.get("job_url")), "date": ctx.today.isoformat(),
        "error_message": ctx.error_raw, "frequency": ctx.frequency, "recipe_name": text_of(inp.get("recipe_name")),
        "error_limit": ctx.error_limit, "error_timestamp": ctx.now.isoformat(),
        "email": text_of(inp.get("to_email_address")), "source_system": ctx.source, "target_system": ctx.target,
        "source_object": ctx.source_obj, "target_object": ctx.target_obj, "status": status,
        "recipe_id": ctx.recipe_id, "job_id": ctx.job_handle, "master_job_id": ctx.master,
        "reprocess_count": count, "reprocess_flag": flag, "error_file_path": ctx.error_file_path or None,
        "error_file_sharable_url": ctx.error_file_url or None, "sharable_link_expires_on": expires,
    }


# ------------------------------------------------------------- writing the error log row


def decode_records(body):
    """[(record_id, fields)] from a data table answer. The query endpoint answers with arrays (the metafields, then
    the fields, both named in `schema`); create and update answer with one object that has a record_id."""
    if not isinstance(body, dict):
        return []
    data = body.get("data")
    if isinstance(data, dict):
        data = [data]
    schema = body.get("schema")
    meta_names = field_names = []
    if isinstance(schema, list) and len(schema) == 2 and all(isinstance(g, list) for g in schema):
        meta_names = [f.get("name") for f in schema[0] if isinstance(f, dict)]
        field_names = [f.get("name") for f in schema[1] if isinstance(f, dict)]
    out = []
    for item in data if isinstance(data, list) else []:
        if isinstance(item, dict):
            doc = item.get("document")
            if isinstance(doc, list):
                doc = {d.get("field_name"): d.get("value") for d in doc if isinstance(d, dict)}
            out.append((text_of(first(item, "record_id", "$record_id", "id")).strip(),
                        doc if isinstance(doc, dict) else {}))
        elif isinstance(item, list) and len(item) == 2 and all(isinstance(g, list) for g in item):
            metas, values = item
            rid = next((text_of(v) for n, v in zip(meta_names, metas) if n == "$record_id"), "")
            out.append((rid.strip() or (text_of(metas[0]).strip() if metas else ""), dict(zip(field_names, values))))
    return out


def row_document(cfg, row):
    """The row in the data table's own column names. A number, flag or date that is empty is left out, so an update
    keeps what is stored (the old recipe's `skip` on Reprocess Count)."""
    doc = {}
    for key, default in TABLE_ROW_KEYS:
        value = row.get(key)
        if value is not None:
            doc[table_column(cfg, key, default)] = value
    return doc


def table_call(cfg, method, path, payload, deadline):
    """One call to the data table API. Tried twice when it was refused for being busy (429, 503), and a PUT (which is
    safe to repeat) also after a timeout or a 5xx. A POST that may have been done is never repeated: no double rows."""
    url = "{}/{}/{}".format(cfg["data_tables_base"].rstrip("/"), cfg["data_table_id"], path)
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Content-Type": "application/json"}
    for attempt in (1, 2):
        body, err = http_json(method, url, headers, payload, call_timeout(cfg, deadline))
        if not err:
            return body
        code = re.search(r" (\d{3}): ", err)
        busy = bool(code) and code.group(1) in ("429", "503")
        repeatable = method == "PUT" and (not code or code.group(1).startswith("5"))
        if attempt == 2 or not (busy or repeatable) or remaining(deadline) < 3:
            raise FetchError(err)
        time.sleep(0.5)


def find_record(cfg, master, deadline):
    """(record_id, fields) of the row for this master job, or None. Master Job ID is the key of the old recipe's upserts:
    a job that is run again and fails again updates its row instead of adding one. Newest first if there are two."""
    payload = {"where": {table_column(cfg, "master_job_id", "Master Job ID"): {"$eq": master}}, "limit": 1,
               "order": {"by": "$created_at", "direction": "desc"}}
    try:
        body = table_call(cfg, "POST", "query", payload, deadline)
    except FetchError as exc:
        if not re.search(r" 4(00|22): ", str(exc)):
            raise
        payload.pop("order")                                  # the order was refused: ask again without it
        body = table_call(cfg, "POST", "query", payload, deadline)
    records = decode_records(body)
    return records[0] if records else None


def jira_user_list(raw, channel):
    """allowed_jira_user_ids as 'U1,U2'. A comma list; the earlier JSON {channel: ids} form still gives this channel's ids."""
    text = text_of(raw).strip()
    try:
        data = json.loads(text) if text.startswith("{") else None
    except ValueError:
        data = None
    if isinstance(data, dict):
        wanted = ("*", "ALL") + tuple(c.upper() for c in re.split(r"[\s,;]+", text_of(channel)) if c)   # one or more channels
        text = ",".join(",".join(map(text_of, v)) if isinstance(v, list) else text_of(v)
                        for k, v in data.items() if text_of(k).strip().upper() in wanted)
    return ",".join(dict.fromkeys(u for u in re.split(r"[\s,;]+", text.upper()) if u))


def alert_columns(ctx):
    """{column: value} of the Slack channel and Jira switch of this call, or {} when it has no channel."""
    cfg = ctx.cfg
    channel = cfg["slack_channel_id"]
    if not channel:
        return {}
    allowed, via_slack = given_switch(ctx, "allowed_jira_ticket_creation"), given_switch(ctx, "jira_ticket_via_slack")
    jira = allowed is not False and via_slack is not False       # user, 2026-12-09: blank = the button shows
    values = {"alert_slack_channel": channel, "alert_jira": "yes" if jira else "no",
              "alert_jira_users": jira_user_list(cfg["allowed_jira_user_ids"], channel)}
    return {table_column(cfg, key, default): values[key] for key, default in ALERT_COLUMNS}


def log_row(ctx, deadline):
    """Upsert the error log row into the data table, the way the old recipe's two upserts did (key: Master Job ID).
    -> {"action": "inserted" | "updated", "record_id": str, "note": str}. Raises FetchError when the table refuses."""
    cfg, row = ctx.cfg, ctx.table_row
    plain_document = {"document": row_document(cfg, row)}
    extra = alert_columns(ctx)
    document = {"document": dict(plain_document["document"], **extra)}
    master = text_of(row.get("master_job_id")).strip()
    found = find_record(cfg, master, deadline) if master else None
    note = ""
    if found and found[0]:
        method, path, action, rid = "PUT", "records/" + urllib_parse.quote(found[0], safe=""), "updated", found[0]
    else:
        if found:
            note = "the row for this master job was found without a record id, so a new row was added"
        method, path, action, rid = "POST", "records", "inserted", ""
    try:
        body = table_call(cfg, method, path, document, deadline)
    except FetchError as exc:
        if not (extra and re.search(r" 4(00|22): ", str(exc))):           # refused: nothing was written, so this is safe
            raise
        users = table_column(cfg, "alert_jira_users", "Alert Jira Users")
        try:                                          # a table that has the first two columns but not the newest one
            body = table_call(cfg, method, path, {"document": {k: v for k, v in document["document"].items() if k != users}},
                              deadline)
            note = "the error log has no {} column yet: the row was logged without it".format(users)
        except FetchError as again:
            if not re.search(r" 4(00|22): ", str(again)):
                raise
            body = table_call(cfg, method, path, plain_document, deadline)
            note = "the error log has no {} columns yet: the row was logged without them, so the summary cannot post to Slack".format(
                " / ".join(extra))
    saved = decode_records(body)
    return {"action": action, "record_id": (saved[0][0] if saved else "") or rid, "note": note}


def write_row(ctx, result, warnings, deadline):
    """Log the row and say what happened in the result. Never raises (the alert must still go out) and never runs
    twice for one call, so it can be called again from the fallback path."""
    if ctx.row_tried:
        return
    ctx.row_tried = True
    cfg = ctx.cfg
    if not cfg["log_row"]:
        return
    if not cfg["workato_api_token"]:
        warnings.append("row not logged: no workato_api_token")
        return
    if cfg["history_rows_json"]:
        warnings.append("row not logged: history_rows_json is set, so this is a test run")
        return
    try:
        done = log_row(ctx, deadline)
    except Exception as exc:  # noqa: BLE001
        result.update({"row_action": "failed", "row_error": clip(str(exc), 300)})
        warnings.append("row not logged: " + clip(str(exc), 240))
        return
    result.update({"row_logged": True, "row_action": done["action"], "row_record_id": done["record_id"]})
    if done["note"]:
        warnings.append(done["note"])


# -------------------------------------------------------------------- rendering

CSS = """
body{margin:0;padding:0;-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}
table{border-collapse:collapse;mso-table-lspace:0;mso-table-rspace:0}
img{border:0;outline:none;text-decoration:none}
a{color:inherit}
@media only screen and (max-width:640px){
 .px{padding-left:18px!important;padding-right:18px!important}
 .outer{padding:12px 4px!important}
 .rc{padding:8px 6px!important;font-size:12px!important}
 .stack{display:block!important;width:100%!important;box-sizing:border-box}
 .flowcell{font-size:11px!important;padding:8px 4px!important}
 .hide-sm{display:none!important}
 .gpill{display:inline-block!important;padding-bottom:4px!important}
 .dcol{padding:0 0 16px!important}
 .h1{font-size:20px!important}
}
"""


# Hover effects. They live in the email's own <style>, so the email needs no external stylesheet (the old health
# check mail got its hover from w3.css; this is the same idea built in).
# What a mail client shows on hover is a change of colour or opacity: a row or cell that changes background, an
# element that dims (the way w3.css writes w3-hover-pale-green and w3-hover-opacity). A shadow on its own is not
# reliably drawn, so every hover class below changes a background or an opacity, and the shadow is only a bonus.
# Plain `:hover` rules, one selector per rule and no media query, because a mail client may drop a whole rule or
# block it does not understand. Only the motion (the lift and the easing) is in a media block for devices that hover.
# The big white header area does not react: only the small pills in it do. hv-err: the error box deepens in its own severity colour. hv-card: a panel or tile
# turns white with a blue edge (its rows then stand out). hv-lift: a white card tints. hv-cell: glows. hv-row / hv-trow:
# the row and its cells are tinted (hv-trow also gets a blue bar). hv-pill: every pill turns a deeper shade of its own
# colour (the .hvp-<background>-<text> rules are written for the pills in this email by pill_hover_css(); a pill
# without one turns the row colour). hv-btn deepens. hv-bar: a chart bar or
# a job square dims. hv-link: underlines. hv-banner: the alert strip deepens.
# __ERR_BG__, __ERR_LINE__ and __PILLS__ are filled in by hover_css() (they depend on the severity and the pills used).
HOVER_CSS = """
.hv-err:hover{background:__ERR_BG__!important;border-color:__ERR_LINE__!important;box-shadow:0 12px 28px rgba(15,23,42,.11)!important}
.hv-card:hover{background:#FFFFFF!important;border-color:#BFD3F7!important;box-shadow:0 12px 28px rgba(15,23,42,.11),0 2px 6px rgba(15,23,42,.06)!important}
.hv-lift:hover{background:#EEF4FF!important;box-shadow:0 12px 28px rgba(15,23,42,.11),0 2px 6px rgba(15,23,42,.06)!important}
.hv-cell:hover{box-shadow:0 8px 20px rgba(15,23,42,.12)!important;background-color:#FFFFFF!important}
.hv-row:hover{background:#EEF4FF!important}
.hv-row:hover td{background-color:#EEF4FF!important}
.hv-trow:hover{background:#EEF4FF!important}
.hv-trow:hover td{background-color:#EEF4FF!important}
.hv-trow:hover td:first-child{box-shadow:inset 3px 0 0 #0056D2!important}
.hv-pill:hover{background:#EEF4FF!important;border-color:#BFD3F7!important;box-shadow:0 5px 12px rgba(15,23,42,.14)!important}
__PILLS__
.hv-btn:hover{background:#E1ECFF!important;border-color:#B5CCF5!important;box-shadow:0 8px 18px rgba(0,86,210,.18)!important}
.hv-link:hover{text-decoration:underline!important}
.hv-bar:hover{opacity:.65!important}
.hv-banner:hover{background:#FEE2E2!important}
@media (hover:hover){
 .hv-err{transition:transform .22s cubic-bezier(.2,.7,.3,1),box-shadow .22s ease,background-color .22s ease,border-color .22s ease}
 .hv-err:hover{transform:translateY(-2px)}
 .hv-card{transition:transform .22s cubic-bezier(.2,.7,.3,1),box-shadow .22s ease,border-color .22s ease,background-color .22s ease}
 .hv-card:hover{transform:translateY(-2px)}
 .hv-lift{transition:transform .22s cubic-bezier(.2,.7,.3,1),box-shadow .22s ease,background-color .22s ease}
 .hv-lift:hover{transform:translateY(-2px)}
 .hv-cell{transition:box-shadow .22s ease,background-color .22s ease}
 .hv-row{transition:background-color .15s ease}
 .hv-trow{transition:background-color .15s ease}
 .hv-pill{transition:transform .18s ease,background-color .18s ease,border-color .18s ease,box-shadow .18s ease}
 .hv-pill:hover{transform:translateY(-1px)}
 .hv-btn{transition:transform .18s ease,box-shadow .18s ease,background-color .18s ease,border-color .18s ease}
 .hv-btn:hover{transform:translateY(-1px)}
 .hv-bar{transition:opacity .15s ease}
 .hv-banner{transition:background-color .2s ease}
}
@media (prefers-reduced-motion:reduce){
 .hv-err{transition:none!important}
 .hv-card{transition:none!important}
 .hv-lift{transition:none!important}
 .hv-pill{transition:none!important}
 .hv-btn{transition:none!important}
}
"""


def hex6(value):
    """'#abc' or 'ABCDEF' as 'AABBCC' (no #, upper case); '' when it is not a hex colour (a name, say)."""
    text = text_of(value).strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return text.upper() if re.match(r"^[0-9A-Fa-f]{6}$", text) else ""


def mix_color(a, b, share):
    """Colour a moved `share` (0..1) of the way to colour b, as #RRGGBB. A colour that is not a hex code (a name) can't
    be blended, so a comes back unchanged."""
    one, two = hex6(a), hex6(b)
    if not one or not two:
        return a
    one, two = [int(one[i:i + 2], 16) for i in (0, 2, 4)], [int(two[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join("{:02X}".format(int(round(x + (y - x) * share))) for x, y in zip(one, two))


def pill_hover_css(body):
    """One hover rule for each kind of pill in `body`: the pill turns a deeper shade of its own colour (its background
    moved towards its text colour) with a matching edge, so a red pill stays red and a grey one stays grey."""
    rules = []
    for bg, fg in sorted(set(re.findall(r"hvp-([0-9A-F]{6})-([0-9A-F]{6})", body))):
        rules.append(".hvp-{b}-{f}:hover{{background:{bg}!important;border-color:{bd}!important}}".format(
            b=bg, f=fg, bg=mix_color("#" + bg, "#" + fg, 0.14), bd=mix_color("#" + bg, "#" + fg, 0.45)))
    return "\n".join(rules)


def hover_css(cfg, sev, pills=""):
    """The hover rules for this email: the row colour from hover_row_color, the error box in its severity colour and one
    rule for each kind of pill (pills: what pill_hover_css() made for this email)."""
    row = cfg["hover_row_color"]
    return (HOVER_CSS.replace("#EEF4FF", row)
            .replace("__ERR_BG__", mix_color(sev["soft"], sev["line"], 0.45))
            .replace("__ERR_LINE__", mix_color(sev["line"], sev["color"], 0.5))
            .replace("__PILLS__", pills))


def rich(text):
    """Escaped text with `code` and **bold** turned into tags."""
    out = esc(text)
    out = re.sub(r"`([^`]{1,120})`", lambda m: '<code style="font-family:{};font-size:12px;background:{};'
                 'border:1px solid {};border-radius:5px;padding:1px 5px;color:{}">{}</code>'.format(
                     MONO, PANEL, LINE, INK, m.group(1)), out)
    return re.sub(r"\*\*([^*]{1,200})\*\*", r"<b>\1</b>", out)


def pill(html, fg, bg, border=None, title=""):
    one, two = hex6(bg), hex6(fg)
    tone = " hvp-{}-{}".format(one, two) if one and two else ""      # its own hover colour, see pill_hover_css()
    return ('<span class="hv-pill{tone}"{title} style="display:inline-block;margin:0 4px 6px 0;padding:4px 8px;border-radius:999px;'
            'background:{bg};color:{fg};border:1px solid {bd};font:600 12px/1.45 {font};white-space:nowrap">'
            '{html}</span>').format(tone=tone, title=' title="{}"'.format(esc(title)) if title else "", bg=bg, fg=fg,
                                    bd=border or bg, font=FONT, html=html)


def chip(text, fg=INK, bg=PANEL, border=LINE):
    return ('<span style="display:inline-block;margin:0 6px 6px 0;padding:2px 8px;border-radius:6px;'
            'background:{};color:{};border:1px solid {};font:600 11px/1.6 {};white-space:nowrap">{}</span>'
            ).format(bg, fg, border, MONO, text)


TIGHT = {"on": False}      # spacing = tight (the default since 2026-12-15); set by render_new before it builds the sections


def heading(ctx, key, right=""):
    title = (ctx.extra.get("titles") or {}).get(key, TITLES.get(key, ""))
    if not title:
        return ""
    icon = ""
    left = ('<td style="font:800 12px/1.4 {};letter-spacing:.09em;text-transform:uppercase;color:{}">'
            '{}{}</td>').format(FONT, MUTED, (icon + "&nbsp; ") if icon else "", esc(title))
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            'style="margin:0 0 {}px"><tr>{}<td align="right" style="font:12px/1.4 {};color:{}">{}</td>'
            '</tr></table>').format(8 if TIGHT["on"] else 12, left, FONT, MUTED, right)


def section(body, top=6, bottom=24):
    if not body:
        return ""
    if TIGHT["on"]:
        top, bottom = min(top, 4), min(bottom, 10)
    return '<tr><td class="px" style="padding:{}px 32px {}px">{}</td></tr>'.format(top, bottom, body)


def button(label, url, bg, fg, border):
    """A light button. The fill, the border and the rounding are all on the link itself: a border on a table cell
    around it shows as a square outline in Gmail."""
    return ('<a class="hv-btn" href="{url}" target="_blank" style="display:inline-block;margin:0 8px 8px 0;padding:9px 16px;'
            'background:{bg};border:1px solid {bd};border-radius:8px;font:600 13px/1.2 {font};color:{fg};'
            'text-decoration:none">{label}</a>').format(url=esc(url), bg=bg, bd=border, font=FONT, fg=fg, label=label)


def kv_rows(pairs, label_width=150, gap=10):
    """label | value rows. The label column is only as wide as its longest label (width 1% and no wrapping make the
    table shrink it), then `gap` px, then the value, so the value sits next to its label. A very long label (over 26
    characters) falls back to a fixed column of label_width px that wraps."""
    pairs = [(label, html) for label, html in pairs if html not in (None, "")]
    if not pairs:
        return ""
    fit = max(len(text_of(label)) for label, _ in pairs) <= 26
    rows = []
    for label, value_html in pairs:
        if fit:
            cell = ('<td valign="top" width="1%" style="width:1%;padding:6px {g}px 6px 0;white-space:nowrap;font:600 13px/1.5 {f};'
                    'color:{m}">{l}</td>')
        else:
            cell = ('<td valign="top" width="{w}" style="width:{w}px;padding:6px {g}px 6px 0;font:600 13px/1.5 {f};'
                    'color:{m}">{l}</td>')
        rows.append(('<tr class="hv-row">' + cell + '<td valign="top" style="padding:6px 0;font:13px/1.5 {f};color:{i};'
                     'word-break:break-word">{v}</td></tr>').format(w=label_width, g=gap, f=FONT, m=MUTED, l=esc(label),
                                                                    i=INK, v=value_html))
    return '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{}</table>'.format(
        "".join(rows))


def tight_rows(pairs, label_width):
    """kv_rows for the compact technical details: a fixed label column (so the blocks line up), thin rows, 12 px text."""
    rows = "".join(
        ('<tr class="hv-row"><td valign="top" width="{w}" style="width:{w}px;padding:2px 8px 2px 0;font:600 12px/1.5 {f};'
         'color:{m}">{l}</td><td valign="top" style="padding:2px 0;font:12px/1.5 {f};color:{i};word-break:break-word">'
         '{v}</td></tr>').format(w=label_width, f=FONT, m=MUTED, l=esc(label), i=INK, v=value)
        for label, value in pairs if value not in (None, ""))
    return rows and '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{}</table>'.format(rows)


def mono(text):
    return '<span style="font-family:{};font-size:12px">{}</span>'.format(MONO, esc(text))


def link(label, url):
    url = safe_url(url)
    if not url:
        return esc(label)
    return '<a class="hv-link" href="{}" target="_blank" style="color:{};text-decoration:none;font-weight:600">{}</a>'.format(
        esc(url), "#0056D2", esc(label))


def panel(body):
    """A light, subtle background that sets one section apart from the next."""
    return ('<div class="hv-card" style="background:{};border:1px solid {};border-radius:12px;padding:14px 16px">{}</div>'
            .format(SOFT, LINE, body))


# user, 2026-12-10: the banner's cross and "Error alert" are red in the blue palette too. They are written as marks and
# filled in after blue_palette has recoloured everything else.
BANNER_REDS = (("__BANNER_CROSS__", "#DC2626"), ("__BANNER_LABEL__", "#DC2626"), ("__FAILED_HERE__", "#DC2626"))


def error_banner(ctx):
    """A red strip at the very top of the email: a cross in a red circle and "Error alert", so it reads as an error before
    anything else is read. Switched by error_banner. In the blue palette only the cross and "Error alert" stay red."""
    return ('<tr><td style="padding:0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            'bgcolor="#FEF2F2" style="background:#FEF2F2;border-bottom:1px solid #FECACA"><tr>'
            '<td class="px hv-banner" bgcolor="#FEF2F2" style="padding:11px 32px;background:#FEF2F2">'
            '<span style="display:inline-block;width:22px;height:22px;border-radius:11px;background:__BANNER_CROSS__;color:#FFFFFF;'
            'font:800 13px/22px {f};text-align:center;vertical-align:middle">&#10005;</span>'
            '<span style="display:inline-block;vertical-align:middle;margin-left:10px;font:800 13px/1.3 {f};letter-spacing:.12em;'
            'text-transform:uppercase;color:__BANNER_LABEL__">Error alert</span>'
            '<span class="hide-sm" style="display:inline-block;vertical-align:middle;margin-left:10px;font:500 13px/1.3 {f};'
            'color:#991B1B">A recipe run failed and needs attention</span>'
            '</td></tr></table></td></tr>').format(f=FONT)


RETRY_TONES = {"will": (GOOD, GOOD_SOFT, "#BBF7D0"), "failed": (BAD, BAD_SOFT, "#FECACA"),
               "no": (BAD, BAD_SOFT, "#FECACA")}


def retry_status(ctx):
    """Will this job be retried? -> (state, icon, headline, detail); state is will | failed | no.
    Shown as a small pill next to the priority (retry_pill) and in the technical details."""
    cfg, d, rep = ctx.cfg, ctx.decision, ctx.repeat
    if rep["enqueued"]:
        return ("will", "♻️", "Will be auto retried",
                "A retry was queued automatically{}.".format(" (job {})".format(rep["job_id"]) if rep["job_id"] else ""))
    if rep["attempted"]:
        return ("failed", "❌", "Auto retry failed",
                "{} It needs a person.".format(clip(plain(rep["error"]) or "The Workato API refused the repeat.", 160)))
    if ctx.is_repeated or ctx.child_job_id or (ctx.job_info and ctx.job_info["is_repeat"]):
        return ("no", "🔁", "Retry failed again",
                "This run was already a retry, so it will not be retried again. It needs a person.")
    if d["reprocessable"]:                                         # retryable, and a guard stopped the retry
        why = rep["skipped"] or "the retry was not started"
        if "_" not in why.split(" ", 1)[0]:                        # not for a setting name such as max_auto_repeats
            why = why[:1].upper() + why[1:]
        return ("no", "⛔", "Will not auto retry", why + ".")
    if d["source"] == "off":
        return ("no", "⛔", "Will not auto retry", "Auto retry is switched off (auto_reprocess = no). This needs a person.")
    if d["source"] == "none":
        return ("no", "⛔", "Will not auto retry", d["reason"] + " This needs a person.")
    reason = clip(plain(d["reason"]), 200)
    return ("no", "⛔", "Will not auto retry", "Needs a fix. {}".format(reason or "A re-run would fail the same way."))


def retry_pill(ctx, make=None):
    """The retry verdict as a small pill next to the priority: green = will be auto retried, red = will not auto retry.
    Why is in its hover text and in the technical details."""
    state, icon, head, detail = retry_status(ctx)
    fg, bg, line = RETRY_TONES[state]
    return (make or pill)("{} {}".format(icon, esc(head)), fg, bg, line, title=detail)


def hero_pills(ctx, make=None):
    """The row of pills: priority, retry verdict, kind of error, repeats, records, time. hero_layout pills puts them at the
    top of the header, error puts them further down in the "status" section, classic keeps its older set under the title.
    Returns (pills, shown): shown = the sections whose facts the classic header leaves to them."""
    sev, cfg = ctx.sev, ctx.cfg
    pill_ = make or pill
    label, icon = category_info(ctx.category, ctx.rules)
    new_layout = cfg["hero_layout"] != "classic"
    if new_layout:
        # The row at the top: priority first (soft tint, coloured dot), then the category in a neutral pill so the two
        # do not compete, then the facts below. Every pill shows here even when its section is also in the email.
        pills = [
            pill_('<span style="color:{c};font-size:14px;line-height:1">&#9679;</span>&nbsp;<b>{sevl} priority</b>'.format(
                c=sev["color"], sevl=esc(sev["label"])), sev["ink"], sev["soft"], sev["line"]),
            retry_pill(ctx, make),
            pill_("{} {}".format(icon, esc(label)), TEXT, PANEL, LINE)]
    else:
        pills = [pill_("{} {}".format(icon, esc(label)), sev["ink"], sev["soft"], sev["line"])]
    h = ctx.history
    # classic keeps the "said once" rule: a pill only when its own section is not in the email
    shown = set() if new_layout else set(ctx.sections)
    if h and "history" not in shown:
        if h["week_total"] >= 2:
            pills.append(pill_("🔁 {}× in 7 days".format(h["week_total"]), BAD, BAD_SOFT, "#FECACA"))
        elif h["same"]:
            pills.append(pill_("🔁 {} in {} days".format(ordinal(h["occurrence"]), h["days"]), WARN, WARN_SOFT, "#FDE68A"))
        else:
            pills.append(pill_("✨ First in {} days".format(h["days"]), INFO, INFO_SOFT, "#BFDBFE"))
    if ctx.rate is not None:
        if "kpis" not in shown:
            pills.append(pill_("📦 {} succeeded".format(fmt_pct(ctx.rate, ctx.failed)), GOOD, GOOD_SOFT, "#BBF7D0"))
    elif ctx.rec["count"] and "records" not in shown:
        pills.append(pill_("📦 {}".format(plural(ctx.rec["count"], "failed record")), TEXT, PANEL, LINE))
    if ctx.cross and "signals" not in shown:
        pills.append(pill_("🌐 +{} other {}".format(len(ctx.cross), "recipe" if len(ctx.cross) == 1 else "recipes"),
                          WARN, WARN_SOFT, "#FDE68A"))
    if new_layout or "signals" in shown:
        pass                                  # the new header has the retry pill next to the priority
    elif ctx.repeat["enqueued"]:
        pills.append(pill_("♻️ Retry queued", GOOD, GOOD_SOFT, "#BBF7D0"))
    elif ctx.repeat["attempted"]:
        pills.append(pill_("❌ Retry failed", BAD, BAD_SOFT, "#FECACA"))
    elif ctx.decision["reprocessable"]:
        pills.append(pill_("♻️ Reprocessable", INFO, INFO_SOFT, "#BFDBFE"))
    elif ctx.decision["source"] not in NO_DECISION:
        pills.append(pill_("✋ Needs a fix", WARN, WARN_SOFT, "#FDE68A"))
    if "details" not in shown:
        pills.append(pill_(esc(pill_when(ctx.now) if not cfg["error_time"] else cfg["error_time"]),
                          TEXT, PANEL, LINE))              # no clock emoji: the row of pills has to fit one line
    return pills, shown


MAIN_ERROR_CHARS = 400     # the error card shows this much of the message; a longer one is shown whole below the card
# Tokens in the error message that people copy or search for: Salesforce ids (15 or 18 letters and digits), error codes
# (DUPLICATE_VALUE) and Workato job ids. The error card sets them in small monospace tags.
ERROR_TOKEN_RE = re.compile(r"\b(?:(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?"
                            r"|[A-Z][A-Z]{2,}(?:_[A-Z]{2,})+|j-[A-Za-z0-9][A-Za-z0-9-]{5,})\b")


def clip_words(text, limit):
    """Cut at a word, never inside one: 'Strategy in Fintech (2 hours…', not '(2 hours maximu'."""
    text = text_of(text)
    if len(text) <= limit:
        return text
    cut = text[: max(0, limit - 1)]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:&-(") + "…"


def main_error(ctx):
    """The error the card at the top shows (hero_layout = error): the message's first line, on one line, cut at a word at
    MAIN_ERROR_CHARS. Its 'Label : value' facts go in the same card, under a thin line. Blank when there is no message."""
    return clip_words(re.sub(r"\s+", " ", text_of(ctx.details["headline"] or ctx.error_plain)).strip(), MAIN_ERROR_CHARS)


def error_message_html(text, sev):
    """The error message, escaped, with its ids and codes in small monospace tags so they stand out and copy cleanly."""
    tag = ('<span style="font-family:{m};font-size:14px;font-weight:600;background:#FFFFFF;border:1px solid {l};'
           'border-radius:4px;padding:0 5px;white-space:nowrap">{{}}</span>').format(m=MONO, l=sev["line"])
    return ERROR_TOKEN_RE.sub(lambda m: tag.format(m.group(0)), esc(text))


def records_attached(ctx):
    """user, 2026-12-15: the failed records table comes straight under the error card, with no heading and no count."""
    return bool(ctx.cfg["records_attached"] and ctx.cols and ctx.rows and "records" in ctx.sections)


def error_card(ctx, bottom=14):
    """The error, as a card that reads as an error at a glance: a tinted box with a thick bar down its left side, a small
    "!" badge and the label "Error message", the codes, the message (larger than the text around it, its ids in tags) and,
    under a thin line, the message's facts (Total Records, Records Failed, SFDC Job Id, ...)."""
    sev = ctx.sev
    error = main_error(ctx)
    codes = "".join(chip(esc(code), sev["ink"], "#FFFFFF", sev["line"]) for code, _ in ctx.codes.most_common(4))
    message = (error_message_html(error, sev) if error else
               '<span style="color:{}">No error message was passed to the error recipe.</span>'.format(MUTED))
    facts = ""
    if ctx.details["facts"]:
        rows = kv_rows([(label, mono(clip(value, 400)) if not NUMBER_RE.match(value)
                         else '<b>{}</b>'.format(esc(fmt_int(to_int(NUMBER_RE.match(value).group(1))))))
                        for label, value in ctx.details["facts"]], label_width=170)
        extra = "".join('<div style="font:13px/1.6 {};color:{};margin-top:6px">{}</div>'.format(FONT, TEXT, esc(clip(x, 500)))
                        for x in ctx.details["extra"][:6])
        facts = '<div style="margin-top:12px;padding-top:6px;border-top:1px solid {}">{}{}</div>'.format(
            sev["line"], rows, extra)
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="margin:{top}px 0 {bottom}px;border-collapse:separate"><tr>'
        '<td class="hv-err" bgcolor="{soft}" style="background:{soft};border:1px solid {line};border-left:5px solid {c};'
        'border-radius:10px;padding:16px 20px">'
        '<div style="margin:0 0 10px;line-height:1">'
        '<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:{c};color:#FFFFFF;'
        'font:800 13px/20px {f};text-align:center;vertical-align:middle">!</span>'
        '<span style="display:inline-block;vertical-align:middle;margin-left:8px;font:800 12px/1.2 {f};letter-spacing:.1em;'
        'text-transform:uppercase;color:{ink}">Error message</span></div>'
        '{codes}'
        '<div class="emsg" style="font:600 17px/1.55 {f};color:{text};word-break:break-word">{message}</div>'
        '{facts}'
        '</td></tr></table>'
    ).format(soft=sev["soft"], line=sev["line"], c=sev["color"], f=FONT, ink=sev["ink"],
             codes='<div style="margin:0 0 6px;line-height:1">{}</div>'.format(codes) if codes else "",
             text=INK, message=message, facts=facts, top=16 if TIGHT["on"] else 22, bottom=bottom)


def hero_logos(ctx, logo):
    """The Coursera logo, then the team logo after a thin divider (only when team_logo_url is set)."""
    cfg = ctx.cfg
    if not safe_url(cfg["team_logo_url"]):
        return logo
    return ('<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            '<td valign="middle">{logo}</td>'
            '<td valign="middle" style="padding:0 14px"><div style="width:1px;height:26px;background:{line};'
            'font-size:0;line-height:0">&nbsp;</div></td>'
            '<td valign="middle"><img src="{team}" alt="{alt}" height="30" '
            'style="height:30px;width:auto;display:block;border:0"></td></tr></table>').format(
        logo=logo, line=LINE, team=esc(cfg["team_logo_url"]), alt=esc(cfg["team_name"] or "Team"))


def hero_error_first(ctx, banner_row, logo, right, intro_row):
    """hero_layout = error (the default since 2.1.0): the error card comes first (error_card), then the recipe name in
    quieter grey text, then the one-line summary. The pills that used to open the email come later, in the status section
    ("At a glance")."""
    sev = ctx.sev
    below = getattr(ctx, "recipe_below", False)       # recipe_line = after_records: render_new puts it under the table
    hero_recipe = "" if below else recipe_line(ctx)
    attach = records_attached(ctx) and not hero_recipe        # nothing between the card and the table: no gap below the card
    if attach and not ctx.cfg["show_intro"] and not ctx.mail_msg:
        intro_row = ""                                        # the thin line under the header has nothing to separate
    return (
        '<tr><td bgcolor="{c}" style="height:6px;line-height:6px;font-size:0;background:{c}">&nbsp;</td></tr>'
        '{banner}'
        '<tr><td class="px" style="padding:{pt}px 32px {pb}px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        '<td align="left" valign="middle">{logos}</td>'
        '<td align="right" valign="middle" style="line-height:1">{right}</td>'
        '</tr></table>'
        '{glance}'
        '{card}'
        '{recipe}'
        '</td></tr>'
        '{intro_row}'
    ).format(c=sev["color"], banner=banner_row, logos=hero_logos(ctx, logo), right=right, card=error_card(
        ctx, 0 if attach else (8 if TIGHT["on"] else 14)),
             glance=glance_row(ctx) if glance_in_hero(ctx) else "",
             recipe=hero_recipe, intro_row=intro_row, pt=20 if TIGHT["on"] else 24,
             pb=0 if attach else (4 if TIGHT["on"] else 8))


def recipe_in_details(ctx):
    """recipe_line = details (the default since 2026-12-15): the recipe name is the last row of the technical details, as the
    subject already has it. Only when that section is in the email; otherwise the name stays where it was."""
    return ctx.cfg["recipe_line"].lower() == "details" and "details" in ctx.sections


def recipe_line(ctx):
    """'Recipe: <name>' in grey and the one-line summary under it (when it does not just repeat the error). The name is left
    out when it is in the technical details (recipe_in_details), the summary when summary_line is off."""
    summary = plain(ctx.story["headline"])
    repeats = not summary or summary.rstrip("…").strip().lower() in ctx.error_plain.lower()
    show_summary = ctx.cfg["summary_line"] and not repeats
    name = "" if recipe_in_details(ctx) else '<div style="font:14px/1.5 {f};color:{m};word-break:break-word">Recipe: {r}</div>'.format(
        f=FONT, m=MUTED, r=esc(ctx.recipe_name))
    summary_div = '<div style="font:15px/1.55 {};color:{};margin:{}px 0 0">{}</div>'.format(
        FONT, TEXT, 10 if name else 0, rich(ctx.story["headline"])) if show_summary else ""
    return name + summary_div


GLANCE_GAP = 4             # px between two glance pills
GLANCE_KEEP = 3            # priority, retry, kind of error: never dropped to make the row fit


def glance_pill(html, fg, bg, border=None, title=""):
    """A glance pill: the hero pill, smaller (11 px, lighter weight, tighter padding), for the one-line row above the error."""
    one, two = hex6(bg), hex6(fg)
    tone = " hvp-{}-{}".format(one, two) if one and two else ""
    return ('<span class="hv-pill{tone}"{title} style="display:inline-block;padding:3px 8px;border-radius:999px;'
            'background:{bg};color:{fg};border:1px solid {bd};font:500 11px/1.4 {font};white-space:nowrap">'
            '{html}</span>').format(tone=tone, title=' title="{}"'.format(esc(title)) if title else "", bg=bg, fg=fg,
                                    bd=border or bg, font=FONT, html=html.replace("<b>", "").replace("</b>", ""))


def pill_width(span):
    """About how wide a glance pill draws, in px: 6 px a character at 11 px, 14 px an emoji, plus padding and border."""
    text = htmllib.unescape(re.sub(r"<[^>]+>", "", span))
    wide = sum(1 for ch in text if ord(ch) > 0x2000)
    return int(round((len(text) - wide) * 6.1 + wide * 14 + 18))


def glance_row(ctx):
    """user, 2026-12-14: the 'At a glance' pills, small, on ONE line above the error card. One table row, one pill a cell,
    no wrapping; pills that would not fit the card's width give way from the end (the time first, it is also in the
    technical details), never the first three. A phone may still wrap them (.gpill)."""
    pills, _ = hero_pills(ctx, glance_pill)
    room = card_width(ctx) - 64
    while len(pills) > GLANCE_KEEP and sum(pill_width(p) + GLANCE_GAP for p in pills) > room:
        pills.pop()
    cells = "".join('<td class="gpill" valign="middle" style="padding:0 {}px 0 0;white-space:nowrap">{}</td>'.format(
        GLANCE_GAP, p) for p in pills)
    return ('<div class="glance" style="margin:14px 0 0"><table role="presentation" cellpadding="0" cellspacing="0" '
            'border="0"><tr>{}</tr></table></div>').format(cells)


def glance_in_hero(ctx):
    """glance = top with the error-first header: the pills are drawn inside the header, between the logo and the card."""
    return (ctx.cfg["glance"] == "top" and ctx.cfg["hero_layout"] == "error" and "hero" in ctx.sections
            and "status" in ctx.sections)


def sec_status(ctx):
    """hero_layout = error: the pills that used to open the email (priority, retry, kind of error, repeats, records,
    time), after the error and the failed records. The other layouts have them in the header, so this is empty there."""
    if ctx.cfg["hero_layout"] != "error" or glance_in_hero(ctx):
        return ""
    if ctx.cfg["glance"] == "top":                  # no header: the small row, before the error box, with no heading
        return section(glance_row(ctx), top=0, bottom=14)
    pills, _ = hero_pills(ctx)
    return section(heading(ctx, "status") + '<div style="line-height:1">{}</div>'.format("".join(pills)), top=0, bottom=18)


def sec_hero(ctx):
    sev, env, cfg = ctx.sev, ctx.env, ctx.cfg
    banner_row = error_banner(ctx) if cfg["error_banner"] else ""
    label, icon = category_info(ctx.category, ctx.rules)
    if cfg["logo_url"] and safe_url(cfg["logo_url"]):
        logo = '<img src="{}" alt="Coursera" height="30" style="height:30px;width:auto;display:block;border:0">'.format(
            esc(cfg["logo_url"]))
    else:
        logo = '<span style="font:800 22px/1 {};color:{};letter-spacing:-.02em">coursera</span>'.format(
            FONT, cfg["brand_color"])
    right = ""
    if env["label"]:
        right += pill(esc(env["label"].upper()), env["chip_text"], env["chip"])
    # the error reference (#signature) is not in the header: it is in the footer and in the technical details
    pills, shown = hero_pills(ctx)
    headline = plain(ctx.story["headline"])
    repeats_error = "error" in shown and headline.rstrip("…").strip().lower() in ctx.error_plain.lower()
    headline_div = "" if (repeats_error or not cfg["summary_line"]) else (        # a one-line error is already in the error box right below
        '<div style="font:500 15px/1.55 {};color:{};margin:0 0 16px">{}</div>'.format(FONT, TEXT, rich(ctx.story["headline"])))
    lede = sanitize_html(ctx.mail_msg) if ctx.mail_msg else (
        "We caught an error in the <b>{}</b> recipe. Here's what happened, why it most likely happened "
        "and what to do next.".format(esc(ctx.recipe_name)))
    # The email opens on the error, not on a greeting: the intro (greeting + "we caught an error in…") is off unless
    # show_intro is on, and a message the caller passed in mail_msg still shows, as one plain line.
    if cfg["show_intro"]:
        intro = '<b style="color:{}">{}</b><br>{}'.format(INK, esc(cfg["greeting"]), lede)
    elif ctx.mail_msg:
        intro = sanitize_html(ctx.mail_msg)
    else:
        intro = ""
    intro_row = ('<tr><td class="px" style="padding:10px 32px {pb}px"><div style="border-top:1px solid {l};padding-top:{pt}px;'
                 'font:15px/1.65 {f};color:{t}">{i}</div></td></tr>').format(
        pb=24 if intro else 4, pt=18 if intro else 0, l=LINE, f=FONT, t=TEXT, i=intro)
    if cfg["hero_layout"] == "error":
        return hero_error_first(ctx, banner_row, logo, right, intro_row)
    if cfg["hero_layout"] != "classic":
        # Coursera logo, then the team logo after a thin divider (only when team_logo_url is set).
        logos = logo
        if safe_url(cfg["team_logo_url"]):
            logos = ('<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
                     '<td valign="middle">{logo}</td>'
                     '<td valign="middle" style="padding:0 14px"><div style="width:1px;height:26px;background:{line};'
                     'font-size:0;line-height:0">&nbsp;</div></td>'
                     '<td valign="middle"><img src="{team}" alt="{alt}" height="30" '
                     'style="height:30px;width:auto;display:block;border:0"></td></tr></table>').format(
                logo=logo, line=LINE, team=esc(cfg["team_logo_url"]), alt=esc(cfg["team_name"] or "Team"))
        return (
            '<tr><td bgcolor="{c}" style="height:6px;line-height:6px;font-size:0;background:{c}">&nbsp;</td></tr>'
            '{banner}'
            '<tr><td class="px" style="padding:24px 32px 4px">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            '<td align="left" valign="middle">{logos}</td>'
            '<td align="right" valign="middle" style="line-height:1">{right}</td>'
            '</tr></table>'
            '<div style="line-height:1;margin:18px 0 10px">{pills}</div>'
            '<div class="h1" style="font:800 21px/1.3 {f};color:{ink};margin:0 0 8px;word-break:break-word">{recipe}</div>'
            '{headline_div}'
            '</td></tr>'
            '{intro_row}'
        ).format(c=sev["color"], banner=banner_row, logos=logos, right=right, pills="".join(pills), f=FONT, ink=INK,
                 recipe=esc(ctx.recipe_name), headline_div=headline_div, intro_row=intro_row)
    return (
        '<tr><td bgcolor="{c}" style="height:6px;line-height:6px;font-size:0;background:{c}">&nbsp;</td></tr>'
        '{banner}'
        '<tr><td class="px" style="padding:24px 32px 4px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        '<td align="left" valign="middle">{logo}</td><td align="right" valign="middle" style="line-height:1">{right}</td>'
        '</tr></table>'
        '<div style="margin:22px 0 8px;font:800 12px/1.4 {f};letter-spacing:.11em;text-transform:uppercase;color:{c}">'
        '{emoji}&nbsp; {sevl} priority · Recipe error alert</div>'
        '<div class="h1" style="font:800 21px/1.3 {f};color:{ink};margin:0 0 8px;word-break:break-word">{recipe}</div>'
        '{headline_div}'
        '<div style="line-height:1">{pills}</div>'
        '</td></tr>'
        '{intro_row}'
    ).format(c=sev["color"], banner=banner_row, logo=logo, right=right, f=FONT, emoji=sev["emoji"], sevl=esc(sev["label"]),
             ink=INK, recipe=esc(ctx.recipe_name), text=TEXT, headline_div=headline_div,
             pills="".join(pills), intro_row=intro_row)


def sec_kpis(ctx):
    """Up to four thin tiles: a small label, then the value and its note on one line. They are background facts, so they
    take little room (about 50 px high)."""
    tiles = ctx.tiles
    if not tiles:
        return ""
    width = 100 // max(len(tiles), 2 if len(tiles) == 2 else 3)        # one tile does not stretch across the whole email
    cells = []
    for tile in tiles:
        cells.append(
            '<td class="stack" width="{w}%" valign="top" style="padding:0 4px 6px">'
            '<div class="hv-card" style="background:{soft};border:1px solid {line};border-radius:10px;padding:7px 12px 8px">'
            '<div style="font:700 10px/1.3 {f};letter-spacing:.07em;text-transform:uppercase;color:{m}">{label}</div>'
            '<div style="margin-top:1px"><span style="font:800 18px/1.3 {f};color:{color};white-space:nowrap">{value}</span>'
            '<span style="font:11px/1.4 {f};color:{m};margin-left:8px">{sub}</span></div>'
            '</div></td>'.format(w=width, soft=SOFT, line=LINE, f=FONT, m=MUTED, label=esc(tile["label"]),
                                 color=tile.get("color") or INK, value=esc(tile["value"]), sub=esc(tile.get("sub", ""))))
    if len(tiles) == 1:                                                   # an empty cell takes the rest of the row
        cells.append('<td class="stack" style="padding:0;font-size:0;line-height:0">&nbsp;</td>')
    return section('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{}</tr>'
                   '</table>'.format("".join(cells)), top=0, bottom=18)


def sec_flow(ctx):
    if not (ctx.source_label or ctx.target_label):
        return ""
    sev, failing = ctx.sev, failing_node(ctx)
    step = ctx.recipe_info["step"] if ctx.recipe_info and ctx.recipe_info.get("step") else None
    action = " › ".join(x for x in (app_label(ctx.errored_app, ctx.extra.get("app_names")) if ctx.errored_app else "",
                                    ctx.errored_action) if x)
    middle_sub = action or (step["title"] if step else "") or clip(ctx.recipe_name, 48)

    small = ctx.cfg["flow_size"] == "small"         # user, 2026-12-14: lower boxes; flow_size = large is the old size

    def node(role, title, sub, name):
        failed = failing == name
        bg, border = (sev["soft"], sev["color"]) if failed else (SOFT, LINE)
        if small:
            badge = ('<div style="margin-top:2px;font:800 10px/1.3 {};color:{};letter-spacing:.04em">&#10005;&#xFE0E; FAILED HERE</div>'
                     .format(FONT, "__FAILED_HERE__") if failed else "")
            return ('<td class="flowcell hv-cell" width="30%" valign="middle" bgcolor="{bg}" style="background:{bg};'
                    'border:{bw}px solid {bd};border-radius:10px;padding:5px 8px;text-align:center">'
                    '<div style="font:700 9px/1.3 {f};letter-spacing:.1em;text-transform:uppercase;color:{m}">{role}</div>'
                    '<div style="font:700 13px/1.3 {f};color:{ink};margin-top:1px;word-break:break-word">{title}</div>'
                    '{sub}{badge}</td>'
                    ).format(bg=bg, bw=2 if failed else 1, bd=border, f=FONT, m=MUTED, role=role, ink=INK,
                             title=esc(title or "—"), badge=badge,
                             sub='<div style="font:11px/1.3 {};color:{};word-break:break-word">{}</div>'.format(
                                 FONT, MUTED, esc(sub)) if sub else "")
        badge = ('<div style="margin-top:6px;font:800 11px/1.3 {};color:{};letter-spacing:.04em">&#10005;&#xFE0E; FAILED HERE</div>'
                 .format(FONT, "__FAILED_HERE__") if failed else "")
        return ('<td class="flowcell hv-cell" width="30%" valign="middle" bgcolor="{bg}" style="background:{bg};'
                'border:{bw}px solid {bd};border-radius:12px;padding:12px 10px;text-align:center">'
                '<div style="font:700 10px/1.3 {f};letter-spacing:.1em;text-transform:uppercase;color:{m}">{role}</div>'
                '<div style="font:700 14px/1.35 {f};color:{ink};margin-top:4px;word-break:break-word">{title}</div>'
                '<div style="font:12px/1.4 {f};color:{m};margin-top:2px;word-break:break-word">{sub}</div>{badge}</td>'
                ).format(bg=bg, bw=2 if failed else 1, bd=border, f=FONT, m=MUTED, role=role, ink=INK,
                         title=esc(title or "—"), sub=esc(sub), badge=badge)

    def arrow(into):
        color = sev["color"] if failing == into else FAINT
        return ('<td width="5%" align="center" valign="middle" style="font:700 18px/1 {};color:{}">&#8594;</td>'
                .format(FONT, color))
    middle_title = "Step " + ctx.step if ctx.step else "Recipe"
    body = heading(ctx, "flow") + (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        'style="border-collapse:separate"><tr>{}{}{}{}{}</tr></table>').format(
        node("Source", ctx.source_label, ctx.source_obj, "source"), arrow("workato"),
        node("Workato", middle_title, middle_sub, "workato"), arrow("target"),
        node("Target", ctx.target_label, ctx.target_obj, "target"))
    return section(body)


def sec_story(ctx):
    story, cfg = ctx.story, ctx.cfg
    titles = ctx.extra.get("titles") or {}

    def card(key, text):
        return ('<td class="stack" width="50%" valign="top" style="padding:0 6px 10px">'
                '<div class="hv-lift" style="background:#FFFFFF;border:1px solid {line};border-top:3px solid {accent};'
                'border-radius:12px;padding:14px 16px">'
                '<div style="font:800 13px/1.4 {f};color:{ink};margin:0 0 6px">{title}</div>'
                '<div style="font:14px/1.6 {f};color:{text}">{body}</div></div></td>').format(
            line=LINE, accent=cfg["brand_color"] if key == "functional" else INK, f=FONT, ink=INK,
            title=esc(titles.get(key, TITLES[key])), text=TEXT, body=rich(text))

    cards = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
             'style="border-collapse:separate"><tr>{}{}</tr></table>').format(
        card("functional", story["functional"]), card("technical", story["technical"]))
    causes = "".join('<tr><td valign="top" width="18" style="padding:3px 0;color:{};font:700 14px/1.5 {}">•</td>'
                     '<td style="padding:3px 0;font:14px/1.55 {};color:{}">{}</td></tr>'.format(
                         ctx.sev["color"], FONT, FONT, TEXT, rich(c)) for c in story["causes"])
    steps = "".join(
        '<tr><td valign="top" width="30" style="padding:4px 0"><span style="display:inline-block;width:20px;height:20px;'
        'border-radius:10px;background:{b};color:#FFFFFF;font:800 11px/20px {f};text-align:center">{n}</span></td>'
        '<td style="padding:4px 0;font:14px/1.55 {f};color:{t}">{s}</td></tr>'.format(
            b=cfg["brand_color"], f=FONT, n=i + 1, t=TEXT, s=rich(s)) for i, s in enumerate(story["steps"]))

    def block(key, rows):
        if not rows:
            return ""
        return ('<td class="stack" width="50%" valign="top" style="padding:4px 6px 0">'
                '<div style="font:800 13px/1.4 {};color:{};margin:0 0 6px">{}</div>'
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{}</table></td>'
                ).format(FONT, INK, esc(titles.get(key, TITLES[key])), rows)
    lists = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
             'style="margin-top:6px"><tr>{}{}</tr></table>').format(block("causes", "" if "story.causes" in ctx.hide_subs else causes),
        block("steps", "" if "story.steps" in ctx.hide_subs else steps))
    if story["source"] == "ai":
        note = "✨ AI-assisted analysis{} · check it before acting".format(
            " · confidence: " + story["confidence"] if story["confidence"] else "")
    else:
        note = "📘 From the playbook for “{}”{}".format(category_info(ctx.category, ctx.rules)[0],
                                                          " · AI analysis unavailable" if ctx.ai_error else "")
    runbook = safe_url((ctx.extra.get("runbooks") or {}).get(ctx.category)) or safe_url(cfg["runbook_url"])
    right = esc(note) + ((" · " + link("Runbook", runbook)) if runbook else "")
    return section(heading(ctx, "story", right) + cards + lists)


def sec_signals(ctx):
    if not ctx.signals:
        return ""
    tones = {"bad": BAD, "warn": WARN, "good": GOOD, "info": INFO}
    rows = "".join(
        '<tr class="hv-row"><td valign="top" width="30" style="padding:9px 0 9px 14px;font:16px/1.4 {f};border-left:3px solid {c}">{i}</td>'
        '<td valign="top" style="padding:9px 14px 9px 8px;font:14px/1.55 {f};color:{t}">{h}</td></tr>'
        '<tr><td colspan="2" style="height:6px;line-height:6px;font-size:0">&nbsp;</td></tr>'.format(
            f=FONT, c=tones.get(s["tone"], INFO), i=s["icon"], t=TEXT, h=s["html"]) for s in ctx.signals)
    return section(heading(ctx, "signals") + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                   'border="0" bgcolor="{s}" style="background:{s};border-radius:12px">'
                   '<tr><td colspan="2" style="height:8px;line-height:8px;font-size:0">&nbsp;</td></tr>{r}</table>'
                   .format(s=SOFT, r=rows))


def sec_error(ctx):
    sev, cfg = ctx.sev, ctx.cfg
    details = ctx.details
    if cfg["hero_layout"] == "error" and "hero" in ctx.sections:
        return error_details_box(ctx)
    codes = "".join(chip(esc(code), sev["ink"], "#FFFFFF", sev["line"]) for code, _ in ctx.codes.most_common(4))
    if not ctx.error_plain:
        body = '<div style="font:14px/1.6 {};color:{}">No error message was passed to the error recipe.</div>'.format(
            FONT, MUTED)
    elif details["facts"]:
        facts = kv_rows([(label, mono(clip(value, 400)) if not NUMBER_RE.match(value)
                          else '<b>{}</b>'.format(esc(fmt_int(to_int(NUMBER_RE.match(value).group(1))))))
                         for label, value in details["facts"]], label_width=170)
        extra = "".join('<div style="font:13px/1.6 {};color:{};margin-top:6px">{}</div>'.format(FONT, TEXT, esc(clip(x, 500)))
                        for x in details["extra"][:6])
        body = ('<div style="font:600 15px/1.55 {f};color:{ink};margin:0 0 10px">{h}</div>{facts}{extra}').format(
            f=FONT, ink=INK, h=esc(clip(details["headline"], 600)), facts=facts, extra=extra)
    else:
        raw = ctx.error_raw
        truncated = len(raw) > cfg["max_error_chars"]
        shown = sanitize_html(raw[: cfg["max_error_chars"]]) if "<" in raw else esc(raw[: cfg["max_error_chars"]])
        body = ('<div style="font:13px/1.6 {m};color:{ink};white-space:pre-wrap;word-break:break-word">{s}</div>{t}').format(
            m=MONO, ink=INK, s=shown, t='<div style="font:12px {};color:{};margin-top:8px">… truncated, full text in the job.</div>'
            .format(FONT, MUTED) if truncated else "")
    box = ('<div class="hv-err" style="background:{soft};border:1px solid {line};'
           'border-radius:10px;padding:16px 18px">{codes}{body}</div>').format(
        soft=sev["soft"], line=sev["line"], c=sev["color"],
        codes='<div style="margin:0 0 6px;line-height:1">{}</div>'.format(codes) if codes else "", body=body)
    return section(heading(ctx, "error") + box)


def error_details_box(ctx):
    """Under an error-first header the error card already shows the message and its facts, so this box is only for a
    message the card had to cut (or one with more lines than its first): it is shown here whole, in a quiet grey box."""
    sev, cfg, details = ctx.sev, ctx.cfg, ctx.details
    if not ctx.error_plain or details["facts"]:
        return ""
    else:
        if re.sub(r"\s+", " ", ctx.error_plain).strip() == main_error(ctx):
            return ""
        raw = ctx.error_raw
        truncated = len(raw) > cfg["max_error_chars"]
        shown = sanitize_html(raw[: cfg["max_error_chars"]]) if "<" in raw else esc(raw[: cfg["max_error_chars"]])
        body = ('<div style="font:13px/1.6 {m};color:{ink};white-space:pre-wrap;word-break:break-word">{s}</div>{t}').format(
            m=MONO, ink=INK, s=shown, t='<div style="font:12px {};color:{};margin-top:8px">… truncated, full text in the job.</div>'
            .format(FONT, MUTED) if truncated else "")
        key = "error_full"
    box = ('<div class="hv-card" style="background:{soft};border:1px solid {line};border-radius:10px;padding:14px 18px">'
           '{body}</div>').format(soft=SOFT, line=LINE, body=body)
    return section(heading(ctx, key) + box)


def cell_html(cell, col_index, ctx, is_id, is_err, dup_values):
    value = cell["value"]
    if is_err:
        match = re.match(r"^\s*([A-Z][A-Z_]{3,})\s*:\s*(.*)$", value, re.S)
        if match:
            content = chip(esc(match.group(1)), ctx.sev["ink"], ctx.sev["soft"], ctx.sev["line"]) + "<br>" + esc(match.group(2))
        else:
            content = esc(value)
    elif is_id:
        content = '<span style="font-family:{};font-size:12px;word-break:break-all">{}</span>'.format(MONO, esc(value))
    else:
        content = esc(value)
    url = safe_url(cell["url"])
    if url:
        content = '<a href="{}" target="_blank" style="color:#0056D2;text-decoration:none">{}</a>'.format(esc(url), content)
    if dup_values and value.strip() in dup_values:
        content += (' <span style="display:inline-block;padding:0 6px;border-radius:999px;background:{};color:{};'
                    'font:700 10px/1.7 {}">×{}</span>').format(WARN_SOFT, WARN, FONT, dup_values[value.strip()])
    style = ""
    if cell["bold"] and cell["bold"].lower() not in ("no", "n", "false", "0"):
        style += "font-weight:700;"
    color = css_color(cell["color"])
    if color:
        style += "color:{};".format(color)
    return content, style


def sec_records(ctx, max_rows):
    if not ctx.cols or not ctx.rows:
        return ""
    rec, sev = ctx.rec, ctx.sev
    shown = ctx.rows[:max_rows]
    count = rec["count"]
    right = pill("{} of {}".format(len(shown), fmt_int(count)) if len(shown) < count else plural(count, "record"),
                 sev["ink"], sev["soft"], sev["line"])
    codes = "".join(chip("{} ×{}".format(esc(code), n), sev["ink"], "#FFFFFF", sev["line"])
                    for code, n in rec["codes"].most_common(6))
    def room(c):
        """The least a column may shrink to: an id keeps room for its start, the error text for a few words."""
        if c["i"] == rec["err_col"]:
            return 220
        return 150 if c["i"] in rec["id_cols"] else 90
    head = "".join('<th class="rc" align="left" {w}style="min-width:{m}px;padding:10px 12px;background:{p};font:700 12px/1.4 {f};'
                   'color:{i};border-bottom:1px solid {l};text-align:left">{n}</th>'.format(
                       w='width="{}%" '.format(c["width"]) if c["width"] else "", m=room(c), p=PANEL, f=FONT, i=INK, l=LINE,
                       n=esc(c["name"])) for c in ctx.cols)
    body = []
    for index, row in enumerate(shown):
        bg = "#FFFFFF" if index % 2 == 0 else "#FAFBFD"
        cells = []
        for c in ctx.cols:
            i = c["i"]
            content, extra_style = cell_html(row[i], i, ctx, i in rec["id_cols"], i == rec["err_col"],
                                             rec["duplicates"].get(i))
            cells.append('<td class="rc" valign="top" style="padding:10px 12px;font:13px/1.5 {f};color:{t};border-bottom:1px solid '
                         '#EEF2F6;word-break:break-word;{x}">{c}</td>'.format(f=FONT, t=TEXT, x=extra_style, c=content))
        body.append('<tr class="hv-trow" bgcolor="{}" style="background:{}">{}</tr>'.format(bg, bg, "".join(cells)))
    table = ('<div style="overflow-x:auto;-webkit-overflow-scrolling:touch">'
             '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
             'style="border-collapse:separate;border:1px solid {};border-radius:10px;overflow:hidden">'
             '<tr>{}</tr>{}</table></div>').format(LINE, head, "".join(body))
    more = ""
    if len(shown) < count:
        more = '<div style="font:12px/1.5 {};color:{};margin-top:8px">Showing the first {} of {} records{}.</div>'.format(
            FONT, MUTED, len(shown), fmt_int(count), ": the full list is in the error file" if ctx.error_file_url else "")
    attached = records_attached(ctx)
    return section(("" if attached else heading(ctx, "records", right)) +
                   ('<div style="margin:0 0 8px;line-height:1">{}</div>'.format(codes) if codes and not attached else "")
                   + table + more,
                   top=8 if attached else 6)


STATUS_COLORS = {"notified": (INFO, INFO_SOFT), "reprocessed": (GOOD, GOOD_SOFT),
                 "failed again": (BAD, BAD_SOFT), "created": (MUTED, PANEL)}


def bar_chart(ctx):
    chart = ctx.history["chart"]
    peak = max((s + o) for _, s, o, _ in chart) or 1
    height = 48
    width = "{:.2f}".format(100.0 / len(chart))
    cells = []
    for day, same, other, today in chart:
        hs = max(4, int(round(height * same / float(peak)))) if same else 0
        ho = max(4, int(round(height * other / float(peak)))) if other else 0
        if hs + ho > height:
            ho = max(0, height - hs)
        parts = []
        blank = height - hs - ho - (0 if (same or other) else 2)
        if blank > 0:
            parts.append('<tr><td height="{0}" style="height:{0}px;line-height:{0}px;font-size:0">&nbsp;</td></tr>'.format(blank))
        if hs:
            color = ctx.sev["ink"] if today else ctx.sev["color"]
            parts.append('<tr><td height="{0}" bgcolor="{1}" style="height:{0}px;line-height:{0}px;font-size:0;'
                         'background:{1};border-radius:3px 3px 0 0">&nbsp;</td></tr>'.format(hs, color))
        if ho:
            parts.append('<tr><td height="{0}" bgcolor="#CBD5E1" style="height:{0}px;line-height:{0}px;font-size:0;'
                         'background:#CBD5E1">&nbsp;</td></tr>'.format(ho))
        if not same and not other:
            parts.append('<tr><td height="2" bgcolor="{0}" style="height:2px;line-height:2px;font-size:0;background:{0}">'
                         '&nbsp;</td></tr>'.format(LINE))
        cells.append('<td class="hv-bar" width="{w}%" valign="bottom" title="{t}" style="padding:0 1px">'
                     '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{p}</table></td>'
                     .format(w=width, t=esc("{}: {} same, {} other".format(short_day(day), same, other)), p="".join(parts)))
    axis = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            '<td style="font:11px/1.6 {f};color:{m};padding-top:4px">{a}</td>'
            '<td align="center" style="font:11px/1.6 {f};color:{m};padding-top:4px">{b}</td>'
            '<td align="right" style="font:11px/1.6 {f};color:{m};padding-top:4px">Today</td></tr></table>').format(
        f=FONT, m=MUTED, a=short_day(chart[0][0]), b=short_day(chart[len(chart) // 2][0]))
    legend = ('<div style="font:11px/1.6 {f};color:{m};margin-top:4px">'
              '<span style="display:inline-block;width:9px;height:9px;background:{c};border-radius:2px"></span> same kind of error'
              '&nbsp;&nbsp;<span style="display:inline-block;width:9px;height:9px;background:#CBD5E1;border-radius:2px"></span>'
              ' other errors in this recipe</div>').format(f=FONT, m=MUTED, c=ctx.sev["color"])
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            'style="border-bottom:1px solid {}"><tr>{}</tr></table>'.format(LINE, "".join(cells)) + axis + legend)


def sec_history(ctx):
    h = ctx.history
    if not h:
        return ""
    label, _ = category_info(ctx.category, ctx.rules)
    trend = {"new": ("✨ New", INFO, INFO_SOFT), "rising": ("📈 Rising", BAD, BAD_SOFT),
             "easing": ("📉 Easing", GOOD, GOOD_SOFT), "steady": ("➖ Steady", MUTED, PANEL),
             "returning": ("↩️ Returning", WARN, WARN_SOFT)}[h["trend"]]
    title_right = pill(esc(trend[0]), trend[1], trend[2], LINE) + '<span style="font:12px {};color:{}">last {} days</span>'.format(
        FONT, MUTED, h["days"])
    if not h["total"]:
        summary = "No earlier failures logged for this recipe in the last {} days. This is the first one.".format(h["days"])
    else:
        summary = ("This recipe failed <b>{}</b> in the last {} days, and <b>{}</b> {} the same kind of error "
                   "(<i>{}</i>).".format(plural(h["total"], "time"), h["days"], fmt_int(h["same"]),
                                         "was" if h["same"] == 1 else "were", esc(label.lower())))
        if h["same"] and ctx.cfg["history_facts"]:
            summary += " First seen {}, last seen {}.".format(rel_day(h["first_seen"], ctx.today),
                                                              rel_day(h["last_seen"], ctx.today))
            summary += " <b>{}×</b> in the last 7 days counting this one.".format(h["week_total"])
            if h["exact"]:
                summary += " {} had exactly the same message.".format(plural(h["exact"], "occurrence"))
            if h["reprocessed"]:
                summary += " {} fixed by reprocessing.".format(plural(h["reprocessed"], "was", "were"))
            if h["failed_again"]:
                summary += " Reprocessing didn't help {}.".format(plural(h["failed_again"], "time"))
    recent = ""
    if h["recent"]:
        rows = []
        for row in h["recent"]:
            when = row["ts"].strftime("%d %b · ") + clock(row["ts"]) if row["ts"] else short_day(row["date"])
            fg, bg = STATUS_COLORS.get(row["status"].lower(), (MUTED, PANEL))
            status = pill(esc(row["status"] or "—"), fg, bg, LINE) if row["status"] else ""
            message = plain(row["message"]) or "(no message)"
            if ctx.cfg["mask_history_pii"]:
                message = mask_emails(message)
            job = (" " + link("job ↗", row["job_url"])) if row["job_url"] else ""
            rows.append('<tr class="hv-trow"><td valign="top" style="padding:8px 10px 8px 0;font:12px/1.5 {mo};color:{m};white-space:nowrap;'
                        'border-bottom:1px solid {l}">{w}</td><td valign="top" class="hide-sm" style="padding:6px 10px 2px 0;'
                        'border-bottom:1px solid {l};white-space:nowrap">{s}</td><td valign="top" style="padding:8px 0;'
                        'font:13px/1.5 {f};color:{t};border-bottom:1px solid {l};word-break:break-word">{msg}{j}</td></tr>'.format(
                            mo=MONO, m=MUTED, l=LINE, w=esc(when), s=status, f=FONT, t=TEXT, msg=esc(clip(message, 150)), j=job))
        recent = ('<div style="font:800 13px/1.4 {};color:{};margin:18px 0 4px">Recent similar failures</div>'
                  '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{}</table>').format(
            FONT, INK, "".join(rows))
    top = ""
    if h["top"] and h["total"]:
        peak = h["top"][0][1]
        rows = []
        for key, n in h["top"]:
            name, icon = category_info(key, ctx.rules)
            pct = max(4, int(round(100.0 * n / peak)))
            color = ctx.sev["color"] if key in ctx.match_categories else "#CBD5E1"
            rest = '<td width="{0}%" style="font-size:0;line-height:8px">&nbsp;</td>'.format(100 - pct) if pct < 100 else ""
            rows.append('<tr class="hv-row"><td width="42%" style="padding:4px 8px 4px 0;font:13px/1.4 {f};color:{t}">{i} {n}</td>'
                        '<td style="padding:4px 8px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                        'border="0"><tr><td width="{p}%" height="8" bgcolor="{c}" style="height:8px;font-size:0;line-height:8px;'
                        'background:{c};border-radius:4px">&nbsp;</td>{r}</tr></table></td>'
                        '<td width="40" align="right" style="padding:4px 0;font:700 13px/1.4 {f};color:{ink}">{k}</td></tr>'.format(
                            f=FONT, t=TEXT, i=icon, n=esc(name), p=pct, c=color, r=rest, ink=INK, k=fmt_int(n)))
        top = ('<div style="font:800 13px/1.4 {};color:{};margin:18px 0 4px">Most common errors in this recipe</div>'
               '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{}</table>').format(
            FONT, INK, "".join(rows))
    body = heading(ctx, "history", title_right) + panel(
        '<div style="font:14px/1.6 {};color:{};margin:0 0 12px">{}</div>'.format(FONT, TEXT, summary)
        + ("" if "history.chart" in ctx.hide_subs else bar_chart(ctx))
        + ("" if "history.recent" in ctx.hide_subs else recent)
        + ("" if "history.common" in ctx.hide_subs else top))
    return section(body)


def sec_job(ctx):
    job, recipe, jobs = ctx.job_info, ctx.recipe_info, ctx.jobs_info
    if not (job or recipe or (jobs and jobs["jobs"])):
        return ""
    left, right = [], []
    if job:
        status = job["status"] or "unknown"
        note = ("the error handler caught the error, so Workato counts it a success"
                if status in ("succeeded", "success", "completed") else "when this alert was built")
        left.append(("Status now", "{} <span style='color:{}'>({})</span>".format(esc(status), MUTED, note)))
        if job["started_at"]:
            left.append(("Started", esc(short_when(job["started_at"]))))
        if job["duration"] is not None:
            left.append(("Ran for", esc(duration(job["duration"])) + (" before failing" if job["error_at"] else "")))
        left.append(("Steps run", fmt_int(job["lines"])))
        if job["failed_line"]:
            fl = job["failed_line"]
            left.append(("Failed at", esc("Line {} · {} › {}".format(fl["number"], app_label(fl["adapter"]), fl["action"]))))
        if job["error_type"]:
            left.append(("Error type", esc(job["error_type"])))
        if job["retry_count"] is not None:
            left.append(("Retries", fmt_int(job["retry_count"])))
        if job["slowest"]:
            s = job["slowest"]
            left.append(("Slowest step", esc("Line {} · {} › {} · {}".format(s["number"], app_label(s["adapter"]),
                                                                            s["action"], duration(s["seconds"])))))
    if recipe:
        running = recipe["running"]
        state = ("<span style='color:{}'>● Running</span>".format(GOOD) if running is True else
                 "<span style='color:{}'>■ Stopped</span>".format(BAD) if running is False else "—")
        right.append(("State", state))
        if recipe["version"] or recipe["updated_at"]:
            right.append(("Version", esc(" · ".join(x for x in (
                "v{}".format(recipe["version"]) if recipe["version"] else "",
                "changed " + rel_age(recipe["updated_at"], ctx.now) if recipe["updated_at"] else "") if x))))
        if recipe["editor"]:
            right.append(("Changed by", esc(recipe["editor"])))
        ok, bad = recipe["succeeded"], recipe["failed"]
        if ok is not None and bad is not None and ok + bad:
            right.append(("Lifetime", "{} success <span style='color:{}'>({} ✓ · {} ✗ · Workato's count)</span>".format(
                esc(fmt_pct(100.0 * ok / (ok + bad), bad)), MUTED, fmt_int(ok), fmt_int(bad))))
        if recipe["step"]:
            st = recipe["step"]
            right.append(("Step {}".format(ctx.step), esc(st["title"] or "{} › {}".format(app_label(st["provider"]), st["name"])) +
                          ("<br><span style='color:{}'>“{}”</span>".format(MUTED, esc(st["comment"])) if st["comment"] else "")))
        apps = [app_label(a) for a in ([recipe["trigger"]] if recipe["trigger"] else []) + recipe["apps"]]
        if apps:
            right.append(("Apps", esc(" → ".join(dict.fromkeys(apps)))))

    def column(title, pairs, first):
        if not pairs:
            return ""
        return '<td class="stack dcol" width="50%" valign="top" style="padding:{}">{}</td>'.format(
            "0 16px 0 0" if first else "0 0 0 16px", dl(title, pairs, tight=True))
    body = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
            '{}{}</tr></table>').format(column("Job", left, True), column("Recipe", right, False))
    if jobs and jobs["jobs"] and "job.recent" not in ctx.hide_subs:
        colors = {"ok": "#22C55E", "fail": "#EF4444", "pending": "#CBD5E1"}
        dots = "".join('<td class="hv-bar" width="14" style="padding:0 3px 0 0"><table role="presentation" cellpadding="0" cellspacing="0" '
                       'border="0"><tr><td width="12" height="12" bgcolor="{0}" title="{1}" style="width:12px;height:12px;'
                       'line-height:12px;font-size:0;background:{0};border-radius:3px">&nbsp;</td></tr></table></td>'.format(
                           colors[j["state"]], esc(j["why"] or {"ok": "succeeded in Workato", "fail": "failed in Workato",
                                                                   "pending": "still running"}[j["state"]])) for j in reversed(jobs["jobs"]))
        if jobs["known"]:
            counts = "{} with an error · {} clean".format(jobs["errors"], jobs["clean"])
        else:
            counts = "Workato's own status, which counts handled errors as successes"
        meta = ('<span style="font-weight:400;letter-spacing:0;text-transform:none;color:{m}"> · {c}{p} · '
                'oldest → newest</span>').format(m=MUTED, c=counts, p=" · {} running".format(jobs["pending"]) if jobs["pending"] else "")
        body += ('<div style="margin-top:16px">{}<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
                 'style="margin-top:8px"><tr>{}</tr></table></div>').format(
            block_title("Last {} jobs".format(len(jobs["jobs"])), meta), dots)
    return section(heading(ctx, "job") + panel(body))


def block_title(text, right=""):
    """The small uppercase title with a line under it that heads every block of the technical details and of the job &
    recipe card."""
    return ('<div style="font:700 11px/1.4 {f};letter-spacing:.08em;text-transform:uppercase;color:{i};margin:0 0 4px;'
            'padding-bottom:6px;border-bottom:1px solid {l}">{t}{r}</div>').format(f=FONT, i=INK, l=LINE, t=esc(text), r=right)


def dl(title, pairs, tight=False):
    """One block of the technical details: a small title with a line under it, then label | value rows. tight: the label
    column is only as wide as its longest label (the job & recipe card), not 36% of the block."""
    pairs = [(label, html) for label, html in pairs if html not in (None, "")]
    if not pairs:
        return ""
    if tight:
        label = ('<td valign="top" width="1%" style="width:1%;white-space:nowrap;padding:4px 12px 4px 0;font:12px/1.5 {f};'
                 'color:{m}">{l}</td>')
    else:
        label = '<td valign="top" width="36%" style="padding:4px 12px 4px 0;font:12px/1.5 {f};color:{m}">{l}</td>'
    rows = "".join(
        ('<tr class="hv-row">' + label + '<td valign="top" style="padding:4px 0;font:13px/1.5 {f};color:{i};'
         'word-break:break-word">{v}</td></tr>').format(f=FONT, m=MUTED, i=INK, l=esc(label_text), v=html)
        for label_text, html in pairs)
    return block_title(title) + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{}</table>'.format(rows)


def job_page(ctx, handle, child=""):
    """The Workato page of a job of the failing recipe; a child job opens under its parent."""
    if not (ctx.recipe_id and handle):
        return ""
    url = "{}/recipes/{}/job/{}".format(ctx.app_host, urllib_parse.quote(ctx.recipe_id),
                                         urllib_parse.quote(handle, safe="-_"))
    return url + ("?child_job_id=" + urllib_parse.quote(child, safe="-_") if child else "")


def id_link(text, url):
    """A recipe or job id in monospace, a link when there is a page to open."""
    style = "font-family:{};font-size:12px;font-weight:600".format(MONO)
    url = safe_url(url)
    if not url:
        return '<span style="{}">{}</span>'.format(style, esc(text))
    return '<a class="hv-link" href="{}" target="_blank" style="{};color:#0056D2;text-decoration:none">{}&nbsp;&#8599;</a>'.format(
        esc(url), style, esc(text))


def sec_details(ctx):
    d, rep = ctx.decision, ctx.repeat
    shown = set(ctx.sections)
    muted = lambda html: '<span style="color:{}">{}</span>'.format(MUTED, html)

    app = app_label(ctx.errored_app, ctx.extra.get("app_names")) if ctx.errored_app else ""
    action = " › ".join(x for x in (app, ctx.errored_action) if x)
    where = " · ".join(x for x in ("Line {}".format(ctx.step) if ctx.step else "", action) if x)
    failure = [("Failed at", esc(where)), ("Error time", esc(ctx.error_time)),
               ("Retries", fmt_int(ctx.retry_count) if ctx.retry_count is not None else "")]

    def side(system, obj):
        return "<b>{}</b>{}".format(esc(system) or "&mdash;", muted(" › " + esc(obj)) if obj else "")
    flow_shown = "flow" in ctx.sections and bool(ctx.source_label or ctx.target_label)
    systems = [] if flow_shown else [
        (label, side(system, obj)) for label, system, obj in
        (("Source", ctx.source_label, ctx.source_obj), ("Target", ctx.target_label, ctx.target_obj)) if system or obj]

    master, handle = ctx.master, ctx.job_handle
    ids = [("Recipe", id_link(ctx.recipe_id, ctx.recipe_url) if ctx.recipe_id else "")]
    for label, person in (("Owner", ctx.developer), ("Last updated by", ctx.last_updater)):
        if person:
            ids.append((label, link(person["name"] or person["email"], "mailto:" + person["email"])))
    if master and handle and master != handle:
        ids.append(("Child job", id_link(handle, ctx.job_url or job_page(ctx, master, handle))))
        ids.append(("Parent job", id_link(master, job_page(ctx, master))))
    elif handle or master:
        ids.append(("Job", id_link(handle or master, ctx.job_url or job_page(ctx, handle or master))))

    handling = []
    status = ctx.table_row.get("status", "") if ctx.table_row else ""
    if status:
        fg, bg = STATUS_COLORS.get(status.lower(), (MUTED, PANEL))
        handling.append(("Logged as", '<span style="display:inline-block;padding:1px 9px;border-radius:999px;'
                         'background:{};color:{};border:1px solid {};font:600 12px/1.6 {}">{}</span>'.format(
                             bg, fg, LINE, FONT, esc(status))))
    state, _, head, detail = retry_status(ctx)
    handling.append(("Retry", "<b>{}</b>{}".format(esc(head), muted(" · " + esc(detail)))))
    if is_deferred(ctx):
        when = []
        if ctx.frequency is not None:
            when.append("every {}".format(plural(ctx.frequency, "day")))
        if ctx.error_limit is not None:
            when.append("over {}".format(plural(ctx.error_limit, "error")))
        handling.append(("Notify", esc(" or ".join(when))))
    if "signals" not in shown:       # the signals already say it when they are in the email
        if d["source"] not in NO_DECISION:
            how = ", ".join(x for x in (DECISION_SOURCES.get(d["source"], d["source"]),
                                        d["confidence"] if d["source"] != "input" else "") if x)
            handling.append(("Reprocessable", "<b>{}</b>{}".format("Yes" if d["reprocessable"] else "No",
                                                                    muted(" · " + esc(how)) if how else "")))
        if rep["enqueued"]:
            new = rep["job_id"]
            handling.append(("Auto-retry", "Queued" + (" as " + id_link(new, job_page(ctx, ctx.master, new)) if new else "")))
        elif rep["attempted"]:
            handling.append(("Auto-retry", "Failed: " + esc(clip(rep["error"], 160))))
        elif rep["skipped"] and d["reprocessable"]:
            handling.append(("Auto-retry", "Not tried: " + esc(clip(rep["skipped"], 160))))
    flags = [name for name, on in (("Scheduled run", ctx.sch_run), ("Repeated alert", ctx.is_repeated)) if on]
    if flags:
        handling.append(("Run type", esc(", ".join(flags))))
    if ctx.file_name:
        handling.append(("File name", mono(ctx.file_name)))
    if ctx.error_file_url:
        handling.append(("Error file", link("View error file", ctx.error_file_url)))
    handling.append(("Reference", muted(mono("#" + ctx.signature + " · " + ctx.category))))
    recipe_name = [("Recipe name", esc(ctx.recipe_name))] if recipe_in_details(ctx) and ctx.recipe_name else []   # last row

    if ctx.cfg["details_layout"] == "compact":
        return compact_details(ctx, failure, ids, systems, handling, recipe_name)
    handling += recipe_name
    left, right, rows_left, rows_right = [], [], 0, 0      # each block goes to the shorter column
    for title, pairs in (("Failure", failure), ("Workato", ids), ("Systems", systems), ("Handling", handling)):
        pairs = [(label, html) for label, html in pairs if html not in (None, "")]
        if not pairs or "details." + title.lower() in ctx.hide_subs:
            continue
        if rows_left <= rows_right:
            left.append(dl(title, pairs))
            rows_left += len(pairs) + 1
        else:
            right.append(dl(title, pairs))
            rows_right += len(pairs) + 1
    gap = '<div style="height:16px;line-height:16px;font-size:0">&nbsp;</div>'
    cells = ""
    if left:
        cells += '<td class="stack dcol" width="50%" valign="top" style="padding:0 16px 0 0">{}</td>'.format(gap.join(left))
    if right:
        cells += '<td class="stack dcol" width="50%" valign="top" style="padding:0 0 0 16px">{}</td>'.format(gap.join(right))
    if not cells:
        return ""
    return section(heading(ctx, "details") + panel(
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{}</tr></table>'.format(cells)))


def compact_details(ctx, failure, ids, systems, handling, recipe_name=()):
    """user, 2026-12-10: the technical details were too big. No group headings: the failure on the left, the recipe and its
    people on the right, long texts across the full width underneath. details_layout = columns keeps the old blocks."""
    def kept(title, pairs):
        if "details." + title.lower() in ctx.hide_subs:
            return []
        return [(label, html) for label, html in pairs if html not in (None, "")]
    failure, ids, systems, handling = (kept(t, p) for t, p in (("Failure", failure), ("Workato", ids),
                                                              ("Systems", systems), ("Handling", handling)))
    facts, notes = dict(failure), dict(handling)
    retries = facts.pop("Retries", "")
    if retries and facts.get("Error time"):
        facts["Error time"] += " · {} {}".format(retries, "retry" if retries == "1" else "retries")
    elif retries:
        facts["Retries"] = retries
    if notes.get("Logged as") and notes.get("Reference"):
        notes["Logged as"] += "&nbsp; " + notes.pop("Reference")
    full = ("Retry", "Auto-retry", "File name", "Error file")        # long values get the whole width
    left = list(facts.items()) + [(label, html) for label, html in notes.items() if label not in full]
    right = sorted(ids, key=lambda pair: pair[0] in ("Owner", "Last updated by"))      # recipe and job, then people
    wide = systems + [(label, html) for label, html in notes.items() if label in full] + list(recipe_name)

    cells = ""
    if left:
        cells += '<td class="stack dcol" width="{}" valign="top" style="padding:0 12px 0 0">{}</td>'.format(
            "56%" if right else "100%", tight_rows(left, 92))
    if right:
        cells += '<td class="stack dcol" width="{}" valign="top" style="padding:0">{}</td>'.format(
            "44%" if left else "100%", tight_rows(right, 98))
    body = ""
    if cells:
        body += '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{}</tr></table>'.format(cells)
    body += tight_rows(wide, 92)
    if not body:
        return ""
    return section(heading(ctx, "details") + (
        '<div class="hv-card" style="background:{};border:1px solid {};border-radius:10px;padding:8px 12px">{}</div>'
    ).format(SOFT, LINE, body))


def sec_actions(ctx):
    cfg = ctx.cfg
    buttons = []
    if ctx.job_url:
        buttons.append(button("View job details &#8594;", ctx.job_url, "#EEF4FF", cfg["brand_color"], "#D4E1FB"))
    if ctx.recipe_url:
        buttons.append(button("Open recipe", ctx.recipe_url, SOFT, TEXT, LINE))
    if ctx.error_file_url:
        buttons.append(button("Error file", ctx.error_file_url, SOFT, TEXT, LINE))
    runbook = safe_url((ctx.extra.get("runbooks") or {}).get(ctx.category)) or safe_url(cfg["runbook_url"])
    if runbook:
        buttons.append(button("Runbook", runbook, SOFT, TEXT, LINE))
    if ctx.history is not None and cfg["data_table_id"]:
        buttons.append(button("Error log", "{}/data_tables/{}".format(ctx.app_host, urllib_parse.quote(cfg["data_table_id"])),
                              SOFT, TEXT, LINE))
    for item in (ctx.extra.get("buttons") or []):
        if isinstance(item, dict) and safe_url(item.get("url")) and item.get("label"):
            buttons.append(button(esc(item["label"]), item["url"], SOFT, TEXT, LINE))
    if not buttons:
        return ""
    return section('<div style="line-height:1">{}</div>'.format("".join(buttons)), top=4, bottom=28)


def footer(ctx):
    cfg = ctx.cfg
    logo = ('<img src="{}" alt="Team" height="34" style="height:34px;width:auto;border:0;display:inline-block">'
            .format(esc(cfg["team_logo_url"])) if safe_url(cfg["team_logo_url"]) else "")
    team = ('<div style="font:700 14px/1.4 {};color:#4A154B;margin:8px 0 10px">{}</div>'.format(FONT, esc(cfg["team_name"]))
            if cfg["team_name"] else "")
    links = []
    if cfg["alert_email"]:
        mail = "mailto:{}?subject={}&body={}".format(
            cfg["alert_email"], urllib_parse.quote("Error in recipe " + ctx.recipe_name),
            urllib_parse.quote("Hi IT Integrations Team,"))
        links.append(link("Email", mail))
    for label, key in (("ServiceNow", "servicenow_url"), ("Slack", "slack_url"), ("Team Charter", "charter_url")):
        if safe_url(cfg[key]):
            links.append(link(label, cfg[key]))
    return ('<tr><td class="px" bgcolor="{s}" style="background:{s};border-top:1px solid {l};padding:24px 32px;text-align:center">'
            '{logo}{team}<div style="font:12px/1.6 {f};color:{m}">{links}</div>'
            '<div style="font:11px/1.6 {f};color:{fa};margin-top:12px">Automated alert from Workato integration monitoring · '
            'error_v2 {v} · #{sig} · built {when}</div></td></tr>').format(
        s=SOFT, l=LINE, logo=logo, team=team, f=FONT, m=MUTED, links=" &nbsp;·&nbsp; ".join(links), fa=FAINT,
        v=VERSION, sig=esc(ctx.signature), when=esc(short_when(ctx.now)))


CARD_WIDTH = 720           # the card's width when the failed-records table has up to three columns
CARD_WIDTH_PER_COLUMN = 120   # ... and what each column after the third adds, so a five-column table is 1,040 px


def card_width(ctx):
    """How wide the card may grow (it is always fluid below that, so a phone shows it at full width). max_width wins when
    it is set. Otherwise the card is 720 px (800 until 2026-12-15; max_width = 800 brings it back), and wider when the failed-records table has four or five columns, so the
    columns keep room for an id or an error text instead of shrinking into a column of broken words."""
    if ctx.cfg["max_width"]:
        return ctx.cfg["max_width"]
    shown = len(ctx.cols) if (ctx.cols and ctx.rows and "records" in ctx.sections) else 0
    return CARD_WIDTH + CARD_WIDTH_PER_COLUMN * max(0, shown - 3)


def render_new(ctx, max_rows):
    cfg, env = ctx.cfg, ctx.env
    TIGHT["on"] = cfg["spacing"] == "tight"
    builders = {"hero": sec_hero, "status": sec_status, "kpis": sec_kpis, "flow": sec_flow, "story": sec_story,
                "signals": sec_signals,
                "error": sec_error, "records": lambda c: sec_records(c, max_rows), "history": sec_history,
                "job": sec_job, "details": sec_details, "actions": sec_actions}
    parts, rendered = [], []
    if cfg["glance"] == "top" and "status" in ctx.sections:       # user, 2026-12-14: the glance comes before the error
        order = [n for n in ctx.sections if n != "status"]
        at = order.index("hero") + 1 if "hero" in order else (order.index("error") if "error" in order else 0)
        ctx.sections = order[:at] + ["status"] + order[at:]
    # user, 2026-12-07: the failed records table comes right after the error card, and the recipe name with the one-line
    # summary after the table (recipe_line = top keeps the old place: under the error card).
    records = builders["records"](ctx) if "records" in ctx.sections else ""
    ctx.recipe_below = bool(records and cfg["recipe_line"].lower() != "top" and cfg["hero_layout"] == "error"
                            and "hero" in ctx.sections)
    for name in ctx.sections:
        html = records if name == "records" else builders[name](ctx)
        if name == "status" and glance_in_hero(ctx) and "hero" in rendered:
            rendered.append(name)                   # drawn inside the header
            continue
        if html:
            parts.append(html)
            rendered.append(name)
        if name == "records" and ctx.recipe_below and recipe_line(ctx):
            parts.append(section(recipe_line(ctx), top=0, bottom=20))
    if "hero" not in rendered:   # keep the coloured bar and the recipe name on top
        parts.insert(0, '<tr><td bgcolor="{0}" style="height:6px;line-height:6px;font-size:0;background:{0}">&nbsp;</td></tr>'
                     '{4}'
                     '<tr><td class="px" style="padding:20px 32px 12px;font:800 20px/1.3 {1};color:{2}">{3}</td></tr>'.format(
                         ctx.sev["color"], FONT, INK, esc(ctx.recipe_name), error_banner(ctx) if cfg["error_banner"] else ""))
    width = card_width(ctx)
    ribbon = ""
    if env["label"]:
        ribbon = ('<tr><td style="padding:0 8px 10px;font:700 11px/1.4 {f};letter-spacing:.1em;text-transform:uppercase;'
                  'color:{m}">● {e} &nbsp;·&nbsp; Workato</td></tr>').format(f=FONT, m=MUTED, e=esc(env["label"]))
    spacer = "&zwnj;&nbsp;" * 60
    body = "".join(parts)
    hover = hover_css(cfg, ctx.sev, pill_hover_css(body)) if cfg["hover_effects"] else ""
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">'
        '<title>{title}</title><style>{css}{hover}</style></head>'
        '<body style="margin:0;padding:0;background:{frame}">'
        '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;opacity:0;color:transparent">{pre}{sp}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{frame}" '
        'style="background:{frame}"><tr><td class="outer" align="center" style="padding:24px 10px">'
        '<!--[if mso]><table role="presentation" width="{w}" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:{w}px">'
        '{ribbon}<tr><td bgcolor="#FFFFFF" style="background:#FFFFFF;border-radius:18px;overflow:hidden;'
        'box-shadow:0 1px 3px rgba(15,23,42,.08),0 10px 28px rgba(15,23,42,.07)">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{body}{foot}</table>'
        '</td></tr></table><!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>'
    ).format(title=esc(ctx.subject), css=CSS, hover=hover, frame=env["frame"], pre=esc(ctx.preheader), sp=spacer, w=width,
             ribbon=ribbon, body=body, foot=footer(ctx))
    if cfg["palette"] == "blue":
        html = blue_palette(html)
    for mark, colour in BANNER_REDS:
        html = html.replace(mark, colour)
    return html, rendered


# palette = blue (the default since 2.1.0): the new look in Coursera blue, light blue and grey only. Every colour of the
# finished email is moved into that family by what it was for, keeping how light it was, so a section added later follows
# without its own rule:
#   greys, white, the navy text and anything already blue    stay as they are
#   red, orange, yellow, purple ("look at this")               blue: #0056D2 for text, bars and dots, light blues for fills
#   green, teal ("this is fine")                               grey: slate text, light grey fills
# A failed job square turns blue and a clean one grey, so the two still differ; every status also says it in words.
# palette = severity keeps the 2.0 colours (red / orange / yellow by priority, green for success).
COURSERA_BLUE = "#0056D2"
BLUE_SHADES = ((0.95, "#EEF4FF"), (0.88, "#E1ECFF"), (0.75, "#C7DAFA"), (0.0, COURSERA_BLUE))
GREY_SHADES = ((0.95, "#F1F5F9"), (0.85, "#E2E8F0"), (0.6, "#CBD5E1"), (0.35, "#94A3B8"), (0.0, "#475569"))
HEX_COLOUR_RE = re.compile(r"#([0-9A-Fa-f]{6})(?![0-9A-Fa-f])")      # not the 8-character #e30fd65b reference


def blue_shade(colour):
    """One colour of the email in the blue palette (see above)."""
    value = hex6(colour)
    if not value:
        return colour
    r, g, b = (int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    hue *= 360
    if sat < 0.12 or 190 <= hue <= 250:
        return colour
    for floor, shade in (GREY_SHADES if 70 <= hue < 190 else BLUE_SHADES):
        if light >= floor:
            return shade
    return colour


def blue_palette(html):
    return HEX_COLOUR_RE.sub(lambda m: blue_shade(m.group(0)), html)


# -------------------------------------------------------------------- calm look
#
# look = calm, the default since 2.1.0. Made from two reviews of the 27 Nov 2026 Customer Pulse alert: the old email gave
# everything the same weight and put the job button on the fourth printed page. This one is one column of about 640 px on
# very light surfaces, with three colour families: slate for text, one blue for actions, one muted red for the error. No
# emoji, pills, banners, charts or hover effects.
# The first screen answers, in this order: what failed (a big headline), whether the run stopped or finished with record
# errors, the real error (the code from the failed rows or the error file, not the recipe's wrapper text), the counts,
# whether it will be retried, who owns it, the next step, and the button to the job. Below it, in smaller text: one line of
# history with its scope spelled out, the AI's suggested cause labelled as a guess, the failed records, the technical details.
# The lookups are the same as the `new` look's (the Slack step reads them through alert_json); only the drawing differs.

C_BG, C_SURFACE, C_INK, C_TEXT = "#F5F7FA", "#FFFFFF", "#172033", "#475569"
C_LINE, C_BLUE, C_RED, C_RED_SOFT = "#E2E8F0", "#1D4ED8", "#B42318", "#FFF4F2"
CALM_COLORS = (C_BG, C_SURFACE, C_INK, C_TEXT, C_LINE, C_BLUE, C_RED, C_RED_SOFT)
CALM_WIDTH, CALM_WIDTH_PER_COLUMN = 640, 120
# The parts of the calm email in their order. hide_sections takes the same names as the new look (error, actions, history,
# story, records, details); the header always shows.
CALM_PARTS = ("hero", "error", "actions", "history", "story", "records", "details")
CALM_SUBJECT = "[{ENV}][{state}] {headline}"
CALM_CSS = """
body{margin:0;padding:0;-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}
table{border-collapse:collapse;mso-table-lspace:0;mso-table-rspace:0}
a{color:#1D4ED8}
@media only screen and (max-width:640px){
 .cpx{padding-left:18px!important;padding-right:18px!important}
 .couter{padding:8px 0!important}
 .ch1{font-size:20px!important}
 .cbtn{display:block!important;text-align:center!important;margin:0 0 12px!important}
 .crc{padding:6px!important;font-size:12px!important}
}
"""

# What the common Salesforce error codes mean, in one plain sentence. Shown under the code in the error box. config_json
# "code_meanings" adds codes or replaces these.
CODE_MEANINGS = {
    "DUPLICATE_VALUE": "A value that must be unique is already used, by another record in the target or by another row in the same load.",
    "DUPLICATE_EXTERNAL_ID": "The external ID used for the upsert matches more than one record in the target.",
    "DUPLICATES_DETECTED": "A duplicate rule in Salesforce blocked the record.",
    "REQUIRED_FIELD_MISSING": "A field the target requires was empty.",
    "FIELD_CUSTOM_VALIDATION_EXCEPTION": "A validation rule in Salesforce rejected the record.",
    "FIELD_INTEGRITY_EXCEPTION": "A value breaks a rule about related data, such as a lookup filter.",
    "INVALID_CROSS_REFERENCE_KEY": "A lookup value points to a record that does not exist or cannot be used.",
    "INVALID_FIELD": "The request names a field that does not exist or that the integration user cannot see.",
    "INVALID_FIELD_FOR_INSERT_UPDATE": "The request writes to a field that cannot be written.",
    "INVALID_TYPE_ON_FIELD_IN_RECORD": "A value has the wrong type for its field.",
    "INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST": "A value is not one of the picklist's allowed values.",
    "INVALID_EMAIL_ADDRESS": "An email field holds an address that is not valid.",
    "STRING_TOO_LONG": "A text value is longer than its field allows.",
    "NUMBER_OUTSIDE_VALID_RANGE": "A number is outside the range its field allows.",
    "MALFORMED_ID": "An ID value is not a valid Salesforce ID.",
    "ENTITY_IS_DELETED": "The record being changed or referred to has been deleted.",
    "UNABLE_TO_LOCK_ROW": "Another process was changing the same record at that moment; a retry usually works.",
    "CANNOT_UPDATE_CONVERTED_LEAD": "The lead was already converted and can no longer be changed.",
    "CANNOT_INSERT_UPDATE_ACTIVATE_ENTITY": "Automation in Salesforce (a trigger, flow or process) failed while saving the record.",
    "INSUFFICIENT_ACCESS_OR_READONLY": "The integration user is not allowed to change this record.",
    "INSUFFICIENT_ACCESS_ON_CROSS_REFERENCE_ENTITY": "The integration user is not allowed to use a related record.",
    "INVALID_SESSION_ID": "The Salesforce session is invalid or has expired.",
    "REQUEST_LIMIT_EXCEEDED": "The Salesforce org reached an API limit.",
}
# A code as Salesforce writes it at the start of an error ("DUPLICATE_VALUE:duplicate value found: ..."): the colon is what
# tells it apart from a value in a data column of the error file (a picklist value such as CLOSED_WON).
FILE_CODE_RE = re.compile(r"\b([A-Z][A-Z]{2,}(?:_[A-Z]{2,})+)\s*:\s*([^\"\r\n|]{0,240})")
FILE_SCAN_CHARS = 200000


def calm_parts(cfg):
    """The parts of the calm email, less what hide_sections names (the unknown names are already warned about)."""
    hidden = set()
    for part in re.split(r"[,\s;|]+", text_of(cfg["hide_sections"]).lower()):
        if part:
            head = part.partition(".")[0]
            hidden.add(SECTION_ALIASES.get(head, head))
    if not cfg["ai"]:                               # user, 2026-12-07: the suggested cause is the AI's, so it goes with AI off
        hidden.add("story")
    return [p for p in CALM_PARTS if p == "hero" or p not in hidden]


def recipe_profile(ctx):
    """The integration's short name, owner, response time and business impact. The step's inputs win, then config_json
    "recipes", keyed by recipe id or recipe name ({"72781561": {"name": ..., "owner": ..., "respond_within": ...,
    "impact": ...}}, or just the owner as a string). Blank when nobody has said: the email never guesses an owner."""
    cfg = ctx.cfg
    table = ctx.extra.get("recipes") if isinstance(ctx.extra.get("recipes"), dict) else {}
    entry = table.get(ctx.recipe_id) or table.get(ctx.recipe_name) or {}
    if not isinstance(entry, dict):
        entry = {"owner": entry}

    def pick(key, setting):
        return text_of(cfg[setting]).strip() or text_of(entry.get(key)).strip()
    return {"name": pick("name", "integration_name"), "owner": pick("owner", "owner"),
            "respond": pick("respond_within", "respond_within"), "impact": pick("impact", "business_impact")}


def failed_count(ctx):
    """Records that failed: the error message's count, else the rows of the failed-records table; None when neither."""
    if ctx.failed is not None:
        return ctx.failed
    return ctx.rec["count"] or None


def object_name(ctx):
    """'Customer Pulse' from the error message, or 'Customer Pulse' from Customer_Pulse__c."""
    name = re.sub(r"__c$", "", text_of(ctx.object_label).strip()).replace("_", " ")
    return re.sub(r"\s+records?$", "", re.sub(r"\s+", " ", name), flags=re.I).strip()


def calm_headline(ctx):
    """The failure as the headline: '57 Customer Pulse records failed to sync to SFDC Enterprise'. Without record counts:
    '<integration> failed: <kind of error>'."""
    failed = failed_count(ctx)
    if failed:
        obj = object_name(ctx)
        whole = failed > 1 and ctx.total is not None and ctx.total == failed
        text = "{}{} {}{} failed to sync".format("All " if whole else "", fmt_int(failed), (obj + " ") if obj else "",
                                                  "record" if failed == 1 else "records")
        return text + (" to " + ctx.target_label if ctx.target_label else "")
    label, _ = category_info(ctx.category, ctx.rules)
    return "{} failed: {}".format(recipe_profile(ctx)["name"] or ctx.recipe_name, label[:1].lower() + label[1:])


def failed_step(ctx):
    """Where the run failed, when the caller's error handler or the job says so: 'Line 12 · Salesforce › upsert_sobject'."""
    app = app_label(ctx.errored_app, ctx.extra.get("app_names")) if ctx.errored_app else ""
    action = " › ".join(x for x in (app, ctx.errored_action) if x)
    given = " · ".join(x for x in ("Line {}".format(ctx.step) if ctx.step else "", action) if x)
    if given:
        return given
    line = ctx.job_info["failed_line"] if ctx.job_info and ctx.job_info.get("failed_line") else None
    if line:
        return "Line {} · {} › {}".format(line["number"], app_label(line["adapter"]), line["action"])
    return ""


def calm_outcome(ctx):
    """One sentence that says whether the run stopped or finished with record errors."""
    failed = failed_count(ctx)
    if failed:
        counts = ("{} of {} records".format(fmt_int(failed), fmt_int(ctx.total)) if ctx.total
                  else plural(failed, "record"))
        if ctx.job_info and ctx.job_info["status"] == "failed":
            return "The run stopped with an error; {} failed.".format(counts)
        return "The run completed with record errors: {} did not reach {}.".format(
            counts, ctx.target_label or "the target system")
    step = failed_step(ctx)
    return "The run stopped at {}.".format(step) if step else ""


def calm_evidence(ctx):
    """The real error behind a batch wrapper: up to three error codes with how often they appear, one example message and
    what the first code means. From the failed rows when the caller passed them, else from the error file's text, else from
    the error message. A count is said with its scope ('of the failed records', 'in the error file')."""
    out = {"codes": [], "scope": "", "sample": "", "meaning": "", "category": ""}
    rec = ctx.rec
    if rec["codes"]:
        out["codes"], out["scope"] = rec["codes"].most_common(3), "of the failed records"
        top = out["codes"][0][0]
        for row in ctx.rows:
            value = text_of(row[rec["err_col"]]["value"]) if rec["err_col"] else ""
            if top in value:
                out["sample"] = value
                break
    else:
        text = plain(text_of(ctx.inp.get("file_content")))[:FILE_SCAN_CHARS]
        found, samples = Counter(), {}
        for match in FILE_CODE_RE.finditer(text):
            found[match.group(1)] += 1
            samples.setdefault(match.group(1), match.group(0))
        if found:
            out["codes"], out["scope"] = found.most_common(3), "in the error file"
            out["sample"] = samples[out["codes"][0][0]]
        elif ctx.codes:
            out["codes"] = [(code, 0) for code, _ in ctx.codes.most_common(3)]
    if out["codes"]:
        meanings = dict(CODE_MEANINGS)
        if isinstance(ctx.extra.get("code_meanings"), dict):
            meanings.update({text_of(k): text_of(v) for k, v in ctx.extra["code_meanings"].items()})
        out["meaning"] = meanings.get(out["codes"][0][0], "")
    sample = re.sub(r"\s+", " ", out["sample"]).strip()
    if out["codes"]:                                   # the code is right above it
        sample = re.sub(r"^" + re.escape(out["codes"][0][0]) + r"\s*:\s*", "", sample)
    sample = re.sub(r"\s*:?\s*-{2,}\s*$", "", sample)        # Salesforce's trailing ':--'
    out["sample"] = mask_emails(clip(sample, 220))
    out["category"] = classify(out["codes"][0][0] + ": " + sample, ctx.rules) if out["codes"] else ""
    return out


def calm_retry(ctx):
    """Will it be retried, as (headline, why). The full reason is in the technical details."""
    state, _, head, detail = retry_status(ctx)
    d, rep = ctx.decision, ctx.repeat
    if rep["enqueued"]:
        return "Retrying automatically", ("as job " + rep["job_id"]) if rep["job_id"] else ""
    if rep["attempted"]:
        return "Automatic retry could not start", "needs a person"
    if head == "Retry failed again":
        return "Will not retry again", "this run was already a retry"
    if d["reprocessable"]:
        return "Will not retry", clip(rep["skipped"] or "the retry was not started", 120)
    if d["source"] == "off":
        return "Will not retry", "automatic retry is switched off"
    if d["source"] == "none":
        return "Will not retry", "no automatic decision was available"
    who = DECISION_SOURCES.get(d["source"], d["source"])
    return "Will not retry", "a re-run would not fix it" + (" ({})".format(who) if who else "")


def no_vendor(text):
    """The email says AI, never the vendor (the decision's reason names Azure when it gave no answer)."""
    return re.sub(r"\bAzure\b", "the AI", re.sub(r"^Azure\b", "The AI", text_of(text)))


def calm_next_step(ctx):
    """One next step that follows from what is known; the data fix itself is left to whoever reads the errors."""
    if ctx.repeat["enqueued"]:
        return "Nothing yet: a retry is running. Another alert follows if it fails again."
    if failed_count(ctx):
        where = "failed records" if (ctx.error_file_url or ctx.rows) else "job's failed records"
        return "Read the errors in the {}, correct what they point to, then reprocess only those records.".format(where)
    steps = playbook_story(ctx)["steps"]
    return steps[0] if steps else "Open the job and check the failing step's input and output."


def calm_recurrence(ctx):
    """One sentence of history with its scope spelled out."""
    h = ctx.history
    if not h:
        return ""
    if not h["same"]:
        text = "First time this kind of error has been logged for this recipe in the last {} days.".format(h["days"])
    else:
        def times(n):
            return "once" if n == 1 else "{} times".format(fmt_int(n))
        text = ("This recipe logged this kind of error {} in the last 7 days and {} in the last {} days, both counting "
                "this one. First logged on {}.").format(times(h["week_total"]), times(h["same"] + 1), h["days"],
                                                       short_day(h["first_seen"]))
    if ctx.cross:
        text += " {} other {} logged the same error in the last {} days.".format(
            len(ctx.cross), "recipe" if len(ctx.cross) == 1 else "recipes", ctx.cfg["cross_recipe_days"])
    return text


def calm_counts(ctx):
    """'9,894 attempted · 9,837 succeeded · 57 failed' as (text, html); blank without counts."""
    failed = failed_count(ctx)
    if not failed:
        return "", ""
    parts = []
    if ctx.total:
        parts.append("{} attempted".format(fmt_int(ctx.total)))
        if ctx.total >= failed:
            parts.append("{} succeeded".format(fmt_int(ctx.total - failed)))
    bad = "{} failed".format(fmt_int(failed))
    text = " · ".join(parts + [bad])
    html = " · ".join([esc(p) for p in parts] + ['<b style="color:{}">{}</b>'.format(C_RED, esc(bad))])
    return text, html


def calm_when(ctx):
    return ctx.cfg["error_time"] or short_when(ctx.now)


def calm_owner(profile):
    if not profile["owner"]:
        return ""
    return profile["owner"] + (" · respond within " + profile["respond"] if profile["respond"] else "")


def calm_links(ctx):
    """The primary link and up to two secondary ones, as (label, url) pairs."""
    runbook = safe_url((ctx.extra.get("runbooks") or {}).get(ctx.category)) or safe_url(ctx.cfg["runbook_url"])
    primary = ("View failed job", ctx.job_url) if ctx.job_url else None
    secondary = [(label, url) for label, url in (("Failed records" if failed_count(ctx) else "Error file", ctx.error_file_url),
                                                 ("Troubleshooting guide", runbook)) if url]
    if len(secondary) < 2 and ctx.recipe_url:
        secondary.append(("Open recipe", ctx.recipe_url))
    if not primary and secondary:
        primary, secondary = secondary[0], secondary[1:]
    return primary, secondary[:2]


def calm_story(ctx, ev=None):
    """The suggested cause and checks, labelled by where they come from: (title, causes, checks). Without the AI it is the
    playbook of the kind of error the evidence shows (DUPLICATE_VALUE in the error file: duplicate record, not the generic
    partial batch failure), said as common causes, not as this error's cause."""
    s, ev = ctx.story, ev or calm_evidence(ctx)
    nxt = calm_next_step(ctx)
    if s["source"] == "ai":
        title = "Suggested cause · from AI, not verified"
        causes = [s["causes"][0] if s["causes"] else s["technical"]]
        steps = s["steps"]
    else:
        category = ev["category"] if ev["category"] not in ("", "unknown", "partial_batch") else ctx.category
        story = s if category == ctx.category else playbook_story(ctx, category)
        label, _ = category_info(category, ctx.rules)
        title = "Common causes of {}{}".format(label[:1].lower() + label[1:],
                                               " · AI analysis unavailable" if ctx.ai_error else "")
        causes = story["causes"][:2]
        steps = story["steps"]
    causes = [c for c in causes if text_of(c).strip(" .")]
    return title, causes, [x for x in steps if x.strip().rstrip(".") != nxt.strip().rstrip(".")][:3]


def calm_rich(text):
    """Escaped text with `code` as plain monospace and **bold** as bold: no tinted boxes."""
    out = esc(text)
    out = re.sub(r"`([^`]{1,120})`", lambda m: '<span style="font-family:{}">{}</span>'.format(MONO, m.group(1)), out)
    return re.sub(r"\*\*([^*]{1,200})\*\*", r"<b>\1</b>", out)


def c_row(body, top=0, bottom=20):
    return '<tr><td class="cpx" style="padding:{}px 28px {}px">{}</td></tr>'.format(top, bottom, body)


def c_title(text):
    return '<div style="font:700 14px/1.4 {};color:{};margin:0 0 6px">{}</div>'.format(FONT, C_INK, esc(text))


def c_pairs(pairs, size=15, label_size=14):
    """label | value rows; the label column is only as wide as its labels."""
    pairs = [(label, html) for label, html in pairs if html]
    if not pairs:
        return ""
    rows = "".join(
        '<tr><td valign="top" width="1%" style="width:1%;white-space:nowrap;padding:3px 16px 3px 0;font:{ls}px/1.5 {f};'
        'color:{t}">{l}</td><td valign="top" style="padding:3px 0;font:{s}px/1.5 {f};color:{i};word-break:break-word">{v}</td>'
        '</tr>'.format(ls=label_size, s=size, f=FONT, t=C_TEXT, i=C_INK, l=esc(label), v=html) for label, html in pairs)
    return '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{}</table>'.format(rows)


def c_link(label, url):
    url = safe_url(url)
    if not url:
        return esc(label)
    return '<a href="{}" target="_blank" style="color:{};text-decoration:underline">{}</a>'.format(esc(url), C_BLUE, esc(label))


def c_mono(text):
    return '<span style="font-family:{};font-size:13px;word-break:break-all">{}</span>'.format(MONO, esc(text))


def calm_hero(ctx, profile):
    """The top line, the headline, the recipe name and whether the run stopped or finished with record errors."""
    label, _ = category_info(ctx.category, ctx.rules)
    sev = ctx.priority
    meta = [esc(ctx.env["label"].upper())] if ctx.env["label"] else []
    meta.append(esc(label))
    priority = esc(ctx.sev["label"]) + " priority"
    meta.append('<span style="color:{};font-weight:700">{}</span>'.format(C_RED, priority) if sev == "CRITICAL" else priority)
    headline = calm_headline(ctx)
    under = ctx.recipe_name
    if profile["name"] and profile["name"] not in headline and profile["name"] != ctx.recipe_name:
        under = profile["name"] + " · " + ctx.recipe_name
    if under in headline:
        under = ""
    outcome = calm_outcome(ctx)
    return c_row(
        '<div style="font:600 13px/1.5 {f};color:{t}">{meta}</div>'
        '<h1 class="ch1" style="margin:8px 0 4px;font:700 24px/1.3 {f};color:{i};word-break:break-word">{h}</h1>'
        '{under}{outcome}'.format(
            f=FONT, t=C_TEXT, meta=" &middot; ".join(meta), i=C_INK, h=esc(headline),
            under='<div style="font:14px/1.5 {};color:{};word-break:break-word">{}</div>'.format(FONT, C_TEXT, esc(under))
            if under else "",
            outcome='<div style="margin-top:12px;font:16px/1.5 {};color:{}">{}</div>'.format(FONT, C_INK, esc(outcome))
            if outcome else ""),
        top=26, bottom=16)


def calm_error(ctx, ev):
    """The one highlighted block: the real error, what it means, an example and the failed step."""
    critical = ctx.priority == "CRITICAL"
    parts = []
    if ev["codes"]:
        for index, (code, count) in enumerate(ev["codes"]):
            scope = (" · {}× {}".format(fmt_int(count), ev["scope"]) if count and ev["scope"] == "in the error file"
                     else " · {} {}".format(fmt_int(count), ev["scope"]) if count and ev["scope"] else "")
            parts.append('<div style="font:700 {sz}px/1.45 {m};color:{i};word-break:break-word;margin-top:{mt}px">{c}'
                         '<span style="font:400 14px/1.45 {f};color:{t}">{s}</span></div>'.format(
                             sz=16 if index == 0 else 14, m=MONO, i=C_INK, mt=0 if index == 0 else 2, c=esc(code), f=FONT,
                             t=C_TEXT, s=esc(scope)))
        if ev["meaning"]:
            parts.append('<div style="margin-top:6px;font:15px/1.5 {};color:{}">{}</div>'.format(FONT, C_INK, esc(ev["meaning"])))
        if ev["sample"]:
            parts.append('<div style="margin-top:8px;font:13px/1.5 {};color:{}">Example: <span style="font-family:{};'
                         'word-break:break-word">{}</span></div>'.format(FONT, C_TEXT, MONO, esc(ev["sample"])))
    else:
        message = ctx.details["headline"] if failed_count(ctx) else ctx.error_plain
        if not message:
            message = "No error message was passed to the error recipe."
        parts.append('<div style="font:600 16px/1.5 {};color:{};white-space:pre-wrap;word-break:break-word">{}</div>'.format(
            FONT, C_INK, esc(clip(message, 600))))
        if failed_count(ctx):
            parts.append('<div style="margin-top:6px;font:14px/1.5 {};color:{}">This message does not say why. Each record\'s '
                         'own error is in the failed records.</div>'.format(FONT, C_TEXT))
    step = failed_step(ctx) if failed_count(ctx) else ""      # without counts the outcome line already names the step
    if step:
        parts.append('<div style="margin-top:8px;font:14px/1.5 {};color:{}">Failed step: {}</div>'.format(FONT, C_TEXT, esc(step)))
    block = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
             '<td bgcolor="{bg}" style="background:{bg};border-left:{bw}px solid {r};border-radius:0 6px 6px 0;padding:14px 16px">'
             '<div style="font:700 12px/1.4 {f};letter-spacing:.06em;text-transform:uppercase;color:{r};margin:0 0 6px">Error</div>'
             '{body}</td></tr></table>').format(bg=C_RED_SOFT, bw=4 if critical else 3, r=C_RED, f=FONT, body="".join(parts))
    return c_row(block, bottom=16)


def calm_summary(ctx, profile):
    """Counts, impact, retry, owner, time, then the next step."""
    _, counts = calm_counts(ctx)
    head, why = calm_retry(ctx)
    retry = "<b>{}</b>{}".format(esc(head), '<span style="color:{}"> · {}</span>'.format(C_TEXT, esc(why)) if why else "")
    pairs = [("Records", counts), ("Impact", esc(profile["impact"])), ("Auto retry", retry),
             ("Owner", esc(calm_owner(profile))), ("Occurred", esc(calm_when(ctx)))]
    nxt = '<div style="margin-top:12px;font:15px/1.5 {};color:{}"><b>Next step:</b> {}</div>'.format(
        FONT, C_INK, esc(calm_next_step(ctx)))
    return c_row(c_pairs(pairs) + nxt, bottom=4)


def calm_actions(ctx):
    primary, secondary = calm_links(ctx)
    if not primary:
        return ""
    out = ('<a class="cbtn" href="{}" target="_blank" style="display:inline-block;margin:0 16px 10px 0;padding:11px 20px;'
           'background:{b};border:1px solid {b};border-radius:6px;font:600 15px/1.2 {f};color:#FFFFFF;text-decoration:none">'
           '{}</a>').format(esc(primary[1]), esc(primary[0]), b=C_BLUE, f=FONT)
    out += "".join('<a class="cbtn" href="{}" target="_blank" style="display:inline-block;margin:0 16px 10px 0;padding:11px 0;'
                   'font:600 15px/1.2 {f};color:{b};text-decoration:underline">{}</a>'.format(esc(url), esc(label), f=FONT, b=C_BLUE)
                   for label, url in secondary)
    return c_row('<div style="line-height:1">{}</div>'.format(out), top=14, bottom=16)


def calm_divider():
    return ('<tr><td class="cpx" style="padding:4px 28px 20px"><div style="border-top:1px solid {};font-size:0;line-height:0">'
            '&nbsp;</div></td></tr>').format(C_LINE)


def calm_history(ctx):
    text = calm_recurrence(ctx)
    if not text:
        return ""
    return c_row('<div style="font:14px/1.6 {};color:{}"><b style="color:{}">History:</b> {}</div>'.format(
        FONT, C_TEXT, C_INK, esc(text)))


def calm_story_html(ctx, ev):
    title, causes, checks = calm_story(ctx, ev)
    if not (causes or checks):
        return ""
    body = c_title(title)
    if len(causes) == 1:
        body += '<div style="font:14px/1.6 {};color:{}">{}</div>'.format(FONT, C_INK, calm_rich(causes[0]))
    else:
        body += "".join('<div style="font:14px/1.6 {};color:{};padding-left:18px;text-indent:-18px">&bull;&nbsp;&nbsp;{}</div>'
                        .format(FONT, C_INK, calm_rich(c)) for c in causes)
    if checks:
        body += '<div style="margin:8px 0 2px;font:600 14px/1.5 {};color:{}">Checks</div>'.format(FONT, C_INK)
        body += "".join('<div style="font:14px/1.6 {};color:{};padding-left:18px;text-indent:-18px">{}.&nbsp; {}</div>'.format(
            FONT, C_INK, i + 1, calm_rich(step)) for i, step in enumerate(checks))
    return c_row(body)


def calm_records(ctx, max_rows):
    if not ctx.cols or not ctx.rows:
        return ""
    rec, shown, count = ctx.rec, ctx.rows[:max_rows], ctx.rec["count"]
    head = "".join('<th class="crc" align="left" style="padding:8px 10px;background:{};border-bottom:1px solid {};'
                   'font:600 13px/1.4 {};color:{};text-align:left">{}</th>'.format(C_BG, C_LINE, FONT, C_INK, esc(c["name"]))
                   for c in ctx.cols)
    body = []
    for row in shown:
        cells = []
        for c in ctx.cols:
            cell = row[c["i"]]
            value = esc(cell["value"])
            if c["i"] in rec["id_cols"]:
                value = c_mono(cell["value"])
            dups = rec["duplicates"].get(c["i"]) or {}
            if cell["value"].strip() in dups:
                value += ' <span style="color:{}">(×{})</span>'.format(C_TEXT, dups[cell["value"].strip()])
            if safe_url(cell["url"]):
                value = '<a href="{}" target="_blank" style="color:{}">{}</a>'.format(esc(safe_url(cell["url"])), C_BLUE, value)
            cells.append('<td class="crc" valign="top" style="padding:8px 10px;border-bottom:1px solid {};font:13px/1.5 {};'
                         'color:{};word-break:break-word">{}</td>'.format(C_LINE, FONT, C_INK, value))
        body.append("<tr>{}</tr>".format("".join(cells)))
    note = ""
    if len(shown) < count:
        note = '<div style="margin-top:6px;font:13px/1.5 {};color:{}">Showing the first {} of {}{}.</div>'.format(
            FONT, C_TEXT, len(shown), fmt_int(count), "; all of them are in the failed records file" if ctx.error_file_url else "")
    table = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
             'style="border:1px solid {}"><tr>{}</tr>{}</table>').format(C_LINE, head, "".join(body))
    title = "Failed records ({})".format(fmt_int(count))
    return c_row(c_title(title) + table + note)


def calm_details(ctx, ev):
    """Everything an engineer may need to copy, in one column of small text."""
    muted = lambda html: '<span style="color:{}">{}</span>'.format(C_TEXT, html)
    pairs = []
    if ctx.recipe_name or ctx.recipe_id:
        pairs.append(("Recipe", c_link(ctx.recipe_name, ctx.recipe_url) +
                      (muted(" · ID " + esc(ctx.recipe_id)) if ctx.recipe_id else "")))
    master, handle = ctx.master, ctx.job_handle
    if master and handle and master != handle:
        pairs.append(("Job", c_link(handle, ctx.job_url or job_page(ctx, master, handle))))
        pairs.append(("Parent job", c_link(master, job_page(ctx, master))))
    elif handle or master:
        pairs.append(("Job", c_link(handle or master, ctx.job_url or job_page(ctx, handle or master))))
    job = ctx.job_info
    if job and job["status"] in ("succeeded", "success", "completed", "failed"):
        note = " · the recipe's error handler caught the error" if job["status"] != "failed" else ""
        pairs.append(("Workato status", esc(job["status"]) + muted(esc(note) + " (when this alert was sent)")))
    flow = " → ".join(x for x in (
        " › ".join(y for y in (ctx.source_label, ctx.source_obj) if y),
        " › ".join(y for y in (ctx.target_label, ctx.target_obj) if y)) if x)
    pairs.append(("Flow", esc(flow)))
    if ev["codes"] or not failed_count(ctx):
        wrapper = ctx.details["headline"] if ctx.details["facts"] else ctx.error_plain
        if wrapper and (ev["codes"] or len(wrapper) > 600):
            pairs.append(("Reported message", esc(clip(wrapper, ctx.cfg["max_error_chars"]))))
    for label, value in ctx.details["facts"]:
        if not NUMBER_RE.match(value):
            pairs.append((clip(label, 40), c_mono(clip(value, 400))))
    for line in ctx.details["extra"][:4]:
        pairs.append(("Note", esc(clip(line, 400))))
    _, _, _, detail = retry_status(ctx)
    detail = re.sub(r"^Needs a fix\.\s*", "", no_vendor(detail))
    who = DECISION_SOURCES.get(ctx.decision["source"], "")
    pairs.append(("Retry decision", esc(detail) + (muted(" · decided by " + esc(who)) if who else "")))
    retries = ctx.retry_count if ctx.retry_count is not None else (job or {}).get("retry_count")
    if retries is not None:
        pairs.append(("Retries so far", fmt_int(retries)))
    status = ctx.table_row.get("status", "") if ctx.table_row else ""
    if status:
        log = ""
        if ctx.history is not None and ctx.cfg["data_table_id"]:
            log = " · " + c_link("error log", "{}/data_tables/{}".format(ctx.app_host, urllib_parse.quote(ctx.cfg["data_table_id"])))
        pairs.append(("Logged as", esc(status) + log))
    recipe = ctx.recipe_info
    if recipe and (recipe["version"] or recipe["updated_at"]):
        pairs.append(("Recipe version", esc(" · ".join(x for x in (
            "v{}".format(recipe["version"]) if recipe["version"] else "",
            "changed " + rel_age(recipe["updated_at"], ctx.now) if recipe["updated_at"] else "") if x))))
    for label, person in (("Recipe owner", ctx.developer), ("Last updated by", ctx.last_updater)):
        if person:
            pairs.append((label, c_link(person["name"] or person["email"], "mailto:" + person["email"])))
    if ctx.file_name:
        pairs.append(("File", c_mono(ctx.file_name)))
    extra = [c_link(text_of(b["label"]), b["url"]) for b in (ctx.extra.get("buttons") or [])
             if isinstance(b, dict) and safe_url(b.get("url")) and b.get("label")]
    if extra:
        pairs.append(("Links", " · ".join(extra)))
    pairs.append(("Reference", muted(c_mono("#" + ctx.signature + " · " + ctx.category))))
    return c_row(c_title("Technical details") + c_pairs(pairs, size=13, label_size=13), bottom=24)


def calm_footer(ctx):
    cfg = ctx.cfg
    links = []
    for label, key in (("ServiceNow", "servicenow_url"), ("Slack", "slack_url")):
        if safe_url(cfg[key]):
            links.append(c_link(label, cfg[key]))
    if cfg["alert_email"]:
        links.append(c_link("Email", "mailto:{}?subject={}".format(
            cfg["alert_email"], urllib_parse.quote("Error in recipe " + ctx.recipe_name))))
    team = esc(cfg["team_name"]) if cfg["team_name"] else ""
    first = " &middot; ".join(x for x in ([team] if team else []) + links)
    return ('<tr><td style="padding:16px 12px 0;font:12px/1.6 {f};color:{t};text-align:center">{first}'
            '<div>Automated alert from Workato integration monitoring · error_v2 {v} · ref #{sig}</div></td></tr>').format(
        f=FONT, t=C_TEXT, first="<div>{}</div>".format(first) if first else "", v=VERSION, sig=esc(ctx.signature))


def calm_width(ctx):
    if ctx.cfg["max_width"]:
        return ctx.cfg["max_width"]
    shown = len(ctx.cols) if (ctx.cols and ctx.rows and "records" in ctx.calm_parts) else 0
    return CALM_WIDTH + CALM_WIDTH_PER_COLUMN * max(0, shown - 3)


def render_calm(ctx, max_rows):
    """The calm email. Returns (html, parts rendered)."""
    profile, ev = recipe_profile(ctx), calm_evidence(ctx)
    parts = ctx.calm_parts
    built = [("hero", calm_hero(ctx, profile)),
             ("error", calm_error(ctx, ev) if "error" in parts else ""),
             ("summary", calm_summary(ctx, profile)),
             ("actions", calm_actions(ctx) if "actions" in parts else "")]
    below = [("history", calm_history(ctx) if "history" in parts else ""),
             ("story", calm_story_html(ctx, ev) if "story" in parts else ""),
             ("records", calm_records(ctx, max_rows) if "records" in parts else ""),
             ("details", calm_details(ctx, ev) if "details" in parts else "")]
    below = [(name, html) for name, html in below if html]
    body = "".join(html for _, html in built)
    if below:
        body += calm_divider() + "".join(html for _, html in below)
    else:
        body += c_row("", bottom=8)
    rendered = [name for name, html in built + below if html and name != "summary"]
    width = calm_width(ctx)
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">'
        '<title>{title}</title><style>{css}</style></head>'
        '<body style="margin:0;padding:0;background:{bg}">'
        '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;opacity:0;color:transparent">{pre}{sp}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{bg}" style="background:{bg}">'
        '<tr><td class="couter" align="center" style="padding:24px 12px">'
        '<!--[if mso]><table role="presentation" width="{w}" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:{w}px">'
        '<tr><td bgcolor="{s}" style="background:{s};border:1px solid {l};border-radius:8px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{body}</table></td></tr>'
        '{foot}</table><!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>'
    ).format(title=esc(ctx.calm_subject), css=CALM_CSS, bg=C_BG, pre=esc(ctx.preheader), sp="&zwnj;&nbsp;" * 60, w=width,
             s=C_SURFACE, l=C_LINE, body=body, foot=calm_footer(ctx))
    return html, rendered


def build_preheader_calm(ctx):
    """The inbox preview: counts, the error code, the retry verdict and the owner, in that order."""
    ev, profile = calm_evidence(ctx), recipe_profile(ctx)
    failed = failed_count(ctx)
    parts = []
    if failed:
        parts.append("{} of {} records failed".format(fmt_int(failed), fmt_int(ctx.total)) if ctx.total
                     else plural(failed, "record") + " failed")
    else:
        parts.append(category_info(ctx.category, ctx.rules)[0])
    if ev["codes"]:
        parts.append(ev["codes"][0][0])
    parts.append(calm_retry(ctx)[0].lower())
    if profile["owner"]:
        parts.append("owner: " + profile["owner"])
    text = " · ".join(parts)
    return clip(text[:1].upper() + text[1:], 150)


def build_text_calm(ctx):
    """The plain-text body in the calm email's order."""
    profile, ev = recipe_profile(ctx), calm_evidence(ctx)
    label, _ = category_info(ctx.category, ctx.rules)
    lines = [" · ".join(x for x in (ctx.env["label"].upper(), label, ctx.sev["label"] + " priority") if x),
             calm_headline(ctx), "Recipe: " + ctx.recipe_name]
    outcome = calm_outcome(ctx)
    if outcome:
        lines.append(outcome)
    lines.append("")
    if ev["codes"]:
        lines.append("Error: " + ", ".join("{} ({} {})".format(c, n, ev["scope"]) if n and ev["scope"] else c
                                           for c, n in ev["codes"]))
        if ev["meaning"]:
            lines.append("Meaning: " + ev["meaning"])
        if ev["sample"]:
            lines.append("Example: " + ev["sample"])
    else:
        lines.append("Error: " + (clip(ctx.details["headline"] if failed_count(ctx) else ctx.error_plain, 1500) or "(none)"))
    step = failed_step(ctx)
    if step:
        lines.append("Failed step: " + step)
    lines.append("")
    counts, _ = calm_counts(ctx)
    head, why = calm_retry(ctx)
    for key, value in (("Records", counts), ("Impact", profile["impact"]), ("Auto retry", head + (" - " + why if why else "")),
                       ("Owner", calm_owner(profile)), ("Occurred", calm_when(ctx))):
        if value:
            lines.append("{}: {}".format(key, value))
    lines.append("Next step: " + calm_next_step(ctx))
    lines.append("")
    primary, secondary = calm_links(ctx)
    for label_, url in ([primary] if primary else []) + secondary:
        lines.append("{}: {}".format(label_, url))
    history = calm_recurrence(ctx)
    if history:
        lines += ["", "History: " + history]
    title, causes, checks = calm_story(ctx, ev)
    if causes or checks:
        lines += ["", title + ":"]
        lines.extend("  - " + c.replace("`", "") for c in causes)
        lines.extend("  {}. {}".format(i + 1, x.replace("`", "")) for i, x in enumerate(checks))
    if ctx.rows:
        lines += ["", "Failed records: {}".format(ctx.rec["count"])]
    lines += ["", "Technical details"]
    if ctx.recipe_url:
        lines.append("Recipe: {} ({})".format(ctx.recipe_name, ctx.recipe_url))
    if ctx.job_handle or ctx.master:
        lines.append("Job: " + (ctx.job_handle or ctx.master))
    lines.append("Reference: #{} · {}".format(ctx.signature, ctx.category))
    return "\n".join(lines)


# --------------------------------------------------------------------- old look

OLD_HTML = """<!DOCTYPE html>
<html lang="en">

<head>
    <meta charset="UTF-8" />
    <title>Workato Alerts</title>
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta name="color-scheme" content="light" />
    <meta name="supported-color-schemes" content="light" />
    <style>
        body {
            margin: 0;
            padding: 24px 16px;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;
            background-color: #ffffff;
            color: #1f2933;
        }

        .frame {
            box-sizing: border-box;
            width: 100%;
            max-width: 956px;
            margin: 0 auto;
            background-color: __ENV_COLOR__;
            border-radius: 20px;
            padding: 18px;
        }

        .container {
            width: 100%;
            max-width: 920px;
            margin: 0 auto;
            background: #ffffff;
            border-radius: 20px;
            overflow: hidden;
            box-shadow: 0 1px 4px rgba(0, 0, 0, 0.08);
        }

        .accent-bar {
            height: 6px;
            line-height: 6px;
            font-size: 0;
            background-color: #__COLOR__;
        }

        .content {
            padding: 32px 32px 8px;
        }

        .logo-row td {
            padding-bottom: 24px;
        }

        .eyebrow {
            font-size: 12px;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: #6b7280;
            margin: 0 0 6px;
        }

        .recipe-name {
            font-size: 18px;
            font-weight: 700;
            color: #111827;
            margin: 0 0 20px;
            line-height: 1.35;
            padding-bottom: 16px;
            border-bottom: 1px solid #eef0f2;
            word-wrap: break-word;
        }

        .greeting {
            font-size: 15px;
            margin: 0 0 12px;
        }

        .lede {
            font-size: 15px;
            line-height: 1.6;
            color: #374151;
            margin: 0 0 20px;
            word-wrap: break-word;
        }

        .alert-box {
            background-color: #__COLOR__;
            border-left: 4px solid #b91c1c;
            border-radius: 6px;
            padding: 16px 18px;
            margin: 0 0 24px;
            word-wrap: break-word;
        }

        .alert-label {
            display: block;
            font-size: 12px;
            font-weight: 800;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            color: #1f2933;
            margin: 0 0 8px;
        }

        .alert-message {
            font-size: 14px;
            font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
            color: #1f2933;
            line-height: 1.5;
            margin: 0;
            word-wrap: break-word;
        }

        .table-scroll {
            width: 100%;
            overflow-x: auto;
            margin: 0 0 8px;
        }

        table {
            width: 100%;
            border-collapse: collapse;
            table-layout: auto;
        }

        th,
        td {
            text-align: left;
            word-wrap: break-word;
            padding: 8px 10px;
            font-size: 13px;
        }

        th {
            width: 140px;
            background-color: #f3f4f6;
            color: #374151;
            font-weight: 600;
            border-bottom: 1px solid #e5e7eb;
        }

        td {
            border-bottom: 1px solid #eef0f2;
            color: #1f2933;
        }

        .error-details2,
        .tech-error-details {
            background-color: #f9fafb;
            border: 1px solid #eef0f2;
            border-left: 3px solid __ENV_COLOR__;
            border-radius: 6px;
            padding: 16px 18px;
            margin: 0;
            word-wrap: break-word;
            font-size: 13px;
            line-height: 1.6;
            max-width: 100%;
        }

        .tech-error-details table,
        .error-details2 table {
            width: auto;
        }

        .tech-error-details th,
        .error-details2 th {
            background-color: transparent;
            border-bottom: none;
            padding: 4px 10px 4px 0;
        }

        .tech-error-details td,
        .error-details2 td {
            border-bottom: none;
            padding: 4px 0;
        }

        .btn-row {
            margin: 0 0 2px;
        }

        .btn-table {
            width: auto;
        }

        .btn {
            display: inline-block;
            background-color: #eef2ff;
            color: #000 !important;
            padding: 1px 1px;
            text-decoration: none;
            border-radius: 6px;
            font-size: 13px;
            font-weight: 700;
        }

        .footer {
            background-color: #f9fafb;
            padding: 24px;
            text-align: center;
        }

        .footer-team {
            font-size: 14px;
            font-weight: 700;
            color: #4A154B;
            margin: 10px 0 14px;
        }

        .footer-links {
            font-size: 12px;
            margin: 0;
        }

        .footer-links a {
            color: rgba(20, 20, 20, 0.55);
            text-decoration: none;
            margin: 0 4px;
        }

        .footer-bottom {
            font-size: 11px;
            color: #9ca3af;
            margin: 16px 0 0;
        }

        .preheader {
            display: none;
            visibility: hidden;
            opacity: 0;
            color: transparent;
            height: 0;
            width: 0;
            overflow: hidden;
            mso-hide: all;
        }

        @media only screen and (max-width: 480px) {
            body {
                padding: 12px;
            }

            .frame {
                border-radius: 14px;
                padding: 10px;
            }

            .container {
                border-radius: 14px;
            }

            .content {
                padding: 20px 20px 4px;
            }

            .btn-row td {
                text-align: center !important;
            }
        }
    </style>
</head>

<body>
    <div class="preheader">
        Error in __RECIPE__: __PREHEADER_ERROR__
        &zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;
    </div>
    <div class="frame">
    <div class="container">
        <div class="accent-bar">&nbsp;</div>

        <div class="content">

            <table role="presentation" class="logo-row" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                    <td align="left">
                        <img src="__LOGO_URL__" alt="Coursera" height="40" style="height: 40px; width: auto; display: inline-block; border: 0;">
                    </td>
                </tr>
            </table>

            <p class="eyebrow">Recipe error alert</p>
            <p class="recipe-name">__RECIPE__</p>

            <p class="greeting">Hi Team,</p>
            <p class="lede">__MAIL_MSG__</p>

            <div class="alert-box">
                <span class="alert-label">Error message</span>
                <p class="alert-message">__ERROR__</p>
            </div>

            <div class="table-scroll">
                __DOCUMENT__
            </div>

            <table role="presentation" class="btn-row" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                    <td align="left" style="text-align: left;">
                        <table role="presentation" class="btn-table" cellpadding="0" cellspacing="0" border="0">
                            <tr>
                                <td align="center" style="border-radius: 6px; background-color: #eef2ff;">
                                    <a href="__JOB_URL__" target="_blank" class="btn">View Job Details &rarr;</a>
                                </td>
                            </tr>
                        </table>
                    </td>
                </tr>
            </table>
        </div>

        <div class="footer">
            <img src="__TEAM_LOGO_URL__" alt="IIS Team" height="36" style="height: 36px; width: auto; border: 0;">
            <p class="footer-team">__TEAM_NAME__</p>
            <p class="footer-links">
                <a href="mailto:__ALERT_EMAIL__?subject=Error%20in%20recipe%20__RECIPE_Q__&amp;body=Hi%20IT%20Integrations%20Team,">Email</a>
                &middot;
                <a href="__SERVICE_NOW_URL__">Service Now</a>
                &middot;
                <a href="__SLACK_URL__">Slack</a>
                &middot;
                <a href="https://coursera.atlassian.net/wiki/spaces/MUL/pages/2573336865/Team+Charter">Team Charter</a>
            </p>
            <p class="footer-bottom">This is an automated alert from Workato integration monitoring.</p>
        </div>
    </div>
    </div>
</body>

</html>
"""

OLD_TABLE_STYLE = """<style>
.table {width:100%; border:1px solid #CCCCCC; border-collapse:collapse; font-size:11px; border-radius:5px; overflow:hidden;}
.header {background-color:#F2F2F2; color:black; border: 0.1px solid #CCCCCC; text-align:center; border-collapse:collapse;}
.cell {text-align:center;  border: 0.1px solid #CCCCCC; border-collapse:collapse;}
.technical-details-table {width:100%; font-size:14px;}
</style>
"""


def old_colors(priority_raw, env_raw):
    """The current recipe's priority / color / env_color formulas."""
    p = text_of(priority_raw).strip().upper()
    if p == "CRITICAL":
        emoji, color = "🚨 ", "ff5c33"
    elif p == "HIGH":
        emoji, color = "❗ ", "ffc299"
    else:
        emoji, color = "⚠️ ", "E6F0FA"
    e = text_of(env_raw).strip().upper()
    env_color = "#D1FAE5" if e == "DEV" else ("#EEF1F4" if e == "PROD" else "#FFF8E1")
    return emoji, color, env_color


def titleize(text):
    """Ruby's String#titleize, as the old recipe applied it to the column names."""
    words = re.sub(r"([a-z\d])([A-Z])", r"\1_\2", re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", text_of(text)))
    words = words.replace("-", "_").lower()
    words = re.sub(r"_id$", "", words)
    words = re.sub(r"[_\s]+", " ", words).strip()
    return re.sub(r"\b('?[a-z])", lambda m: m.group(1).upper(), words)


def old_document(ctx):
    """moustache_template.md, filled in the way Workato's moustache step fills it."""
    out = [OLD_TABLE_STYLE]
    present = {c["i"]: c for c in ctx.cols}
    if 1 in present:
        out.append('<table class="table">\n  <tr>\n')
        for i in range(1, 6):
            if i in present:
                width = present[i]["width"]
                style = ' style="width:{}%"'.format(width) if width else ""
                out.append('    <th class="header" {}>{}</th>\n'.format(style.strip(), esc(titleize(present[i]["name"]))))
        out.append("  </tr>\n")
        for row in ctx.rows:
            out.append("  <tr>\n")
            for i in range(1, 6):
                if i not in present:
                    continue
                cell = row[i]
                style = ("font-weight:bold;" if cell["bold"] else "") + (
                    "color: {};".format(esc(cell["color"])) if cell["color"] else "")
                value = esc(cell["value"])
                if cell["url"]:
                    value = '<a href="{}">{}</a>'.format(esc(cell["url"]), value)
                out.append('    <td class="cell" style="{}">{}</td>\n'.format(style, value))
            out.append("  </tr>\n")
        out.append("</table>\n")
    rows = []
    for label, value in (("Source System", ctx.source), ("Target System", ctx.target),
                         ("Source Object", ctx.source_obj), ("Target Object", ctx.target_obj),
                         ("Errored App", ctx.errored_app)):
        if value:
            rows.append("<tr><th>{}</th><td>: {}</td></tr>".format(label, esc(value)))
    if ctx.errored_action:
        rows.append("<tr><th>Errored Action</th><td>: {}{}</td></tr>".format(
            "Line {}: ".format(esc(ctx.step)) if ctx.step else "", esc(ctx.errored_action)))
    rows.append("<tr><th>Error Time</th><td>: {}</td></tr>".format(esc(ctx.old_error_time)))
    if ctx.retry_count is not None and text_of(ctx.inp.get("retry_count")).strip():
        rows.append("<tr><th>Retry Count</th><td>: {}</td></tr>".format(esc(text_of(ctx.inp.get("retry_count")).strip())))
    if ctx.error_file_url:
        rows.append('<tr><th>Error File</th><td>: <a href="{}" target="_blank">View Error File</a></td></tr>'.format(
            esc(ctx.error_file_url)))
    out.append('\n<div class="tech-error-details">\n  <h4 style="text-align:left;">Technical Details</h4>\n'
               '  <table class="technical-details-table">\n    {}\n  </table>\n</div>'.format("\n    ".join(rows)))
    return "".join(out)


def old_error_time(now, given):
    if given:
        return given
    hour = now.hour % 12 or 12
    return "{}, {:02d} {} {} {}:{:02d}{} {}".format(now.strftime("%A"), now.day, now.strftime("%B"), now.year, hour,
                                                    now.minute, "AM" if now.hour < 12 else "PM", tz_label(now))


def render_old(ctx):
    cfg = ctx.cfg
    _, color, env_color = old_colors(ctx.priority_raw, cfg["env"])
    mail_msg = sanitize_html(ctx.mail_msg) if ctx.mail_msg else (
        "We've identified some exceptions occurring in the <b>{}</b> recipe. Kindly review the details provided below."
        .format(esc(ctx.recipe_name)))
    replacements = (
        ("__ENV_COLOR__", env_color), ("__COLOR__", color),
        ("__PREHEADER_ERROR__", esc(clip(ctx.error_plain, 200))),
        ("__RECIPE_Q__", urllib_parse.quote(ctx.recipe_name)), ("__RECIPE__", esc(ctx.recipe_name)),
        ("__MAIL_MSG__", mail_msg), ("__ERROR__", sanitize_html(ctx.error_raw)),
        ("__DOCUMENT__", old_document(ctx)), ("__JOB_URL__", esc(ctx.job_url)),
        ("__LOGO_URL__", esc(cfg["logo_url"])), ("__TEAM_LOGO_URL__", esc(cfg["team_logo_url"])),
        ("__TEAM_NAME__", esc(cfg["team_name"])), ("__ALERT_EMAIL__", esc(cfg["alert_email"])),
        ("__SERVICE_NOW_URL__", esc(cfg["servicenow_url"])), ("__SLACK_URL__", esc(cfg["slack_url"])),
    )
    html = OLD_HTML
    for token, value in replacements:
        html = html.replace(token, value)
    return html


# ------------------------------------------------------------- subject and text


def build_subject(ctx, look):
    if look == "old":
        emoji, _, _ = old_colors(ctx.priority_raw, ctx.cfg["env"])
        env = " ".join(w.capitalize() for w in re.split(r"[_\s]+", ctx.cfg["env"]) if w)
        return re.sub(r"\s{2,}", " ", "{}{} | {}".format(emoji, env, ctx.subject_in)).strip()
    label, icon = category_info(ctx.category, ctx.rules)
    h = ctx.history
    occurrence, recurring = "", ""
    if h and h["same"]:
        occurrence = "{}× in 7d".format(h["week_total"]) if h["week_total"] >= 2 else ordinal(h["occurrence"]) + " in {}d".format(h["days"])
        recurring = " · 🔁 " + occurrence
    env = " ".join(w.capitalize() for w in re.split(r"[_\s]+", ctx.cfg["env"]) if w)
    values = {"emoji": ctx.sev["emoji"], "env": env, "ENV": env.upper(), "subject": ctx.subject_in,
              "recipe": ctx.recipe_name, "priority": ctx.sev["label"], "PRIORITY": ctx.sev["label"].upper(),
              "category": label, "category_icon": icon, "occurrence": occurrence, "recurring": recurring,
              "failed": fmt_int(ctx.failed) if ctx.failed is not None else "",
              "total": fmt_int(ctx.total) if ctx.total is not None else "", "signature": ctx.signature}
    template = ctx.cfg["subject_format"]
    if look == "calm":
        # [PROD][Action required] 57 Customer Pulse records failed to sync to SFDC Enterprise. A subject_format the recipe
        # set itself still wins, and may use {headline} {state} {owner} too.
        if ctx.repeat["enqueued"]:
            state = "Retrying"
        elif ctx.repeat["attempted"] or retry_status(ctx)[2] == "Retry failed again":
            state = "Retry failed"
        else:
            state = "Action required"
        values.update({"headline": calm_headline(ctx), "state": state, "owner": recipe_profile(ctx)["owner"]})
        if template == SUBJECT_FORMAT:
            template = CALM_SUBJECT
    subject = fill(template, values)
    if look == "calm":
        subject = re.sub(r"\[\s*\]", "", subject)            # no env: "[][Action required]" -> "[Action required]"
    subject = re.sub(r"\s{2,}", " ", subject).strip()
    subject = re.sub(r"^\|\s*|\s*\|\s*\|", " | ", subject).strip(" |")
    return subject or ctx.subject_in


def build_preheader(ctx):
    label, _ = category_info(ctx.category, ctx.rules)
    headline = plain(ctx.story["headline"])
    parts = [headline] + ([] if label.lower() in headline.lower() else [label])
    h = ctx.history
    if h:
        parts.append("{}× this week".format(h["week_total"]) if h["same"] else "first in {} days".format(h["days"]))
    return clip(" · ".join(p for p in parts if p), 150)


def build_text(ctx):
    s, lines = ctx.story, []
    lines.append("[{}] Recipe error alert{}".format(ctx.sev["label"].upper(),
                                                    " ({})".format(ctx.env["label"]) if ctx.env["label"] else ""))
    lines.append(ctx.recipe_name)
    lines.append(plain(s["headline"]))
    state, _, head, detail = retry_status(ctx)
    lines.append("Retry: {} - {}".format(head, detail))
    lines.append("")
    story_on = "story" in ctx.sections or (ctx.cfg["look"] == "calm" and "story" in getattr(ctx, "calm_parts", []))
    if story_on:                                    # user, 2026-12-07: the text follows the html (AI off or hidden: left out)
        lines.append("In plain words: " + s["functional"].replace("`", ""))
        lines.append("Under the hood: " + s["technical"].replace("`", ""))
    d = ctx.decision
    if d["source"] not in NO_DECISION:
        lines.append("Reprocessable: {} ({}){}".format("yes" if d["reprocessable"] else "no", d["source"],
                                                       " - " + d["reason"] if d["reason"] else ""))
    if ctx.repeat["enqueued"]:
        lines.append("Auto-retry: queued{}".format(" as " + ctx.repeat["job_id"] if ctx.repeat["job_id"] else ""))
    elif ctx.repeat["attempted"]:
        lines.append("Auto-retry: failed - " + ctx.repeat["error"])
    if s["causes"] and story_on:
        lines.append("")
        lines.append("Likely cause:")
        lines.extend("  - " + c.replace("`", "") for c in s["causes"])
    if s["steps"] and story_on:
        lines.append("")
        lines.append("Next steps:")
        lines.extend("  {}. {}".format(i + 1, x.replace("`", "")) for i, x in enumerate(s["steps"]))
    if ctx.signals and "signals" in ctx.sections:
        lines.append("")
        lines.append("Signals:")
        lines.extend("  - " + plain(x["html"]) for x in ctx.signals)
    lines.append("")
    lines.append("Error message:")
    lines.append(clip(ctx.error_plain, 1500) or "(none)")
    if ctx.rows:
        lines.append("")
        lines.append("Failed records: {}".format(ctx.rec["count"]))
    lines.append("")
    if ctx.job_url:
        lines.append("View job: " + ctx.job_url)
    if ctx.recipe_url:
        lines.append("Open recipe: " + ctx.recipe_url)
    if ctx.error_file_url:
        lines.append("Error file: " + ctx.error_file_url)
    return "\n".join(lines)


# ---------------------------------------------------------- scheduled runs: summary and repeat
#
# The two scheduler recipes call the error recipe with run_mode, and this step does their whole job (user, 2026-12-01):
#
#   summary  'Email Notification Summary- SCH' (daily). Replaces the SCH's grouping and 'Email Notification Summary - Func'.
#            Reads the error log rows that were logged but never emailed (Status Created, or Failed Again on a deferred call),
#            groups them like the old SCH (recipient + recipe + frequency + error limit + systems + objects; a blank frequency
#            counts as 7 days and a blank limit as 20), and a group is due when it has MORE than its error limit or its
#            oldest row is older than its frequency in days. Every due group of one recipient goes into ONE summary email
#            (output `emails`, one item per recipient; the recipe sends each). The rows it covers are set to Notified.
#   repeat   'Failure Jobs Repeater - SCH' (every 3 hours). Reruns the jobs of rows with Reprocess_Flag true, a Reprocess
#            Count below repeat_max_count (3) and a Status that is not Reprocessed / Notified, logged in the last
#            repeat_max_age_days (3: an old flag must not rerun a job from months ago), at most repeat_limit (10) per run,
#            through POST /api/recipes/:id/repeat_jobs. A rerun row becomes Reprocessed with its count + 1; a refused rerun
#            only adds 1 to its count, so it is tried at most repeat_max_count times and then left to the summary.
#
# Neither mode writes a new error row or calls Azure. dry_run = yes builds everything and changes nothing (no row is marked,
# no job is rerun). In both modes html stays empty, so the recipe's own "if html, send" step sends nothing.

TABLE_COLUMN_NAMES = dict(TABLE_ROW_KEYS + ALERT_COLUMNS)
REPEAT_OK = ("enqueued", "queued", "success", "succeeded", "ok", "repeated")
SUMMARY_SUBJECT = "{env} | Error summary · {errors} in {recipes}"
SUMMARY_WIDTH = 760
SUMMARY_SPARK_DAYS = 14

# The summary's own colours: violet and indigo on a lilac page, so it is never mistaken for an error alert (blue and grey,
# or the severity colours). Amber marks a recipe that went over its error limit.
S_PAGE, S_CARD, S_INK, S_TEXT, S_MUTED = "#F3F0FB", "#FFFFFF", "#1E1B4B", "#3F3D56", "#6B7280"
S_DEEP, S_PRIMARY, S_ACCENT, S_SOFT, S_LINE = "#3B0764", "#6D28D9", "#8B5CF6", "#F5F3FF", "#DDD6FE"
S_HEAD_TEXT, S_HEAD_SUB = "#FFFFFF", "#E9D5FF"
S_AMBER, S_AMBER_SOFT, S_AMBER_LINE = "#B45309", "#FFFBEB", "#FDE68A"
S_ROW_LINE = "#EEEAF7"
SUMMARY_CSS = """
body{margin:0;padding:0;-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}
table{border-collapse:collapse;mso-table-lspace:0;mso-table-rspace:0}
img{border:0;outline:none;text-decoration:none}
a{color:#6D28D9}
@media only screen and (max-width:640px){
 .spx{padding-left:16px!important;padding-right:16px!important}
 .souter{padding:10px 4px!important}
 .sstack{display:block!important;width:100%!important;box-sizing:border-box}
 .stitle{font-size:22px!important}
 .shide{display:none!important}
}
"""


def col(cfg, key):
    """The error log column for a TABLE_ROW_KEYS key (config_json "table_columns" can rename it)."""
    return table_column(cfg, key, TABLE_COLUMN_NAMES[key])


def table_records(body):
    """[(record_id, fields)] from a query answer: the real API's arrays (decode_records) or a list of objects."""
    data = body.get("data") if isinstance(body, dict) else None
    if isinstance(data, list) and data and all(isinstance(d, dict) for d in data):
        out = []
        for item in data:
            doc = item.get("document")
            if isinstance(doc, list):
                doc = {d.get("field_name"): d.get("value") for d in doc if isinstance(d, dict)}
            if not isinstance(doc, dict):
                doc = {k: v for k, v in item.items() if not text_of(k).startswith("$")}
            out.append((text_of(first(item, "$record_id", "record_id", "id")).strip(), doc))
        return out
    return decode_records(body)


def query_records(cfg, where, deadline, max_rows, newest_first=True):
    """Every error log record that matches `where`, 200 a page. -> (records, cut): cut is True when max_rows stopped the
    reading before the end. If the API refuses the `order` the rows are read without it."""
    base = [col(cfg, key) for key, _ in TABLE_ROW_KEYS]
    columns = base + [col(cfg, key) for key, _ in ALERT_COLUMNS]
    wanted_order = {"by": "$created_at", "direction": "desc" if newest_first else "asc"}
    # what to give up, in turn, when the API refuses the first page: the order, then the Slack columns (not added yet)
    older = columns[:-1]                                       # without the newest Slack column
    retries = [(columns, None), (older, wanted_order), (older, None), (base, wanted_order), (base, None)]
    order = wanted_order
    out, token = [], None
    while True:
        payload = {"select": columns, "where": where, "limit": 200}
        if order:
            payload["order"] = order
        if token:
            payload["continuation_token"] = token
        try:
            body = table_call(cfg, "POST", "query", payload, deadline)
        except FetchError as exc:
            if retries and not token and re.search(r" 4(00|22): ", str(exc)):
                columns, order = retries.pop(0)
                continue
            raise
        out.extend(table_records(body))
        token = body.get("continuation_token") if isinstance(body, dict) else None
        if not token or len(out) >= max_rows:
            return out[:max_rows], bool(token)


def read_log(cfg, where, deadline, max_rows, newest_first=True):
    """The error log rows for a scheduled run. history_rows_json (or --history-csv locally) stands in for the table: then
    the rows are filtered here and nothing is written (writes_off)."""
    given = cfg["history_rows_json"]
    if given:
        rows = load_rows_json(given)
        if rows is None:
            raise FetchError("history_rows_json is not a JSON list of rows")
        return [(text_of(first(r, "$record_id", "record_id", "id") or "").strip(), r) for r in rows], False
    return query_records(cfg, where, deadline, max_rows, newest_first)


def writes_off(cfg):
    """dry_run, or a run on given rows (a test): nothing is marked and no job is rerun."""
    return bool(cfg["dry_run"] or cfg["history_rows_json"])


def log_record(cfg, rid, doc, tz):
    """One error log record in the shape the summary and the repeat read."""
    def get(key):
        return doc.get(col(cfg, key))
    ts = parse_dt(get("error_timestamp"), tz)
    day = parse_date(get("date")) or (ts.date() if ts else None)
    return {"record_id": rid, "date": day, "ts": ts, "status": text_of(get("status")).strip(),
            "recipe_name": text_of(get("recipe_name")).strip() or "Unnamed recipe",
            "recipe_id": re.sub(r"\D", "", text_of(get("recipe_id"))), "message": text_of(get("error_message")),
            "frequency": to_int(get("frequency")), "error_limit": to_int(get("error_limit")),
            "email": text_of(get("email")).strip(), "source": text_of(get("source_system")).strip(),
            "target": text_of(get("target_system")).strip(), "source_obj": text_of(get("source_object")).strip(),
            "target_obj": text_of(get("target_object")).strip(), "job_url": safe_url(get("job_url")),
            "job_id": text_of(get("job_id")).strip(), "master": text_of(get("master_job_id")).strip(),
            "flag": truthy(get("reprocess_flag")), "count": to_int(get("reprocess_count")),
            "file_url": safe_url(get("error_file_sharable_url")), "file_expires": to_int(get("sharable_link_expires_on")),
            "channel": text_of(get("alert_slack_channel")).strip(), "jira_ok": truthy(get("alert_jira")),
            "jira_users": text_of(get("alert_jira_users")).strip(),
            "fp": fingerprint_text(get("error_message"))}


INLINE_TOTAL = re.compile(r"total\s+records?\s*:\s*(\d[\d,]*)", re.I)
INLINE_FAILED = re.compile(r"(?:failed\s+records?|records?\s+failed)\s*:\s*(\d[\d,]*)", re.I)
INLINE_OBJECT = re.compile(r"\bobject\s*:\s*([A-Za-z][\w.]*)", re.I)


def batch_numbers(message):
    """(failed, total, object) of a batch error: its 'Label : value' lines, or the same facts on one line
    ('Object:Lead Total Records: 2630 Failed Records: 14'). None where the message does not say."""
    metrics = parse_details(message)["metrics"]
    text = plain(message)
    failed, total = metrics.get("failed"), metrics.get("total")
    if failed is None and INLINE_FAILED.search(text):
        failed = to_int(INLINE_FAILED.search(text).group(1))
    if total is None and INLINE_TOTAL.search(text):
        total = to_int(INLINE_TOTAL.search(text).group(1))
    obj = INLINE_OBJECT.search(text)
    return failed, total, obj.group(1) if obj else None


def run_numbers(rec):
    """'Lead · 14 of 2,630 records failed' from a batch error's own numbers, or ''."""
    failed, total, obj = batch_numbers(rec["message"])
    if failed is None:
        return ""
    text = "{} of {} records failed".format(fmt_int(failed), fmt_int(total)) if total else plural(failed, "record") + " failed"
    return "{} · {}".format(obj, text) if obj else text


def logged_at(rec, now):
    """When the error was logged: its timestamp, else the start of its date, else now."""
    if rec["ts"]:
        return rec["ts"]
    if rec["date"]:
        return datetime(rec["date"].year, rec["date"].month, rec["date"].day, tzinfo=now.tzinfo)
    return now


def status_list(cfg):
    return [s.strip() for s in re.split(r"[,;|]", cfg["summary_statuses"]) if s.strip()] or ["Created"]


def is_waiting(rec, statuses):
    """Logged and never emailed. A Failed Again row was emailed at once, unless its caller deferred it (frequency or error
    limit set): only that one still waits for the summary."""
    status = rec["status"].lower()
    if status not in statuses:
        return False
    if status == "failed again":
        return rec["frequency"] is not None or rec["error_limit"] is not None
    return True


def summary_groups(cfg, recs, inp, now):
    """The waiting rows grouped like the old SCH, each with its numbers and whether it is due."""
    fallback = cfg["summary_to"] or text_of(inp.get("to_email_address")).strip() or cfg["alert_email"]
    groups = {}
    for r in recs:
        to = cfg["summary_to"] or r["email"] or fallback
        freq = r["frequency"] if r["frequency"] is not None else cfg["summary_default_frequency"]
        limit = r["error_limit"] if r["error_limit"] is not None else cfg["summary_default_error_limit"]
        key = (to.lower(), r["recipe_name"].lower(), freq, limit, r["source"].lower(), r["target"].lower(),
               r["source_obj"].lower(), r["target_obj"].lower())
        group = groups.get(key)
        if group is None:
            group = groups[key] = {"to": to, "recipe_name": r["recipe_name"], "frequency": max(1, freq),
                                   "error_limit": limit, "source": r["source"], "target": r["target"],
                                   "source_obj": r["source_obj"], "target_obj": r["target_obj"], "rows": []}
        group["rows"].append(r)
    out = []
    for g in groups.values():
        g["rows"].sort(key=lambda r: logged_at(r, now), reverse=True)            # newest first
        g["count"] = len(g["rows"])
        g["newest"], g["oldest"] = logged_at(g["rows"][0], now), logged_at(g["rows"][-1], now)
        ids = Counter(r["recipe_id"] for r in g["rows"] if r["recipe_id"])
        g["recipe_id"] = ids.most_common(1)[0][0] if ids else ""
        g["over"] = g["count"] > g["error_limit"]
        g["late"] = g["oldest"] < now - timedelta(days=g["frequency"])
        g["due"] = bool(cfg["summary_send_all"] or g["over"] or g["late"])
        g["due_on"] = g["oldest"] + timedelta(days=g["frequency"])
        g["age_days"] = max(0, (now - g["oldest"]).days)
        out.append(g)
    out.sort(key=lambda g: (-g["count"], g["recipe_name"].lower()))
    return out


def by_recipe(groups, now):
    """The groups of one recipe as one card: the due rule is per group (as the old SCH), the email shows a recipe once.
    A card keeps its groups in `parts`; its numbers are the sums, its rows newest first."""
    cards = {}
    for g in groups:
        card = cards.get(g["recipe_name"].lower())
        if card is None:
            card = cards[g["recipe_name"].lower()] = {"recipe_name": g["recipe_name"], "recipe_id": g["recipe_id"],
                                                      "parts": [], "rows": []}
        card["parts"].append(g)
        card["rows"].extend(g["rows"])
        card["recipe_id"] = card["recipe_id"] or g["recipe_id"]
    out = []
    for card in cards.values():
        parts = card["parts"]
        card["rows"].sort(key=lambda r: logged_at(r, now), reverse=True)
        card["count"] = len(card["rows"])
        card["oldest"], card["newest"] = min(p["oldest"] for p in parts), max(p["newest"] for p in parts)
        card["over"], card["late"] = any(p["over"] for p in parts), any(p["late"] for p in parts)
        card["due_on"] = min(p["due_on"] for p in parts)
        card["errors_left"] = min(max(1, p["error_limit"] - p["count"] + 1) for p in parts)
        out.append(card)
    out.sort(key=lambda c: (-c["count"], c["recipe_name"].lower()))
    return out


def summary_reason(card, now):
    """Why the recipe is in this summary, in a few words."""
    over = [p for p in card["parts"] if p["over"]]
    if over:
        return "Over the limit · {} of {}".format(fmt_int(over[0]["count"]), fmt_int(over[0]["error_limit"]))
    late = sorted((p for p in card["parts"] if p["late"]), key=lambda p: p["oldest"])
    if late:
        return "{}-day summary · oldest {} old".format(late[0]["frequency"], plural(max(0, (now - late[0]["oldest"]).days),
                                                                                      "day"))
    return "Sent on request"


# --------------------------------------------------------------- the summary email


def s_pill(text, fg, bg, line):
    return ('<span style="display:inline-block;margin:0 6px 6px 0;padding:3px 10px;border-radius:999px;background:{};'
            'color:{};border:1px solid {};font:600 12px/1.5 {};white-space:nowrap">{}</span>').format(bg, fg, line, FONT, text)


def s_button(label, url, solid=False):
    if not safe_url(url):
        return ""
    bg, fg, line = (S_PRIMARY, "#FFFFFF", S_PRIMARY) if solid else ("#FFFFFF", S_PRIMARY, S_LINE)
    return ('<a href="{}" target="_blank" style="display:inline-block;margin:0 8px 8px 0;padding:8px 14px;background:{};'
            'border:1px solid {};border-radius:8px;font:600 13px/1.2 {};color:{};text-decoration:none">{}</a>').format(
        esc(url), bg, line, FONT, fg, label)


def s_tiles(tiles):
    cells = "".join(
        '<td class="sstack" width="25%" valign="top" style="padding:0 5px 10px">'
        '<div style="background:{soft};border:1px solid {line};border-radius:12px;padding:12px 14px">'
        '<div style="font:700 10px/1.3 {f};letter-spacing:.08em;text-transform:uppercase;color:{p}">{label}</div>'
        '<div style="font:800 24px/1.25 {f};color:{color};margin-top:4px;white-space:nowrap">{value}</div>'
        '<div style="font:12px/1.4 {f};color:{m};margin-top:2px">{sub}</div></div></td>'.format(
            soft=S_SOFT, line=S_LINE, f=FONT, p=S_PRIMARY, label=esc(label), color=color or S_INK, value=esc(value),
            m=S_MUTED, sub=esc(sub)) for label, value, sub, color in tiles)
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{}</tr></table>'
            .format(cells))


def s_spark(g, today):
    """Errors a day over the last SUMMARY_SPARK_DAYS days, as small violet bars (email-safe tables)."""
    days = [today - timedelta(days=n) for n in range(SUMMARY_SPARK_DAYS - 1, -1, -1)]
    counts = Counter(r["date"] for r in g["rows"] if r["date"])
    peak = max([counts.get(d, 0) for d in days] + [1])
    earlier = sum(n for d, n in counts.items() if d < days[0])
    if not any(counts.get(d) for d in days):
        return ""                         # nothing in the window: an empty row of bars says nothing (the date pill does)
    cells = []
    for d in days:
        n = counts.get(d, 0)
        bar, colour = (max(3, int(round(28 * n / float(peak)))), S_ACCENT) if n else (2, S_LINE)
        cells.append('<td valign="bottom" style="padding:0 1px"><div title="{} {}" style="height:{}px;background:{};'
                     'font-size:0;line-height:0">&nbsp;</div></td>'.format(short_day(d), n, bar, colour))
    note = "errors a day, last {} days".format(SUMMARY_SPARK_DAYS) + (
        " · {} earlier".format(fmt_int(earlier)) if earlier else "")
    return ('<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr><td valign="bottom" width="190">'
            '<table role="presentation" width="190" cellpadding="0" cellspacing="0" border="0" style="width:190px">'
            '<tr style="height:30px">{}</tr></table></td><td valign="bottom" style="padding-left:12px;font:12px/1.4 {};'
            'color:{}">{}</td></tr></table>').format("".join(cells), FONT, S_MUTED, esc(note))


def s_common(g, rules, limit):
    """The group's most common errors (same message once its ids and numbers are taken out), with how often."""
    seen = {}
    for r in g["rows"]:
        fp = fingerprint_text(r["message"]) or "(no message)"
        entry = seen.setdefault(fp, {"n": 0, "message": r["message"]})
        entry["n"] += 1
    top = sorted(seen.values(), key=lambda e: -e["n"])[:limit]
    rows = []
    for e in top:
        label, _ = category_info(classify(e["message"], rules), rules)
        message = mask_emails(clip(plain(e["message"]) or "(no message)", 220))
        rows.append(
            '<tr><td valign="top" width="46" style="padding:6px 10px 6px 0"><span style="display:inline-block;min-width:26px;'
            'padding:2px 6px;border-radius:6px;background:{soft};border:1px solid {line};font:700 12px/1.4 {f};color:{p};'
            'text-align:center">{n}×</span></td><td valign="top" style="padding:6px 0;border-bottom:1px solid {rl}">'
            '<div style="font:700 11px/1.4 {f};letter-spacing:.04em;text-transform:uppercase;color:{m}">{label}</div>'
            '<div style="font:13px/1.5 {f};color:{t};word-break:break-word">{msg}</div></td></tr>'.format(
                soft=S_SOFT, line=S_LINE, f=FONT, p=S_PRIMARY, n=fmt_int(e["n"]), rl=S_ROW_LINE, m=S_MUTED,
                label=esc(label), t=S_TEXT, msg=esc(message)))
    if not rows:
        return ""
    more = len(seen) - len(top)
    tail = ('<div style="font:12px/1.5 {};color:{};margin-top:4px">and {} other {}</div>'.format(
        FONT, S_MUTED, fmt_int(more), "message" if more == 1 else "messages") if more > 0 else "")
    return ('<div style="font:800 12px/1.4 {f};letter-spacing:.06em;text-transform:uppercase;color:{i};margin:14px 0 2px">'
            'Most common errors</div><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
            '{rows}</table>{tail}').format(f=FONT, i=S_INK, rows="".join(rows), tail=tail)


def s_latest(g, now, limit):
    """The newest few rows of the group: when, the message, and links to the job and the error file."""
    rows = []
    common = Counter(r["fp"] for r in g["rows"]).most_common(1)[0][0] if g["rows"] else ""
    for r in g["rows"][:limit]:
        when = logged_at(r, now)
        text = run_numbers(r)
        if not text:
            text = "same error" if r["fp"] == common and len(g["rows"]) > 1 else \
                mask_emails(clip(plain(r["message"]) or "(no message)", 130))
        links = []
        if r["job_url"]:
            links.append('<a href="{}" style="color:{};text-decoration:none">job&nbsp;&#8599;</a>'.format(
                esc(r["job_url"]), S_PRIMARY))
        if r["file_url"] and not (r["file_expires"] and r["file_expires"] < now.timestamp()):
            links.append('<a href="{}" style="color:{};text-decoration:none">file&nbsp;&#8599;</a>'.format(
                esc(r["file_url"]), S_PRIMARY))
        rows.append('<tr><td valign="top" width="1%" style="padding:5px 12px 5px 0;color:{m};white-space:nowrap">{w}</td>'
                    '<td valign="top" style="padding:5px 8px 5px 0;color:{t};word-break:break-word">{msg}</td>'
                    '<td valign="top" width="1%" align="right" style="padding:5px 0;white-space:nowrap">{links}</td></tr>'.format(
                        m=S_MUTED, w=esc("{} · {}".format(short_day(when.date()), clock(when))),
                        t=S_MUTED if text == "same error" else S_TEXT, msg=esc(text), links=" &nbsp;".join(links)))
    if not rows:
        return ""
    title = "Latest" if g["count"] <= limit else "Latest {} of {}".format(limit, fmt_int(g["count"]))
    return ('<div style="font:800 12px/1.4 {f};letter-spacing:.06em;text-transform:uppercase;color:{i};margin:14px 0 2px">'
            '{title}</div><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            'style="font:13px/1.5 {f}">{rows}</table>').format(f=FONT, i=S_INK, title=esc(title), rows="".join(rows))


def s_systems(g):
    def side(system, obj):
        return " › ".join(x for x in (pretty_name(system), obj) if x)
    return " → ".join(x for x in (side(g["source"], g["source_obj"]), side(g["target"], g["target_obj"])) if x)


def card_systems(card, cfg):
    """The line under the recipe name: 'Chili Piper → SFDC Services', systems only. Off by default (summary_show_systems):
    the user found the source / object lines noise (2026-12-02). The objects are left out because a recipe's Source Object
    column often holds a value per row (a program name), which made one line per row."""
    if not cfg["summary_show_systems"]:
        return []
    routes = []
    for p in card["parts"]:
        source, target = pretty_name(p["source"]), pretty_name(p["target"])
        route = source if source == target else " → ".join(x for x in (source, target) if x)
        if route and route not in routes:
            routes.append(route)
    if len(routes) > 2:
        return routes[:2] + ["and {} more".format(plural(len(routes) - 2, "route"))]
    return routes


def s_card(g, run, recent, messages):
    """One recipe of the summary: name, count, why it is here, a 14-day bar chart, its common errors and newest rows."""
    over = g["over"]
    edge = S_AMBER if over else S_ACCENT
    url = "{}/recipes/{}".format(run["app_host"], g["recipe_id"]) if g["recipe_id"] else ""
    name = ('<a href="{}" target="_blank" style="color:{};text-decoration:none">{}</a>'.format(esc(url), S_INK, esc(g["recipe_name"]))
            if url else esc(g["recipe_name"]))
    systems = card_systems(g, run["cfg"])
    reason = summary_reason(g, run["now"])
    pills = [s_pill(esc(reason), S_AMBER, S_AMBER_SOFT, S_AMBER_LINE) if over else s_pill(esc(reason), S_PRIMARY, S_SOFT, S_LINE)]
    first_day, last_day = short_day(g["oldest"].date()), short_day(g["newest"].date())
    pills.append(s_pill(esc(first_day if first_day == last_day else "{} – {}".format(first_day, last_day)),
                        S_TEXT, "#FFFFFF", S_LINE))
    failed = [batch_numbers(r["message"])[0] for r in g["rows"]]
    failed = [n for n in failed if n is not None]
    if failed:
        pills.append(s_pill(esc("{} failed across {}".format(plural(sum(failed), "record"), plural(len(failed), "run"))),
                            S_TEXT, "#FFFFFF", S_LINE))
    again = sum(1 for r in g["rows"] if r["status"].lower() == "failed again")
    if again:
        pills.append(s_pill(esc("{} failed again after a retry".format(fmt_int(again))), S_AMBER, S_AMBER_SOFT, S_AMBER_LINE))
    buttons = s_button("Open recipe", url)
    return (
        '<tr><td class="spx" style="padding:0 32px 16px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:separate">'
        '<tr><td style="background:#FFFFFF;border:1px solid {line};border-left:5px solid {edge};border-radius:12px;'
        'padding:16px 18px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        '<td valign="top"><div style="font:800 16px/1.4 {f};color:{ink};word-break:break-word">{name}</div>'
        '{systems}</td>'
        '<td valign="top" align="right" style="padding-left:12px;white-space:nowrap">'
        '<div style="font:800 26px/1.1 {f};color:{count_color}">{count}</div>'
        '<div style="font:12px/1.4 {f};color:{m}">{errors}</div></td></tr></table>'
        '<div style="margin-top:10px;line-height:1">{pills}</div>'
        '{spark}'
        '{common}{latest}'
        '{buttons}'
        '</td></tr></table></td></tr>'
    ).format(line=S_LINE, edge=edge, f=FONT, ink=S_INK, name=name,
             systems="".join('<div style="font:13px/1.5 {};color:{};margin-top:2px">{}</div>'.format(FONT, S_MUTED, esc(x))
                             for x in systems),
             count_color=S_AMBER if over else S_PRIMARY, count=fmt_int(g["count"]), m=S_MUTED,
             errors="error" if g["count"] == 1 else "errors", pills="".join(pills),
             spark=(lambda x: '<div style="margin-top:6px">{}</div>'.format(x) if x else "")(s_spark(g, run["today"])),
             common=s_common(g, run["rules"], messages) if messages else "", latest=s_latest(g, run["now"], recent),
             buttons='<div style="margin-top:14px;line-height:1">{}</div>'.format(buttons) if buttons else "")


def s_pending(pending, run):
    """Groups that are still collecting (not due yet), one line each: they are not marked and come in a later summary."""
    if not pending:
        return ""
    rows = []
    for g in pending[:15]:
        left = g["errors_left"]
        when = "{} or after {} more {}".format(short_day(g["due_on"].date()), fmt_int(left), "error" if left == 1 else "errors")
        rows.append('<tr><td style="padding:7px 10px 7px 0;font:13px/1.5 {f};color:{t};border-bottom:1px solid {rl};'
                    'word-break:break-word">{name}</td><td align="right" style="padding:7px 10px;font:700 13px/1.5 {f};'
                    'color:{p};border-bottom:1px solid {rl};white-space:nowrap">{n}</td><td class="shide" align="right" '
                    'style="padding:7px 0;font:12px/1.5 {f};color:{m};border-bottom:1px solid {rl};white-space:nowrap">'
                    'due {w}</td></tr>'.format(f=FONT, t=S_TEXT, rl=S_ROW_LINE, name=esc(g["recipe_name"]), p=S_PRIMARY,
                                               n=fmt_int(g["count"]), m=S_MUTED, w=esc(when)))
    more = len(pending) - 15
    return (
        '<tr><td class="spx" style="padding:8px 32px 22px">'
        '<div style="background:{soft};border:1px solid {line};border-radius:12px;padding:14px 18px">'
        '<div style="font:800 12px/1.4 {f};letter-spacing:.06em;text-transform:uppercase;color:{i};margin:0 0 2px">'
        'Still collecting</div><div style="font:13px/1.5 {f};color:{m};margin:0 0 6px">Logged, not due yet: they come in a '
        'later summary.</div><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{rows}</table>'
        '{more}</div></td></tr>').format(
        soft=S_SOFT, line=S_LINE, f=FONT, i=S_INK, m=S_MUTED, rows="".join(rows),
        more='<div style="font:12px/1.5 {};color:{};margin-top:6px">and {} more</div>'.format(FONT, S_MUTED, more)
        if more > 0 else "")


def s_footer(run):
    cfg = run["cfg"]
    links = []
    if cfg["alert_email"]:
        links.append('<a href="mailto:{}" style="color:{};text-decoration:none">Email</a>'.format(esc(cfg["alert_email"]), S_PRIMARY))
    for label, key in (("ServiceNow", "servicenow_url"), ("Slack", "slack_url"), ("Team Charter", "charter_url")):
        if safe_url(cfg[key]):
            links.append('<a href="{}" target="_blank" style="color:{};text-decoration:none">{}</a>'.format(
                esc(cfg[key]), S_PRIMARY, label))
    team = ('<div style="font:700 14px/1.4 {};color:{};margin:0 0 6px">{}</div>'.format(FONT, S_DEEP, esc(cfg["team_name"]))
            if cfg["team_name"] else "")
    return ('<tr><td class="spx" bgcolor="{soft}" style="background:{soft};border-top:1px solid {line};padding:20px 32px;'
            'text-align:center">{team}<div style="font:12px/1.6 {f};color:{m}">{links}</div>'
            '<div style="font:11px/1.6 {f};color:{m};margin-top:10px">Automated error summary from Workato integration '
            'monitoring · error_v2 {v} · built {when}</div></td></tr>').format(
        soft=S_SOFT, line=S_LINE, team=team, f=FONT, m=S_MUTED, links=" &nbsp;·&nbsp; ".join(links), v=VERSION,
        when=esc(short_when(run["now"])))


def summary_subject(run, errors, recipes):
    values = {"env": run["env_title"], "ENV": run["env_title"].upper(), "errors": plural(errors, "error"),
              "recipes": plural(recipes, "recipe"), "error_count": errors, "recipe_count": recipes,
              "date": short_day(run["today"])}
    subject = fill(run["cfg"]["summary_subject_format"] or SUMMARY_SUBJECT, values)
    subject = re.sub(r"^\s*\|\s*", "", re.sub(r"\s{2,}", " ", subject)).strip()
    return subject or "Error summary"


def render_summary(run, due, pending, recent, messages):
    """The summary email for one recipient (due and pending are cards, see by_recipe). -> (html, subject, preheader, text)."""
    errors = sum(g["count"] for g in due)
    recipes = len(due)
    over = sum(1 for g in due if g["over"])
    oldest = min(g["oldest"] for g in due)
    span_from, span_to = short_day(oldest.date()), short_day(max(g["newest"] for g in due).date())
    subject = summary_subject(run, errors, recipes)
    tiles = [("Errors", fmt_int(errors), "waiting to be emailed", None),
             ("Recipes", fmt_int(recipes), "with errors", None),
             ("Over the limit", fmt_int(over), "of {}".format(plural(recipes, "recipe")), S_AMBER if over else None),
             ("Oldest", plural(max(0, (run["now"] - oldest).days), "day"), "since {}".format(span_from), None)]
    cfg = run["cfg"]
    if safe_url(cfg["logo_url"]):
        logo = '<img src="{}" alt="Coursera" height="28" style="height:28px;width:auto;display:block;border:0">'.format(
            esc(cfg["logo_url"]))
    else:
        logo = '<span style="font:800 21px/1 {};color:#FFFFFF;letter-spacing:-.02em">coursera</span>'.format(FONT)
    env = ('<span style="display:inline-block;padding:3px 10px;border-radius:999px;background:#FFFFFF;color:{};'
           'font:700 11px/1.5 {};letter-spacing:.08em">{}</span>'.format(S_DEEP, FONT, esc(run["env_label"].upper()))
           if run["env_label"] else "")
    header = (
        '<tr><td class="spx" bgcolor="{deep}" style="background:{deep};background-image:linear-gradient(135deg,{deep} 0%,'
        '{primary} 100%);padding:24px 32px 26px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        '<td valign="middle">{logo}</td><td align="right" valign="middle">{env}</td></tr></table>'
        '<div style="margin:22px 0 6px;font:700 12px/1.4 {f};letter-spacing:.14em;text-transform:uppercase;color:{sub}">'
        'Error summary · {date}</div>'
        '<div class="stitle" style="font:800 26px/1.25 {f};color:{white}">{title}</div>'
        '<div style="margin-top:8px;font:14px/1.6 {f};color:{sub}">These errors were logged without an email, because their '
        'recipes asked for a summary (every few days, or once they pass an error limit). Logged {span}.</div>'
        '</td></tr>').format(
        deep=S_DEEP, primary=S_PRIMARY, logo=logo, env=env, f=FONT, sub=S_HEAD_SUB, date=esc(short_day(run["today"])),
        white=S_HEAD_TEXT, title=esc("{} in {}".format(plural(errors, "error"), plural(recipes, "recipe"))),
        span=esc(span_from if span_from == span_to else "{} to {}".format(span_from, span_to)))
    body = header
    body += '<tr><td class="spx" style="padding:20px 27px 6px">{}</td></tr>'.format(s_tiles(tiles))
    body += ('<tr><td class="spx" style="padding:4px 32px 10px;font:800 12px/1.4 {};letter-spacing:.09em;'
             'text-transform:uppercase;color:{}">By recipe</td></tr>').format(FONT, S_MUTED)
    body += "".join(s_card(g, run, recent, messages) for g in due)
    if run["error_log"]:
        body += '<tr><td class="spx" style="padding:0 32px 18px;line-height:1">{}</td></tr>'.format(
            s_button("Open the error log &#8594;", run["error_log"], solid=True))
    if cfg["summary_show_pending"]:
        body += s_pending(pending, run)
    body += s_footer(run)
    preheader = clip("{} in {}: {}".format(plural(errors, "error"), plural(recipes, "recipe"), ", ".join(
        "{} ({})".format(clip(g["recipe_name"], 50), g["count"]) for g in due[:3])), 150)
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">'
        '<title>{title}</title><style>{css}</style></head>'
        '<body style="margin:0;padding:0;background:{page}">'
        '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;opacity:0;color:transparent">{pre}{sp}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{page}" '
        'style="background:{page}"><tr><td class="souter" align="center" style="padding:24px 10px">'
        '<!--[if mso]><table role="presentation" width="{w}" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:{w}px">'
        '<tr><td bgcolor="{card}" style="background:{card};border-radius:18px;overflow:hidden;'
        'box-shadow:0 1px 3px rgba(30,27,75,.08),0 12px 32px rgba(59,7,100,.10)">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{body}</table>'
        '</td></tr></table><!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>'
    ).format(title=esc(subject), css=SUMMARY_CSS, page=S_PAGE, pre=esc(preheader), sp="&zwnj;&nbsp;" * 60,
             w=SUMMARY_WIDTH, card=S_CARD, body=body)
    return html, subject, preheader, summary_text(run, due, pending, errors, recipes)


def summary_text(run, due, pending, errors, recipes):
    lines = ["Error summary · {}".format(short_day(run["today"])) + (" ({})".format(run["env_label"]) if run["env_label"] else ""),
             "{} in {}".format(plural(errors, "error"), plural(recipes, "recipe")), ""]
    for g in due:
        lines.append("{}: {} · {}".format(g["recipe_name"], plural(g["count"], "error"), summary_reason(g, run["now"])))
        lines.extend("  " + x for x in card_systems(g, run["cfg"]))
        for r in g["rows"][:3]:
            when = logged_at(r, run["now"])
            lines.append("  - {} {}: {}".format(short_day(when.date()), clock(when),
                                                mask_emails(clip(plain(r["message"]) or "(no message)", 160))))
        if g["recipe_id"]:
            lines.append("  Recipe: {}/recipes/{}".format(run["app_host"], g["recipe_id"]))
        lines.append("")
    if pending and run["cfg"]["summary_show_pending"]:
        lines.append("Still collecting (not due yet):")
        lines.extend("  - {} ({})".format(g["recipe_name"], g["count"]) for g in pending[:15])
    return "\n".join(lines).rstrip()


def summary_email(run, to, due, pending):
    """The html for one recipient, made smaller (fewer rows, then fewer messages) until it fits html_limit_kb."""
    limit = run["cfg"]["html_limit_kb"] * 1024
    recent, messages = run["cfg"]["summary_recent_rows"], 3
    while True:
        html, subject, preheader, text = render_summary(run, due, pending, recent, messages)
        if len(html.encode("utf-8")) <= limit or (recent == 0 and messages <= 1):
            break
        if recent > 0:
            recent = recent // 2
        else:
            messages = 1
    if len(html.encode("utf-8")) > limit:
        run["warnings"].append("summary for {} is {} KB, over html_limit_kb; Gmail may clip it".format(
            to, len(html.encode("utf-8")) // 1024))
    return {"to_email": to, "subject": subject, "html": html, "text_body": text, "preheader": preheader,
            "errors": sum(g["count"] for g in due), "recipes": len(due)}


# ------------------------------------------------------------------- the summary in Slack
#
# user, 2026-12-02: a recipe that defers its errors (frequency / error_limit) and has a Slack channel gets them there too, as one
# message per recipe with a table, and one Create Jira ticket button for all of them. This step only builds the facts and the CSV;
# the recipe saves the CSV (Workato FileStorage), makes its link and runs error_slack.py with both.

SUMMARY_TABLE_ROWS = 50               # errors handed to the Slack table; the CSV has them all
SUMMARY_CELL_CHARS = 5000             # characters of an error message in the CSV
SUMMARY_FILE_CHARS = 20000            # characters of one run's error file in the CSV
SUMMARY_FILE_COUNT = 50               # error files read per summary run
SUMMARY_FILE_TOTAL = 3000000          # characters of error files per summary run
ERROR_FILE_HOST = "file-storage.workato.com"      # the only place an error file is read from
CSV_HEADERS = ("Error time", "Status", "Error message", "Job URL", "Job id", "Master job id", "Source system", "Source object",
               "Target system", "Target object", "Error file link", "Failed records (from the error file)")


def http_text(url, timeout=8, limit=SUMMARY_FILE_CHARS):
    """(text, error) of a file link. Never raises."""
    try:
        with urllib_request.urlopen(urllib_request.Request(url), timeout=timeout) as response:
            return response.read(limit * 4).decode("utf-8", "replace")[:limit], None
    except Exception as exc:  # noqa: BLE001
        return "", "{}: {}".format(type(exc).__name__, clip(str(exc), 120))


def file_is_open(rec, now):
    return bool(rec["file_url"]) and not (rec["file_expires"] and rec["file_expires"] < now.timestamp())


def read_error_files(rows, run, deadline, spent):
    """{record id: text} of the rows' error files. `spent` = [files read, characters read, rows left out] for the whole run."""
    out = {}
    if not run["cfg"]["summary_fetch_files"]:
        return out
    for r in rows:
        url = r["file_url"]
        if not file_is_open(r, run["now"]):
            continue
        parts = urllib_parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc.lower() != ERROR_FILE_HOST:
            continue
        if spent[0] >= SUMMARY_FILE_COUNT or spent[1] >= SUMMARY_FILE_TOTAL or remaining(deadline) < 6:
            spent[2] += 1
            continue
        text, err = http_text(url, min(8, max(2, int(remaining(deadline) - 4))))
        spent[0] += 1
        if err:
            run["warnings"].append("summary: error file of job {} not read: {}".format(r["job_id"] or "?", err))
            continue
        spent[1] += len(text)
        out[r["record_id"]] = text
    return out


def csv_cell(value):
    """A cell a spreadsheet will not run as a formula."""
    text = text_of(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def summary_csv(rows, files, now):
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CSV_HEADERS)
    for r in rows:
        when = logged_at(r, now)
        writer.writerow([csv_cell(x) for x in (
            "{} {}".format(when.date().isoformat(), when.strftime("%H:%M %Z")).strip(), r["status"],
            clip("\n".join(html_to_lines(r["message"])), SUMMARY_CELL_CHARS), r["job_url"], r["job_id"], r["master"], r["source"],
            r["source_obj"], r["target"], r["target_obj"], r["file_url"] if file_is_open(r, now) else "",
            files.get(r["record_id"], ""))])
    return buffer.getvalue()


def common_errors(rows, limit=3):
    """[(count, message)] of the errors that repeat most (ids and numbers aside)."""
    seen = {}
    for r in rows:
        entry = seen.setdefault(r["fp"] or "(no message)", [0, r["message"]])
        entry[0] += 1
    return [(n, clip(re.sub(r"\s+", " ", plain(m)) or "(no message)", 220))
            for n, m in sorted(seen.values(), key=lambda e: -e[0])[:limit]]


def summary_jira(run, card, rows):
    """The one ticket for all of a recipe's errors. Emails are masked here, as in every ticket; the CSV has the full text."""
    cfg, name, count = run["cfg"], card["recipe_name"], len(rows)
    env = "[{}] ".format(run["env_label"]) if run["env_label"] else ""
    summary = clip("{}{}: {} in the error summary".format(env, name, plural(count, "error")), JIRA_SUMMARY_CHARS)
    span = "{} to {}".format(short_day(card["oldest"].date()), short_day(card["newest"].date()))
    reason = summary_reason(card, run["now"])
    url = "{}/recipes/{}".format(run["app_host"], card["recipe_id"]) if card["recipe_id"] else ""
    top = common_errors(rows)
    impact = "{} failed {} between {}. {}.".format(name, plural(count, "time"), span, reason)
    details = ["* *Recipe:* {}{}".format(jira_link(name, url), " (id {})".format(card["recipe_id"]) if card["recipe_id"] else ""),
               "* *Errors:* {}".format(count), "* *Logged:* {}".format(span), "* *Why now:* {}".format(jira_text(reason))]
    latest = ["* {} · {}{}".format(jira_text(short_day(logged_at(r, run["now"]).date())),
                                   jira_link(r["job_id"] or "job", r["job_url"]),
                                   " · " + jira_text(run_numbers(r)) if run_numbers(r) else "") for r in rows[:10]]

    def common(limit, width):
        return ["* *{}×* {}".format(n, jira_text(clip(m, width))) for n, m in top[:limit]]

    description = "\n".join(["h3. What happened", jira_text(impact), "", "h3. Details"] + details + ["", "h3. Most common errors"]
                            + common(3, 220) + ["", "h3. Latest runs"] + latest)
    short = "\n".join(["h3. What happened", jira_text(clip(impact, 300)), ""] + details + ["", "h3. Most common error"] + common(1, 160))
    business = "{} errors in {} are waiting to be fixed.\n\nWhy it matters: {}\n\nWhen it is fixed: the recipe runs cleanly again.".format(
        count, name, mask_emails(impact))
    priorities = dict(JIRA_PRIORITIES)
    if isinstance(cfg["extra"].get("jira_priorities"), dict):
        priorities.update({text_of(k).upper(): text_of(v) for k, v in cfg["extra"]["jira_priorities"].items() if text_of(v).strip()})
    labels = [re.sub(r"\s+", "-", x.strip()) for x in re.split(r"[,;]", cfg["jira_labels"]) if x.strip()] + ["error-summary"]
    return {"summary": summary, "description": description, "description_short": short, "business_value": clip(business, 4000),
            "impact": mask_emails(impact), "priority": priorities.get("HIGH" if card["over"] else "MEDIUM"),
            "labels": ",".join(dict.fromkeys(labels))}


def summary_slack_item(run, channel, groups, rows, deadline, spent):
    """One Slack message: a recipe's errors for one channel. alert_json is what error_slack.py posts, csv the file with them all."""
    now = run["now"]
    rows = sorted(rows, key=lambda r: logged_at(r, now), reverse=True)
    card = by_recipe(groups, now)[0]
    card["oldest"], card["newest"] = logged_at(rows[-1], now), logged_at(rows[0], now)      # this channel's own rows
    name, recipe_id, count = card["recipe_name"], card["recipe_id"], len(rows)
    jira_ok = rows[0]["jira_ok"]                                         # the newest call of the recipe decides
    slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")[:60] or "recipe"
    stamp = now.strftime("%Y%m%d_%H%M%S")
    file_name = "error_summary_{}_{}_{}.csv".format(slug, re.sub(r"[^A-Za-z0-9]", "", channel), stamp)
    master = "summary-{}-{}".format(recipe_id or slug, stamp)
    files = read_error_files(rows, run, deadline, spent)
    table = []
    for r in rows[:SUMMARY_TABLE_ROWS]:
        when = logged_at(r, now)
        table.append({"when": "{} · {}".format(short_day(when.date()), clock(when)), "status": r["status"],
                      "error": clip(re.sub(r"\s+", " ", plain(r["message"])) or "(no message)", 200), "records": run_numbers(r),
                      "job_id": r["job_id"], "job_url": r["job_url"]})
    facts = {
        "v": 1, "version": VERSION, "kind": "summary", "send_email": True, "deferred": False, "action": "summary",
        "master": master, "job_handle": "", "recipe_id": recipe_id, "recipe_name": name,
        "recipe_url": "{}/recipes/{}".format(run["app_host"], recipe_id) if recipe_id else "",
        "env": run["env_label"], "sev": {"label": "High" if card["over"] else "Medium", "emoji": "❗" if card["over"] else "⚠️",
                                         "color": "#EA580C" if card["over"] else "#D97706"},
        "signature": "", "data_table_id": run["cfg"]["data_table_id"], "count": count, "reason": summary_reason(card, now),
        "first": short_day(card["oldest"].date()), "last": short_day(card["newest"].date()), "now_text": short_when(now),
        "table": table, "common": [[n, m] for n, m in common_errors(rows)],
        "links": {"error_log": run["error_log"]},
        "jira": summary_jira(run, card, rows) if jira_ok else None, "jira_button": jira_ok, "jira_auto": False,
        "allowed_jira_user_ids": rows[0]["jira_users"],                  # the newest call of the recipe decides, as for jira_ok
    }
    return {"channel": channel, "recipe_name": name, "recipe_id": recipe_id, "errors": count, "jira_button": jira_ok,
            "file_name": file_name, "csv": summary_csv(rows, files, now), "master": master,
            "alert_json": json.dumps(facts, ensure_ascii=False, default=str)}


def summary_slack_items(run, due, deadline):
    """The Slack messages of the due groups: one per recipe and channel. A row logged without a channel stays email only."""
    if not run["cfg"]["summary_slack"]:
        return []
    buckets = {}
    for g in due:
        for r in g["rows"]:
            if r["channel"]:
                bucket = buckets.setdefault((r["channel"], g["recipe_name"].lower()), {"groups": [], "rows": []})
                if g not in bucket["groups"]:
                    bucket["groups"].append(g)
                bucket["rows"].append(r)
    out, spent = [], [0, 0, 0]
    for key in sorted(buckets):
        try:
            out.append(summary_slack_item(run, key[0], buckets[key]["groups"], buckets[key]["rows"], deadline, spent))
        except Exception as exc:  # noqa: BLE001 - the email summary must still go out
            run["warnings"].append("summary: no Slack message for {}: {}: {}".format(key[1], type(exc).__name__, clip(str(exc), 160)))
    if spent[2]:
        run["warnings"].append("summary: {} not read into the CSV (limits); their links are in it".format(
            plural(spent[2], "error file")))
    return out


def mark_rows(cfg, record_ids, document, deadline):
    """PUT the same change on many error log rows, 8 at a time. -> (done, failed, first error)."""
    ids = [rid for rid in record_ids if rid]
    failed, errors = len(record_ids) - len(ids), []

    def one(rid):
        table_call(cfg, "PUT", "records/" + urllib_parse.quote(rid, safe=""), {"document": document}, deadline)
    done = 0
    if ids:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(ids)))
        try:
            for future in [pool.submit(one, rid) for rid in ids]:
                try:
                    future.result()
                    done += 1
                except Exception as exc:  # noqa: BLE001
                    failed += 1
                    errors.append(clip(str(exc), 200))
        finally:
            pool.shutdown(wait=True)
    if failed and not errors:
        errors.append("a row had no record id")
    return done, failed, errors[0] if errors else ""


def run_context(cfg, inp, now, warnings):
    """What both scheduled modes share: the time, the environment, the links."""
    _, _, _, host = parse_job_url(inp.get("job_url"))
    app_host = host if "workato" in host else "https://app.workato.com"
    env = env_for(cfg["env"], cfg["extra"])
    return {"cfg": cfg, "now": now, "today": now.date(), "warnings": warnings, "app_host": app_host,
            "env_label": env["label"], "env_title": " ".join(w.capitalize() for w in re.split(r"[_\s]+", cfg["env"]) if w),
            "rules": category_rules(cfg["extra"]),
            "error_log": "{}/data_tables/{}".format(app_host, urllib_parse.quote(cfg["data_table_id"]))
            if cfg["data_table_id"] else ""}


def run_summary(cfg, inp, now, deadline, result, warnings):
    run = run_context(cfg, inp, now, warnings)
    statuses = status_list(cfg)
    where = {col(cfg, "status"): {"$in": statuses}}
    records, cut = read_log(cfg, where, deadline, cfg["summary_read_limit"])
    if cut:
        warnings.append("summary: more than {} waiting rows; the newest {} were read, the rest come next time".format(
            cfg["summary_read_limit"], len(records)))
    wanted = {s.lower() for s in statuses}
    recs = [r for r in (log_record(cfg, rid, doc, now.tzinfo) for rid, doc in records) if is_waiting(r, wanted)]
    groups = summary_groups(cfg, recs, inp, now)
    due = [g for g in groups if g["due"]]
    no_to = [g for g in due if not g["to"]]
    if no_to:
        warnings.append("summary: {} not sent: no Email on the rows, no summary_to and no alert_email".format(
            plural(len(no_to), "group")))
        due = [g for g in due if g["to"]]
    emails, covered = [], []
    for to in sorted({g["to"] for g in due}, key=lambda x: x.lower()):
        mine = [g for g in due if g["to"] == to]
        pending = [g for g in groups if not g["due"] and g["to"] == to]
        emails.append(summary_email(run, to, by_recipe(mine, now), by_recipe(pending, now)))
        covered.extend(r["record_id"] for g in mine for r in g["rows"])
    # the error files are read before the rows are marked, with time kept back for the marking
    result["slack_summaries"] = summary_slack_items(run, due, deadline - 10)
    result.update({"emails": emails, "summary_groups": len(groups), "summary_due": len(due),
                   "summary_errors": sum(g["count"] for g in due)})
    marked = failed = 0
    if covered and cfg["summary_mark_notified"] and not writes_off(cfg):
        marked, failed, err = mark_rows(cfg, covered, {col(cfg, "status"): "Notified"}, deadline)
        if failed:
            warnings.append("summary: {} not marked Notified ({}); they come in the next summary too".format(
                plural(failed, "row"), err))
    result.update({"rows_marked": marked, "rows_mark_failed": failed})
    if not groups:
        note = "Summary: nothing is waiting."
    elif not emails:
        note = "Summary: {} waiting in {}, none due yet.".format(plural(len(recs), "error"), plural(len(groups), "group"))
    else:
        note = "Summary: {} to {} ({} in {}); {} not due yet; {}.".format(
            plural(len(emails), "email"), ", ".join(e["to_email"] for e in emails), plural(result["summary_errors"], "error"),
            plural(len(due), "group"), plural(len(groups) - len(due), "group"),
            "nothing marked (dry run or test rows)" if writes_off(cfg) else "{} marked Notified".format(plural(marked, "row")))
    if result["slack_summaries"]:
        note += " {} for Slack.".format(plural(len(result["slack_summaries"]), "message"))
    result["run_note"] = note


def repeat_jobs_call(cfg, recipe_id, job_ids, deadline):
    """POST /api/recipes/:recipe_id/repeat_jobs with several job ids (the call the alert path makes with one).
    -> {job id: {"enqueued", "job_id", "error"}}."""
    out = {j: {"enqueued": False, "job_id": "", "error": ""} for j in job_ids}
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        for item in out.values():
            item["error"] = str(exc)
        return out
    url = "{}/recipes/{}/repeat_jobs".format(cfg["workato_api_base"].rstrip("/"), urllib_parse.quote(recipe_id))
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Content-Type": "application/json",
               "Accept": "application/json"}
    body, err = http_json("POST", url, headers, {"job_ids": list(job_ids)}, timeout)
    if err:
        for item in out.values():
            item["error"] = err
        return out
    body = body if isinstance(body, dict) else {}
    results = [r for r in (body.get("results") or []) if isinstance(r, dict)] if isinstance(body.get("results"), list) else []
    summary = body.get("summary") if isinstance(body.get("summary"), dict) else {}
    all_ok = (to_int(summary.get("total_enqueued"), 0) or 0) >= len(job_ids) > 0
    for index, item in enumerate(results):
        asked = text_of(first(item, "requested_job_id", "job_id", "requested_job_handle")).strip()
        if asked not in out:
            asked = job_ids[index] if index < len(job_ids) else ""
        if not asked:
            continue
        job = item.get("job") if isinstance(item.get("job"), dict) else {}
        status = text_of(item.get("status")).lower()
        ok = status in REPEAT_OK or (all_ok and not item.get("error"))
        out[asked] = {"enqueued": ok, "job_id": text_of(job.get("id") or job.get("handle")),
                      "error": "" if ok else clip(text_of(item.get("error") or status or "Workato did not enqueue the repeat"), 300)}
    for job_id, item in out.items():
        if not item["enqueued"] and not item["error"]:
            if all_ok:
                item["enqueued"] = True
            else:
                item["error"] = "Workato did not say whether job {} was repeated".format(job_id)
    return out


def run_repeat(cfg, inp, now, deadline, result, warnings):
    """Rerun the jobs flagged for reprocessing, like 'Failure Jobs Repeater - SCH', and record it on their rows."""
    since = now.date() - timedelta(days=cfg["repeat_max_age_days"] - 1)
    where = {"$and": [{col(cfg, "reprocess_flag"): {"$eq": True}}, {col(cfg, "date"): {"$gte": since.isoformat()}}]}
    records, _ = read_log(cfg, where, deadline, 1000, newest_first=False)
    recs = [log_record(cfg, rid, doc, now.tzinfo) for rid, doc in records]
    eligible = [r for r in recs if r["flag"] and r["status"].lower() not in ("reprocessed", "notified")
                and r["date"] is not None and since <= r["date"] <= now.date()
                and r["count"] is not None and r["count"] < cfg["repeat_max_count"]
                and r["recipe_id"] and (r["master"] or r["job_id"])]
    eligible.sort(key=lambda r: logged_at(r, now))                         # oldest first, like the old repeater
    chosen = eligible[: cfg["repeat_limit"]]
    if len(eligible) > len(chosen):
        warnings.append("repeat: {} waiting, {} rerun now (repeat_limit), the rest next run".format(
            len(eligible), len(chosen)))
    by_recipe = {}
    for r in chosen:
        by_recipe.setdefault(r["recipe_id"], []).append(r)
    results = []
    for recipe_id, rows in by_recipe.items():
        job_ids = list(dict.fromkeys(r["master"] or r["job_id"] for r in rows))
        if writes_off(cfg):
            answers = {j: {"enqueued": False, "job_id": "", "error": "dry run: not rerun"} for j in job_ids}
        elif not cfg["workato_api_token"]:
            answers = {j: {"enqueued": False, "job_id": "", "error": "no workato_api_token"} for j in job_ids}
        else:
            answers = repeat_jobs_call(cfg, recipe_id, job_ids, deadline)
        for r in rows:
            answer = answers.get(r["master"] or r["job_id"]) or {"enqueued": False, "job_id": "", "error": "no answer"}
            item = {"recipe_id": recipe_id, "recipe_name": r["recipe_name"], "job_id": r["master"] or r["job_id"],
                    "record_id": r["record_id"], "enqueued": answer["enqueued"], "new_job_id": answer["job_id"],
                    "error": answer["error"], "row_updated": False}
            if not writes_off(cfg) and cfg["workato_api_token"]:
                doc = {col(cfg, "reprocess_count"): r["count"] + 1}          # a refused rerun still uses one of the tries
                if answer["enqueued"]:
                    doc[col(cfg, "status")] = "Reprocessed"
                done, _, err = mark_rows(cfg, [r["record_id"]], doc, deadline)
                item["row_updated"] = bool(done)
                if not done:
                    warnings.append("repeat: row {} not updated: {}".format(r["record_id"] or "?", err))
            results.append(item)
    enqueued = sum(1 for x in results if x["enqueued"])
    failed = 0 if writes_off(cfg) else len(results) - enqueued
    for x in results:
        if x["error"] and not writes_off(cfg):
            warnings.append("repeat: {} job {}: {}".format(x["recipe_name"], x["job_id"], clip(x["error"], 200)))
    result.update({"repeat_checked": len(eligible), "repeat_enqueued": enqueued, "repeat_failed": failed,
                   "repeat_results": results})
    if not results:
        note = "Repeat: no job is waiting to be rerun."
    elif writes_off(cfg):
        note = "Repeat (dry run): would rerun {} in {}.".format(plural(len(results), "job"), plural(len(by_recipe), "recipe"))
    else:
        note = "Repeat: {} rerun in {}{}.".format(plural(enqueued, "job"), plural(len(by_recipe), "recipe"),
                                                    ", {} refused".format(failed) if failed else "")
    result["run_note"] = note


def run_scheduled(inp, result, started):
    """run_mode = summary or repeat. Never raises: a failure is in `error` and ok is False."""
    warnings = []
    try:
        cfg, more = settings(inp)
        warnings.extend(more)
        result.update({"run_mode": cfg["run_mode"], "action": cfg["run_mode"], "send_email": False})
        tz = get_tz(cfg["timezone"])
        now = current_time(cfg, tz)
        deadline = started + cfg["time_budget"]
        if not cfg["workato_api_token"] and not cfg["history_rows_json"]:
            raise FetchError("no workato_api_token: the error log can't be read")
        if cfg["run_mode"] == "summary":
            run_summary(cfg, inp, now, deadline, result, warnings)
        else:
            run_repeat(cfg, inp, now, deadline, result, warnings)
        result["ok"] = True
    except Exception as exc:  # noqa: BLE001 - the scheduler gets an answer either way
        result["ok"] = False
        result["error"] = "{}: {}".format(type(exc).__name__, clip(str(exc), 300))
        result["run_note"] = result["run_note"] or "{} run failed: {}".format(result["run_mode"], result["error"])
    result["warnings"] = warnings
    result["elapsed_ms"] = int((time.time() - started) * 1000)
    return result


# -------------------------------------------------------------------------- main


def current_time(cfg, tz):
    if cfg["now"]:
        dt = parse_dt(cfg["now"], tz)
        if dt:
            return dt
    return datetime.now(timezone.utc).astimezone(tz)


def run_mode_is_alert(cfg):
    return text_of(cfg.get("run_mode")).strip().lower() in ("", "alert", "error", "notify", "notification")


def fill_outputs(result, ctx):
    label, _ = category_info(ctx.category, ctx.rules)
    h = ctx.history
    result.update({
        "priority": ctx.sev["label"], "priority_escalated": ctx.priority != ctx.priority_in,
        "severity_color": ctx.sev["color"], "env": ctx.env["label"],
        "error_category": ctx.category, "error_category_label": label, "error_signature": ctx.signature,
        "is_batch": ctx.is_batch, "records_total": ctx.total or 0,
        "records_failed": ctx.failed if ctx.failed is not None else ctx.rec["count"],
        "success_rate": fmt_pct(ctx.rate, ctx.failed) if ctx.rate is not None else "",
        "signals": [plain(s["html"]) for s in ctx.signals],
        "job_context_used": bool(ctx.job_info or ctx.recipe_info or ctx.jobs_info),
    })
    if getattr(ctx, "story", None):
        s = ctx.story
        result.update({"headline": plain(s["headline"]), "explanation_source": s["source"], "ai_error": ctx.ai_error,
                       "functional_summary": s["functional"], "technical_summary": s["technical"],
                       "likely_causes": list(s["causes"]), "next_steps": list(s["steps"])})
    if h:
        result.update({"history_used": True, "history_total": h["total"], "history_same_type": h["same"],
                       "history_7d": h["week_total"], "history_trend": h["trend"],
                       "first_seen": h["first_seen"].isoformat() if h["first_seen"] else "",
                       "last_seen": h["last_seen"].isoformat() if h["last_seen"] else "",
                       "is_recurring": h["same"] > 0})
    if ctx.cross:
        result["other_recipes_affected"] = len(ctx.cross)
    if ctx.recipe_info and ctx.recipe_info["running"] is not None:
        result["recipe_running"] = "yes" if ctx.recipe_info["running"] else "no"
    if ctx.developer:
        result["developer_name"], result["developer_email"] = ctx.developer["name"], ctx.developer["email"]
    if ctx.last_updater:
        result["last_updater_name"], result["last_updater_email"] = ctx.last_updater["name"], ctx.last_updater["email"]
    if ctx.jobs_info:
        result["recent_jobs_checked"] = len(ctx.jobs_info["jobs"])
        result["recent_jobs_failed"] = ctx.jobs_info["fail"]
    d, rep = ctx.decision, ctx.repeat
    result.update({
        "action": ctx.action, "send_email": ctx.send_email, "to_email": ctx.to_email,
        "reprocessable": bool(d["reprocessable"]), "reprocess_source": d["source"],
        "reprocess_reason": d["reason"], "reprocess_confidence": d["confidence"],
        "reprocess_attempted": rep["attempted"], "reprocess_enqueued": rep["enqueued"],
        "reprocess_job_id": rep["job_id"], "reprocess_error": rep["error"] or rep["skipped"],
        "master_job_id": ctx.master, "table_row": dict(ctx.table_row),
        "table_row_json": json.dumps({column: ctx.table_row.get(key) for key, column in TABLE_ROW_KEYS},
                                     ensure_ascii=False) if ctx.table_row else "",
    })


ALERT_ROWS = 100          # failed records handed on in alert_json
ALERT_CELL = 400          # characters of one cell


def alert_facts(ctx):
    """What the alert says, as plain data (no HTML, no Slack): the error_slack step turns it into a Slack message. It is the
    one thing that step takes from this one, so the history, the job and recipe lookups, the Azure story and the retry decision
    are worked out once and never twice. Texts are plain; times are already written out."""
    cfg, sev, h = ctx.cfg, ctx.sev, ctx.history
    label, icon = category_info(ctx.category, ctx.rules)
    story = getattr(ctx, "story", None) or playbook_story(ctx)
    # user, 2026-12-07: Slack shows what the email shows. AI off: no write-up (plain words, under the hood, next steps, thumbs);
    # the signals and the job & recipe only when their email sections are on (hidden by default, see HIDDEN_BY_DEFAULT).
    wanted = getattr(ctx, "sections_wanted", None)

    def shown(name):
        return wanted is None or name in wanted
    if not cfg["ai"]:
        story = dict(story, source="off", functional="", technical="", causes=[], steps=[])
    state, ricon, head, detail = retry_status(ctx)
    step = ctx.recipe_info["step"] if ctx.recipe_info and ctx.recipe_info.get("step") else None
    runbook = safe_url((ctx.extra.get("runbooks") or {}).get(ctx.category)) or safe_url(cfg["runbook_url"])
    rows = [[{"value": clip(text_of(row[i]["value"]), ALERT_CELL), "url": row[i]["url"], "bold": row[i]["bold"],
              "color": row[i]["color"]} for i in range(1, 6)] for row in ctx.rows[:ALERT_ROWS]]
    facts = {
        "v": 1, "version": VERSION, "subject": getattr(ctx, "subject", "") or build_subject(ctx, "new"),
        "send_email": ctx.send_email, "action": ctx.action, "deferred": is_deferred(ctx),
        "recipe_name": ctx.recipe_name, "recipe_id": ctx.recipe_id, "recipe_url": ctx.recipe_url, "job_url": ctx.job_url,
        "job_handle": ctx.job_handle, "master": ctx.master, "child_job": ctx.child_job_id, "app_host": ctx.app_host,
        "mail_msg": plain(ctx.mail_msg) if ctx.mail_msg else "", "to_email": ctx.to_email, "subject_in": ctx.subject_in,
        "sev": {"label": sev["label"], "emoji": sev["emoji"], "color": sev["color"]},
        "priority_raw": ctx.priority_raw, "priority_changed": ctx.priority != ctx.priority_in,
        "env": ctx.env["label"], "category": {"key": ctx.category, "label": label, "icon": icon},
        "signature": ctx.signature, "error_time": cfg["error_time"] or pill_when(ctx.now), "now": ctx.now.isoformat(),
        "now_text": short_when(ctx.now), "timezone": cfg["timezone"], "headline": plain(story["headline"]),
        "details": {"headline": ctx.details["headline"], "facts": [list(p) for p in ctx.details["facts"]],
                    "extra": list(ctx.details["extra"])},
        "error_plain": ctx.error_plain, "max_error_chars": cfg["max_error_chars"],
        "codes": [[c, n] for c, n in ctx.codes.most_common(8)],
        "total": ctx.total, "failed": ctx.failed, "rate": ctx.rate,
        "rate_text": fmt_pct(ctx.rate, ctx.failed) if ctx.rate is not None else "",
        "cols": [{"i": c["i"], "name": c["name"], "width": c["width"]} for c in ctx.cols], "rows": rows,
        "rec": {"count": ctx.rec["count"], "err_col": ctx.rec["err_col"], "id_cols": sorted(ctx.rec["id_cols"]),
                "codes": [[c, n] for c, n in ctx.rec["codes"].most_common(8)]},
        "source": ctx.source_label, "target": ctx.target_label, "source_obj": ctx.source_obj, "target_obj": ctx.target_obj,
        "errored_app": app_label(ctx.errored_app, ctx.extra.get("app_names")) if ctx.errored_app else "",
        "errored_action": ctx.errored_action, "step": ctx.step, "step_title": step["title"] if step else "",
        "failing": failing_node(ctx), "retry_count": ctx.retry_count if ctx.retry_count is not None
        else (ctx.job_info or {}).get("retry_count"),
        "retry": {"state": state, "icon": ricon, "head": head, "detail": detail},
        "decision": dict(ctx.decision), "repeat": dict(ctx.repeat),
        "story": {"source": story["source"], "functional": story["functional"], "technical": story["technical"],
                  "causes": list(story["causes"]), "steps": list(story["steps"])}, "ai_error": ctx.ai_error,
        "tiles": [{"label": t["label"], "value": t["value"], "sub": t.get("sub", "")} for t in ctx.tiles],
        "signals": [{"icon": x["icon"], "text": plain(x["html"]), "tone": x["tone"]} for x in ctx.signals] if shown("signals") else [],
        "cross": len(ctx.cross) if ctx.cross else 0,
        "history": None, "job": None, "recipe": None, "last_jobs": [],
        "links": {"runbook": runbook, "error_file": ctx.error_file_url,
                  "error_log": "{}/data_tables/{}".format(ctx.app_host, urllib_parse.quote(cfg["data_table_id"]))
                  if (h is not None and cfg["data_table_id"]) else "",
                  "extra": [{"label": text_of(b["label"]), "url": safe_url(b["url"])} for b in (ctx.extra.get("buttons") or [])
                            if isinstance(b, dict) and safe_url(b.get("url")) and b.get("label")]},
        "team": {"name": cfg["team_name"], "logo_url": safe_url(cfg["logo_url"]), "team_logo_url": safe_url(cfg["team_logo_url"]),
                 "alert_email": cfg["alert_email"], "servicenow_url": safe_url(cfg["servicenow_url"]),
                 "slack_url": safe_url(cfg["slack_url"]), "charter_url": safe_url(cfg["charter_url"])},
        "data_table_id": cfg["data_table_id"], "sch_run": ctx.sch_run, "is_repeated": ctx.is_repeated,
        "frequency": ctx.frequency, "error_limit": ctx.error_limit, "file_name": ctx.file_name,
        "file_content": clip(plain(text_of(ctx.inp.get("file_content"))), 1500),
        "error_file_path": ctx.error_file_path,
        "error_file_expires": short_when(ctx.now + timedelta(seconds=ctx.error_file_expires_in))
        if ctx.error_file_expires_in else "",
        "logged_status": ctx.table_row.get("status", "") if ctx.table_row else "",
        "developer": (ctx.developer["name"] or ctx.developer["email"]) if ctx.developer else "",
        "last_updater": (ctx.last_updater["name"] or ctx.last_updater["email"]) if ctx.last_updater else "",
        "reprocess_via_slack": bool(cfg["reprocess_via_slack"]),       # false: error_slack leaves the Reprocess button out
        "notify_via": cfg["notify_via"],                                 # email: error_slack posts nothing; slack: no email (html blank)
    }
    if h:
        facts["history"] = {
            "days": h["days"], "same": h["same"], "week_total": h["week_total"], "occurrence": h["occurrence"],
            "trend": h["trend"], "reprocessed": h["reprocessed"], "failed_again": h["failed_again"],
            "first_seen": short_day(h["first_seen"]) if h["first_seen"] else "",
            "last_seen": short_day(h["last_seen"]) if h["last_seen"] else "",
            "chart": [["{} {}".format(day.strftime("%b"), day.day), same, other] for day, same, other, _ in h["chart"]],
            "top": [[category_info(key, ctx.rules)[0], n] for key, n in h["top"]],
            "recent": [{"when": short_day(r["date"]), "status": r["status"], "job": r["job_id"]} for r in h["recent"]]}
    job, recipe, jobs = (ctx.job_info, ctx.recipe_info, ctx.jobs_info) if shown("job") else (None, None, None)
    if job:
        fl, sl = job["failed_line"], job["slowest"]
        facts["job"] = {
            "status": job["status"], "started": short_when(job["started_at"]) if job["started_at"] else "",
            "duration": duration(job["duration"]) if job["duration"] is not None else "", "steps": job["lines"],
            "failed_at": "Line {} · {} › {}".format(fl["number"], app_label(fl["adapter"]), fl["action"]) if fl else "",
            "error_type": job["error_type"],
            "slowest": "Line {} · {} · {}".format(sl["number"], sl["action"], duration(sl["seconds"])) if sl else ""}
    if recipe:
        apps = [app_label(a) for a in ([recipe["trigger"]] if recipe["trigger"] else []) + recipe["apps"]]
        facts["recipe"] = {
            "running": recipe["running"], "version": recipe["version"],
            "changed": rel_age(recipe["updated_at"], ctx.now) if recipe["updated_at"] else "", "editor": recipe["editor"],
            "apps": " → ".join(dict.fromkeys(apps))}
    if jobs and jobs["jobs"]:
        facts["last_jobs"] = [j["state"] for j in jobs["jobs"]]
    jira = getattr(ctx, "jira", None)
    facts.update({"jira": jira["draft"] if jira else None, "jira_button": bool(jira and jira["button"]),
                  "jira_auto": bool(jira and jira["create"]), "jira_via_slack": bool(cfg["jira_ticket_via_slack"])})
    return facts


# ------------------------------------------------------------------------------------------------ the Jira ticket
#
# user, 2026-12-02. Three switches (inputs of the error recipe, or config_json keys):
#   allowed_jira_ticket_creation  true = the Slack alert gets a "Create Jira ticket" button. A click goes to error_slack.py, which
#                                 hands the recipe these same fields (they ride in the button, see alert_facts "jira"); the
#                                 recipe's Jira step (connection 22578874, set up like recipe 74527689) creates the task, and
#                                 error_slack posts it in the alert's thread with who asked for it.
#   auto_create_jira_ticket       true = a ticket for every error that is notified, without a button: output jira_create is true
#                                 and the recipe's Jira step right after this one creates it. Like the email, never for an error
#                                 that is being retried automatically, or for a call with frequency / error_limit (only logged).
#   jira_ticket_via_slack         true = the button as well (the same as allowed_jira_ticket_creation). false = no button in Slack;
#                                 nothing else changes. Blank = the button shows (user, 2026-12-09: Jira is there by default; a
#                                 false on either switch hides it).
# The fields are made from what the alert already worked out (the Azure story when Azure answered, else the built-in playbook):
# there is no second AI call. The description is in Jira's wiki markup. Emails in it are masked, and no failed-record rows go in
# (they can hold learner data): the counts and the error codes do.

JIRA_PRIORITIES = {"CRITICAL": "Highest (P0)", "HIGH": "High (P1)", "MEDIUM": "Medium (P2)", "LOW": "Low (P3)",
                   "INFO": "Low (P3)"}       # Info: the lowest Jira priority known to exist (config_json jira_priorities can change it)
JIRA_SUMMARY_CHARS = 250
JIRA_SPECIAL_RE = re.compile(r"([\[\]{}|])")
JIRA_AUTO_FOOTER = "----\n_Created automatically by the Workato error alert (auto_create_jira_ticket)._"


def jira_text(text):
    """Prose for Jira's wiki markup: the characters that start a link or a macro escaped, `code` as {{code}}, emails masked."""
    out = JIRA_SPECIAL_RE.sub(r"\\\1", mask_emails(text_of(text)))
    return re.sub(r"`([^`\n]{1,120})`", r"{{\1}}", out)


def jira_link(label, url):
    url = safe_url(url)
    label = re.sub(r"\s+", " ", re.sub(r"[\[\]|{}]", " ", text_of(label))).strip()
    return "[{}|{}]".format(label or url, url) if url else jira_text(label)


def jira_block(text):
    return "{noformat}\n" + text_of(text).replace("{noformat}", "{ noformat}") + "\n{noformat}"


def jira_impact(ctx):
    """What the failure costs, in plain sentences: the records, how often, other recipes, whether it is being retried."""
    h, parts = ctx.history, []
    sentence = impact_sentence(ctx)
    if sentence:
        parts.append(sentence)
    else:
        where = " at step {}".format(ctx.step) if ctx.step else ""
        parts.append("The {} run stopped{}, so what it was doing did not finish.".format(ctx.recipe_name, where))
    if h and h["same"]:
        parts.append("This kind of error hit this recipe {}× in the last 7 days and {} times in {} days, counting this one.".format(
            h["week_total"], h["same"] + 1, h["days"]))
    elif h:
        parts.append("It is the first error of this kind in this recipe in {} days.".format(h["days"]))
    if ctx.cross:
        parts.append("The same error hit {} in the last {} days.".format(plural(len(ctx.cross), "other recipe"),
                                                                        ctx.cfg["cross_recipe_days"]))
    _, _, head, detail = retry_status(ctx)
    parts.append("{}: {}".format(head, detail.rstrip(".") + "."))
    return " ".join(parts)


def jira_draft(ctx):
    """The ticket: summary, description (and a short one for when the long one does not fit in a Slack button), business value,
    impact, priority and labels."""
    cfg, h = ctx.cfg, ctx.history
    story = getattr(ctx, "story", None) or playbook_story(ctx)
    label, _ = category_info(ctx.category, ctx.rules)
    headline = re.sub(r"\s+", " ", plain(story["headline"]) or rule_headline(ctx)).strip()
    env = "[{}] ".format(ctx.env["key"]) if ctx.env["raw"] else ""
    summary = clip(mask_emails(re.sub(r"\s+", " ", "{}{}: {}".format(env, ctx.recipe_name, headline)).strip()), JIRA_SUMMARY_CHARS)
    impact = jira_impact(ctx)
    # the headline first: the playbook's plain words follow on from it ("SFDC refused them because ...")
    said = headline.rstrip(".") + "."
    functional = story["functional"] if story["functional"] and story["functional"].strip() != headline else ""
    if ctx.source_label and ctx.target_label:
        fixed = "{} data from {} reaches {} again".format(ctx.object_label or "The", ctx.source_label, ctx.target_label)
    else:
        fixed = "the {} recipe runs cleanly again".format(ctx.recipe_name)
    business = "{}{}\n\nWhy it matters: {}\n\nWhen it is fixed: {}.".format(
        mask_emails(said), " " + mask_emails(functional).replace("`", "") if functional else "", mask_emails(impact),
        fixed[:1].upper() + fixed[1:])
    error_lines = "\n".join(html_to_lines(ctx.error_raw)) or "(no error message was passed to the error recipe)"
    error = mask_emails(clip(error_lines, 1500))
    codes = ", ".join("{} ×{}".format(code, n) for code, n in ctx.rec["codes"].most_common(5))
    ai = story["source"] == "ai"

    def details(short=False):
        rows = [("Recipe", "{}{}".format(jira_link(ctx.recipe_name, ctx.recipe_url),
                                         " (id {})".format(ctx.recipe_id) if ctx.recipe_id else ""))]
        if ctx.job_url or ctx.job_handle:
            rows.append(("Job", jira_link(ctx.job_handle or "View job", ctx.job_url or job_page(ctx, ctx.job_handle))))
        if ctx.master and ctx.job_handle and ctx.master != ctx.job_handle:
            rows.append(("Parent job", jira_link(ctx.master, job_page(ctx, ctx.master))))
        if short:
            return rows
        rows.append(("Environment", " · ".join(x for x in (jira_text(ctx.env["label"]),
                                                           "alert priority {}".format(ctx.sev["label"])) if x)))
        rows.append(("Kind of error", jira_text(label)))
        side = lambda system, obj: " ".join(x for x in (jira_text(system), "({})".format(jira_text(obj)) if obj else "") if x)
        if ctx.source_label or ctx.target_label:
            rows.append(("Systems", " → ".join(x for x in (side(ctx.source_label, ctx.source_obj),
                                                          side(ctx.target_label, ctx.target_obj)) if x)))
        step = " · ".join(x for x in ("Line {}".format(ctx.step) if ctx.step else "", " › ".join(
            x for x in (app_label(ctx.errored_app, ctx.extra.get("app_names")) if ctx.errored_app else "", ctx.errored_action) if x)) if x)
        if step:
            rows.append(("Failed step", jira_text(step)))
        if ctx.total is not None or ctx.failed is not None or ctx.rec["count"]:
            counts = []
            if ctx.total is not None:
                counts.append("{} processed".format(fmt_int(ctx.total)))
            counts.append("{} failed".format(fmt_int(ctx.failed if ctx.failed is not None else ctx.rec["count"])))
            rows.append(("Records", " · ".join(counts)))
        if h and h["same"]:
            rows.append(("Seen before", "{}× in 7 days · first seen {}".format(h["week_total"], short_day(h["first_seen"]))))
        if ctx.error_file_url:
            rows.append(("Error file", jira_link("Download the error file", ctx.error_file_url)))
        rows.append(("Occurred", jira_text(ctx.error_time)))
        rows.append(("Reference", "#{} · {}".format(ctx.signature, ctx.category)))
        return rows

    def lines(rows):
        return ["* *{}:* {}".format(k, v) for k, v in rows if v]

    what = "*{}*{}".format(jira_text(said), "\n" + jira_text(functional) if functional else "")
    body = ["h3. What happened", what, "", "h3. Impact", jira_text(impact), "", "h3. Error", jira_block(error)]
    if codes:
        body.append("Error codes in the failed records: " + jira_text(codes))
    body.append("")
    if story["causes"]:
        body += ["h3. Likely cause", "_{}_".format("From the AI analysis of this alert: check it before acting." if ai else
                                                   "From the playbook for this kind of error."), ""]
        body += ["* " + jira_text(c) for c in story["causes"][:3]] + [""]
    if story["steps"]:
        body += ["h3. Next steps"] + ["# " + jira_text(s) for s in story["steps"][:4]] + [""]
    body += ["h3. Details"] + lines(details())
    short = ["h3. What happened", "*{}*{}".format(jira_text(said), "\n" + jira_text(clip(functional, 300)) if functional else ""),
             "", "h3. Impact", jira_text(clip(impact, 400)), "",
             "h3. Error", jira_block(clip(error, 400)), "", "h3. Details"] + lines(details(short=True))
    labels = [re.sub(r"\s+", "-", x.strip()) for x in re.split(r"[,;]", cfg["jira_labels"]) if x.strip()]
    labels.append(ctx.category.replace("_", "-"))
    priorities = dict(JIRA_PRIORITIES)
    if isinstance(ctx.extra.get("jira_priorities"), dict):
        priorities.update({text_of(k).upper(): text_of(v) for k, v in ctx.extra["jira_priorities"].items() if text_of(v).strip()})
    return {"summary": summary, "description": "\n".join(body).strip(), "description_short": "\n".join(short).strip(),
            "business_value": clip(business, 4000), "impact": impact,
            "priority": priorities.get(ctx.priority, JIRA_PRIORITIES["MEDIUM"]), "labels": ",".join(dict.fromkeys(labels)),
            "source": "ai" if ai else "playbook"}       # playbook: a Create Jira ticket click asks Azure to write it (error_slack)


def given_switch(ctx, name):
    """True / False when the caller set a yes/no switch (as an input or in config_json), None when it was left blank."""
    for value in (ctx.inp.get(name), ctx.extra.get(name)):
        if value is not None and not (isinstance(value, str) and not value.strip()):
            return truthy(value)
    return None


def prepare_jira(ctx, result, warnings):
    """Works out the ticket when a Jira switch is on, and whether the recipe creates it now (jira_create) or Slack shows the
    button (jira_button). The button shows unless allowed_jira_ticket_creation or jira_ticket_via_slack is set to false (user,
    2026-12-09: "Jira ticket should be there by default"; before, a blank switch meant no button).
    A failure here only warns: it never touches the email."""
    cfg = ctx.cfg
    ctx.jira = None
    allowed, via_slack = given_switch(ctx, "allowed_jira_ticket_creation"), given_switch(ctx, "jira_ticket_via_slack")
    wants_button = allowed is not False and via_slack is not False       # user, 2026-12-09: blank = the button shows; only a false hides it
    if not (cfg["auto_create_jira_ticket"] or allowed is not False):
        return                                       # "Allow Jira ticket creation" set to no (and no automatic ticket)
    try:
        draft = jira_draft(ctx)
    except Exception as exc:  # noqa: BLE001
        warnings.append("Jira ticket fields not built: {}: {}".format(type(exc).__name__, clip(str(exc), 160)))
        return
    create = bool(cfg["auto_create_jira_ticket"] and ctx.send_email and not is_deferred(ctx))
    button = bool(wants_button and not cfg["auto_create_jira_ticket"])
    ctx.jira = {"draft": draft, "create": create, "button": button}
    description = draft["description"] + ("\n\n" + JIRA_AUTO_FOOTER if create else "")
    result.update({"jira_create": create, "jira_button": button, "jira_summary": draft["summary"],
                   "jira_description": description, "jira_business_value": draft["business_value"],
                   "jira_impact": draft["impact"], "jira_priority": draft["priority"], "jira_labels": draft["labels"]})


def build_email(ctx, result, warnings, look):
    """Everything only an email needs: the signals, the tiles and the html in the chosen look (calm, new or old)."""
    cfg = ctx.cfg
    ctx.signals = build_signals(ctx)
    ctx.tiles = build_tiles(ctx)
    if look == "calm":
        ctx.subject = build_subject(ctx, "new")          # what alert_json (and so the Slack step) has always carried
        ctx.calm_subject = build_subject(ctx, "calm")
        ctx.preheader = build_preheader_calm(ctx)
        max_rows = cfg["max_table_rows"]
        html, rendered = render_calm(ctx, max_rows)
        limit = cfg["html_limit_kb"] * 1024
        while len(html.encode("utf-8")) > limit and max_rows > 5:
            max_rows = max(5, max_rows // 2)
            html, rendered = render_calm(ctx, max_rows)
        if len(html.encode("utf-8")) > limit:
            warnings.append("html is {} KB, over html_limit_kb; Gmail may clip it".format(
                len(html.encode("utf-8")) // 1024))
        elif max_rows < cfg["max_table_rows"] and ctx.rec["count"] > max_rows:
            warnings.append("records table cut to {} rows to stay under {} KB".format(max_rows, cfg["html_limit_kb"]))
        result.update({"html": html, "look_used": "calm", "sections_rendered": rendered,
                       "subject": ctx.calm_subject, "preheader": ctx.preheader, "text_body": build_text_calm(ctx)})
    elif look == "new":
        ctx.subject = build_subject(ctx, "new")
        ctx.preheader = build_preheader(ctx)
        max_rows = cfg["max_table_rows"]
        html, rendered = render_new(ctx, max_rows)
        limit = cfg["html_limit_kb"] * 1024
        while len(html.encode("utf-8")) > limit and max_rows > 5:
            max_rows = max(5, max_rows // 2)
            html, rendered = render_new(ctx, max_rows)
        if len(html.encode("utf-8")) > limit:
            warnings.append("html is {} KB, over html_limit_kb; Gmail may clip it".format(
                len(html.encode("utf-8")) // 1024))
        elif max_rows < cfg["max_table_rows"] and ctx.rec["count"] > max_rows:
            warnings.append("records table cut to {} rows to stay under {} KB".format(max_rows, cfg["html_limit_kb"]))
        result.update({"html": html, "look_used": "new", "sections_rendered": rendered,
                       "subject": ctx.subject, "preheader": ctx.preheader})
    else:
        result.update({"html": render_old(ctx), "look_used": "old", "sections_rendered": [],
                       "subject": build_subject(ctx, "old"),
                       "preheader": clip("Error in {}: {}".format(ctx.recipe_name, ctx.error_plain), 150)})
    if look != "calm":
        result["text_body"] = build_text(ctx)
    result["ok"] = True
    fill_outputs(result, ctx)
    share_alert(ctx, result, warnings)


def deferred_marker(ctx):
    """alert_json for a call with frequency / error_limit: no alert, only the word that it was deferred, so the Slack step posts
    nothing (user, 2026-12-02: "if frequency and threshold is set, no Slack alert"). An empty alert_json would make it post its
    bare fallback alert instead, the one meant for a notifier that failed."""
    return json.dumps({"v": 1, "version": VERSION, "deferred": True, "send_email": False, "action": ctx.action,
                       "recipe_name": ctx.recipe_name, "recipe_id": ctx.recipe_id, "master": ctx.master,
                       "frequency": ctx.frequency, "error_limit": ctx.error_limit}, ensure_ascii=False)


def share_alert(ctx, result, warnings):
    """The Jira ticket's fields and alert_json, the error_slack step's input. A failure here only warns: never the email."""
    prepare_jira(ctx, result, warnings)      # the Jira ticket's fields (also in alert_json, for the Slack button)
    try:                                     # for the error_slack step; a failure here never touches the email
        result["alert_json"] = json.dumps(alert_facts(ctx), ensure_ascii=False, default=str)
    except Exception as exc:  # noqa: BLE001
        warnings.append("alert_json not built: {}: {}".format(type(exc).__name__, clip(str(exc), 160)))


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    started = time.time()
    result = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
              for k, v in OUTPUT_DEFAULTS}
    warnings = []
    inp = input if isinstance(input, dict) else {}
    try:
        mode = settings(inp)[0]["run_mode"]
    except Exception:  # noqa: BLE001 - an input settings() can't read is an alert, as it has always been
        mode = "alert"
    if mode != "alert":                     # the daily summary or the rerun sweep (SCHEDULED RUNS)
        return run_scheduled(inp, result, started)
    ctx = None
    try:
        cfg, more = settings(inp)
        warnings.extend(more)
        tz = get_tz(cfg["timezone"])
        now = current_time(cfg, tz)
        ctx = build_context(inp, cfg, now)
        ctx.old_error_time = old_error_time(now, cfg["error_time"])
        look = cfg["look"]
        # calm reads exactly what the new look reads (its sections decide the lookups, the signals and the tiles, which the
        # Slack step gets through alert_json); it only draws a different email from them.
        new_look = look in ("new", "calm")
        ctx.sections = resolve_sections(cfg, warnings) if new_look else []
        ctx.hide_subs = cfg.get("hide_subs", set())
        ctx.sections_wanted = set(ctx.sections)
        ctx.calm_parts = calm_parts(cfg) if look == "calm" else []
        if "details" in ctx.calm_parts:
            ctx.sections_wanted.add("details")          # the recipe author (show_developer) is in the calm details
        # A call that asked for deferral (frequency / error_limit) is only logged: no email goes out from here, so skip
        # what only the email needs (history, job and recipe lookups, the html). The reprocess decision and the master
        # job id are still worked out, because the logged row needs them.
        light = is_deferred(ctx) and not cfg["always_render"]
        if light:
            ctx.sections, ctx.sections_wanted = [], set()

        # What this run needs, and how the time budget is shared out.
        write_reserve = min(10, cfg["http_timeout"] * 2) if cfg["log_row"] and cfg["workato_api_token"] else 0
        hard_deadline = started + cfg["time_budget"]
        deadline = hard_deadline - write_reserve          # the lookups and Azure stop here; the row write has the rest
        need_decision = cfg["auto_reprocess"]
        # user, 2026-12-07: two switches. ai = the AI's write-up (one full Azure call, which also answers the re-run question);
        # ai_reprocess = only "would a re-run help?" (a short call when ai is off). Both off: Azure is never called.
        need_story = cfg["ai"] and new_look and bool({"story", "hero"} & ctx.sections_wanted)
        ai_decides = need_decision and cfg["ai_reprocess"] and cfg["reprocess_policy"].lower() != "rules"
        ai_on = bool(cfg["azure_api_key"]) and (need_story or ai_decides)
        if not cfg["azure_api_key"] and (need_story or ai_decides):
            warnings.append("AI skipped: no azure_api_key")
        repeat_reserve = min(8, cfg["http_timeout"]) if cfg["auto_reprocess"] else 0
        ai_reserve = min(20, cfg["time_budget"] * 0.45) if ai_on else 0
        need_history = cfg["history"] and (bool({"history", "signals", "kpis", "hero"} & ctx.sections_wanted)
                                           or cfg["auto_reprocess"])
        need_job = not ctx.master_job_id or cfg["auto_reprocess"]
        gather(ctx, deadline - ai_reserve - repeat_reserve, warnings, need_history, need_job)

        if ctx.history_rows is not None and cfg["history"]:
            ctx.history = analyze_history(ctx)
            if ctx.cross_rows is not None and cfg["cross_recipe_days"]:
                ctx.cross = analyze_cross(ctx) or None
        mark_failed_runs(ctx)
        if ctx.category == "unknown" and ctx.job_info and "stop" in ctx.job_info["error_type"].lower():
            ctx.category = STOP_JOB[0]
        maybe_escalate(ctx)
        if ai_on and need_story:
            ctx.story = explain(ctx, deadline - repeat_reserve, warnings)
        else:
            ctx.story = playbook_story(ctx)
            if ai_on:                                   # only the re-run question goes to Azure
                ctx.ai_verdict = ai_verdict(ai_story(ctx, deadline - repeat_reserve, warnings, reprocess_only=True))

        # The old recipe's logic: decide, (repeat), route, log row.
        ctx.decision = decide_reprocess(ctx, warnings)
        ctx.master = resolve_master(ctx)
        blocker = repeat_blocker(ctx)
        if blocker:
            ctx.repeat["skipped"] = blocker
        else:
            ctx.repeat = repeat_job(ctx, deadline)
            if ctx.repeat["error"]:
                warnings.append("auto-retry failed: " + ctx.repeat["error"])
        ctx.action, ctx.send_email = route(ctx)
        ctx.table_row = build_table_row(ctx)
        write_row(ctx, result, warnings, hard_deadline)    # first, before the email is built: the log must not depend on it

        if light:
            ctx.subject = build_subject(ctx, look)
            result.update({"html": "", "subject": ctx.subject, "look_used": "log_only", "sections_rendered": [], "ok": True})
            fill_outputs(result, ctx)
            result["alert_json"] = deferred_marker(ctx)
        else:
            build_email(ctx, result, warnings, look)
            if cfg["notify_via"] == "slack" and run_mode_is_alert(cfg):
                # user, 2026-12-07: Slack only. The html stays out, so the recipe's "if html is present -> send email" skips the
                # email; everything else (the row, the retry, alert_json for Slack, Jira) is as before.
                result.update({"html": "", "email_skipped": "notify_via is slack: Slack only, no email"})
    except Exception as exc:  # noqa: BLE001 - the alert must still go out
        result["error"] = "{}: {}".format(type(exc).__name__, clip(str(exc), 300))
        try:
            if ctx is None:
                cfg, _ = settings({})
                tz = get_tz(cfg["timezone"])
                ctx = build_context(inp, cfg, current_time(cfg, tz))
                ctx.old_error_time = old_error_time(ctx.now, "")
            result["html"] = render_old(ctx)
            result["subject"] = build_subject(ctx, "old")
            result["look_used"] = "old"
            result["ok"] = True
            deferred = is_deferred(ctx)       # a deferred call is still only logged if building the email failed
            result["send_email"], result["action"] = (False, "log_only") if deferred else (True, "notify")
            result["to_email"] = ctx.to_email
            if not ctx.table_row:
                ctx.master = ctx.master or resolve_master(ctx)
                ctx.send_email = not deferred
                ctx.table_row = build_table_row(ctx)
            result["table_row"] = dict(ctx.table_row)
            result["table_row_json"] = json.dumps({c: ctx.table_row.get(k) for k, c in TABLE_ROW_KEYS},
                                                  ensure_ascii=False)
            result["master_job_id"] = ctx.master
            write_row(ctx, result, warnings, started + ctx.cfg["time_budget"])    # a no-op if it was already tried
            warnings.append("building the email failed, so the old look was sent")
        except Exception as again:  # noqa: BLE001
            name = esc(text_of(inp.get("recipe_name")) or "a recipe")
            result["html"] = ("<html><body><p><b>Recipe error alert:</b> {}</p><p>{}</p><p><a href=\"{}\">View job</a></p>"
                              "</body></html>").format(name, esc(plain(inp.get("error_details"))),
                                                       esc(safe_url(inp.get("job_url"))))
            result["subject"] = "⚠️ Error in " + text_of(inp.get("recipe_name") or "a recipe")
            result["look_used"] = "plain"
            result["ok"] = True
            warnings.append("old look failed too: {}".format(clip(str(again), 200)))
    result["warnings"] = warnings
    result["html_bytes"] = len(result["html"].encode("utf-8"))
    result["elapsed_ms"] = int((time.time() - started) * 1000)
    return result


# ---------------------------------------------------------------- local preview


def load_history_csv(path):
    """The data table's CSV export as rows (for local previews only)."""
    import csv
    csv.field_size_limit(10 ** 9)
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Render the error alert email locally.")
    parser.add_argument("input_json", help="a JSON file with the step's inputs")
    parser.add_argument("--out", help="where to write the html (default: print a summary only)")
    parser.add_argument("--history-csv", help="the error log data table exported as CSV")
    parser.add_argument("--set", action="append", default=[], help="override an input: name=value")
    args = parser.parse_args()
    with open(args.input_json, encoding="utf-8") as handle:
        data = json.load(handle)
    if args.history_csv:
        data["history_rows_json"] = json.dumps(load_history_csv(args.history_csv))
    for item in args.set:
        key, _, value = item.partition("=")
        data[key] = value
    output = main(data)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(output["html"] or (output["emails"][0]["html"] if output["emails"] else ""))
    summary = {k: v for k, v in output.items() if k not in ("html", "text_body")}
    summary["emails"] = [{k: v for k, v in e.items() if k != "html"} for e in output["emails"]]
    json.dump(summary, sys.stdout, indent=2, ensure_ascii=False, default=str)
    sys.stdout.write("\n")
