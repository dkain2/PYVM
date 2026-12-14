"""
error_slack.py -- the ONE Workato Python step for everything Slack in the error alert: it posts the alert, and it does what the
buttons on it ask. Which of the two is decided by what the recipe passes in.

POST   (slack_channel_id, and the notifier's alert_json)
    error_notification.py works out the alert (history, the job and recipe, the AI story, the retry decision) and returns the
    facts as one output, `alert_json`. This step turns them into a compact Slack message and posts it with `slack_bot_token`. The
    email is untouched: this step never sends or stops it. It posts when the alert would be emailed (a retried error, or a call
    with frequency / error_limit, posts nothing: `skipped` says why; for the latter the notifier hands on a small alert_json
    that only says "deferred", user 2026-12-02). If alert_json is empty (the notifier failed, or was not
    mapped) a short alert is posted from subject, recipe_name, error_details, priority and job_url.
    THE SHORT LOOK (the default, slack_look blank or new): business only, nobody has to scroll past it to see the point. It sits
    in ONE attachment with a red sidebar (bar, the default -- user, 2026-11-21: "bring this format back"), a divider between the
    parts (feature dividers), top to bottom:
        title (priority and recipe), one grey headline (feature headline), a meta line: the retry verdict, when, the environment
        ---  the error, in a code block under a red label (its facts lined up, the error codes beside the label)
        ---  Where it broke (feature flow): a small grey block drawing Source > Workato > Target with a cross on the system that
             failed (a tick on those before it, a white dot on those after it, which were never reached), then the source object,
             the failed step, the target object
        ---  What happened / Impact / What to do next as plain sections, then one row of buttons (Reprocess, Mark resolved,
             Diagnosis, the links)
        ---  the status with Take it: the "Diagnosis requested" line when someone asked, "Open - nobody has picked this up yet"
             while nobody owns the error (feature status_last, user, 2026-11-22: "keep the old formatting, bring the status after
             What to do next")
        ---  the failed records as a table with page navigation (data_table; -datatables gives the plain table)
        (feature footer, off by default: a last line that points to the email for the details, with the error's reference)
        No Assign person picker: it cannot sit here (it is in the full look).
    The wording and the emoji are the original ones, except that the Where it broke block and the clock before the time carry
    none (+flow_icons and +clock_icon bring them back). The tick, cross and white dot on the three systems stay (they say which one
    failed), and the line under them is labelled "Source object: ... Target object: ..." instead of icons. slack_features
    "-status_last" puts the status back between the flow and What happened; "-dividers -flow -headline -status_last" is the short look before the recent changes. "+professional" asks for the
    summary-first look instead (set aside by the user on 2026-11-22, kept as an option): the status with Take it right under the
    title, What happened / Impact / What to do next and the buttons, then the flow and the error, no decorative emojis, the time in
    each reader's own time zone.
    +grid swaps the three plain sections for a 2 x 2 grid of small containers instead (What happened | Impact, What to do next |
    Open) -- but it needs -bar: confirmed live (2026-11-21), Slack refuses the grid's layout block outright inside an attachment
    ("Block type is not supported in this container"), every time, whatever is inside it, so asking for both lands back on the
    plain sections anyway (one wasted retry). A grid box's body is rich_text, not a section, so it never folds behind "Show
    more" the way a section does once it sits inside a container (confirmed live); -rich falls back to a section there.
    A plain section (the default cards, and the records table under -datatables) DOES fold behind "Show more" inside this
    attachment even with expand: true (confirmed live: an attachment does not honour it) -- accepted, not fought: the reader can
    always open it, and the full story is in the email besides.
    THE FULL LOOK (slack_look = full) reads like the email for a wider and wider audience, the technical part and the actions last:
        1  a plain-language message for the business: the headline, what happened, the impact (the raw error comes later)
        2  one carousel, a card to a section: what to do next / the error, where it broke, the failed records / how often, run
           health, worth knowing / under the hood, ids, handling (the last three cards are for the developer)
        3  the failed records, folded, as a table with page navigation (data_table; each column, link, bold and colour kept)
        4  the technical details, folded: every id, system, file and setting, the job and recipe, the full error text
        5  the buttons: links, then Reprocess / Acknowledge / Mark resolved / Assign to, then thumbs on the AI analysis
    Each new block is a feature (slack_features) that Slack may refuse in a workspace: an invalid_blocks answer takes that one
    feature out and the message is sent again, down to a plain card (slack_look = old goes straight there), then to text.
    Off unless slack_features asks (+charts, +tiles, +adaptive, +chips, +markdown): trend charts, run-health tiles, fact chips (buttons
    that only show a fact), the recent-failures table. Emails are shown as written; slack_mask_pii = yes masks them.
    After posting, the step writes where the message is (channel, ts, link, when) to the error log row the notifier wrote.

THE TITLE AND ONE POST PER JOB (user, 2026-12-04)
    The title always starts with :alert: whatever the priority ("High · recipe"), and nothing sits before the Error label (feature siren;
    "-siren" is the old title with the priority's emoji and the rotating light before Error). Mark resolved turns the title into
    ":white_check_mark: Resolved · High · recipe"; so does a reprocess that Check status finds completed (the click comes from the thread
    reply, so the alert, its parent, is read and edited). A failure of the same job after that turns it back into the siren. title_status = no
    leaves the title alone.
    The error log row of a job (keyed on its master job id, the same for every retry) holds the post's channel and ts and the count of
    retries (Reprocess Count: a Reprocess click and the notifier's automatic retry both add one). When a job that already has a post fails
    again, that post is EDITED, not repeated: siren back, a grey line under the title ("Retried 2 times · failed again <time>", replaced
    each time, never stacked), "Failed again" on the status line with the Open line back unless someone has it, and the Reprocess / Mark
    resolved / Take it buttons a click took away are put back. A retry the notifier queues (send_email false) posts nothing, but bumps that
    line on an existing post ("retry queued"). With no post yet nothing is posted for a queued retry, as before; a first post that already has
    retries behind it carries the line from the start. Outputs: alert_updated, retries. merge_repeats = no posts for every failure as before.
    Both edits read the earlier message with conversations.history, so the Slack app needs channels:history (public channels) and
    groups:history (private ones). Without it nothing breaks: a repeat failure posts a new message, a completed check closes only the thread
    reply, and the warnings name the missing scope.

CLICK  (payload, or action_id with value / user_id / channel / message_ts)
    Slack sends a click to the app's Interactivity Request URL as a `block_actions` payload. One recipe sits behind that URL; its
    trigger passes only the clicks whose action id starts with

        error_notification_

    to this step, which does the work and writes down who did it. Every button that does something starts that way, so ONE filter
    catches them all; link buttons (error_link_*) and fact chips (error_info_*) do not, so a click on them never runs the recipe.

    error_notification_reprocess     "Reprocess". Slack has already asked "Reprocess this job?" (the button's confirm popup), so a
                                     click here is a confirmed one. The step repeats the master job through the Workato API
                                     (POST /recipes/:id/repeat_jobs), marks the error log row Reprocessed (count + 1), and records
                                     who, when and the new job id. Refused, with a private message to the person who clicked, when
                                     the job was reprocessed less than `cooldown_minutes` ago (a double click, or someone else
                                     just did it) or when it has been reprocessed `max_reprocess` times already. A person who is
                                     not on the team (TEAM_USER_IDS) or in `allowed_user_ids` for that channel gets a pop-up instead (a Slack modal, opened with the click's
                                     trigger_id): "Sorry, you do not have privilege to reprocess this job." and an Okay button.
                                     This is checked first of all, before any lookup, because the trigger_id lives ~3 seconds; if
                                     the pop-up cannot open, the same words go as a private message.
    error_notification_acknowledge   "Take it", the button on the status line: someone is looking into it. The line then says who.
    error_notification_resolve       "Mark resolved" (confirmed by a popup too). Closes the buttons.
    error_notification_assign        the "Assign to..." person picker: records the owner and tags them in the thread.
    error_notification_feedback      thumbs up / down on the AI analysis.
    error_notification_check         "🔄 Check status", on the thread reply a successful Reprocess posts (not on the alert itself).
                                     Reads the new job from the Workato API and the error log row (the error log is the one source
                                     that knows a handled error from a real success, same as everywhere else in these two steps):
                                     still running -> the button stays, relabelled "Check again"; finished and the row says Failed
                                     Again (and that row is newer than this reprocess) -> the button goes, the error is posted back
                                     into the thread as a new reply; finished and not Failed Again -> "Completed", button goes.
                                     Every one of these lines names who reprocessed ("Reprocessed by Ada"): the name rides in the
                                     button's value, else it is read from the error log row, whoever clicks Check status.
    error_notification_call_genie    ":ai-: Diagnosis", the fifth button. Read-only, so it stays after a reprocess or a resolve. The
                                     click posts "Diagnosing..." in the thread and RETURNS genie_requested, genie_prompt (everything
                                     known about the failure, no failed-record rows) and genie_context; the recipe's IF on this action
                                     id sends genie_prompt to the Error Troubleshooter genie (genie_error_troubleshooter.md) and calls
                                     this step again with genie_response + genie_context (mode = genie), which replaces the "Diagnosing..."
                                     reply with the analysis, in the same place (a new thread reply only if that reply cannot be
                                     edited). This step never calls the genie itself.
    error_notification_create_jira   ":jira-new: Create Jira ticket" (user, 2026-12-02), on the alert by default (user, 2026-12-09:
                                     blank switches = shown); allowed_jira_ticket_creation or jira_ticket_via_slack = no hides it. Confirmed by a popup that
                                     shows the ticket about to be made: its summary, priority and what is affected.
                                     The click takes the button away, puts "Jira ticket requested by <who>" in grey at the bottom,
                                     posts "Creating a Jira ticket..." in the thread and RETURNS action = create_jira with the ticket's
                                     fields (jira_summary, jira_description, jira_business_value, jira_priority, jira_labels,
                                     jira_impact: the notifier made them from the alert's own analysis, and they ride packed in the
                                     button) and jira_context. The recipe's IF on create_jira runs its Jira "Create issue" step and
                                     calls this step again with jira_context + jira_issue_key / jira_issue_self, or jira_error
                                     (mode = jira): the reply becomes the ticket (link, summary, priority, who asked), the alert gets
                                     a link to it; a failure says why and puts the button back. This step never calls Jira itself.
                                     With auto_create_jira_ticket the recipe makes the ticket before the post: pass its key and self
                                     link to the post (jira_issue_key, jira_issue_self) and the alert shows a link instead of a button.
                                     The ticket's page is jira_host + /browse/<key> (default https://coursera.atlassian.net): the
                                     self link an OAuth connection returns is on api.atlassian.com, not the company's site.
                                     Only the seeded people (JIRA_USER_IDS: the team, tyler.teschon, josh.keller, vignesh.s) and those in `allowed_jira_user_ids` (per channel, the
                                     same format as allowed_user_ids) may click it; anyone else gets the pop-up "Sorry, you do not
                                     have privilege to create Jira tickets." (checked first, before any lookup).
    A click on a link or fact button that does reach this step is answered with action = noop.

    WHAT A CLICK DOES TO THE MESSAGE. The status line under the title (block id error_notification_status) is replaced, newest first,
    with who did what and when ("♻️ Reprocess queued by Ada · Nov 20 at 3:41 PM · job j-..."): the time is drawn in each reader's
    own time zone. A reprocess takes its button away, a resolve all of them, so it cannot be done twice. A short reply goes in the
    thread as well. Both can be switched off (update_message, thread_reply). A failure to edit the message never undoes the action.

    WHICH JOB A CLICK IS ABOUT. Each button carries it as compact JSON in its value. A person picker has no value, so the job is also
    in the id of the block the buttons sit in (error_notification_actions|<master job>|<recipe id>), and failing both the message
    is searched for that block, and last the error log for the row with this message's ts (Slack Message TS).

    WHO CLICKED. The Slack user is looked up (users.info; needs users:read and users:read.email) for a name and an email. Without
    them the user id is what is written. A lookup that fails is only a warning.

    IS THE REQUEST REAL. Anyone who knows the webhook URL could post a forged payload. If the recipe passes `slack_signing_secret`
    together with `raw_body`, `slack_request_timestamp` and `slack_signature` (the X-Slack-* headers), the step checks Slack's
    signature (HMAC-SHA256 of v0:<timestamp>:<body>, at most 5 minutes old) and does nothing when it does not match. Slack's own
    Workato trigger does this check already; with a generic webhook, pass these. Blank secret = not checked.

A REPROCESS THAT IS CHECKED, NOT WATCHED. Nothing here polls on its own (no cron, no wait): the "check status" button only acts
when someone clicks it. The reprocessed job itself is never guaranteed to post its own alert back to this thread if it fails again
(a fresh failure is a brand-new call to the error recipe, a new top-level message, not a reply here) -- the check button is how the
thread finds out without waiting for that.

WHAT IT WRITES DOWN (the error log table, one row per master job; 26 new columns, see TRACK_COLUMNS and data_table_new_columns.md)
    Notified Via / Slack Channel / Slack Message TS / Slack Message URL / Notified At (when posting); Last Action, Last Action By /
    By Slack ID / By Email / At / Result, Action Log (every action, one line each, newest last), Reprocessed By / By Slack ID / By
    Email / At, Reprocess Job ID, Reprocess Source ("Slack button"), Reprocess Result, Reprocess Error, Acknowledged By / At, Resolved
    By / At, Assigned To, AI Feedback. A reprocess also sets the columns the old recipes use: Status = Reprocessed, Reprocess
    Count + 1, Reprocess_Flag = false. If the table does not have the new columns yet, the action is still done and the old columns
    are still written; the warnings say so.

`mode` = post, click, genie or jira forces one; blank decides: a genie_response (or genie_error) means genie, a payload or action_id
means click, a genie_context means genie, a jira_context means jira, a slack_channel_id (or an alert_json) means post.
NOTHING HERE MAY BREAK THE RECIPE. Every call has a timeout; a failure goes into `error` / `warnings` and the step still returns.

Input schema: error_slack_input_schema.json   Output schema: error_slack_output_schema.json
Run it locally:   python3 error_slack.py testdata/click_reprocess.json      (reads SLACK_BOT_TOKEN and WORKATO_API_TOKEN)
                  python3 error_slack.py testdata/post_alert.json --slack-out /tmp/alert.json   (nothing is posted: {blocks} for Block Kit Builder)
"""

import base64
import hashlib
import hmac
import json
import os
import re
import sys
import time
import zlib
from datetime import datetime, timedelta, timezone
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

VERSION = "1.0.0"

SLACK_API = "https://slack.com/api/"
WORKATO_API = "https://www.workato.com/api"
DATA_TABLES_API = "https://data-tables.workato.com/api/v1/tables"
ERROR_TABLE_ID = "c1444a9a-03a7-4c82-8618-7796b7384b37"      # Error Notification - TBL

# This step owns these names: they are the contract with the step that posts the alert (its test compares with these).
ACTION_PREFIX = "error_notification_"
ACT_REPROCESS = ACTION_PREFIX + "reprocess"
ACT_ACK = ACTION_PREFIX + "acknowledge"
ACT_RESOLVE = ACTION_PREFIX + "resolve"
ACT_ASSIGN = ACTION_PREFIX + "assign"
ACT_FEEDBACK = ACTION_PREFIX + "feedback"
ACT_CHECK = ACTION_PREFIX + "check"
ACT_GENIE = ACTION_PREFIX + "call_genie"        # "Diagnosis": the recipe's IF on this (or on genie_requested) calls the genie
ACT_JIRA = ACTION_PREFIX + "create_jira"        # "Create Jira ticket": the recipe's IF on action = create_jira runs its Jira step
# user, 2026-11-22: "use this emoji for diagnosis :ai-: ... not diagnosis with AI": the workspace's own emoji stands in for the brain, and
# every line of the feature says just "Diagnosis" (the disclaimer under the answer still says it was written by AI). To go back to the old
# icon and wording, change these two and the strings that use them (do_diagnose, genie_flow, diagnosis_blocks, b_actions).
AI_ICON = ":ai-:"
DIAGNOSE_LABEL = "Diagnosis"
INFO_PREFIX = "error_info_"
LINK_PREFIX = "error_link_"
STATUS_BLOCK_ID = "error_notification_status"
ACTIONS_BLOCK_ID = "error_notification_actions"
CHECK_BLOCK_ID = "error_notification_check"     # the thread reply that holds the "check status" button
CHECK_CONTEXT_ID = "error_notification_check_who"   # the small grey line under it: "Reprocessed by Name · job ... · time" (user, 2026-12-04)
SUMMARY_PREFIX = "summary-"                     # the "job" of a summary message (error_notification.py, run_mode = summary)
# user, 2026-11-23: "take it button is going up when someone asked for a diagnosis ... keep this update in context at the bottom of the
# message": a Diagnosis click writes its line in a small grey context block (this id) at the end of the message, newest first, and the
# status section with Take it is left alone. diagnosis_on_status = yes puts it back on the status line, as it was.
ACTIVITY_BLOCK_ID = "error_notification_activity"
ACTIONS = {ACT_REPROCESS: "reprocess", ACT_ACK: "acknowledge", ACT_RESOLVE: "resolve", ACT_ASSIGN: "assign",
           ACT_FEEDBACK: "feedback", ACT_CHECK: "check", ACT_GENIE: "call_genie", ACT_JIRA: "create_jira"}
JOB_FINISHED_STATUSES = {"succeeded", "success", "completed", "failed", "error", "errored", "stopped", "cancelled", "aborted"}

# The old columns this step reads and writes, and the new ones (data_table_new_columns.md lists them for adding by hand).
BASE_COLUMNS = {"master_job_id": "Master Job ID", "recipe_id": "Recipie Id", "recipe_name": "Recipe Name", "job_id": "Job Id",
                "status": "Status", "reprocess_count": "Reprocess Count", "reprocess_flag": "Reprocess_Flag"}
TRACK_COLUMNS = {
    "notified_via": "Notified Via", "slack_channel": "Slack Channel", "slack_ts": "Slack Message TS",
    "slack_url": "Slack Message URL", "notified_at": "Notified At",
    "last_action": "Last Action", "last_action_by": "Last Action By", "last_action_by_id": "Last Action By Slack ID",
    "last_action_by_email": "Last Action By Email", "last_action_at": "Last Action At",
    "last_action_result": "Last Action Result", "action_log": "Action Log",
    "reprocessed_by": "Reprocessed By", "reprocessed_by_id": "Reprocessed By Slack ID",
    "reprocessed_by_email": "Reprocessed By Email", "reprocessed_at": "Reprocessed At",
    "reprocess_job_id": "Reprocess Job ID", "reprocess_source": "Reprocess Source",
    "reprocess_result": "Reprocess Result", "reprocess_error": "Reprocess Error",
    "acknowledged_by": "Acknowledged By", "acknowledged_at": "Acknowledged At",
    "resolved_by": "Resolved By", "resolved_at": "Resolved At",
    "assigned_to": "Assigned To", "ai_feedback": "AI Feedback",
}
TRACK_DATE_KEYS = {"notified_at", "last_action_at", "reprocessed_at", "acknowledged_at", "resolved_at"}   # the date_time columns
ACTION_LOG_LIMIT = 8000
STATUS_LINES = 5                 # lines kept in the status block, newest first
SOURCE = "Slack button"
# user, 2026-12-04: after a Reprocess the step keeps checking the new job ITSELF, every CHECK_EVERY seconds, for check_wait seconds
# (default 70: a Python step times out at 90), with the workspace's own :hourglass-timer: on the button and the status line. A job that
# is still running then is handed back to the button ("Click to check status"), and the next click runs the same cycle again.
# check_wait = 0 is the old behaviour: one check per click.
WAIT_ICON = ":hourglass-timer:"
ERROR_ICON = ":error3:"          # user, 2026-12-04: the workspace's own emoji for an error outcome (a check that failed again, a failed reprocess)
CHECK_EVERY = 5                  # seconds between two looks at the job
CHECK_GRACE = 40                 # seconds after a job finishes that the error log row is given to say "Failed Again": the error recipe took about 25 s
                                 # to write it in the user's live test (2026-12-04), so 20 was too short
FRESH_NOTICE = 180               # a "Failed again" check reply written this recently means the wait loop has just told the thread
CHECK_HARD = 82                  # the step must be done this many seconds after it started (a Python step is cut at 90)
clock = time.time                # the two clocks the wait loop uses; the tests replace them so nothing really sleeps


def nap(seconds):
    time.sleep(seconds)

OUTPUT_DEFAULTS = (
    ("ok", False), ("error", ""), ("warnings", []), ("mode", ""),
    ("posted", False), ("alert_updated", False), ("retries", 0), ("skipped", ""), ("alert_source", ""), ("look_used", ""), ("text", ""), ("blocks", 0),
    ("blocks_json", ""), ("permalink", ""),
    ("channel", ""), ("message_ts", ""), ("channels_posted", ""),
    ("action", ""), ("handled", False), ("refused", ""), ("result", ""),
    ("user_id", ""), ("user_name", ""), ("user_email", ""),
    ("master_job_id", ""), ("recipe_id", ""),
    ("reprocess_attempted", False), ("reprocess_enqueued", False), ("reprocess_job_id", ""), ("reprocess_error", ""),
    ("check_result", ""),
    ("genie_requested", False), ("genie_prompt", ""), ("genie_context", ""), ("genie_posted", False),
    ("jira_requested", False), ("jira_ai", ""), ("jira_summary", ""), ("jira_description", ""), ("jira_business_value", ""), ("jira_impact", ""),
    ("jira_priority", ""), ("jira_labels", ""), ("jira_context", ""), ("jira_issue_key", ""), ("jira_issue_url", ""),
    ("jira_posted", False),
    ("jira_reporter_email", ""), ("jira_assignee_email", ""), ("jira_attachment_path", ""), ("jira_attachment_name", ""),
    ("row_action", ""), ("row_record_id", ""), ("row_error", ""),
    ("message_updated", False), ("thread_posted", False), ("private_message_sent", False),
    ("assigned_user_id", ""), ("feedback", ""), ("signature_checked", False),
    ("elapsed_ms", 0),
)
INPUT_NAMES = (
    "mode", "slack_channel_id", "alert_json", "slack_bot_token", "workato_api_token",
    "slack_look", "slack_features", "slack_buttons", "slack_mention", "slack_mask_pii", "slack_thread_ts", "max_table_rows",
    "subject", "recipe_name", "error_details", "priority", "job_url", "calling_master_job_id",
    "payload", "action_id", "value", "user_id", "channel", "message_ts", "selected_user", "feedback_value",
    "genie_response", "genie_context", "genie_error",
    "jira_context", "jira_issue_key", "jira_issue_id", "jira_issue_self", "jira_issue_url", "jira_error", "jira_host",
    "jira_assignee_id", "jira_attachment", "error_file_url", "error_file_path",
    "allowed_user_ids", "allowed_jira_user_ids", "cooldown_minutes", "max_reprocess", "update_message", "thread_reply", "diagnosis_on_status",
    "title_status", "merge_repeats", "check_wait", "resolve_on_complete", "repeat_notice",
    "slack_signing_secret", "raw_body", "slack_request_timestamp", "slack_signature",
    "data_table_id", "workato_api_base", "timezone", "http_timeout", "time_budget", "now",
    "azure_api_key", "azure_url", "jira_ai",
)


# ------------------------------------------------------------------------------------------------ small helpers


def text_of(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def clip(value, limit):
    value = text_of(value)
    return value if len(value) <= limit else value[: max(0, limit - 1)].rstrip() + "…"


def truthy(value, default=False):
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        return value
    return text_of(value).strip().lower() in ("1", "true", "yes", "y", "on")


def to_int(value, default=None):
    try:
        return int(float(text_of(value).replace(",", "").strip()))
    except (TypeError, ValueError):
        return default


def sx(text):
    return text_of(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class FetchError(Exception):
    pass


def http_json(method, url, headers, payload=None, timeout=12):
    """(body, error). Never raises on an HTTP or network failure."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib_request.Request(url, data=data, method=method, headers=headers or {})
    host = urllib_parse.urlsplit(url).netloc
    try:
        with urllib_request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib_error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            detail = ""
        return None, "{} {}: {}".format(host, exc.code, clip(detail, 300))
    except Exception as exc:  # noqa: BLE001 - timeouts, DNS, TLS
        return None, "{}: {}: {}".format(host, type(exc).__name__, clip(str(exc), 200))
    if not raw.strip():
        return {}, None
    try:
        return json.loads(raw), None
    except ValueError:
        return None, "{}: response is not JSON".format(host)


def remaining(deadline):
    return deadline - time.time()


def call_timeout(cfg, deadline):
    left = remaining(deadline)
    if left < 1.5:
        raise FetchError("out of time")
    return max(1.5, min(cfg["http_timeout"], left))


# ------------------------------------------------------------------------------------------------ settings


TEAM_USER_IDS = frozenset(["U029BCDA22K", "U038ZCDAY6P", "U05KF0K2NP4", "U05NQAA7NP6"])   # always may reprocess / resolve, in every channel


def allowed_by_channel(raw):
    """`allowed_user_ids` is text holding a JSON object {"<channel id>": "U1,U2" or ["U1", "U2"], ...}: the people allowed IN
    ADDITION to TEAM_USER_IDS, per channel. The key "*" (or "all") means every channel. Text that is not a JSON object is
    read as a plain list of user ids for every channel (the old way)."""
    text = text_of(raw).strip()
    if not text:
        return {}
    def ids(value):
        if isinstance(value, (list, tuple)):
            value = ",".join(text_of(v) for v in value)
        return {u for u in re.split(r"[\s,;]+", text_of(value).upper()) if u}
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return {"*": ids(text)}
    out = {}
    for key, value in data.items():
        key = text_of(key).strip().upper()
        key = "*" if key in ("*", "ALL") else key
        out.setdefault(key, set()).update(ids(value))
    return out


# user, 2026-12-02: "every recipe will have their own channel and their own Slack ID ... keep them as comma separated values". A
# click is a new run that never sees the recipe's inputs, so the post writes the extra people INTO the buttons they apply to
# ("au" on Reprocess and Mark resolved, "aj" on Create Jira ticket) and the click reads them back from the button.
ALLOWED_MAX = 50                 # extra ids a button carries (a button's value is at most 2,000 characters)


def ids_for(table, channel):
    """The ids of an allowed list that apply in this channel, as 'U1,U2'."""
    ids = set(table.get("*", ())) | set(table.get(text_of(channel).upper(), ()))
    return ",".join(sorted(ids)[:ALLOWED_MAX])


def widen_allowed(cfg, value):
    """Adds the people the clicked button carries to the lists the permission checks read."""
    try:
        data = json.loads(value) if text_of(value).strip().startswith("{") else {}
    except ValueError:
        data = {}
    for key, name in (("au", "allowed"), ("aj", "allowed_jira")):
        extra = allowed_by_channel(data.get(key)) if isinstance(data, dict) else {}
        if extra:
            cfg[name] = dict(cfg[name], **{"*": set(cfg[name].get("*", ())) | extra.get("*", set())})


def may_act(cfg, user_id, channel):
    user_id = text_of(user_id).upper()
    extra = cfg["allowed"]
    return user_id in TEAM_USER_IDS or user_id in extra.get("*", ()) or user_id in extra.get(text_of(channel).upper(), ())


# The people seeded for Create Jira ticket: the team above, and (user, 2026-12-02) tyler.teschon, josh.keller and vignesh.s. They are NOT
# added to TEAM_USER_IDS, so they do not gain the right to reprocess or resolve.
JIRA_USER_IDS = TEAM_USER_IDS | frozenset(["U0303FYUNCR", "UHBV9J927", "U0A5R6E57T5"])


def may_create_jira(cfg, user_id, channel):
    """Who may click Create Jira ticket (user, 2026-12-02: "like reprocessing, only a few people"): the seeded team (TEAM_USER_IDS) and
    the people in `allowed_jira_user_ids`, which is read like allowed_user_ids (a JSON object per channel, "*" = every channel, or a
    plain list of ids). Blank = the seeded team only."""
    user_id = text_of(user_id).upper()
    extra = cfg["allowed_jira"]
    return user_id in JIRA_USER_IDS or user_id in extra.get("*", ()) or user_id in extra.get(text_of(channel).upper(), ())


def settings(inp):
    def pick(name, default=""):
        value = inp.get(name)
        return default if value is None or (isinstance(value, str) and not value.strip()) else value

    cfg = {
        "workato_api_token": text_of(pick("workato_api_token")).strip(),
        "slack_bot_token": text_of(pick("slack_bot_token")).strip(),
        "data_table_id": text_of(pick("data_table_id", ERROR_TABLE_ID)).strip(),
        "workato_api_base": text_of(pick("workato_api_base", WORKATO_API)).strip().rstrip("/"),
        "data_tables_base": DATA_TABLES_API,
        # user, 2026-12-07: Create Jira ticket asks Azure for the ticket's words when the alert had none (AI write-up off)
        "azure_api_key": text_of(pick("azure_api_key")).strip(),
        "azure_url": text_of(pick("azure_url", AZURE_URL)).strip(),
        "jira_ai": truthy(inp.get("jira_ai"), True),
        "allowed": allowed_by_channel(inp.get("allowed_user_ids")),
        "allowed_jira": allowed_by_channel(inp.get("allowed_jira_user_ids")),
        "cooldown_minutes": max(0, min(1440, to_int(inp.get("cooldown_minutes"), 10))),
        "max_reprocess": max(1, min(50, to_int(inp.get("max_reprocess"), 3))),
        "update_message": truthy(inp.get("update_message"), True),
        "thread_reply": truthy(inp.get("thread_reply"), True),
        "diagnosis_on_status": truthy(inp.get("diagnosis_on_status"), False),
        "title_status": truthy(inp.get("title_status"), True),
        "merge_repeats": truthy(inp.get("merge_repeats"), True),
        "check_wait": max(0, min(80, to_int(inp.get("check_wait"), 70))),
        "resolve_on_complete": truthy(inp.get("resolve_on_complete"), False),
        "repeat_notice": {"thread": "thread", "none": "none"}.get(text_of(inp.get("repeat_notice")).strip().lower(), "channel"),
        "timezone": text_of(pick("timezone", "America/Los_Angeles")).strip(),
        "http_timeout": max(3, min(60, to_int(inp.get("http_timeout"), 12))),
        "time_budget": max(5, min(85, to_int(inp.get("time_budget"), 25))),
        "secret": text_of(inp.get("slack_signing_secret")).strip(),
        "slack_channel_id": text_of(pick("slack_channel_id")).strip(),
        "slack_look": {"old": "old", "full": "full"}.get(text_of(pick("slack_look", "new")).strip().lower(), "new"),
        "slack_features": text_of(inp.get("slack_features")), "slack_buttons": text_of(inp.get("slack_buttons")),
        "slack_mention": text_of(inp.get("slack_mention")).strip(), "slack_mask_pii": truthy(inp.get("slack_mask_pii"), False),
        "genie_mask_pii": truthy(inp.get("slack_mask_pii"), True),      # what goes to the AI stays masked unless told "no"
        "slack_thread_ts": text_of(inp.get("slack_thread_ts")).strip(),
        "jira_host": text_of(pick("jira_host")).strip(),
        "max_table_rows": max(1, min(500, to_int(inp.get("max_table_rows"), 25))),
    }
    return cfg


def get_tz(name):
    if ZoneInfo:
        try:
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001
            pass
    return timezone(timedelta(hours=-8), "PST")


def parse_when(value):
    """An ISO date-time as the table stores it ('2026-11-20T15:41:00.000-08:00', or with Z); None when it is not one."""
    raw = text_of(value).strip()
    if not raw:
        return None
    raw = raw.replace("Z", "+00:00")
    raw = re.sub(r"(\.\d{1,6})\d*", r"\1", raw)
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def slack_when(dt):
    """A time that Slack draws in each reader's own time zone."""
    stamp = int(dt.timestamp())
    return "<!date^{}^{{date_short_pretty}} at {{time}}|{}>".format(stamp, dt.strftime("%b %d %H:%M %Z").strip())


# ------------------------------------------------------------------------------------------------ the request


def verify_signature(cfg, inp, now):
    """(checked, error). Slack signs v0:<timestamp>:<raw body> with the app's signing secret."""
    if not cfg["secret"]:
        return False, ""
    stamp = text_of(inp.get("slack_request_timestamp")).strip()
    given = text_of(inp.get("slack_signature")).strip()
    body = inp.get("raw_body")
    if not (stamp and given and body is not None):
        return True, "the request carries no signature (slack_request_timestamp, slack_signature and raw_body are needed)"
    seconds = to_int(stamp)
    if seconds is None or abs(now.timestamp() - seconds) > 300:
        return True, "the request is too old or its timestamp is not a time"
    expected = "v0=" + hmac.new(cfg["secret"].encode("utf-8"), "v0:{}:{}".format(stamp, text_of(body)).encode("utf-8"),
                                hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, given):
        return True, "the signature does not match"
    return True, ""


def read_payload(inp):
    """The block_actions payload as a dict: JSON, or still form-encoded as payload=..., or {} when there is none."""
    raw = inp.get("payload")
    if isinstance(raw, str) and raw.strip().startswith("payload="):
        raw = (urllib_parse.parse_qs(raw.strip()).get("payload") or [""])[0]
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = {}
    return raw if isinstance(raw, dict) else {}


def as_dict(value):
    return value if isinstance(value, dict) else {}


def parse_click(inp):
    """What was clicked, by whom, on which message. The plain inputs win over the payload (a recipe may map the fields)."""
    payload = read_payload(inp)
    actions = payload.get("actions") if isinstance(payload.get("actions"), list) else []
    action = as_dict(actions[0]) if actions else {}
    message, container = as_dict(payload.get("message")), as_dict(payload.get("container"))
    selected = action.get("selected_user") or as_dict(action.get("selected_option")).get("value")
    click = {
        "action_id": text_of(inp.get("action_id") or action.get("action_id")).strip(),
        "block_id": text_of(action.get("block_id")).strip(),
        "value": text_of(inp.get("value") if inp.get("value") not in (None, "") else action.get("value")),
        "selected_user": text_of(inp.get("selected_user") or selected).strip(),
        "user_id": text_of(inp.get("user_id") or as_dict(payload.get("user")).get("id")).strip(),
        "user_name": text_of(as_dict(payload.get("user")).get("name") or as_dict(payload.get("user")).get("username")).strip(),
        "channel": text_of(inp.get("channel") or as_dict(payload.get("channel")).get("id") or container.get("channel_id")).strip(),
        "message_ts": text_of(inp.get("message_ts") or message.get("ts") or container.get("message_ts")).strip(),
        "thread_ts": text_of(message.get("thread_ts")).strip(),
        "trigger_id": text_of(payload.get("trigger_id")).strip(),      # lets the step open a pop-up; Slack lets it live ~3 seconds
        "message": message,
    }
    if inp.get("feedback_value") not in (None, ""):
        click["value"] = text_of(inp.get("feedback_value"))
    return click


def job_from_block_id(block_id):
    """(master job id, recipe id) from error_notification_actions|<master>|<recipe>."""
    parts = text_of(block_id).split("|")
    if len(parts) >= 3 and parts[0] == ACTIONS_BLOCK_ID and parts[1]:
        return parts[1], parts[2]
    return "", ""


def blocks_of(message):
    """The lists of blocks of a message: the top level, then each attachment's."""
    lists = []
    if isinstance(message.get("blocks"), list):
        lists.append(message["blocks"])
    for attachment in message.get("attachments") or []:
        if isinstance(attachment, dict) and isinstance(attachment.get("blocks"), list):
            lists.append(attachment["blocks"])
    return lists


def nested(block):
    """A block and every block inside it: carousel cards, layout items, container children."""
    if not isinstance(block, dict):
        return
    yield block
    kids = []
    if block.get("type") == "carousel":
        kids = block.get("elements") or []
    elif block.get("type") == "layout":
        kids = [item.get("block") for row in block.get("rows") or [] for item in row.get("items") or []]
    elif block.get("type") == "container":
        kids = block.get("child_blocks") or []
    for kid in kids:
        for inner in nested(kid):
            yield inner


def job_context(click):
    """{master, recipe_id, recipe_name, job_id, environment, priority, signature, table} from the button value, the block id or
    the message. {} when the click does not say which job it is about."""
    ctx = {}
    try:
        value = json.loads(click["value"]) if click["value"].strip().startswith("{") else {}
    except ValueError:
        value = {}
    if isinstance(value, dict) and value.get("m"):
        ctx = {"master": text_of(value.get("m")), "recipe_id": text_of(value.get("r")), "job_id": text_of(value.get("j")),
               "recipe_name": text_of(value.get("n")), "environment": text_of(value.get("e")),
               "priority": text_of(value.get("p")), "signature": text_of(value.get("s")), "table": text_of(value.get("d"))}
        return ctx
    master, recipe = job_from_block_id(click["block_id"])
    if not master:
        for blocks in blocks_of(click["message"]):
            for block in blocks:
                for item in nested(block):
                    master, recipe = job_from_block_id(item.get("block_id")) if isinstance(item, dict) else ("", "")
                    if master:
                        break
                if master:
                    break
            if master:
                break
    if master:
        return {"master": master, "recipe_id": recipe, "job_id": master, "recipe_name": "", "environment": "",
                "priority": "", "signature": "", "table": ""}
    return {}


# ------------------------------------------------------------------------------------------------ Slack


def slack_call(cfg, method, payload, deadline):
    """(body, error)."""
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        return None, str(exc)
    headers = {"Authorization": "Bearer " + cfg["slack_bot_token"], "Content-Type": "application/json; charset=utf-8"}
    body, err = http_json("POST", SLACK_API + method, headers, payload, timeout)
    if err:
        return None, "slack.{}: {}".format(method, err)
    if not isinstance(body, dict) or not body.get("ok"):
        body = body if isinstance(body, dict) else {}
        notes = (body.get("response_metadata") or {}).get("messages") or []
        why = "; ".join(text_of(n) for n in notes[:3])
        return None, "slack.{}: {}{}".format(method, body.get("error") or "unknown", " ({})".format(clip(why, 300)) if why else "")
    return body, None


def slack_user(cfg, user_id, fallback_name, deadline):
    """{id, name, email, note}. users.info needs users:read (+ users:read.email); a miss falls back to what the payload had."""
    out = {"id": user_id, "name": fallback_name or user_id, "email": "", "note": ""}
    if not (user_id and cfg["slack_bot_token"]):
        return out
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        out["note"] = str(exc)
        return out
    url = SLACK_API + "users.info?" + urllib_parse.urlencode({"user": user_id})
    body, err = http_json("GET", url, {"Authorization": "Bearer " + cfg["slack_bot_token"]}, None, timeout)
    if err or not isinstance(body, dict) or not body.get("ok"):
        out["note"] = clip(err or text_of(as_dict(body).get("error")) or "unknown", 160)
        return out
    user = as_dict(body.get("user"))
    profile = as_dict(user.get("profile"))
    out["name"] = (profile.get("real_name") or user.get("real_name") or profile.get("display_name") or user.get("name")
                   or out["name"])
    out["email"] = text_of(profile.get("email"))
    return out


def edit_message(message, edit):
    """A copy of the message's block lists with `edit(blocks)` applied to each. -> (blocks, attachments)."""
    top = [dict(b) for b in message["blocks"]] if isinstance(message.get("blocks"), list) else None
    attachments = [dict(a, blocks=[dict(b) for b in a["blocks"]]) if isinstance(a, dict) and isinstance(a.get("blocks"), list)
                   else a for a in (message.get("attachments") or [])]
    if top is not None:
        edit(top)
    for attachment in attachments:
        if isinstance(attachment, dict) and isinstance(attachment.get("blocks"), list):
            edit(attachment["blocks"])
    return top, attachments


def status_text(blocks):
    for block in blocks:
        if block.get("block_id") == STATUS_BLOCK_ID:
            if block.get("type") == "section":
                return text_of((block.get("text") or {}).get("text"))
            elements = block.get("elements") or []
            return text_of(elements[0].get("text")) if elements else ""
    return ""


def stacked(old, line, keep_open=False):
    """The new line first, then what was there before (the 'Open' line is dropped), at most STATUS_LINES. keep_open: the click does
    not change who owns the error (a diagnosis was asked for), so "Open · nobody has picked this up yet" stays, last, under it."""
    # Slack returns an emoji as its :name: in a message it hands back, so ":new:" is the Open line as much as the emoji is
    # (it was not dropped: "Open · nobody has picked this up yet" stayed under every click); the plain wording is matched as well
    def is_open(l):
        return l.startswith(("🆕", ":new:")) or bool(re.search(r"nobody has (picked this up|taken this) yet", l, re.I))
    given = [l for l in text_of(old).split("\n") if l.strip()]
    lines = [l for l in given if not is_open(l)]
    opened = [l for l in given if is_open(l)][:1] if keep_open else []
    return "\n".join(([line] + lines)[:STATUS_LINES - len(opened)] + opened)


def patch_blocks(blocks, line, remove, keep_open=False):
    """Put `line` first in the status block, and take the buttons in `remove` (action ids) out of the actions block; a block
    left with no element goes. Returns whether the status block was there."""
    found = False
    for block in list(blocks):
        if block.get("block_id") == STATUS_BLOCK_ID:
            text = stacked(status_text(blocks), line, keep_open) if line is not None else None   # None: the buttons only
            if block.get("type") == "section":                 # the status line with its Take it button
                if text is not None:
                    block["text"] = {"type": "mrkdwn", "text": text}
                if (block.get("accessory") or {}).get("action_id") in remove:
                    block.pop("accessory")
            elif text is not None:
                block["elements"] = [{"type": "mrkdwn", "text": text}]
            found = True
        elif block.get("type") == "actions" and text_of(block.get("block_id")).startswith(ACTIONS_BLOCK_ID):
            block["elements"] = [e for e in block.get("elements", []) if e.get("action_id") not in remove]
            if not block["elements"]:
                blocks.remove(block)
        elif block.get("type") == "layout":                  # the short look's grid: containers in rows
            for row in block.get("rows") or []:
                for item in row.get("items") or []:
                    inner = dict(item.get("block") or {})
                    if isinstance(inner.get("child_blocks"), list):
                        inner["child_blocks"] = [dict(k) for k in inner["child_blocks"]]
                        patch_blocks(inner["child_blocks"], line, remove, keep_open)
                    item["block"] = inner
        elif block.get("type") == "container" and isinstance(block.get("child_blocks"), list):
            block["child_blocks"] = [dict(k) for k in block["child_blocks"]]
            found = patch_blocks(block["child_blocks"], line, remove, keep_open) or found
        elif block.get("type") == "carousel":               # the short look keeps its buttons in the cards
            cards = []
            for card in block.get("elements") or []:
                card = dict(card)
                if card.get("actions"):
                    card["actions"] = [e for e in card["actions"] if e.get("action_id") not in remove]
                    if not card["actions"]:
                        card.pop("actions")
                cards.append(card)
            block["elements"] = cards
    return found


def patch_activity(blocks, line, drop=None):
    """Put `line` first in the grey activity block at the end of `blocks` (ACTIVITY_BLOCK_ID), at most STATUS_LINES, newest first;
    the block is added at the very end the first time. drop: a regex; older lines that match it go (a line this one replaces)."""
    for block in blocks:
        if block.get("block_id") == ACTIVITY_BLOCK_ID:
            elements = block.get("elements") or []
            old = [l for l in text_of(elements[0].get("text") if elements else "").split("\n") if l.strip()]
            if drop:
                old = [l for l in old if not re.search(drop, l)]
            block["elements"] = [mrk("\n".join(([line] + old)[:STATUS_LINES]))]
            return
    blocks.append({"type": "context", "block_id": ACTIVITY_BLOCK_ID, "elements": [mrk(line)]})


# ---- the title: a siren while the error is open, a green check and "Resolved" once it is not (user, 2026-12-04)
#
# The alert's title always starts with SIREN, whatever the priority (the priority stays in words: "High · recipe"). Mark resolved, and a
# reprocess that Check status found completed, turn it into ":white_check_mark: Resolved · High · recipe"; a failure of the same job
# after that turns it back into the siren. Both are text edits of the title block (its id starts with TITLE_PREFIX), so they work on a
# message of any earlier look too: whatever icon led the title is replaced. title_status = no leaves the title alone.
SIREN = ":alert:"
# user, 2026-12-07: the title's icon follows the priority. Unknown or missing priority: SIREN.
SEV_ICONS = {"critical": ":alert:", "high": ":orange_alert:", "medium": ":purple_alert:", "low": ":alert-blue:",
             "info": ":green_alert:"}


def siren_for(label):
    """The open alert's title icon for a priority label (Critical, High, Medium, Low, Info)."""
    return SEV_ICONS.get(text_of(label).strip().lower(), SIREN)


RESOLVED_MARK = ":white_check_mark:"
TITLE_PREFIX = "en_title_"
RETRY_BLOCK_ID = "error_notification_retries"       # the grey "Retried 2 times · ..." line right under the title
HEAD_MARK_RE = re.compile("^\\s*(?:(?::[a-z0-9_+\\-]+:|[←-⯿\U0001F000-\U0001FAFF️‍])+\\s*)?(?:Resolved\\s*[·•-]\\s*)?")


def is_title(block):
    return isinstance(block, dict) and block.get("type") == "header" and text_of(block.get("block_id")).startswith(TITLE_PREFIX)


def retitle(blocks, state):
    """Put the title of the alert into `state` ("resolved" or "open"): the icon in front is replaced, the rest of the title is kept.
    Returns whether a title was there."""
    done = False
    for block in blocks:
        if is_title(block):
            old = text_of((block.get("text") or {}).get("text"))
            base = HEAD_MARK_RE.sub("", old, count=1).strip() or old
            level = base.split("·", 1)[0].strip() if "·" in base else ""          # "High · recipe": the priority comes first
            head = "{} Resolved · {}".format(RESOLVED_MARK, base) if state == "resolved" else "{} {}".format(siren_for(level), base)
            block["text"] = dict(block.get("text") or {}, type="plain_text", text=clip(head, 150), emoji=True)
            done = True
    return done


def put_retry_line(blocks, text):
    """The grey retry line (its own block) right under the title; replaced when it is there. Only in a list that holds the title."""
    if not any(is_title(b) for b in blocks):
        return False
    for block in blocks:
        if isinstance(block, dict) and block.get("block_id") == RETRY_BLOCK_ID:
            block["elements"] = [{"type": "mrkdwn", "text": text}]
            return True
    at = next(i for i, b in enumerate(blocks) if is_title(b)) + 1
    blocks.insert(at, {"type": "context", "block_id": RETRY_BLOCK_ID, "elements": [{"type": "mrkdwn", "text": text}]})
    return True


def posted_retries(blocks):
    """The number in the post's grey retry line ("Retried 12 times · ..."), 0 when it has none."""
    for block in blocks:
        if isinstance(block, dict) and block.get("block_id") == RETRY_BLOCK_ID:
            found = re.search(r"Retried ([\d,]+) time", " ".join(text_of(e.get("text")) for e in block.get("elements") or [] if isinstance(e, dict)))
            return int(found.group(1).replace(",", "")) if found else 0
    return 0


def retry_line(count, what, when):
    return "Retried {} · {} {}".format("{:,} time{}".format(count, "" if count == 1 else "s"), what, when)


def reopen_blocks(blocks, line, fresh):
    """The same job failed again: the title is a siren again, `line` leads the status, the Open line is back unless someone has the
    error, and the Reprocess / Mark resolved buttons (and Take it) a click may have taken away are put back. `fresh` is every block of
    the message this failure would have posted (where the buttons come from)."""
    if not any(is_title(b) for b in blocks):
        return False
    retitle(blocks, "open")
    fresh_status = next((b for b in fresh if b.get("block_id") == STATUS_BLOCK_ID), None)
    for block in blocks:
        if block.get("block_id") == STATUS_BLOCK_ID:
            kept = stacked(status_text(blocks), line).split("\n")
            owned = any(re.search(r"looking into it", l, re.I) for l in kept)
            text = "\n".join(kept[: STATUS_LINES - (0 if owned else 1)] + ([] if owned else [status_open()]))
            if block.get("type") == "section":
                block["text"] = {"type": "mrkdwn", "text": text}
                if not owned and not block.get("accessory") and fresh_status and fresh_status.get("accessory"):
                    block["accessory"] = fresh_status["accessory"]
            else:
                block["elements"] = [{"type": "mrkdwn", "text": text}]
    for action_id in (ACT_REPROCESS, ACT_RESOLVE):
        element = next((e for b in fresh if b.get("type") == "actions" and text_of(b.get("block_id")).startswith(ACTIONS_BLOCK_ID)
                        for e in b.get("elements", []) if e.get("action_id") == action_id), None)
        if element:
            add_button(blocks, dict(element))
    # put the row back in the order a fresh alert has (add_button appends: Diagnosis and Jira would come before Reprocess and Mark resolved)
    order = [e.get("action_id") for b in fresh if b.get("type") == "actions" and text_of(b.get("block_id")).startswith(ACTIONS_BLOCK_ID)
             for e in b.get("elements", [])]
    for block in blocks:
        if block.get("type") == "actions" and text_of(block.get("block_id")).startswith(ACTIONS_BLOCK_ID):
            block["elements"] = sorted(block.get("elements", []), key=lambda e: order.index(e.get("action_id")) if e.get("action_id") in order else len(order))
    return True


def fetch_message(cfg, channel, ts, deadline):
    """(message, error): one message of a channel as Slack stores it now. Needs the app's history scope (channels:history for a public
    channel, groups:history for a private one); without it the error says so and the callers carry on without the edit."""
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        return None, str(exc)
    url = SLACK_API + "conversations.history?" + urllib_parse.urlencode(
        {"channel": channel, "latest": ts, "oldest": ts, "inclusive": "true", "limit": 1})
    body, err = http_json("GET", url, {"Authorization": "Bearer " + cfg["slack_bot_token"]}, None, timeout)
    if err or not isinstance(body, dict) or not body.get("ok"):
        return None, clip(err or text_of(as_dict(body).get("error")) or "unknown", 160)
    for message in body.get("messages") or []:
        if isinstance(message, dict) and text_of(message.get("ts")) == ts:
            return message, None
    return None, "the message was not found"


def activity_target(lists):
    """Of a message's block lists, the one that holds the alert (its status or its buttons), else the last one: the attachment of
    the red-bar look."""
    return next((b for b in lists if any(x.get("block_id") == STATUS_BLOCK_ID or text_of(x.get("block_id")).startswith(ACTIONS_BLOCK_ID)
                                         for x in b if isinstance(x, dict))), lists[-1])


def add_button(blocks, element):
    """Put `element` in the alert's own button row (block id error_notification_actions|...), replacing a button with the same
    action id; nested rows (the grid's boxes) too. Returns whether a row took it."""
    done = False
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "actions" and text_of(block.get("block_id")).startswith(ACTIONS_BLOCK_ID):
            kept = [e for e in block.get("elements", []) if e.get("action_id") != element["action_id"]]
            # before the person picker, so the buttons stay together
            at = next((n for n, e in enumerate(kept) if e.get("type") != "button"), len(kept))
            block["elements"] = kept[:at] + [element] + kept[at:]
            done = True
        elif block.get("type") == "layout":
            for row in block.get("rows") or []:
                for item in row.get("items") or []:
                    inner = dict(item.get("block") or {})
                    if isinstance(inner.get("child_blocks"), list):
                        inner["child_blocks"] = [dict(k) for k in inner["child_blocks"]]
                        done = add_button(inner["child_blocks"], element) or done
                    item["block"] = inner
        elif block.get("type") == "container" and isinstance(block.get("child_blocks"), list):
            block["child_blocks"] = [dict(k) for k in block["child_blocks"]]
            done = add_button(block["child_blocks"], element) or done
    return done


def rewrite_message(cfg, channel, ts, message, edit, deadline):
    """chat.update of a message with `edit(blocks)` applied to a copy of each of its block lists. -> (updated, error, the message
    as sent: {text, blocks, attachments})."""
    top, attachments = edit_message(message, edit)
    return send_edited(cfg, channel, ts, message, top, attachments, deadline)


def send_edited(cfg, channel, ts, message, top, attachments, deadline):
    """chat.update with the block lists edit_message() made from `message`. -> (updated, error, the message as sent)."""
    # A message posted as one attachment (the red bar) has no top-level text on purpose: Slack shows that text above the card. An
    # edit must not give it one, so the "Error alert" fallback is only for a message that holds blocks at its top level, and the
    # one an earlier edit already put on a card is cleared (text "" is what removes it).
    shown = text_of(message.get("text"))
    carded = any(isinstance(a, dict) for a in attachments)
    if carded and shown.strip() in ("", "Error alert"):
        shown = ""
    elif not shown:
        shown = "Error alert"
    payload = {"channel": channel, "ts": ts, "text": shown}
    sent = {"text": shown}
    if top is not None:
        payload["blocks"] = sent["blocks"] = top
    if carded:
        payload["attachments"] = sent["attachments"] = attachments
    body, err = slack_call(cfg, "chat.update", payload, deadline)
    return body is not None, err or "", sent


def update_message(cfg, click, line, remove, deadline, keep_open=False, bottom=False, title=None):
    """chat.update with the status line and without the buttons in `remove`. bottom: the line goes in the grey activity block at the
    end of the message instead, and the status block is not touched. title: "resolved" also turns the title into the green check
    (unless title_status = no). -> (updated, error)."""
    message = click["message"]
    if not (click["channel"] and click["message_ts"] and blocks_of(message)):
        return False, "the click did not carry the message"
    seen = []
    if bottom:
        lists = []
        top, attachments = edit_message(message, lists.append)
        patch_activity(activity_target(lists), line)
    else:
        def apply(blocks):
            seen.append(patch_blocks(blocks, line, remove, keep_open))
            if title and cfg["title_status"]:
                retitle(blocks, title)
        top, attachments = edit_message(message, apply)
        if not any(seen):
            return False, "the message has no status block"
    ok, err, _ = send_edited(cfg, click["channel"], click["message_ts"], message, top, attachments, deadline)
    return ok, err


# ------------------------------------------------------------------------------------------------ the error log table


def decode_records(body):
    """[(record_id, fields)] from a data table answer (the query answers with arrays named in `schema`)."""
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
            rid = text_of(item.get("record_id") or item.get("$record_id") or item.get("id")).strip()
            out.append((rid, doc if isinstance(doc, dict) else {}))
        elif isinstance(item, list) and len(item) == 2 and all(isinstance(g, list) for g in item):
            metas, values = item
            rid = next((text_of(v) for n, v in zip(meta_names, metas) if n == "$record_id"), "")
            out.append((rid.strip() or (text_of(metas[0]).strip() if metas else ""), dict(zip(field_names, values))))
    return out


def table_call(cfg, method, path, payload, deadline):
    """One call to the data table API. Tried twice when it was busy (429, 503); a PUT also after a timeout or a 5xx."""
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


def find_row(cfg, field, value, deadline):
    """(record_id, fields) of the newest row whose column `field` equals value, or None."""
    payload = {"where": {field: {"$eq": value}}, "limit": 1, "order": {"by": "$created_at", "direction": "desc"}}
    try:
        body = table_call(cfg, "POST", "query", payload, deadline)
    except FetchError as exc:
        if not re.search(r" 4(00|22): ", str(exc)):
            raise
        payload.pop("order")
        body = table_call(cfg, "POST", "query", payload, deadline)
    records = decode_records(body)
    return records[0] if records else None


def merge_log(old, new):
    text = (text_of(old).rstrip("\n") + "\n" + new).strip("\n") if text_of(old).strip() else new
    if len(text) > ACTION_LOG_LIMIT:
        text = text[-ACTION_LOG_LIMIT:]
        text = text[text.find("\n") + 1:] if "\n" in text else text
    return text


def save_row(cfg, found, master, fields, base_fields, deadline):
    """Update the row (or add one if the job has none). `fields` are the new columns, `base_fields` the old ones: when the table
    does not have the new columns yet (a 400 / 422), only the old ones go. -> (action, record_id, note)."""
    def write(document):
        body = {"document": document}
        if found and found[0]:
            return table_call(cfg, "PUT", "records/" + urllib_parse.quote(found[0], safe=""), body, deadline), "updated"
        return table_call(cfg, "POST", "records", body, deadline), "inserted"

    note = ""
    both = dict(base_fields)
    both.update(fields)
    try:
        body, action = write(both)
    except FetchError as exc:
        if not (fields and re.search(r" 4(00|22): ", str(exc))):
            raise
        note = "the tracking columns are not in the error log table yet, so only the old columns were written"
        if not base_fields:
            return "skipped", "", note
        body, action = write(base_fields)
    saved = decode_records(body)
    return action, (saved[0][0] if saved else "") or (found[0] if found else ""), note


# ------------------------------------------------------------------------------------------------ the actions


def who_line(user):
    return "{} ({})".format(user["name"], user["id"]) if user["id"] and user["name"] != user["id"] else (user["name"] or user["id"])


def common_fields(user, now, action, result, stored, log_result=None):
    """The Last Action columns and the log line every action writes."""
    stamp = now.isoformat()
    line = " | ".join(x for x in (stamp, who_line(user), action, log_result if log_result is not None else result) if x)
    return {TRACK_COLUMNS["last_action"]: action, TRACK_COLUMNS["last_action_by"]: user["name"],
            TRACK_COLUMNS["last_action_by_id"]: user["id"], TRACK_COLUMNS["last_action_by_email"]: user["email"] or None,
            TRACK_COLUMNS["last_action_at"]: stamp, TRACK_COLUMNS["last_action_result"]: clip(result, 500),
            TRACK_COLUMNS["action_log"]: merge_log(stored.get(TRACK_COLUMNS["action_log"]), line)}


def repeat_job(cfg, recipe_id, master, deadline):
    """POST /api/recipes/:recipe_id/repeat_jobs with the master job id. -> {"enqueued", "job_id", "error"}."""
    out = {"enqueued": False, "job_id": "", "error": ""}
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        out["error"] = str(exc)
        return out
    url = "{}/recipes/{}/repeat_jobs".format(cfg["workato_api_base"], urllib_parse.quote(recipe_id))
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Content-Type": "application/json",
               "Accept": "application/json"}
    body, err = http_json("POST", url, headers, {"job_ids": [master]}, timeout)
    if err:
        out["error"] = err
        return out
    body = as_dict(body)
    results = body.get("results") if isinstance(body.get("results"), list) else []
    first = as_dict(results[0]) if results else {}
    job = as_dict(first.get("job"))
    summary = as_dict(body.get("summary"))
    status = text_of(first.get("status")).lower()
    out["job_id"] = text_of(job.get("id") or job.get("handle"))
    out["enqueued"] = (to_int(summary.get("total_enqueued"), 0) or 0) > 0 or status in (
        "enqueued", "queued", "success", "succeeded", "ok", "repeated")
    if not out["enqueued"]:
        out["error"] = clip(text_of(first.get("error") or status or "Workato did not enqueue the repeat"), 300)
    return out


def workato_get(cfg, path, deadline):
    """A plain GET against the Workato API (some answers wrap the body in a top-level "result")."""
    url = cfg["workato_api_base"] + path
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Accept": "application/json"}
    body, err = http_json("GET", url, headers, None, call_timeout(cfg, deadline))
    if err:
        raise FetchError(err)
    body = body if isinstance(body, dict) else {}
    return body["result"] if isinstance(body.get("result"), dict) else body


def job_finished(body):
    """Best guess at whether a Workato job has stopped running: a completed_at, or a status word that reads as terminal. Not
    verified against the live API (the same caveat as error_notification.py's parse_job); an unexpected shape just reads as
    still running, so a check never wrongly calls a live job finished."""
    if text_of(body.get("completed_at")).strip():
        return True
    return text_of(body.get("status")).strip().lower() in JOB_FINISHED_STATUSES


def reprocessed_by(value, stored):
    """'Reprocessed by *Name*' for the check thread: the person comes from the button (u, un), else from the error log row. Their
    Slack id alone is shown as a mention; with nobody known the line says so rather than leave the question open."""
    name = text_of(value.get("un")).strip() or text_of(stored.get(TRACK_COLUMNS["reprocessed_by"])).strip()
    uid = text_of(value.get("u")).strip() or text_of(stored.get(TRACK_COLUMNS["reprocessed_by_id"])).strip()
    who = "*{}*".format(sx(name)) if name else "<@{}>".format(uid) if uid else "someone (not recorded)"
    return "Reprocessed by " + who


class Run(object):
    """Everything one click needs, and what it leaves behind."""

    def __init__(self, cfg, click, job, user, now, result, warnings, deadline):
        self.cfg, self.click, self.job, self.user, self.now = cfg, click, job, user, now
        self.result, self.warnings, self.deadline = result, warnings, deadline
        self.row = None
        self.stored = {}
        self.check_msg = None            # the thread reply with the check button, once this run has posted it

    # -- Slack
    def tell(self, line, remove=(), thread=None, keep_open=False, bottom=False, title=None):
        """The status line on the message (best effort), the reply in the thread, both optional. thread=False skips the thread
        reply entirely (do_reprocess posts its own, with a check-status button, instead); any other value (including the default,
        None) posts one, with `thread` as its text, or `line` when `thread` is blank."""
        cfg, click, result = self.cfg, self.click, self.result
        if cfg["slack_bot_token"] and cfg["update_message"]:
            ok, err = update_message(cfg, click, line, set(remove), self.deadline, keep_open, bottom, title)
            result["message_updated"] = ok
            if not ok and err:
                self.warnings.append("message not updated: " + clip(err, 200))
        if cfg["slack_bot_token"] and cfg["thread_reply"] and thread is not False and click["channel"] and click["message_ts"]:
            body, err = slack_call(cfg, "chat.postMessage", {"channel": click["channel"], "thread_ts": click["thread_ts"] or click["message_ts"],
                                                            "text": thread or line, "unfurl_links": False}, self.deadline)
            result["thread_posted"] = body is not None
            if err:
                self.warnings.append("thread reply not posted: " + clip(err, 200))

    def whisper(self, text):
        """A private message to the person who clicked."""
        cfg, click = self.cfg, self.click
        if not (cfg["slack_bot_token"] and click["channel"] and self.user["id"]):
            return
        body, err = slack_call(cfg, "chat.postEphemeral", {"channel": click["channel"], "user": self.user["id"], "text": text}, self.deadline)
        self.result["private_message_sent"] = body is not None
        if err:
            self.warnings.append("private message not sent: " + clip(err, 200))

    def popup(self, title, text):
        """A pop-up in the middle of the screen with one "Okay" button (a Slack modal: views.open with the click's trigger_id, which
        only lives ~3 seconds, so callers use this before anything slow). Returns whether it opened. When it cannot (no trigger_id, it
        expired, Slack said no) the same words go as a private message instead, so the person is never left with silence."""
        cfg, click = self.cfg, self.click
        if cfg["slack_bot_token"] and click.get("trigger_id"):
            view = {"type": "modal", "title": pt(title, 24), "close": pt("Okay", 24), "blocks": [{"type": "section", "text": mrk(text)}]}
            body, err = slack_call(cfg, "views.open", {"trigger_id": click["trigger_id"], "view": view}, self.deadline)
            if body is not None:
                return True
            self.warnings.append("pop-up not opened, sent as a private message instead: " + clip(err, 200))
        self.whisper(text)
        return False

    def post_check_thread(self, master, recipe_id, job_id):
        """A reply with a 'Check status' button, in its own block (CHECK_BLOCK_ID) so a later click can find and edit just this
        message. The button carries master, recipe_id, the new job id and when this reprocess happened (so a check never reads a
        Failed Again left over from an earlier reprocess as this one's result)."""
        cfg, click = self.cfg, self.click
        if not (cfg["slack_bot_token"] and cfg["thread_reply"] and click["channel"] and click["message_ts"]):
            return
        # who reprocessed rides in the button (u = Slack id, un = name), so every later check can say it without the error log
        who = reprocessed_by({"u": self.user["id"], "un": self.user["name"]}, {})
        waits = cfg["check_wait"] > 0
        head = "*Job is being processed* {}".format(WAIT_ICON) if waits else "⏳ *In progress*"
        detail = "Job `{}` · checking every {} seconds".format(job_id, CHECK_EVERY) if waits else "Job `{}`".format(job_id)
        value = json.dumps({"v": 1, "m": master, "r": recipe_id, "j": job_id, "t": self.now.isoformat(),
                            "u": self.user["id"], "un": clip(self.user["name"], 80)},
                           separators=(",", ":"), ensure_ascii=False)[:1900]
        block = {"type": "section", "block_id": CHECK_BLOCK_ID, "text": mrk(head + "\n" + detail), "expand": True}
        if not waits:                                  # while the step watches the job itself there is nothing to press (user, 2026-12-04)
            block["accessory"] = {"type": "button", "text": pt("🔄 Check status"), "action_id": ACT_CHECK, "value": value}
        who_block = {"type": "context", "block_id": CHECK_CONTEXT_ID, "elements": [mrk(who)]}
        body, err = slack_call(cfg, "chat.postMessage", {"channel": click["channel"], "thread_ts": click["thread_ts"] or click["message_ts"],
                                                        "text": "♻️ Reprocess queued as job {}".format(job_id), "blocks": [block, who_block],
                                                        "unfurl_links": False}, self.deadline)
        self.result["thread_posted"] = body is not None
        if err:
            self.warnings.append("thread status button not posted: " + clip(err, 200))
        elif body and text_of(body.get("ts")):
            self.check_msg = {"ts": text_of(body.get("ts")), "blocks": [block, who_block], "value": value}

    def update_check(self, head, detail, who, button_label=None):
        """Edits the CHECK_BLOCK_ID message this click came from. The main block beside the button has two lines: `head`, the state, and
        under it `detail` (the job, how long, when it was last looked at), so it is clear what is happening. `who` is the small grey line
        at the very end (Reprocessed by ...). The button is relabelled (still running) or goes (finished). A reply posted before the grey
        line existed gets one added."""
        cfg, click, result = self.cfg, self.click, self.result
        if not (cfg["slack_bot_token"] and cfg["update_message"]):
            return
        msg = self.check_msg                 # a reply this very run posted (after a Reprocess), else the one that was clicked
        blocks = [dict(b) for b in (msg["blocks"] if msg else (click["message"].get("blocks") or []))]
        ts, value = (msg["ts"], msg["value"]) if msg else (click["message_ts"], click["value"])
        at = next((n for n, b in enumerate(blocks) if b.get("block_id") == CHECK_BLOCK_ID), None)
        if at is None:
            self.warnings.append("check message not updated: the message has no check block")
            return
        block = blocks[at]
        block["text"] = mrk(head + "\n" + detail)
        if button_label:
            block["accessory"] = {"type": "button", "text": pt(button_label), "action_id": ACT_CHECK, "value": value}
        else:
            block.pop("accessory", None)
        line = {"type": "context", "block_id": CHECK_CONTEXT_ID, "elements": [mrk(who)]}
        who = next((n for n, b in enumerate(blocks) if b.get("block_id") == CHECK_CONTEXT_ID), None)
        if who is None:
            blocks.insert(at + 1, line)
        else:
            blocks[who] = line
        if msg:
            msg["blocks"] = blocks
        body, err = slack_call(cfg, "chat.update", {"channel": click["channel"], "ts": ts,
                                                    "text": (text_of(click["message"].get("text")) if not msg else "") or head,
                                                    "blocks": blocks}, self.deadline)
        result["message_updated"] = body is not None
        if not body and err:
            self.warnings.append("check message not updated: " + clip(err, 200))

    def close_alert(self, line, parent=None):
        """A reprocess went through (Check status found it completed): the ALERT itself, the thread's parent, becomes Resolved too: its
        title turns into the green check, its status line says so, and its buttons go. The click came from the thread reply, so the
        alert is read first (conversations.history: the app needs the channels:history / groups:history scope). Best effort: without
        it the warnings say what is missing and the thread reply still tells the story."""
        cfg, click, result = self.cfg, self.click, self.result
        parent = parent or click["thread_ts"]           # the alert: given (the click was on it), else the thread's parent
        if not (cfg["slack_bot_token"] and cfg["update_message"] and cfg["title_status"] and click["channel"] and parent
                and (parent != click["message_ts"] or self.check_msg)):
            return
        message, err = fetch_message(cfg, click["channel"], parent, self.deadline)
        if message is None:
            self.warnings.append("the alert was not marked resolved: its message could not be read ({}). Slack needs the app's "
                                 "channels:history / groups:history scope for that".format(err))
            return
        touched = []

        def edit(blocks):
            if any(is_title(b) for b in blocks):
                patch_blocks(blocks, line, {ACT_REPROCESS, ACT_RESOLVE, ACT_ACK, ACT_ASSIGN})
                touched.append(retitle(blocks, "resolved"))
        top, attachments = edit_message(message, edit)
        if not any(touched):
            self.warnings.append("the alert was not marked resolved: its message has no title block")
            return
        ok, err, _ = send_edited(cfg, click["channel"], parent, message, top, attachments, self.deadline)
        result["alert_updated"] = ok
        if not ok:
            self.warnings.append("the alert was not marked resolved: " + clip(err, 200))

    def post_thread(self, text, broadcast=False):
        """A plain reply in the thread (used to bring a failed-again error back). broadcast: also shown in the channel, so it notifies."""
        cfg, click = self.cfg, self.click
        if not (cfg["slack_bot_token"] and cfg["thread_reply"] and click["channel"] and click["message_ts"]):
            return
        payload = {"channel": click["channel"], "thread_ts": click["thread_ts"] or click["message_ts"], "text": text, "unfurl_links": False}
        if broadcast:
            payload["reply_broadcast"] = True
        body, err = slack_call(cfg, "chat.postMessage", payload, self.deadline)
        self.result["thread_posted"] = body is not None
        if err:
            self.warnings.append("thread reply not posted: " + clip(err, 200))

    # -- the table
    def load_row(self):
        cfg = self.cfg
        if not cfg["workato_api_token"]:
            self.warnings.append("no workato_api_token: the error log was not read or written")
            return
        try:
            found = find_row(cfg, BASE_COLUMNS["master_job_id"], self.job["master"], self.deadline) if self.job["master"] else None
            if not found and self.click["message_ts"]:
                found = find_row(cfg, TRACK_COLUMNS["slack_ts"], self.click["message_ts"], self.deadline)
        except Exception as exc:  # noqa: BLE001
            self.warnings.append("error log not read: " + clip(str(exc), 200))
            return
        self.row = found
        self.stored = found[1] if found else {}

    def write(self, fields, base_fields=None):
        cfg, result = self.cfg, self.result
        if not cfg["workato_api_token"]:
            return
        base = dict(base_fields or {})
        if self.job["master"].startswith(SUMMARY_PREFIX):           # a summary message is about many errors: it has no row
            return
        if not self.row and not self.job["master"]:
            self.warnings.append("no error log row for this click, and no job to make one for")
            return
        if not self.row:
            # The job has no row (its logging failed, or it is older than the log): make one. A status is
            # needed, or the old summary recipe would count the row as an error nobody was told about.
            base.setdefault(BASE_COLUMNS["status"], "Notified")
            base.setdefault(BASE_COLUMNS["master_job_id"], self.job["master"])
            base.setdefault(BASE_COLUMNS["recipe_id"], self.job["recipe_id"])
            base.setdefault(BASE_COLUMNS["recipe_name"], self.job["recipe_name"] or "Unknown recipe")
            base.setdefault(BASE_COLUMNS["job_id"], self.job["job_id"] or self.job["master"])
            base.setdefault("Date", self.now.date().isoformat())
        clean = {k: v for k, v in fields.items() if v is not None}
        try:
            action, rid, note = save_row(cfg, self.row, self.job["master"], clean, base, self.deadline)
        except Exception as exc:  # noqa: BLE001
            result.update({"row_action": "failed", "row_error": clip(str(exc), 300)})
            self.warnings.append("error log not written: " + clip(str(exc), 240))
            return
        result.update({"row_action": action, "row_record_id": rid})
        if note:
            self.warnings.append(note)


def refuse(run, why, line):
    run.result.update({"refused": why, "result": line, "handled": True})
    run.whisper(line)


NO_REPROCESS_RIGHT = "Sorry, you do not have privilege to reprocess this job."
NO_JIRA_RIGHT = "Sorry, you do not have privilege to create Jira tickets."


def not_allowed_to_reprocess(cfg, user_id, channel=""):
    return not may_act(cfg, user_id, channel)


def do_reprocess(run):
    cfg, job, user, now, result = run.cfg, run.job, run.user, run.now, run.result
    if not (job["master"] and job["recipe_id"]):
        return refuse(run, "no job", "This message does not say which job to reprocess.")
    if not cfg["workato_api_token"]:
        return refuse(run, "no workato_api_token", "Reprocess is not set up: the step has no Workato token.")
    if not_allowed_to_reprocess(cfg, user["id"], run.click["channel"]):         # click_flow normally stops this earlier, with the pop-up
        result.update({"refused": "not allowed", "result": NO_REPROCESS_RIGHT, "handled": True})
        run.popup("Reprocess", NO_REPROCESS_RIGHT)
        return
    stored = run.stored
    # user, 2026-12-04: "remove all these restrictions when I am in dev ... I do a lot of testing": in Development neither the cooldown nor the
    # count limit applies. The environment rides in the button (e); a button without it is treated as production, so both guards stay.
    # (Who may click is not one of them: the team list is checked for every environment.)
    dev = text_of(job.get("environment")).strip().lower().startswith("dev")
    last = parse_when(stored.get(TRACK_COLUMNS["reprocessed_at"]))
    if not dev and last and cfg["cooldown_minutes"] and timedelta(0) <= now - last < timedelta(minutes=cfg["cooldown_minutes"]):
        who = text_of(stored.get(TRACK_COLUMNS["reprocessed_by"])) or "someone"
        ago = max(1, int((now - last).total_seconds() // 60))
        again = text_of(stored.get(TRACK_COLUMNS["reprocess_job_id"]))
        return refuse(run, "cooldown", "Already reprocessed {} min ago by {}{}. Give it a moment before trying again.".format(
            ago, who, " (job {})".format(again) if again else ""))
    count = to_int(stored.get(BASE_COLUMNS["reprocess_count"]), 0) or 0
    if count >= cfg["max_reprocess"] and not dev:
        return refuse(run, "max reprocess", "This job has been reprocessed {} times already (the limit is {}). "
                      "Look at the cause instead of running it again.".format(count, cfg["max_reprocess"]))
    out = repeat_job(cfg, job["recipe_id"], job["master"], run.deadline)
    result.update({"reprocess_attempted": True, "reprocess_enqueued": out["enqueued"], "reprocess_job_id": out["job_id"],
                   "reprocess_error": out["error"], "handled": True})
    if out["enqueued"]:
        said = "queued as job {}".format(out["job_id"]) if out["job_id"] else "queued"
        fields = common_fields(user, now, "Reprocess", said, run.stored)
        fields.update({TRACK_COLUMNS["reprocessed_by"]: user["name"], TRACK_COLUMNS["reprocessed_by_id"]: user["id"],
                       TRACK_COLUMNS["reprocessed_by_email"]: user["email"] or None, TRACK_COLUMNS["reprocessed_at"]: now.isoformat(),
                       TRACK_COLUMNS["reprocess_job_id"]: out["job_id"] or None, TRACK_COLUMNS["reprocess_source"]: SOURCE,
                       TRACK_COLUMNS["reprocess_result"]: "enqueued", TRACK_COLUMNS["reprocess_error"]: ""})
        run.write(fields, {BASE_COLUMNS["status"]: "Reprocessed", BASE_COLUMNS["reprocess_count"]: count + 1,
                           BASE_COLUMNS["reprocess_flag"]: False})
        result["result"] = "Reprocess {}".format(said)
        line = "♻️ *Reprocess queued* by <@{}> · {}{}".format(user["id"], slack_when(now),
                                                              " · job `{}`".format(out["job_id"]) if out["job_id"] else "")
        if out["job_id"]:
            # a thread message of its own, with a button to check on it later, instead of a plain line nobody can follow up on
            run.tell(line, remove={ACT_REPROCESS}, thread=False)   # resolving and acknowledging stay possible
            run.post_check_thread(job["master"], job["recipe_id"], out["job_id"])
            if run.check_msg and cfg["check_wait"] > 0:        # watch the job here, on the button, instead of waiting for a click
                queued = result["result"]
                watch_job(run, job["recipe_id"], out["job_id"], now, reprocessed_by({"u": user["id"], "un": user["name"]}, {}), True)
                result["result"] = queued                          # this click's answer stays "Reprocess queued"; check_result says how it ended
        else:
            run.tell(line, remove={ACT_REPROCESS},
                     thread="♻️ {} reprocessed this job: {}.".format(sx(user["name"]), said))
        return
    said = "failed: " + clip(out["error"], 200)
    fields = common_fields(user, now, "Reprocess", said, run.stored)
    fields.update({TRACK_COLUMNS["reprocess_source"]: SOURCE, TRACK_COLUMNS["reprocess_result"]: "failed",
                   TRACK_COLUMNS["reprocess_error"]: clip(out["error"], 400)})
    run.write(fields)                                   # the old columns stay as they were: nothing was reprocessed
    result["result"] = "Reprocess " + said
    result["error"] = "reprocess failed: " + clip(out["error"], 300)
    line = "{} *Reprocess failed* ({}) · {} · {}".format(ERROR_ICON, sx(user["name"]), slack_when(now), sx(clip(out["error"], 160)))
    run.tell(line, remove=(), thread="{} Reprocess by {} failed: {}".format(ERROR_ICON, sx(user["name"]), sx(clip(out["error"], 200))))
    run.whisper("The reprocess did not start: {}".format(clip(out["error"], 300)))


def do_acknowledge(run):
    user, now = run.user, run.now
    already = text_of(run.stored.get(TRACK_COLUMNS["acknowledged_by"]))
    fields = common_fields(user, now, "Acknowledge", "acknowledged", run.stored)
    fields.update({TRACK_COLUMNS["acknowledged_by"]: user["name"], TRACK_COLUMNS["acknowledged_at"]: now.isoformat()})
    run.write(fields)
    run.result.update({"handled": True, "result": "Taken by " + user["name"]})
    run.tell("🙋 <@{}> *is looking into it* · {}".format(user["id"], slack_when(now)), remove={ACT_ACK},
             thread="👀 {} is looking at this{}.".format(sx(user["name"]), " (it was already acknowledged by {})".format(sx(already)) if already else ""))


def do_resolve(run):
    cfg, user, now = run.cfg, run.user, run.now
    if not may_act(cfg, user["id"], run.click["channel"]):
        return refuse(run, "not allowed", "You are not on the list of people who may resolve errors.")
    fields = common_fields(user, now, "Resolve", "resolved", run.stored)
    fields.update({TRACK_COLUMNS["resolved_by"]: user["name"], TRACK_COLUMNS["resolved_at"]: now.isoformat()})
    run.write(fields)
    run.result.update({"handled": True, "result": "Resolved by " + user["name"]})
    run.tell("✅ *Resolved* by <@{}> · {}".format(user["id"], slack_when(now)), remove={ACT_REPROCESS, ACT_RESOLVE, ACT_ACK, ACT_ASSIGN},
             thread="✅ {} marked this error as resolved.".format(sx(user["name"])), title="resolved")


def do_assign(run):
    cfg, user, now, click = run.cfg, run.user, run.now, run.click
    target = click["selected_user"]
    if not target:
        return refuse(run, "no user", "Pick a person to assign this to.")
    other = slack_user(cfg, target, "", run.deadline) if target != user["id"] else dict(user)
    fields = common_fields(user, now, "Assign", "assigned to {}".format(who_line(other)), run.stored)
    fields[TRACK_COLUMNS["assigned_to"]] = who_line(other)
    run.write(fields)
    run.result.update({"handled": True, "assigned_user_id": target, "result": "Assigned to " + other["name"]})
    run.tell("🙋 *Assigned to* <@{}> by <@{}> · {}".format(target, user["id"], slack_when(now)), remove=(),
             thread="🙋 <@{}> this error was assigned to you by {}.".format(target, sx(user["name"])))


def do_feedback(run):
    user, now, click = run.user, run.now, run.click
    value = click["value"].strip().lower()
    if value not in ("positive", "negative"):
        return refuse(run, "bad feedback", "That feedback was not positive or negative.")
    stamp = now.isoformat()
    line = " | ".join((stamp, who_line(user), "AI feedback", value))
    run.write({TRACK_COLUMNS["ai_feedback"]: value, TRACK_COLUMNS["action_log"]: merge_log(run.stored.get(TRACK_COLUMNS["action_log"]), line)})
    run.result.update({"handled": True, "feedback": value, "result": "AI feedback: " + value})
    run.whisper("Thanks for the feedback: {}.".format("glad it helped" if value == "positive" else "noted, the analysis needs work"))


def do_check(run):
    """The 'Check status' button on a reprocess's thread reply. Workato's job status says whether the new job is still running;
    once it is finished, the error log row (keyed on the same master job, same as everywhere else in these two steps) is what says
    whether it actually went through: Workato calls a handled error a success, so the row's Status is the one to trust."""
    cfg, click, now, result = run.cfg, run.click, run.now, run.result
    job_id, recipe_id = run.job["job_id"], run.job["recipe_id"]
    if not (job_id and recipe_id):
        return refuse(run, "no job", "This button does not say which job to check.")
    if not cfg["workato_api_token"]:
        return refuse(run, "no workato_api_token", "Checking needs a Workato token.")
    result["handled"] = True
    try:
        value = json.loads(click["value"]) if click["value"].strip().startswith("{") else {}
    except ValueError:
        value = {}
    reprocessed_at = parse_when(value.get("t"))
    value = value if isinstance(value, dict) else {}
    by = reprocessed_by(value, run.stored)
    run.check_msg = None                       # the reply that was clicked, not one this run posted
    watch_job(run, recipe_id, job_id, reprocessed_at, by, False)


def row_failed_again(run, reprocessed_at):
    """Does the error log row say the reprocessed job failed again? Its Status is Failed Again and its Error TimeStamp is not older than
    this reprocess (so an old failure is never shown as the new one)."""
    status = text_of(run.stored.get(BASE_COLUMNS["status"])).strip().lower()
    error_ts = parse_when(run.stored.get("Error TimeStamp"))
    return status == "failed again" and (not reprocessed_at or not error_ts or error_ts >= reprocessed_at)


def finish_check(run, failed_again, by, at, job_id=""):
    """The job is finished. Failed again: the thread reply says so and the error comes back as a new reply. Otherwise it completed:
    the reply says so and the alert itself becomes Resolved (green check)."""
    result = run.result
    log_fields = common_fields(run.user, at, "Check", "failed again" if failed_again else "completed", run.stored)
    if failed_again:
        message = text_of(run.stored.get("Error Message")).strip() or "(the error log row has no error message)"
        result.update({"check_result": "failed_again", "result": "failed again"})
        log_fields[TRACK_COLUMNS["reprocess_result"]] = "failed_again"
        run.write(log_fields)
        run.update_check("{} *Failed again*".format(ERROR_ICON), "Job `{}` · {}".format(job_id, slack_when(at)), by)
        shown = clip(message, 2800).replace('''```''', "'''")
        # no icon and no name: the status message above has both. repeat_notice = channel also shows it in the channel (a notification)
        run.post_thread("*The reprocessed job failed again*\n```{}```".format(shown), run.cfg["repeat_notice"] == "channel")
    else:
        result.update({"check_result": "completed", "result": "completed"})
        log_fields[TRACK_COLUMNS["reprocess_result"]] = "completed"
        run.write(log_fields)
        if run.cfg["resolve_on_complete"]:
            run.update_check("✅ *Completed*", "Job `{}` · {}".format(job_id, slack_when(at)), by)
            run.close_alert("✅ *Resolved* · {} and it completed · {}".format(by, slack_when(at)),
                            run.click["message_ts"] if run.check_msg else None)
        else:
            # user, 2026-12-04: a finished job is NOT a resolved error. The recipes catch their errors, so Workato calls the job a success
            # even when it failed, and the error recipe's row (the only proof of a failure) can arrive after any wait. The alert is left as
            # it is; if the job failed, that call updates this same post (retry count) and a person marks it resolved.
            run.update_check("*The job finished*", "Job `{}` · {}\nNo error has been reported for it so far. If the recipe caught one, the alert above "
                             "will update with it.".format(job_id, slack_when(at)), by)


def watch_job(run, recipe_id, job_id, reprocessed_at, by, fresh):
    """Look at the reprocessed job every CHECK_EVERY seconds for check_wait seconds, with the hourglass on the button; when it
    finishes, finish_check. Still running at the end: the button says "Click to check status" and the next click runs this again.
    Workato's job status only says running or finished; a handled error counts as a success there, so once it is finished the error log
    row says whether it really went through. The error recipe writes that row some seconds after the job ends, so a finished job whose
    row says nothing yet is given CHECK_GRACE seconds before it counts as completed. check_wait = 0: one look, no loop (the old
    behaviour). fresh: the button was posted a moment ago, so the first update is skipped."""
    cfg, result = run.cfg, run.result
    wait = cfg["check_wait"]
    path = "/recipes/{}/jobs/{}".format(urllib_parse.quote(recipe_id), urllib_parse.quote(job_id))
    t0 = clock()
    end = t0
    if wait > 0:
        hard_end = run.deadline - cfg["time_budget"] + CHECK_HARD         # the step is cut at 90 s: the loop ends well before
        run.deadline = max(run.deadline, hard_end)
        end = t0 + min(wait, max(0.0, hard_end - time.time()))
    seen_done, n, state = None, 0, "running"
    while True:
        n += 1
        at = run.now + timedelta(seconds=clock() - t0)
        if wait > 0 and not (fresh and n == 1):
            if state == "running":
                run.update_check("*Job is being processed* {}".format(WAIT_ICON),
                                 "Job `{}` · {} s so far".format(job_id, int(clock() - t0)), by)
            else:
                run.update_check("*The job finished* {}".format(WAIT_ICON), "Job `{}` · confirming the result".format(job_id), by)
        try:
            body = workato_get(cfg, path, run.deadline)
        except Exception as exc:  # noqa: BLE001 - a failed check must never raise
            run.warnings.append("job status not read: " + clip(str(exc), 200))
            if wait > 0 and clock() + CHECK_EVERY <= end:
                nap(CHECK_EVERY)                                           # one failed look is not the end: try again
                continue
            result["result"] = "check failed: " + clip(str(exc), 200)
            if wait > 0:
                run.update_check("{} *Could not read the job*".format(ERROR_ICON), "Job `{}` · {}".format(job_id, slack_when(at)), by,
                                 "🔄 Click to check status")
            run.whisper("Could not check the job right now: {}".format(clip(str(exc), 200)))
            return
        if not job_finished(body):
            state = "running"
        else:
            if wait > 0:
                run.load_row()                                             # the error recipe may have written it since
            if row_failed_again(run, reprocessed_at):
                return finish_check(run, True, by, at, job_id)
            if wait <= 0:
                return finish_check(run, False, by, at, job_id)
            if seen_done is None:
                seen_done = clock()
            age = clock() - seen_done
            done_at = parse_when(body.get("completed_at"))
            if done_at:
                age = max(age, (datetime.now(timezone.utc) - done_at).total_seconds())
            if age >= CHECK_GRACE:
                return finish_check(run, False, by, at, job_id)
            state = "settling"
        if wait <= 0:
            result["check_result"], result["result"] = "running", "still running"
            run.update_check("⏳ *Still running*", "Job `{}` · last checked {}".format(job_id, slack_when(at)), by, "🔄 Check again")
            return
        if clock() + CHECK_EVERY > end:                                    # the time for this click is used up: hand it back
            result["check_result"], result["result"] = "running", "still running"
            # the time for this click is used up: only now is there a button, to check by hand (the next click runs the same cycle again)
            run.update_check("⏳ *The job is still in progress*" if state == "running" else "*The job finished*",
                             "Job `{}` · last checked {}\n{}".format(
                                 job_id, slack_when(at), "Click the button to check again by hand." if state == "running" else
                                 "The result is not confirmed yet. Click the button to check again by hand."), by, "🔄 Click to check status")
            return
        nap(CHECK_EVERY)


# ------------------------------------------------------------------------------------------------ Diagnose with AI
#
# Two calls of this step, with the recipe's genie step between them (the recipe does the IF on action = call_genie, or on
# genie_requested = true, or on the action id error_notification_call_genie):
#   1. the CLICK on "Diagnosis" -> this step posts a "Diagnosing..." reply in the thread and returns `genie_prompt` (all it
#      knows: ids, the error, the systems, what the alert said, the error log row) and `genie_context` (where to answer).
#   2. the recipe sends genie_prompt to the error troubleshooter genie (genie_error_troubleshooter.md), which reads the job and the
#      recipe in Workato and answers; then this step is called again with genie_response + genie_context (mode = genie), and
#      replaces the "Diagnosing..." reply (genie_context carries its ts) with the analysis. Nothing here calls the genie: that is the recipe's step.
# No failed record rows go in the prompt (they can hold learner data), only the error, the counts and the ids.
# The answer is posted the way the genie responder (genie_console/responder/responder.py) lays one out: header, a divider between
# sections, native tables, thumbs; md_to_mrkdwn, split_sections and native_table below are ported from it (a Workato step cannot import it).

GENIE_BRIEF = """Analyse why this Workato recipe job failed. Explain what went wrong in business terms first, then the technical cause and the fix.

# The failure (from the alert)
{facts}

# What the alert said
{alert}

# What to do
1. Read the job in Workato with your tools: the master job {master} of recipe {recipe_id} (job handle {job_id}). Read the recipe itself too. Do not guess what a tool can tell you.
2. Walk the job from its start (the trigger) to the step that failed, in order: what each step did, with which input, what it returned, and whether it succeeded. Use the recipe's own step comments and names. Stop at the failing step and look at its input and error closely; a callable recipe or function that was called is part of the flow, so check that it was running.
3. Find the root cause and say how sure you are. If something cannot be read (a tool failed, no access), say so and do not fill the gap with a guess.

# How to answer (this is posted to Slack, keep it under about 3,500 characters)
Use these sections, in this order, each starting with its title in bold (*Title*):
*In plain words*: two or three sentences a non-technical person understands. No step numbers, no field names.
*Business impact*: who or what is affected, how much, and whether data was lost or only delayed.
*What happened, step by step*: the flow from the trigger to the error, one short line per step: ✅ for a step that worked, ❌ for the one that failed, ⚪ for steps never reached.
*Root cause*: the technical reason, with the evidence (step, field, value or missing value, status).
*How to fix it*: numbered steps, and who does each (recipe owner, Salesforce admin, data team).
*After the fix*: is it safe to reprocess this job, and could it create duplicates or other side effects?
*Confidence*: high, medium or low, and what you could not verify.
Recipes: never write a recipe id or a recipe number in the answer. Name a recipe by its name, as a Slack link with the id only inside the link: <https://app.workato.com/recipes/RECIPE_ID|Recipe name>. Job ids may be written in `code`.
Formatting: Slack mrkdwn only (*bold*, `code`, "•" bullets, numbered lines). No tables, no # headings. Never write personal data (names or emails of learners, record values); use ids and counts."""


def message_text(message, cfg, limit=3000):
    """The words of the alert as shown in Slack (title, headline, error, status, cards), without the failed-records table, the
    buttons or anything else that is not prose."""
    def strings(x, out):
        if isinstance(x, dict):
            for key, val in x.items():
                if key in ("accessory", "value", "action_id", "block_id", "image_url"):
                    continue
                if key == "text" and isinstance(val, str):
                    out.append(val)
                else:
                    strings(val, out)
        elif isinstance(x, list):
            for item in x:
                strings(item, out)
    lines = []
    for blocks in blocks_of(message):
        for block in blocks:
            if isinstance(block, dict) and block.get("type") in ("header", "section", "context", "rich_text"):
                parts = []
                strings(block, parts)
                line = "".join(parts).strip() if block.get("type") == "rich_text" else " ".join(p.strip() for p in parts if p.strip())
                if line:
                    lines.append(line)
    return clip("\n".join(lines), limit)


def genie_prompt(run):
    """Everything this step knows about the failure, as the message to send to the troubleshooter genie."""
    cfg, job, stored, click = run.cfg, run.job, run.stored, run.click
    def row(column):
        return text_of(stored.get(column)).strip()
    systems = " > ".join(x for x in ("{}{}".format(row("Source System"), " ({})".format(row("Source Object")) if row("Source Object") else ""),
                                     "Workato", "{}{}".format(row("Target System"), " ({})".format(row("Target Object")) if row("Target Object") else "")) if x.strip())
    lines = [("Environment", job.get("environment")), ("Priority", job.get("priority")),
             ("Recipe", "{} (id {})".format(job.get("recipe_name") or row("Recipe Name"), job.get("recipe_id")) if job.get("recipe_id") else job.get("recipe_name")),
             ("Master job", job.get("master")), ("Job handle", job.get("job_id")), ("Job link", row("Job URL")),
             ("Error time", row("Error TimeStamp")), ("Systems (source > Workato > target)", systems if row("Source System") or row("Target System") else ""),
             ("Status in the error log", row("Status")), ("Reprocessed so far", "{} time(s)".format(row("Reprocess Count")) if row("Reprocess Count") else ""),
             ("Alert reference", job.get("signature")),
             ("Error message (error log)", clip(row("Error Message"), 1500))]
    facts = "\n".join("- {}: {}".format(k, text_of(v).strip()) for k, v in lines if text_of(v).strip()) or "- (the alert carried no ids)"
    alert = message_text(click["message"], cfg)
    if cfg["genie_mask_pii"]:                     # Slack shows addresses; what goes to the AI does not (unless told "no")
        facts, alert = (EMAIL_RE.sub(lambda m: "•••@" + m.group().split("@", 1)[1], x) for x in (facts, alert))
    return clip(GENIE_BRIEF.format(facts=facts, alert=alert or "(the alert text was not part of the click)",
                                   master=job.get("master") or "?", recipe_id=job.get("recipe_id") or "?",
                                   job_id=job.get("job_id") or job.get("master") or "?"), 12000)


def do_diagnose(run):
    """'Diagnosis': tell the thread, hand the recipe a prompt for the genie and where to answer (see the block above)."""
    cfg, job, user, now, result, click = run.cfg, run.job, run.user, run.now, run.result, run.click
    if not job["master"]:
        return refuse(run, "no job", "This message does not say which job to diagnose.")
    result["handled"] = True
    # "Diagnosis requested by <who>" goes in a grey context block at the bottom of the message (user, 2026-11-23), so the status
    # section with Take it stays as it was: asking for a diagnosis does not change who owns the error. diagnosis_on_status = yes is
    # the old way: the line on the status line, "Open · nobody has picked this up yet" kept under it.
    asked = "{} *{} requested* by <@{}> · {}".format(AI_ICON, DIAGNOSE_LABEL, user["id"], slack_when(now))
    if cfg["diagnosis_on_status"]:
        run.tell(asked, remove=(), thread=False, keep_open=True)
    else:
        run.tell(asked, remove=(), thread=False, bottom=True)
    thread_ts, progress_ts = click["thread_ts"] or click["message_ts"], ""
    if cfg["slack_bot_token"] and cfg["thread_reply"] and click["channel"] and thread_ts:
        # short on purpose (user, 2026-11-22): the line, a spinner emoji, and who asked in a grey context line under it
        body, err = slack_call(cfg, "chat.postMessage", {"channel": click["channel"], "thread_ts": thread_ts, "unfurl_links": False,
                                                        "text": AI_ICON + " Diagnosing…",
                                                        "blocks": [sl_section(AI_ICON + " Diagnosing…  :loading-2:"),
                                                                   sl_context("Asked by {}".format(sx(user["name"])))]},
                               run.deadline)
        result["thread_posted"] = body is not None
        progress_ts = text_of(as_dict(body).get("ts"))
        if err:
            run.warnings.append("thread reply not posted: " + clip(err, 200))
    context = {"v": 1, "channel": click["channel"], "thread_ts": thread_ts, "progress_ts": progress_ts, "master": job["master"],
               "recipe_id": job["recipe_id"], "job_id": job["job_id"], "recipe_name": job["recipe_name"],
               "user_id": user["id"], "user_name": user["name"], "t": now.isoformat()}
    result.update({"genie_requested": True, "genie_prompt": genie_prompt(run), "result": "AI diagnosis requested",
                   "genie_context": json.dumps(context, separators=(",", ":"), ensure_ascii=False)})
    run.write(common_fields(user, now, "Diagnose", "AI diagnosis requested", run.stored))


RECIPE_ID_IN_CODE = re.compile(r"`(?:id:\s*)?(\d{6,10})`")
RECIPE_ID_AFTER_WORD = re.compile(r"(?i)\b(recipe)(?:\s+id)?[:#\s]+(\d{6,10})\b")
RECIPE_ID_PAREN = re.compile(r"(?i)\(\s*id:\s*(\d{6,10})\s*\)")
MAX_RECIPE_LOOKUPS = 6


def recipe_link(recipe_id, name):
    """A recipe as its clickable name: the id lives only inside the link (user, 2026-11-22: show names, not recipe ids)."""
    return "<https://app.workato.com/recipes/{}|{}>".format(recipe_id, sx(clip(name, 90)).replace("|", "/"))


def name_recipes(text, cfg, deadline, warnings, known=None):
    """Recipe ids the genie wrote anyway become the recipe's name: `52902528` -> a link with the name, "recipe 52902528" -> "recipe
    <link>", "(id: 52902528)" -> "(name)". A number is only replaced when Workato says it is a recipe (up to MAX_RECIPE_LOOKUPS
    lookups; `known` = {id: name} needs none), so a connection id or a count is left alone. Inside a code block there is no link, so
    the plain name goes there. A lookup that fails leaves the id as it was."""
    ids = (set(RECIPE_ID_IN_CODE.findall(text)) | {m[1] for m in RECIPE_ID_AFTER_WORD.findall(text)}
           | set(RECIPE_ID_PAREN.findall(text)))
    names = {k: v for k, v in (known or {}).items() if k in ids and v}
    lookups = failed = 0
    for rid in sorted(ids - set(names)):
        if not cfg["workato_api_token"] or lookups >= MAX_RECIPE_LOOKUPS:
            break
        lookups += 1
        try:
            body = workato_get(cfg, "/recipes/{}?exclude_code=yes".format(urllib_parse.quote(rid)), deadline)
        except Exception:  # noqa: BLE001 - a 404 means "not a recipe"; anything else only leaves the id
            failed += 1
            continue
        if text_of(as_dict(body).get("name")).strip():
            names[rid] = text_of(body["name"]).strip()
    if failed and not names:
        warnings.append("recipe names not looked up ({} lookups failed): the answer keeps its ids".format(failed))
    if not names:
        return text
    def plain_in_code(part):
        for rid, name in names.items():
            shown = sx(name).replace("\\", "/")
            part = re.sub(r"\(\s*id:\s*{}\s*\)".format(rid), lambda m: "(" + shown + ")", part)
            part = re.sub(r"(?<!\d){}(?!\d)".format(rid), lambda m: shown, part)
        return part

    def linked_in_prose(part):
        part = RECIPE_ID_IN_CODE.sub(lambda m: recipe_link(m.group(1), names[m.group(1)]) if m.group(1) in names else m.group(0), part)
        spans = part.split("`")                                   # what is left inside inline code has no link: the plain name
        for j in range(len(spans)):
            if j % 2:
                spans[j] = plain_in_code(spans[j])
                continue
            for rid, name in names.items():
                link = recipe_link(rid, name)
                spans[j] = re.sub(r"(?i)\b(recipe)(?:\s+id)?[:#\s]+{}\b".format(rid), lambda m: m.group(1) + " " + link, spans[j])
                spans[j] = re.sub(r"\(\s*id:\s*{}\s*\)".format(rid), lambda m: "(" + link + ")", spans[j])
        return "`".join(spans)

    pieces = text.split("```")                                    # odd pieces are code blocks
    return "```".join(plain_in_code(piece) if i % 2 else linked_in_prose(piece) for i, piece in enumerate(pieces))


def genie_text(raw):
    """The genie's answer as text: a string, or what an action returns (an object with response / text / answer / ...)."""
    if isinstance(raw, str) and raw.strip().startswith(("{", "[")):
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
    if isinstance(raw, dict):
        for key in ("response", "answer", "text", "output", "message", "content", "result"):
            if text_of(raw.get(key)).strip():
                return genie_text(raw[key])
        return ""
    if isinstance(raw, list):
        return "\n".join(x for x in (genie_text(i) for i in raw) if x)
    return text_of(raw).strip()


# ---- the answer, made to look like the genie responder's (genie_console/responder/responder.py: to_mrkdwn, split_sections,
# native tables, dividers, header, thumbs). That file cannot be imported from a Workato step, so the logic is ported here.

DIVIDER_MARK = "\x00divider\x00"        # stands in for a markdown rule until the blocks are built
TABLE_MARK = "\x00table:{}\x00"         # stands in for a table until the blocks are built
TABLE_MARK_RE = re.compile(r"\x00table:(\d+)\x00")
HEADER_RE = re.compile(r"^\s*#{1,2}[ \t]+(.+?)[ \t]*#*[ \t]*(?:\n|$)")
MD_LABEL = r"(?:[^\[\]]|\[[^\[\]]*\])+"           # a link's label may hold brackets: "[FIN] - recipe"
CELL_TOKEN = re.compile(r"`[^`]+`|\*\*[^*]+?\*\*|\[" + MD_LABEL + r"\]\(https?://[^)\s]+\)|\*[^*\s][^*]*\*")
CELL_LINK = re.compile(r"\[(" + MD_LABEL + r")\]\((https?://[^)\s]+)\)")
SLACK_LINK = re.compile(r"<(https?://[^|>\s]+)\|([^>\n]+)>")
SLACK_BARE_LINK = re.compile(r"<(https?://[^|>\s]+)>")
KEEP_LINK = re.compile(r"<(?:https?://|mailto:)[^<>\s|]+(?:\|[^<>\n]*)?>")


def neutralize(text):
    """& < > escaped everywhere except in a real link (<https://...|label>), so a mention (<@U..>, <!channel>) in an answer can
    never ping anyone, while a link the genie wrote the Slack way stays a link."""
    text, out, pos = text_of(text).replace("\r\n", "\n"), [], 0
    for match in KEEP_LINK.finditer(text):
        out.append(sx(text[pos:match.start()]))
        out.append(match.group(0))
        pos = match.end()
    out.append(sx(text[pos:]))
    return "".join(out)


def md_inline(text):
    """Bold, strike and links, outside `inline code` only."""
    parts = text.split("`")
    for i in range(0, len(parts), 2):
        part = re.sub(r"\*\*(.+?)\*\*", r"*\1*", parts[i])
        part = re.sub(r"__(.+?)__", r"*\1*", part)
        part = re.sub(r"~~(.+?)~~", r"~\1~", part)
        parts[i] = re.sub(r"\[(" + MD_LABEL + r")\]\((https?://[^)\s]+)\)",
                          lambda m: "<{}|{}>".format(m.group(2), m.group(1).replace("|", "/")), part)
    return "`".join(parts)


def slack_links_to_markdown(text):
    """<url|label> -> [label](url) outside `code`: in a table row the | of a Slack link would cut the cell in two."""
    parts = text.split("`")
    for i in range(0, len(parts), 2):
        parts[i] = SLACK_LINK.sub(lambda m: "[{}]({})".format(m.group(2).replace("|", "/"), m.group(1)), parts[i])
        parts[i] = SLACK_BARE_LINK.sub(r"\1", parts[i])
    return "`".join(parts)


def cell_elements(text, bold=False):
    """A table cell's markdown (`code`, **bold**, *italic*, [link](url)) as rich_text elements."""
    elements, position = [], 0

    def add(piece, **style):
        if bold:
            style["bold"] = True
        element = {"type": "text", "text": piece}
        if style:
            element["style"] = style
        elements.append(element)

    for match in CELL_TOKEN.finditer(text):
        if match.start() > position:
            add(text[position:match.start()])
        token = match.group(0)
        if token.startswith("`"):
            add(token[1:-1], code=True)
        elif token.startswith("**"):
            add(token[2:-2], bold=True)
        elif token.startswith("["):
            label, url = CELL_LINK.match(token).groups()
            element = {"type": "link", "url": url, "text": label}
            if bold:
                element["style"] = {"bold": True}
            elements.append(element)
        else:
            add(token[1:-1], italic=True)
        position = match.end()
    if position < len(text):
        add(text[position:])
    return elements


def native_cell(text, header=False):
    text = text.strip()
    if not text:
        return {"type": "raw_text", "text": " "}                      # a cell may not be empty
    if not header and not CELL_TOKEN.search(text):
        return {"type": "raw_text", "text": text}
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": cell_elements(text, bold=header)}]}


def native_table(rows):
    """A Slack table block: bold header row, cells that wrap. column_settings has one real object per column."""
    columns = len(rows[0])
    body = [[native_cell(row[i] if i < len(row) else "", header=(n == 0)) for i in range(columns)] for n, row in enumerate(rows)]
    return {"type": "table", "rows": body, "column_settings": [{"align": "left", "is_wrapped": True} for _ in range(columns)]}


def md_to_mrkdwn(markdown, tables):
    """What a model writes -> what Slack renders; code blocks are left alone. A markdown table becomes a native table: its rows are
    appended to `tables` and a marker (TABLE_MARK) is left in the text; a rule (---) becomes DIVIDER_MARK; headings become *bold*
    lines, - bullets become bullets. A table over Slack's limits is cut, with a note under it."""
    out, table, in_fence = [], [], False

    def flush_table():
        if not table:
            return
        rows = [[cell.strip() for cell in slack_links_to_markdown(r).strip().strip("|").split("|")]
                for r in table if not re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", r)]
        del table[:]
        if not rows:
            return
        columns = min(max(len(row) for row in rows), SL_TABLE_COLS)
        kept = rows[:SL_TABLE_ROWS]
        while len(kept) > 1 and sum(len(cell) for row in kept for cell in row) > SL_TABLE_CHARS:
            kept.pop()
        out.append(TABLE_MARK.format(len(tables)))
        tables.append([(row + [""] * columns)[:columns] for row in kept])
        if len(kept) < len(rows) or columns < max(len(row) for row in rows):
            out.append("_The table was too big for one Slack table and was cut short ({} of {} rows)._".format(len(kept) - 1, len(rows) - 1))

    for line in (markdown or "").replace("\r\n", "\n").split("\n"):
        if line.strip().startswith("```"):
            flush_table()
            in_fence = not in_fence
            out.append("```")
            continue
        if in_fence:
            out.append(line)
            continue
        if re.match(r"^\s*\|.*\|\s*$", line):
            table.append(line)
            continue
        flush_table()
        if re.match(r"^\s*([-*_])(\s*\1){2,}\s*$", line):               # ---, ***, ___
            out.append(DIVIDER_MARK)
            continue
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if heading:
            out.append("*{}*".format(heading.group(1).replace("**", "").replace("*", "")))
            continue
        out.append(md_inline(re.sub(r"^(\s*)[-*+]\s+", "\\1• ", line)))
    flush_table()
    if in_fence:
        out.append("```")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def split_sections(text, limit=2900):          # = SL_SECTION, which is defined further down
    """Pieces under `limit`, cut at blank lines and never inside a code block; a paragraph still too long is cut at line breaks, and a
    cut code block is closed and reopened so each piece renders on its own."""
    units, current, in_fence = [], [], False
    for line in text.split("\n"):
        if line.count("```") % 2:
            in_fence = not in_fence
        current.append(line)
        if not line.strip() and not in_fence:
            units.append("\n".join(current).strip())
            current = []
    if current:
        units.append("\n".join(current).strip())
    pieces = []
    for unit in filter(None, units):
        if len(unit) <= limit:
            pieces.append(unit)
            continue
        fenced = unit.startswith("```") and unit.endswith("```")
        body, chunk = (unit[3:-3] if fenced else unit), ""
        wrap = "```{}```" if fenced else "{}"
        for line in body.split("\n"):
            while len(line) > limit - 10:                               # one enormous line
                pieces.append(wrap.format(line[:limit - 10]))
                line = line[limit - 10:]
            if len(chunk) + len(line) + 1 > limit - 10:
                pieces.append(wrap.format(chunk.strip("\n")))
                chunk = ""
            chunk += line + "\n"
        if chunk.strip():
            pieces.append(wrap.format(chunk.strip("\n")))
    merged = []
    for piece in pieces:                                                # pack small pieces together
        if merged and len(merged[-1]) + len(piece) + 2 <= limit:
            merged[-1] += "\n\n" + piece
        else:
            merged.append(piece)
    return merged


def split_title(answer):
    """(title, rest): a # heading on the answer's first line becomes the card's header. No title when the answer is only that."""
    match = HEADER_RE.match(answer or "")
    if not match:
        return "", answer
    title = re.sub(r"[*_`~]", "", CELL_LINK.sub(r"\1", match.group(1))).strip()
    rest = answer[match.end():].strip()
    return (title, rest) if title and rest else ("", answer)


def diagnosis_sections(text):
    """The answer cut at its bold titles (a line that starts with *Title*): In plain words, Business impact, Root cause, ... A
    paragraph that opens with a short bold phrase of its own splits too, which is harmless. No titles = one piece."""
    parts = [p.strip() for p in re.split(r"\n(?=\*[^*\n]{2,70}\*)", text) if p.strip()]
    return parts or [text]


def flat_text(answer, limit=3800):
    """The answer as plain mrkdwn text: for a notification and for the message that goes out when Slack refuses the blocks."""
    tables = []
    text = md_to_mrkdwn(neutralize(split_title(answer)[1]), tables)
    text = text.replace(DIVIDER_MARK, "――――――")
    text = TABLE_MARK_RE.sub(lambda m: "```{}```".format("\n".join(" | ".join(r) for r in tables[int(m.group(1))])), text)
    return clip(text, limit)


def feedback_block(block_id):
    """Thumbs under the answer (the responder has them too). The block id carries the job, so a click is written to its error log row."""
    return {"type": "context_actions", "block_id": block_id, "elements": [{
        "type": "feedback_buttons", "action_id": ACT_FEEDBACK,
        "positive_button": {"text": pt("Helpful analysis", 75), "value": "positive"},
        "negative_button": {"text": pt("Not helpful", 75), "value": "negative"}}]}


def diagnosis_blocks(answer, asker, feedback_id="", max_body=44, max_chars=30000):
    """The analysis as blocks, the way the responder lays out an answer: a header (the answer's own # title, else "AI diagnosis"),
    each section of it on its own with a divider between sections (a rule in the text is a divider too), a markdown table as a
    native table, who asked in a grey context line, and thumbs. One table block per message: later tables are shown as code."""
    title, rest = split_title(answer)
    tables = []
    sections = diagnosis_sections(md_to_mrkdwn(neutralize(rest), tables))
    body, cut, used_table = [], False, False
    for section in sections:
        if body:
            body.append({"type": "divider"})
        for part in section.split(DIVIDER_MARK):
            for n, piece in enumerate(TABLE_MARK_RE.split(part)):          # text, table number, text, ...
                if n % 2:
                    rows = tables[int(piece)]
                    if not used_table:
                        body.append(native_table(rows))
                        used_table = True
                    else:
                        body.append(sl_section("```{}```".format("\n".join(" | ".join(r) for r in rows))))
                    continue
                body += [sl_section(c) for c in split_sections(piece.strip())]
            body.append({"type": "divider"})
    out = []
    for block in body:                                                      # no divider first, last or twice in a row
        if block["type"] == "divider" and (not out or out[-1]["type"] == "divider"):
            continue
        out.append(block)
    while out and out[-1]["type"] == "divider":
        out.pop()
    kept, size = [], 0
    for block in out:                                                       # Slack: 50 blocks, and a message that is not huge
        size += len(json.dumps(block, ensure_ascii=False))
        if len(kept) >= max_body or size > max_chars:
            cut = True
            break
        kept.append(block)
    out = kept
    while out and out[-1]["type"] == "divider":
        out.pop()
    head = {"type": "header", "text": {"type": "plain_text", "text": clip(AI_ICON + " " + (title or DIAGNOSE_LABEL), 150), "emoji": True}}
    foot = sl_context("Asked by {} · written by AI from the job and the recipe in Workato · check it before acting on it".format(sx(asker)))
    blocks = [head] + out
    if cut:
        blocks.append(sl_context("_The diagnosis was longer than one Slack message and was cut short._"))
    blocks.append(foot)
    if feedback_id:
        blocks.append(feedback_block(feedback_id))
    return blocks


def genie_flow(inp, cfg, result, warnings, now, deadline):
    """The second call: put the genie's analysis into the "Diagnosing..." reply (genie_response + the genie_context the first call returned)."""
    try:
        ctx = json.loads(text_of(inp.get("genie_context"))) if text_of(inp.get("genie_context")).strip() else {}
    except ValueError:
        ctx = {}
    ctx = ctx if isinstance(ctx, dict) else {}
    channel, thread_ts, progress_ts = text_of(ctx.get("channel")), text_of(ctx.get("thread_ts")), text_of(ctx.get("progress_ts"))
    result.update({"channel": channel, "message_ts": thread_ts, "master_job_id": text_of(ctx.get("master")),
                   "recipe_id": text_of(ctx.get("recipe_id")), "user_id": text_of(ctx.get("user_id")),
                   "user_name": text_of(ctx.get("user_name")), "action": "call_genie", "handled": True})
    if not (channel and thread_ts):
        result["error"] = "genie_context is needed (the genie_context the Diagnose click returned): it says which thread to answer in"
        return
    if not cfg["slack_bot_token"]:
        result["error"] = "no slack_bot_token"
        return
    asker = text_of(ctx.get("user_name")).strip() or "someone"
    answer = genie_text(inp.get("genie_response")).strip()
    if answer:
        known = {text_of(ctx.get("recipe_id")): text_of(ctx.get("recipe_name"))} if ctx.get("recipe_id") and ctx.get("recipe_name") else {}
        answer = name_recipes(answer, cfg, deadline, warnings, known)
    problem = ""
    if not answer:
        problem = clip(genie_text(inp.get("genie_error")) or "the AI came back with nothing", 300)
        blocks = [sl_section("⚠️ *The diagnosis could not be produced*: {}\nClick *{}* to try again.".format(sx(problem), DIAGNOSE_LABEL)),
                  sl_context("Asked by {}".format(sx(asker)))]
        text = "The AI could not produce a diagnosis: " + problem
    else:
        job_block = "{}|{}|{}".format(ACTIONS_BLOCK_ID, ctx.get("master"), ctx.get("recipe_id"))[:250] if ctx.get("master") and ctx.get("recipe_id") else ""
        blocks = diagnosis_blocks(answer, asker, job_block)
        text = clip("{} {}: {}".format(AI_ICON, DIAGNOSE_LABEL, flat_text(answer)), 3000)
    plain = clip("{} *{}*\n{}".format(AI_ICON, DIAGNOSE_LABEL, flat_text(answer) if answer else text), 3900)

    def put(method, target):
        """The diagnosis sent with `method`: as blocks, then without the thumbs, then as plain text. -> (body, error)."""
        payload = dict(target, text=text, blocks=blocks)
        body, err = slack_call(cfg, method, payload, deadline)
        if body is None and "invalid_blocks" in text_of(err) and answer and blocks[-1].get("type") == "context_actions":
            # the thumbs are the likeliest block a workspace refuses: send the same message without them before giving up on blocks
            warnings.append("Slack refused the thumbs under the diagnosis ({}); sent without them".format(clip(err, 160)))
            payload["blocks"] = blocks[:-1]
            body, err = slack_call(cfg, method, payload, deadline)
        if body is None and "invalid_blocks" in text_of(err):      # a refused block must not cost the analysis: plain text instead
            warnings.append("Slack refused the diagnosis blocks ({}); sent as text".format(clip(err, 160)))
            if method == "chat.update":                            # an edit keeps its old blocks unless it brings new ones
                body, err = slack_call(cfg, method, dict(target, text=plain, blocks=[sl_section(c) for c in split_sections(plain)[:45]]), deadline)
            else:
                body, err = slack_call(cfg, method, dict(target, text=plain), deadline)
        return body, err

    # user, 2026-11-22: "i dont want to see 'AI diagnosis . ready below' ... just update this message with the diagnosis, store the
    # thread id": the "Diagnosing..." reply (its ts rode in genie_context from the click) becomes the diagnosis, in the same place. Only
    # when it cannot be edited (no ts, deleted, an edit refused) is the diagnosis posted as a new reply in the thread.
    body, err = None, ""
    if progress_ts:
        body, err = put("chat.update", {"channel": channel, "ts": progress_ts})
        if body is None:
            warnings.append("the Diagnosing reply was not updated ({}); posted the diagnosis as a new reply".format(clip(err, 160)))
    if body is None:
        body, err = put("chat.postMessage", {"channel": channel, "thread_ts": thread_ts, "unfurl_links": False})
    result["genie_posted"] = body is not None
    if body is None:
        result["error"] = "the diagnosis was not posted: " + clip(err, 300)
        return
    if problem:
        result["error"] = "no diagnosis: " + problem
    result["result"] = "AI diagnosis posted" if answer else "AI diagnosis failed"
    if cfg["workato_api_token"] and ctx.get("master"):               # the Action Log keeps who asked, and that it was answered
        click = {"channel": channel, "message_ts": thread_ts, "thread_ts": thread_ts, "message": {}, "value": "", "block_id": "",
                 "action_id": ACT_GENIE, "selected_user": "", "user_id": text_of(ctx.get("user_id")), "user_name": asker}
        job = {"master": text_of(ctx.get("master")), "recipe_id": text_of(ctx.get("recipe_id")), "job_id": text_of(ctx.get("job_id")),
               "recipe_name": text_of(ctx.get("recipe_name")), "environment": "", "priority": "", "signature": "", "table": ""}
        user = {"id": text_of(ctx.get("user_id")), "name": asker, "email": "", "note": ""}
        run = Run(cfg, click, job, user, now, result, warnings, deadline)
        run.load_row()
        run.write(common_fields(user, now, "Diagnose", result["result"], run.stored))


# ------------------------------------------------------------------------------------------------ Create Jira ticket
#
# Two calls of this step, with the recipe's Jira step between them (user, 2026-12-02), the way Diagnosis works with the genie:
#   1. the CLICK on "Create Jira ticket" (do_jira) -> the button leaves the alert (so nobody makes a second ticket), "Jira ticket
#      requested by <who>" goes in grey at the bottom of it, a "Creating a Jira ticket..." reply goes in the thread, and the step
#      RETURNS action = create_jira with the ticket's fields (jira_summary, jira_description, jira_business_value, jira_priority,
#      jira_labels, jira_impact) and jira_context (where to answer, and the alert as it now is).
#   2. the recipe's IF on action = create_jira runs its Jira "Create issue" step (connection 22578874, project and people as in
#      recipe 74527689), then calls this step again with jira_context and the new ticket's key and self link (or jira_error when
#      the Jira step failed). jira_flow turns the "Creating..." reply into the ticket (key, link, summary, priority, who asked),
#      puts a link to it on the alert, and says so at the bottom; a failure says why and puts the button back.
# Nothing here calls Jira: that is the recipe's step, with the team's own connection.

JIRA_DONE_RE = r"Jira ticket requested|Jira ticket <[^>]+> created|Jira ticket [A-Z][A-Z0-9_]*-\d+ created"


def jira_in_progress(message):
    """Whether this alert already has a ticket, or one on its way: the grey line a click leaves at its bottom."""
    for blocks in blocks_of(message):
        for block in blocks:
            if isinstance(block, dict) and block.get("block_id") == ACTIVITY_BLOCK_ID:
                text = " ".join(text_of(e.get("text")) for e in block.get("elements") or [] if isinstance(e, dict))
                if re.search(JIRA_DONE_RE, text):
                    return True
    return False


def jira_escape(text):
    return re.sub(r"([\[\]{}|*_])", r"\\\1", text_of(text))


def jira_fallback_draft(run):
    """A ticket from the alert as Slack shows it, for a button that carries none (cut short, or from an older alert)."""
    job = run.job
    text = message_text(run.click["message"], run.cfg, 2500) or "(the alert text was not part of the click)"
    first = text.split("\n", 1)[0]
    name = job.get("recipe_name") or "a Workato recipe"
    return {"s": clip(re.sub(r"\s+", " ", "{}: {}".format(name, first)), 250),
            "d": "h3. The alert\n{noformat}\n" + text.replace("{noformat}", "{ noformat}") + "\n{noformat}",
            "b": "A Workato integration failed ({}): {}".format(name, clip(first, 300)), "i": "",
            "p": JIRA_PRIORITIES.get(text_of(job.get("priority")).strip().lower(), JIRA_PRIORITIES["medium"]), "l": "workato-error"}


def find_element(message, action_id):
    """The first button (or other element) with this action id anywhere in the message, or None."""
    for blocks in blocks_of(message):
        for block in blocks:
            for item in nested(block):
                for element in (item.get("elements") or []) + (item.get("actions") or []) if isinstance(item, dict) else []:
                    if isinstance(element, dict) and element.get("action_id") == action_id:
                        return element
    return None


def jira_edit(cfg, channel, ts, message, line, deadline, add=None):
    """The alert without the Create Jira ticket button, `line` at its bottom in place of any older Jira line, and `add` (a link
    to the ticket, or the button back) in its row of buttons. -> (updated, error, the message as sent)."""
    lists = []
    top, attachments = edit_message(message, lists.append)
    if not lists:
        return False, "the alert has no blocks", {}
    for blocks in lists:
        patch_blocks(blocks, None, {ACT_JIRA})
    patch_activity(activity_target(lists), line, drop=r"Jira ticket")
    if add:
        for blocks in lists:
            add_button(blocks, add)
    return send_edited(cfg, channel, ts, message, top, attachments, deadline)


COMPANY_EMAIL_DOMAIN = "coursera.org"     # only these authors count as a recipe's last updater
EDITOR_MAX_VERSIONS = 30                  # how far back to look for one


def recipe_editor(cfg, recipe_id, deadline):
    """(name, email, note) of the ticket's assignee: who last updated the recipe (user, 2026-12-02), counting down from the
    current version to the newest one written by a COMPANY_EMAIL_DOMAIN address (user, 2026-12-10)."""
    if not (cfg["workato_api_token"] and recipe_id):
        return "", "", "no workato_api_token or recipe id: the recipe's last editor was not read"
    path = "/recipes/{}?exclude_code=yes".format(urllib_parse.quote(recipe_id))
    try:
        body = workato_get(cfg, path, deadline)
        newest = to_int(body.get("version_no"), 1) or 1
        for version_no in range(newest, max(newest - EDITOR_MAX_VERSIONS, 0), -1):
            if version_no != newest:
                try:
                    body = workato_get(cfg, "{}&version_no={}".format(path, version_no), deadline)
                except FetchError as exc:
                    if " 404:" in str(exc):          # a gap in the version history
                        continue
                    raise
            email = text_of(body.get("version_author_email")).strip().lower()
            if email.endswith("@" + COMPANY_EMAIL_DOMAIN):
                return text_of(body.get("version_author_name")).strip(), email, ""
    except Exception as exc:  # noqa: BLE001
        return "", "", "the recipe's last editor was not read: " + clip(str(exc), 160)
    return "", "", "no version of the recipe was written by a @{} address".format(COMPANY_EMAIL_DOMAIN)


# The model call goes to OpenAI's Responses API; the inputs keep their old names (azure_api_key now carries the OpenAI key).
OPENAI_URL = "https://api.openai.com/v1/responses"
OPENAI_MODEL = "gpt-5.4-mini"
OPENAI_EXACT_EFFORT = "low"          # exact = temperature <= 0.3: a little reasoning, no temperature
OPENAI_PROSE_EFFORT = "none"
OPENAI_REASONING_ROOM = 500          # reasoning tokens count against max_output_tokens
AZURE_URL = OPENAI_URL


def openai_request(system, user, temperature, max_tokens, plain=False):
    """The Responses API body. Exact calls (temperature <= 0.3) reason a little and send no temperature."""
    if "json" not in user.lower():
        user += "\n\nReturn JSON only."                   # JSON mode refuses a prompt that never says it
    payload = {"model": OPENAI_MODEL, "instructions": system, "input": user, "store": False,
               "text": {"format": {"type": "json_object"}}}
    if plain or temperature <= 0.3:
        payload["reasoning"] = {"effort": OPENAI_EXACT_EFFORT}
        payload["max_output_tokens"] = max_tokens + OPENAI_REASONING_ROOM
    else:
        payload["reasoning"] = {"effort": OPENAI_PROSE_EFFORT}
        payload["temperature"] = temperature
        payload["max_output_tokens"] = max(16, max_tokens)
    return payload


def openai_output_text(body):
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


def openai_text(url, api_key, system, user, temperature, max_tokens, deadline):
    """(text, error): one OpenAI Responses call; once more in the plain shape on an HTTP 400 if 3 s of the budget remain."""
    url = url if url and "azure" not in str(url).lower() else OPENAI_URL     # a recipe may still hold the dead Azure url
    key = str(api_key or "").strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    payload = openai_request(system, user, temperature, max_tokens)
    body, err = http_json("POST", url, headers, payload, max(3, min(20, remaining(deadline) - 3)))
    # http_json words a refusal "<host> 400: ..."; a fake or a proxy may say "HTTP 400"
    if err and (err.startswith("HTTP 400") or re.match(r"^\S+ 400:", err)) and remaining(deadline) >= 3:
        payload = openai_request(system, user, temperature, max_tokens, plain=True)
        body, err = http_json("POST", url, headers, payload, max(3, min(20, remaining(deadline) - 3)))
    if err:
        return None, "openai " + err
    if not isinstance(body, dict):
        return None, "openai: unexpected response shape"
    if body.get("error"):
        return None, "openai: " + clip(str(body["error"]), 200)
    text = openai_output_text(body)
    if not text:
        why = (body.get("incomplete_details") or {}).get("reason") or body.get("status")
        return None, "openai: no text in the response ({})".format(why)
    return text, None


JIRA_AI_SYSTEM = (
    "You write a Jira ticket for a failed Workato integration job, for Coursera's IT Integrations team. You get the ticket as the "
    "alert's built-in text wrote it. Use ONLY those facts: never invent counts, names, ids or dates. Plain, specific, calm words; "
    "no emoji. Return a JSON object with exactly these keys:\n"
    "summary: the ticket title, at most 15 words: what failed and where.\n"
    "what_happened: 2-3 sentences a non-technical reader understands.\n"
    "impact: 1-2 sentences: what it means for the business.\n"
    "business_value: 1-2 sentences: why fixing it matters.\n"
    "likely_causes: array of 1-3 short strings, most likely first.\n"
    "next_steps: array of 2-4 short imperative steps, most useful first; suggest reprocessing only after the fix."
)
JIRA_AI_SECTIONS = ("what happened", "impact", "likely cause", "next steps")


def jira_sections(text):
    """[(heading, body)] of a Jira wiki description split at its h3. headings ('' heading for text before the first)."""
    out = []
    for part in re.split(r"(?m)^(?=h3\. )", text_of(text)):
        if part.startswith("h3. "):
            head, _, body = part.partition("\n")
            out.append((head[4:].strip(), body))
        elif part.strip():
            out.append(("", part))
    return out


def ai_jira_draft(cfg, draft, job, deadline, warnings):
    """(draft, how): OpenAI rewrites the ticket's words when they came from the built-in playbook (user, 2026-12-07: "when someone clicks
    Create Jira ticket, use Azure even if it was off"). The error text and the details stay as they were; only what happened, impact,
    likely cause, next steps, the summary and the business value are replaced. Any failure keeps the playbook ticket."""
    if text_of(draft.get("a")).lower() == "ai":
        return draft, "already written by AI"
    if not cfg["jira_ai"]:
        return draft, "off (jira_ai = no)"
    if not cfg["azure_api_key"]:
        warnings.append("Jira ticket written without AI: no azure_api_key on this step")
        return draft, "no azure_api_key"
    left = deadline - time.time()
    if left < 6:
        warnings.append("Jira ticket written without AI: no time left for Azure")
        return draft, "no time"
    emails = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
    facts = {"recipe": job.get("recipe_name") or job.get("recipe_id"), "summary": draft.get("s"), "priority": draft.get("p"),
             "description": clip(emails.sub("[email]", text_of(draft.get("d"))), 6000),
             "impact": emails.sub("[email]", text_of(draft.get("i"))), "business_value": emails.sub("[email]", text_of(draft.get("b")))}
    try:
        text, err = openai_text(cfg["azure_url"], cfg["azure_api_key"], JIRA_AI_SYSTEM, json.dumps(facts, ensure_ascii=False),
                                0.2, 700, deadline)
        if err:
            raise ValueError(err)
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", text_of(text).strip()))
        if not isinstance(data, dict) or not text_of(data.get("summary")).strip():
            raise ValueError("the answer had no summary")
    except Exception as exc:  # noqa: BLE001 - the ticket goes out with the playbook's words
        warnings.append("Jira ticket written without AI: Azure failed ({})".format(clip(str(exc), 160)))
        return draft, "failed"

    def items(value, n):
        value = [value] if isinstance(value, str) else value if isinstance(value, list) else []
        return [clip(text_of(v).strip(), 240) for v in value if text_of(v).strip()][:n]
    what, impact = clip(text_of(data.get("what_happened")).strip(), 900), clip(text_of(data.get("impact")).strip(), 600)
    causes, steps = items(data.get("likely_causes"), 3), items(data.get("next_steps"), 4)
    new = {"what happened": what + "\n", "impact": impact + "\n",
           "likely cause": "_From the AI analysis of this alert: check it before acting._\n" + "".join("* {}\n".format(c) for c in causes),
           "next steps": "".join("# {}\n".format(s) for s in steps)}
    parts, seen = [], set()
    for head, body in jira_sections(draft.get("d")):
        key = head.lower()
        if key in new:
            seen.add(key)
            if new[key].strip():
                parts.append("h3. {}\n{}".format(head, new[key]))
            continue
        parts.append(("h3. {}\n{}".format(head, body) if head else body).rstrip("\n") + "\n")
    extra = [k for k in JIRA_AI_SECTIONS if k not in seen and new[k].strip() and k != "what happened"]
    first = [] if "what happened" in seen or not what else ["h3. What happened\n" + new["what happened"]]
    tail = ["h3. {}\n{}".format(k.capitalize(), new[k]) for k in extra]
    out = dict(draft, s=clip(text_of(data.get("summary")).strip(), 250), d="\n".join(first + parts + tail).strip(),
               b=clip(text_of(data.get("business_value")).strip(), 4000) or draft.get("b"), i=impact or draft.get("i"), a="ai")
    return out, "written by AI"


def csv_name(path):
    return text_of(path).rsplit("/", 1)[-1]


def do_jira(run):
    """'Create Jira ticket': take the button away, tell the thread, hand the recipe the ticket's fields (see the block above)."""
    cfg, job, user, now, result, click = run.cfg, run.job, run.user, run.now, run.result, run.click
    if not job["master"]:
        return refuse(run, "no job", "This message does not say which error to make a Jira ticket for.")
    if jira_in_progress(click["message"]):
        return refuse(run, "already requested", "A Jira ticket for this error was already asked for: it is in the thread.")
    try:
        value = json.loads(click["value"]) if click["value"].strip().startswith("{") else {}
    except ValueError:
        value = {}
    draft = unpack_jira(as_dict(value).get("z"))
    if not text_of(draft.get("s")).strip():
        draft = jira_fallback_draft(run)
        run.warnings.append("the button carried no ticket fields: the ticket was made from the alert's text")
    draft, result["jira_ai"] = ai_jira_draft(cfg, draft, job, run.deadline, run.warnings)
    result["handled"] = True
    thread_ts = click["thread_ts"] or click["message_ts"]
    button = find_element(click["message"], ACT_JIRA)            # put back if the ticket cannot be made
    line = "{} *Jira ticket requested* by <@{}> · {}".format(JIRA_ICON, user["id"], slack_when(now))
    message = {k: click["message"][k] for k in ("text", "blocks", "attachments") if k in click["message"]}
    if cfg["slack_bot_token"] and cfg["update_message"] and click["channel"] and click["message_ts"] and blocks_of(message):
        ok, err, sent = jira_edit(cfg, click["channel"], click["message_ts"], message, line, run.deadline)
        result["message_updated"] = ok
        if ok:
            message = sent
        elif err:
            run.warnings.append("message not updated: " + clip(err, 200))
    progress_ts = ""
    if cfg["slack_bot_token"] and cfg["thread_reply"] and click["channel"] and thread_ts:
        body, err = slack_call(cfg, "chat.postMessage", {"channel": click["channel"], "thread_ts": thread_ts, "unfurl_links": False,
                                                        "text": JIRA_ICON + " Creating a Jira ticket…",
                                                        "blocks": [sl_section(JIRA_ICON + " Creating a Jira ticket…  :loading-2:"),
                                                                   sl_context("Asked by {}".format(sx(user["name"])))]}, run.deadline)
        result["thread_posted"] = body is not None
        progress_ts = text_of(as_dict(body).get("ts"))
        if err:
            run.warnings.append("thread reply not posted: " + clip(err, 200))
    link = ""
    if cfg["slack_bot_token"] and click["channel"] and thread_ts:
        link, why = get_permalink(cfg, click["channel"], thread_ts, run.deadline)
        if why:
            run.warnings.append("Slack link not read: " + clip(why, 160))
    asked = "Requested from Slack by {}{} on {}{}.".format(
        jira_escape(user["name"]), " ({})".format(jira_escape(user["email"])) if user["email"] else "",
        now.strftime("%d %b %Y, %H:%M %Z").strip(), " · [Slack alert|{}]".format(link) if safe_url(link) else "")
    description = (text_of(draft.get("d")).strip() + "\n\n----\n_{}_".format(asked)).strip()
    path, file_url = text_of(draft.get("f")).strip(), safe_url(draft.get("u"))
    if file_url:                                       # at the very end, so it is easy to find (the file is attached as well)
        description += "\n\nAll errors (CSV, this link expires in 7 days): " + file_url
    editor_name, editor_email, why = recipe_editor(cfg, job["recipe_id"], run.deadline)
    if why:
        run.warnings.append(why)
    context = {"v": 1, "channel": click["channel"], "thread_ts": thread_ts, "progress_ts": progress_ts, "message_ts": click["message_ts"],
               "master": job["master"], "recipe_id": job["recipe_id"], "job_id": job["job_id"], "recipe_name": job["recipe_name"],
               "user_id": user["id"], "user_name": user["name"], "t": now.isoformat(), "summary": text_of(draft.get("s")),
               "priority": text_of(draft.get("p")), "button": button, "message": message, "jira_host": cfg["jira_host"],
               "assignee": editor_name or editor_email, "attachment": csv_name(path)}
    result.update({"jira_requested": True, "result": "Jira ticket requested", "jira_summary": clip(text_of(draft.get("s")), 250),
                   "jira_description": description, "jira_business_value": text_of(draft.get("b")) or text_of(draft.get("s")),
                   "jira_impact": text_of(draft.get("i")), "jira_priority": text_of(draft.get("p")) or JIRA_PRIORITIES["medium"],
                   "jira_labels": text_of(draft.get("l")),
                   "jira_reporter_email": user["email"], "jira_assignee_email": editor_email,
                   "jira_attachment_path": path, "jira_attachment_name": csv_name(path),
                   "jira_context": json.dumps(context, separators=(",", ":"), ensure_ascii=False)})
    run.write(common_fields(user, now, "Jira", "Jira ticket requested", run.stored))


def jira_flow(inp, cfg, result, warnings, now, deadline):
    """The second call: the recipe's Jira step has run. The "Creating..." reply becomes the ticket, and the alert links to it."""
    try:
        ctx = json.loads(text_of(inp.get("jira_context"))) if text_of(inp.get("jira_context")).strip() else {}
    except ValueError:
        ctx = {}
    ctx = ctx if isinstance(ctx, dict) else {}
    channel, thread_ts = text_of(ctx.get("channel")), text_of(ctx.get("thread_ts"))
    progress_ts, message_ts = text_of(ctx.get("progress_ts")), text_of(ctx.get("message_ts")) or text_of(ctx.get("thread_ts"))
    key = text_of(inp.get("jira_issue_key")).strip()
    url = jira_browse_url(key, inp.get("jira_issue_self"), inp.get("jira_issue_url"), cfg["jira_host"] or text_of(ctx.get("jira_host")))
    asker_id, asker = text_of(ctx.get("user_id")), text_of(ctx.get("user_name")).strip() or "someone"
    result.update({"channel": channel, "message_ts": message_ts, "master_job_id": text_of(ctx.get("master")),
                   "recipe_id": text_of(ctx.get("recipe_id")), "user_id": asker_id, "user_name": asker, "action": "create_jira",
                   "handled": True, "jira_issue_key": key, "jira_issue_url": url})
    if not (channel and thread_ts):
        result["error"] = "jira_context is needed (the jira_context the Create Jira ticket click returned): it says which thread to answer in"
        return
    if not cfg["slack_bot_token"]:
        result["error"] = "no slack_bot_token"
        return
    who = "<@{}>".format(asker_id) if asker_id else sx(asker)
    when = slack_when(now)
    problem = "" if key else clip(text_of(inp.get("jira_error")).strip() or "the Jira step gave back no ticket key", 300)
    if key:
        ticket = "<{}|{}>".format(sl_url(url), sx(key)) if url else "`{}`".format(sx(key))
        lines = ["{} *Jira ticket {} created*".format(JIRA_ICON, ticket)]
        if text_of(ctx.get("summary")).strip():
            lines.append("*Summary:* " + sx(clip(ctx["summary"], 250)))
        if text_of(ctx.get("priority")).strip():
            lines.append("*Priority:* " + sx(ctx["priority"]))
        if "assignee" in ctx:                                   # a context from before this change says nothing
            person = text_of(ctx.get("assignee")).strip()
            if person and text_of(inp.get("jira_assignee_id")).strip():
                lines.append("*Assignee:* {} (last updated the recipe)".format(sx(person)))
            else:
                lines.append("*Assignee:* the default person ({})".format(
                    "no Jira account found for {}".format(sx(person)) if person else "the recipe's last editor is not known"))
        if text_of(ctx.get("attachment")).strip():
            lines.append("*All errors:* {}".format(
                "`{}` attached".format(sx(ctx["attachment"])) if text_of(inp.get("jira_attachment")).strip()
                else "the CSV could not be attached; its link is at the end of the description"))
        blocks = [sl_section("\n".join(lines)), sl_context("Requested by {} · {}".format(who, when))]
        text = clip("Jira ticket {} created: {}".format(key, text_of(ctx.get("summary"))), 3000)
        bottom = "{} *Jira ticket {} created* · requested by {} · {}".format(JIRA_ICON, ticket, who, when)
        add = jira_link_button({"key": key, "url": url}) if url else None
    else:
        blocks = [sl_section("⚠️ *The Jira ticket could not be created*: {}\nClick *Create Jira ticket* on the alert to try again.".format(
            sx(problem))), sl_context("Asked by {} · {}".format(who, when))]
        text = "The Jira ticket could not be created: " + problem
        bottom = "⚠️ *Jira ticket not created* (asked by {}) · {}".format(who, when)
        add = ctx.get("button") if isinstance(ctx.get("button"), dict) and ctx["button"].get("action_id") == ACT_JIRA else None
    # the thread: the "Creating a Jira ticket..." reply becomes the answer, in the same place; a new reply only if it cannot be edited
    body, err = None, ""
    if progress_ts:
        body, err = slack_call(cfg, "chat.update", {"channel": channel, "ts": progress_ts, "text": text, "blocks": blocks}, deadline)
        if body is None:
            warnings.append("the Creating reply was not updated ({}); posted the ticket as a new reply".format(clip(err, 160)))
    if body is None and cfg["thread_reply"]:
        body, err = slack_call(cfg, "chat.postMessage", {"channel": channel, "thread_ts": thread_ts, "text": text, "blocks": blocks,
                                                        "unfurl_links": False}, deadline)
    result["jira_posted"] = body is not None
    if body is None and err:
        warnings.append("thread reply not posted: " + clip(err, 200))
    # the alert: a link to the ticket in its row of buttons (or the button back), and the line at the bottom
    message = ctx.get("message")
    if cfg["update_message"] and isinstance(message, dict) and blocks_of(message) and message_ts:
        ok, err, _ = jira_edit(cfg, channel, message_ts, message, bottom, deadline, add)
        result["message_updated"] = ok
        if not ok and err:
            warnings.append("message not updated: " + clip(err, 200))
    if key:
        result["result"] = "Jira ticket {} created".format(key)
    else:
        result.update({"result": "Jira ticket not created", "error": "Jira ticket not created: " + problem})
    if cfg["workato_api_token"] and ctx.get("master"):               # the Action Log keeps who asked, and what came of it
        click = {"channel": channel, "message_ts": message_ts, "thread_ts": thread_ts, "message": {}, "value": "", "block_id": "",
                 "action_id": ACT_JIRA, "selected_user": "", "user_id": asker_id, "user_name": asker}
        job = {"master": text_of(ctx.get("master")), "recipe_id": text_of(ctx.get("recipe_id")), "job_id": text_of(ctx.get("job_id")),
               "recipe_name": text_of(ctx.get("recipe_name")), "environment": "", "priority": "", "signature": "", "table": ""}
        user = {"id": asker_id, "name": asker, "email": "", "note": ""}
        run = Run(cfg, click, job, user, now, result, warnings, deadline)
        run.load_row()
        run.write(common_fields(user, now, "Jira", result["result"], run.stored))


HANDLERS = {"reprocess": do_reprocess, "acknowledge": do_acknowledge, "resolve": do_resolve, "assign": do_assign,
            "feedback": do_feedback, "check": do_check, "call_genie": do_diagnose, "create_jira": do_jira}


# ================================================================================================ POST: the alert
#
# The alert as a compact Slack message built from `alert_json`, the facts error_notification.py works out (history, job and
# recipe, the AI story, the retry decision) and hands on as one output. Top to bottom, the order of an email for a wider and
# wider audience, the technical part and the actions last:
#   1 a plain-language message for the business: the headline, what happened, the impact
#   2 one carousel, a card to a section: what to do next / the error, where it broke, the failed records / how often, run
#     health, worth knowing / under the hood, ids, handling (the last three are for the developer)
#   3 the failed records, folded, as a table with page navigation (data_table)
#   4 the technical details, folded (every id, system, file and setting)
#   5 the buttons: links, then Reprocess / Acknowledge / Mark resolved / Assign to, then thumbs on the AI analysis
# Every new block is a feature that Slack may refuse; an invalid_blocks answer takes that one feature out and the message goes
# again, down to a plain card, then to text. Charts, run-health tiles, fact chips and the recent-failures table are there but
# off unless slack_features asks for them (the message is meant to be short).
# NOT used, on purpose: plan and task_card (Slack refuses them in an ordinary message), input blocks (modals only) and
# fallback_canary (a test block for clients).

SLACK_FEATURES = ("headers", "bar", "grid", "cards", "panels", "datatables", "tables", "rich", "feedback",
                  "chips", "tiles", "adaptive", "charts", "markdown", "dividers", "flow", "headline", "professional", "status_last", "footer", "card_icons",
                  "flow_icons", "clock_icon", "records_after_error", "meta_context", "meta_after_records", "error_log_button", "siren", "headline_line")
# error_log_button (user, 2026-12-02: "remove error log button, not at all useful"): off by default on the alert and on the summary;
# "+error_log_button" brings it back.
# bar IS back in the default set (user, 2026-11-21: "bring this format back, let the show more button be visible"): one red
# attachment reading as an error at a glance. grid is NOT default alongside it: Slack refuses the grid's layout block outright
# inside an attachment ("Block type is not supported in this container"), every time, so asking for both would only cost a
# wasted retry before landing on the same plain-section cards anyway -- those cards may fold behind "Show more" inside an
# attachment (confirmed live: a section's expand is not honoured there), which is accepted rather than fought. +grid is still
# there to ask for outside the bar (-bar +grid, or slack_look = full, which never uses either).
# dividers and flow (user, 2026-11-21: "add divider before error, after error and take it ... add a section telling the source,
# workato and target ... cross for failed system") are on by default and are the short look's only; Slack never refuses either
# (a divider and a context block are the oldest blocks there are), so neither is in SL_PEEL. "-dividers -flow" is the short look
# exactly as it was before them (a test pins that), so the old layout stays one input away.
# headline (user, 2026-11-22: "put the headline in context"): the one-sentence headline under the title is a small grey context block
# and the retry / time / environment line below it a section of its own; "-headline" is the old bold section holding both.
# status_last (user, 2026-11-22: "keep the old formatting only, just bring the status section after What to do next"): the status
# (the "AI diagnosis requested" line, the "Open" line and Take it) sits after What happened / Impact / What to do next and the
# buttons, with a divider on each side, instead of between the flow and What happened. The wording and every emoji are the old ones.
# "-status_last" puts it back in the middle.
# card_icons (user, 2026-11-22: "remove emojis from this section: What happened · Formula / data shape ... Impact"): the megaphone on What
# happened, the category's icon beside its name (the abacus) and the chart on Impact are off by default; "+card_icons" brings them back.
# What to do next keeps its tick (the user did not name it); +professional drops that one too.
# flow_icons and clock_icon (user, 2026-11-22: "remove emojis from this section: Where it broke ... also remove the emoji clock", then "that
# green tick and cross was good"): the compass and the icons on the line under the three systems are off by default (that line says
# "Source object: ... Target object: ..." instead); "+flow_icons" brings them back, and also gives a box with no verdict its icon. The
# tick, cross and white dot on the systems are NOT behind it: they stay in every look. The alarm clock before the time in the meta line
# is off by default; "+clock_icon" brings it back.
# footer (user, 2026-11-22: "remove this part: Full details are in the email to ... · #signature"): the last line of the short look is
# off by default; "+footer" brings it back. (The signature is still in the technical details of the full look and in the email.)
# records_after_error (user, 2026-11-22: "failed record section should come after error section"): the failed records table sits right
# under the Error section, before Where it broke, instead of at the very bottom. "-records_after_error" puts it back at the bottom.
# meta_context (user, 2026-11-23: "bring this section as context: Will not auto retry · 21 Nov · 8:52 PM PST · DEVELOPMENT"): the
# retry / time / environment line under the headline is a small grey context block, not a section. It only applies with headline on
# (-headline keeps the old bold section holding both). "-meta_context" puts it back as a section.
# meta_after_records (user, 2026-12-01: "bring this part after failed record tables divider, before where it broke ... want people to
# pay attention to error"): the retry / time / environment line moves from under the headline to after the error and the failed
# records, with a divider on each side, right before Where it broke. Only with headline on, and not in +professional.
# "-meta_after_records" puts it back under the headline.
# siren (user, 2026-12-04: "regardless of the severity ... always put the siren at the front of the recipe name, not before the error, too
# many emoji can be bad"): the title starts with :alert: whatever the priority (the priority stays as a word), and the Error label has no
# icon. "-siren" is the old look: the priority's own emoji in the title and the rotating light before Error.
# headline_line (user, 2026-12-04: "what is this third line at the top ... please remove it"): the one-sentence headline under the title
# ("Recipe 'X' failed due to a stopped called recipe.") is off by default: the Error block and What happened already say it. "+headline_line"
# brings it back. The retry line ("Retried 3 times · failed again ...") and the meta line are not part of it.
# professional (user, 2026-11-22, then set aside the same day): summary first and details after, the status with Take it right
# under the title, no decorative emojis, the time in each reader's own time zone. It is still here and is OFF by default:
# "+professional" asks for it.
DEFAULT_FEATURES = ("headers", "bar", "cards", "panels", "datatables", "tables", "rich", "feedback", "dividers", "flow", "headline",
                    "status_last", "records_after_error", "meta_context", "meta_after_records", "siren")
BAR_COLOR = "#DC2626"         # the short look sits in one attachment with a red bar: it reads as an error at a glance
LAST_SENT = {}                # the last message posted (for the command line preview)
SLACK_BUTTONS = ("reprocess", "acknowledge", "resolve", "assign", "diagnose", "jira")   # jira: only when alert_json asks for it
SL_HEADER, SL_SECTION, SL_FIELD, SL_BUTTON = 150, 2900, 1900, 75
SL_CARD_TEXT, SL_CARD_BODY, SL_CAROUSEL = 150, 200, 10
SL_TABLE_ROWS, SL_TABLE_COLS, SL_TABLE_CHARS, SL_CELL = 100, 20, 9000, 280
SL_MAX_BLOCKS, SL_MAX_BYTES = 50, 90000
SL_PEEL = ("adaptive", "charts", "grid", "bar", "datatables", "panels", "cards", "tiles", "markdown", "tables", "rich", "feedback",
           "headers", "chips")                          # when Slack does not say which block it refused: likeliest to be refused first
SL_FEATURE_OF = {"layout": "tiles", "data_visualization": "charts", "container": "panels", "carousel": "cards",
                 "card": "cards", "table": "tables", "data_table": "datatables", "markdown": "markdown",
                 "condition": "adaptive", "context_actions": "feedback", "rich_text": "rich"}
AUDIENCE = {"business": "For the business", "alert": "Alert details", "stats": "Statistics", "tech": "For developers"}
TONE_LABEL = {"good": "Good news", "warn": "Worth a look", "bad": "Needs attention", "info": "Good to know"}
DOT_EMOJI = {"red": "🔴", "orange": "🟠", "yellow": "🟡", "green": "🟢", "blue": "🔵", "purple": "🟣"}
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NUMBER_RE = re.compile(r"^\s*(-?\d[\d,]*(?:\.\d+)?)\s*(%|records?|rows?|items?)?\s*$", re.I)


def slack_choice(value, universe, default):
    """The set a features / buttons input asks for. Blank = the default set. Names listed = exactly those. 'all' = every one.
    '+name' adds one to what is chosen, '-name' takes one away, 'none' = nothing."""
    tokens = [t for t in re.split(r"[\s,;]+", text_of(value).strip().lower()) if t]
    if "none" in tokens:
        return frozenset()
    named = [t for t in tokens if t in universe]
    base = set(universe) if "all" in tokens else set(named) if named else set(default)
    for token in tokens:
        if token[:1] == "+" and token[1:] in universe:
            base.add(token[1:])
        elif token[:1] == "-" and token[1:] in universe:
            base.discard(token[1:])
    return frozenset(base)


class SlackLook(object):
    """Which features and buttons a message uses. Hands out block ids (en_card_1, ...), the same on every run."""

    def __init__(self, features=DEFAULT_FEATURES, buttons=SLACK_BUTTONS, old=False):
        self.features, self.buttons, self.old = frozenset(features), frozenset(buttons), old
        self._n, self.notes = {}, []

    def on(self, feature):
        return feature in self.features

    def has(self, button):
        return button in self.buttons

    def bid(self, kind):
        self._n[kind] = self._n.get(kind, 0) + 1
        return "en_{}_{}".format(kind, self._n[kind])

    def without(self, features=(), buttons=()):
        return SlackLook(self.features - set(features), self.buttons - set(buttons), self.old)


# ---- small pieces


def g(data, key, default=""):
    value = data.get(key) if isinstance(data, dict) else None
    return default if value is None else value


def fmt_int(value):
    n = to_int(value)
    return "{:,}".format(n) if n is not None else text_of(value)


def plural(count, word, many=None):
    return "{} {}".format(fmt_int(count), word if count == 1 else (many or word + "s"))


def ordinal(n):
    n = int(n)
    return "{}{}".format(n, "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def safe_url(value):
    url = text_of(value).strip()
    return url if re.match(r"^(https?://|mailto:)[^\s<>\"']+$", url, re.I) else ""


def sl_url(url):
    u = safe_url(url)
    return re.sub(r"[ <>|]", lambda m: "%{:02X}".format(ord(m.group())), u) if u else ""


def sl_link(label, url):
    u = sl_url(url)
    return "<{}|{}>".format(u, sx(label).replace("|", "¦")) if u else sx(label)


def mrk(text):
    return {"type": "mrkdwn", "text": text}


def pt(text, limit=SL_BUTTON):
    return {"type": "plain_text", "text": clip(text_of(text), limit) or " ", "emoji": True}


EMOJI_LEAD_RE = re.compile("^[\U0001F000-\U0001FFFF←-⯿️‍]+\\s*")


def strip_lead_emoji(text):
    """A container's title bar shows a leading emoji as the literal ':name:' text instead of the glyph (confirmed live,
    2026-11-21: 'What happened' showed as ':mega: What happened'); its subtitle and its buttons render the same emoji fine, so
    only a title built for that bar has its leading icon taken off."""
    text = text_of(text)
    return EMOJI_LEAD_RE.sub("", text).strip() or text


def sl_section(text, limit=SL_SECTION, expand=True, **extra):
    """A section block. Slack folds a long one behind a 'Show more' unless expand is on; every section built here is meant to be
    read in full, so it defaults to on."""
    return dict({"type": "section", "text": mrk(clip(text, limit) or " "), "expand": expand}, **extra)


def sl_context(*texts):
    return {"type": "context", "elements": [mrk(clip(t, 2900)) for t in texts if t][:10]}


def mono_s(value):
    return "`{}`".format(text_of(value).replace("`", "'")) if text_of(value).strip() else ""


def mask(cfg, text):
    """With slack_mask_pii = yes emails are shown as •••@domain; by default they are shown (user, 2026-12-02)."""
    text = text_of(text)
    return EMAIL_RE.sub(lambda m: "•••@" + m.group().split("@", 1)[1], text) if cfg["slack_mask_pii"] else text


def color_dot(value):
    """A coloured dot for a cell's colour (the caller's column colours): Slack has no cell colours."""
    raw = text_of(value).strip()
    match = re.match(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$", raw)
    if not match:
        return ""
    h = match.group(1)
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    r, gr, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    top, low = max(r, gr, b), min(r, gr, b)
    if top - low < 0.12:
        return ""                                            # grey, black or white: no colour to show
    if top == r:
        hue = (60 * ((gr - b) / (top - low))) % 360
    elif top == gr:
        hue = 60 * ((b - r) / (top - low)) + 120
    else:
        hue = 60 * ((r - gr) / (top - low)) + 240
    for limit, name in ((15, "red"), (40, "orange"), (70, "yellow"), (170, "green"), (260, "blue"), (330, "purple"), (361, "red")):
        if hue < limit:
            return DOT_EMOJI[name]
    return DOT_EMOJI["red"]


def rich_inline(text, bold=False):
    elements = []
    for index, piece in enumerate(re.split(r"`([^`]+)`", text_of(text))):
        if not piece:
            continue
        style = {}
        if index % 2:
            style["code"] = True
        if bold:
            style["bold"] = True
        element = {"type": "text", "text": piece}
        if style:
            element["style"] = style
        elements.append(element)
    return elements or [{"type": "text", "text": " "}]


def rich_block(*elements):
    return {"type": "rich_text", "elements": list(elements)}


def rich_lines(title, text):
    return {"type": "rich_text_section", "elements": rich_inline(title + "\n", bold=True) + rich_inline(text)}


def rich_list(items, ordered=False):
    return {"type": "rich_text_list", "style": "ordered" if ordered else "bullet", "indent": 0,
            "elements": [{"type": "rich_text_section", "elements": rich_inline(clip(i, 400))} for i in items]}


def preformatted(text, limit=2800):
    return {"type": "rich_text_preformatted", "elements": [{"type": "text", "text": clip(text_of(text), limit) or " "}]}


def sl_fields(pairs, head=""):
    """Sections of up to ten fields (label in bold over the value); `head` is the first one's text."""
    pairs = [(k, v) for k, v in pairs if text_of(v).strip()]
    blocks = []
    for start in range(0, len(pairs), 10):
        fields = [mrk(clip("*{}*\n{}".format(sx(k), v), SL_FIELD)) for k, v in pairs[start:start + 10]]
        block = {"type": "section", "fields": fields}
        if head and not start:
            block["text"] = mrk(head)
        blocks.append(block)
    if head and not blocks:
        blocks.append(sl_section(head))
    return blocks


def with_ids(look, blocks, kind):
    out = []
    for block in blocks:
        block = dict(block)
        block.setdefault("block_id", look.bid(kind))
        out.append(block)
    return out


def sl_panel(look, title, children, subtitle="", collapsed=True, kind="panel"):
    """A titled, collapsible container, closed to begin with. Title and subtitle are plain text."""
    block = {"type": "container", "block_id": look.bid(kind), "title": pt(title, 150), "is_collapsible": True,
             "default_collapsed": bool(collapsed), "child_blocks": with_ids(look, children, kind + "_part")}
    if subtitle:
        block["subtitle"] = pt(subtitle, 150)
    return block


def button_context(f):
    """What a click needs to know, as compact JSON for a button's value (at most 2,000 characters)."""
    data = {"v": 1, "m": g(f, "master") or g(f, "job_handle"), "r": g(f, "recipe_id"), "j": g(f, "job_handle"),
            "n": clip(g(f, "recipe_name"), 90), "e": g(f, "env"), "p": g(g(f, "sev", {}), "label"), "s": g(f, "signature")}
    if g(f, "data_table_id") and f["data_table_id"] != ERROR_TABLE_ID:
        data["d"] = f["data_table_id"]
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)[:1900]


def gated_value(f, key, field):
    """button_context plus the extra people who may press this button (f[field], 'U1,U2'), under `key`."""
    value = button_context(f)
    if not g(f, field):
        return value
    return json.dumps(dict(json.loads(value), **{key: f[field]}), separators=(",", ":"), ensure_ascii=False)


# ---- the Jira ticket (user, 2026-12-02)
#
# The notifier (error_notification.py) works the ticket out from what the alert knows and hands it on in alert_json "jira":
# summary, description (and a shorter one), business value, impact, priority, labels. "jira_button" says whether the alert shows
# "Create Jira ticket" (allowed_jira_ticket_creation and jira_ticket_via_slack, and not auto_create_jira_ticket); "jira_auto"
# says the recipe creates the ticket itself, and then the post gets its key (jira_issue_key + jira_issue_self) and shows a link to
# it instead. An auto ticket that did not come back (the Jira step failed) gets the button, so a person can still make one.
# The fields ride in the button itself, zlib-packed (Slack keeps a button's value to 2,000 characters; the error log table has no
# column for them), so the click needs nothing but the payload. The click and what follows: do_jira and jira_flow below.

JIRA_VALUE_MAX = 2000
JIRA_ICON = ":jira-new:"           # user, 2026-12-02: the workspace's own Jira emoji, on the button and every Jira line
JIRA_PRIORITIES = {"critical": "Highest (P0)", "high": "High (P1)", "medium": "Medium (P2)", "low": "Low (P3)"}
JIRA_LINK_ID = LINK_PREFIX + "jira"
JIRA_REQUESTED_RE = r"Jira ticket requested"          # the activity line a click leaves until the ticket is there


def pack_jira(draft):
    raw = json.dumps(draft, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii")


def unpack_jira(text):
    """The draft a button carries, or {} when it carries none (or it cannot be read)."""
    text = text_of(text).strip()
    if not text:
        return {}
    try:
        data = json.loads(zlib.decompress(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))).decode("utf-8"))
    except Exception:  # noqa: BLE001 - a cut or foreign value: the click builds the ticket from the message instead
        return {}
    return data if isinstance(data, dict) else {}


def jira_draft_of(f):
    draft = f.get("jira") if isinstance(f, dict) else None
    return draft if isinstance(draft, dict) and text_of(draft.get("summary")).strip() else None


def jira_value(f):
    """The Create Jira ticket button's value: the job (as every button has it) and the packed ticket, made shorter until it fits."""
    base = json.loads(gated_value(f, "aj", "allowed_jira"))
    d = jira_draft_of(f) or {}
    full, short, business = d.get("description", ""), d.get("description_short", ""), d.get("business_value", "")
    file = f.get("file") if isinstance(f.get("file"), dict) else {}
    files = {k: v for k, v in (("f", file.get("path")), ("u", file.get("url"))) if v}      # the summary's CSV
    for desc, value in ((full, business), (short, business), (short, clip(business, 800)), (clip(short, 400), clip(business, 400)),
                        ("", clip(business, 200))):
        packed = pack_jira(dict({"s": d.get("summary", ""), "d": desc, "b": value, "i": clip(d.get("impact", ""), 1200),
                                 "p": d.get("priority", ""), "l": d.get("labels", ""), "a": d.get("source", "")}, **files))
        text = json.dumps(dict(base, z=packed), separators=(",", ":"), ensure_ascii=False)
        if len(text) <= JIRA_VALUE_MAX:
            return text
    if files:                                        # the file matters more than the words: it has every error
        packed = pack_jira(dict({"s": clip(d.get("summary", ""), 150), "p": d.get("priority", "")}, **files))
        text = json.dumps(dict(base, z=packed), separators=(",", ":"), ensure_ascii=False)
        if len(text) <= JIRA_VALUE_MAX:
            return text
    return json.dumps(base, separators=(",", ":"), ensure_ascii=False)


DEFAULT_JIRA_HOST = "https://coursera.atlassian.net"       # the company's Jira site (input jira_host overrides it)


def jira_site(host):
    """'coursera.atlassian.net', 'https://coursera.atlassian.net/' or a full page of it, as 'https://coursera.atlassian.net'; '' when
    it is not a host."""
    text = text_of(host).strip()
    if not text:
        return ""
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I):
        text = "https://" + text
    parts = urllib_parse.urlsplit(text)
    ok = parts.scheme in ("http", "https") and re.match(r"^[A-Za-z0-9.-]+(:\d{1,5})?$", parts.netloc or "")
    return "{}://{}".format(parts.scheme.lower(), parts.netloc.lower()) if ok else ""


def jira_browse_url(key, self_url="", url="", host=""):
    """The ticket's page. The given url, else <jira_host>/browse/<key>. Without a host: the site in the API's self link, unless
    that is Atlassian's gateway (api.atlassian.com, what an OAuth connection returns: user, 2026-12-02, the link opened there and
    not on the company's site), then DEFAULT_JIRA_HOST."""
    if safe_url(url):
        return url
    if not text_of(key).strip():
        return ""
    base = jira_site(host)
    if not base:
        site = jira_site(self_url)
        base = site if site and urllib_parse.urlsplit(site).netloc.lower().split(":")[0] not in ("api.atlassian.com",) else ""
    return "{}/browse/{}".format(base or DEFAULT_JIRA_HOST, urllib_parse.quote(text_of(key).strip()))


def show_jira_button(f, look):
    if not (look.has("jira") and jira_draft_of(f)) or g(f, "jira_issue"):
        return False
    if f.get("jira_button"):
        return True
    return bool(f.get("jira_auto") and f.get("jira_via_slack", True))      # the auto ticket did not come back: a person can make one


CONFIRM_TEXT_MAX = 300             # Slack keeps a confirm dialog's text to this


def jira_confirm_text(draft):
    """What the pop-up shows (user, 2026-12-02: "I would like to see a summary of what is being created in Jira", then "the pop-up
    does not support markup ... use symbols and new lines to show details"): the ticket about to be made, one labelled line each
    for its summary, priority and what is affected, not how it gets done. A confirm dialog's text is shown as it is, so no mrkdwn
    here (no *, no &amp;): plain words, "Label: value" and new lines. A line that does not fit is shortened with an ellipsis, and the
    impact, the last line, only gets the room the others leave."""
    def one_line(text, limit):
        flat = re.sub(r"\s+", " ", text_of(text)).strip()
        return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"
    summary, priority = one_line(draft.get("summary"), 150), one_line(draft.get("priority"), 30)
    impact = re.split(r"(?<=[.!?])\s", one_line(draft.get("impact"), 400), maxsplit=1)[0]
    lines = [x for x in ("Summary: " + summary if summary else "", "Priority: " + priority if priority else "") if x]
    room = CONFIRM_TEXT_MAX - len("\n".join(lines)) - 1
    if impact and room >= len("Impact: ") + 30:                       # too little room for a useful line: leave it out
        lines.append(one_line("Impact: " + impact, room))
    return clip("\n".join(lines), CONFIRM_TEXT_MAX) or "Create a Jira ticket for this error."


def jira_button(f, look):
    pro = look.on("professional")
    return {"type": "button", "text": pt("Create Jira ticket" if pro else "{} Create Jira ticket".format(JIRA_ICON)),
            "action_id": ACT_JIRA, "value": jira_value(f),
            "confirm": {"title": pt("Create this Jira ticket?", 100), "text": pt(jira_confirm_text(jira_draft_of(f) or {}), CONFIRM_TEXT_MAX),
                        "confirm": pt("Yes, create it", 30), "deny": pt("Cancel", 30)}}


def jira_link_button(issue):
    return {"type": "button", "text": pt("{} {}".format(JIRA_ICON, issue["key"])), "url": sl_url(issue["url"]), "action_id": JIRA_LINK_ID}


def link_list(f):
    """[(label, url, style)] for the buttons that open a page."""
    links, out = g(f, "links", {}), []
    # no "Open recipe" button (user, 2026-12-02: "View job can serve the purpose")
    for label, url, style in (("View job", g(f, "job_url"), "primary"),
                              ("Error file", g(links, "error_file"), None), ("Runbook", g(links, "runbook"), None),
                              ("Error log", g(links, "error_log"), None)):
        if safe_url(url):
            out.append((label, url, style))
    for item in g(links, "extra", []):
        if isinstance(item, dict) and safe_url(item.get("url")) and item.get("label"):
            out.append((text_of(item["label"]), item["url"], None))
    return out


def link_buttons(items, look, prefix_id):
    return [dict({"type": "button", "text": pt(label), "url": sl_url(url), "action_id": "{}{}_{}".format(LINK_PREFIX, prefix_id, n)},
                 **({"style": style} if style else {})) for n, (label, url, style) in enumerate(items, 1)]


# ---- the parts. Each returns [(priority, block)]: when the message is over Slack's limits the highest numbers go first.


def impact_line(f):
    total, failed, count = f.get("total"), f.get("failed"), g(g(f, "rec", {}), "count", 0)
    obj = (g(f, "target_obj") or g(f, "source_obj")) + " " if (g(f, "target_obj") or g(f, "source_obj")) else ""
    target = g(f, "target") or "the target system"
    if failed is not None and total:
        return "{} of {} {}records didn't reach {}; the other {} went through.".format(
            fmt_int(failed), fmt_int(total), obj, target, fmt_int(total - failed))
    if count:
        return "{} {}didn't reach {}.".format(plural(count, obj + "record"), "", target).replace("  ", " ")
    return "The recipe stopped with an error before it finished."


def b_top(f, look, cfg):
    sev, team = g(f, "sev", {}), g(f, "team", {})
    brand = []
    for url, alt in ((g(team, "logo_url"), "Coursera"), (g(team, "team_logo_url"), g(team, "name") or "Team")):
        if sl_url(url):
            brand.append({"type": "image", "image_url": sl_url(url), "alt_text": clip(alt, 100)})
    words = ["*{}*".format(sx(team["name"])) if g(team, "name") else "", "Workato error alert", g(f, "env").upper()]
    mention = cfg["slack_mention"] if g(sev, "label") in ("Critical", "High") else ""
    brand.append(mrk(" · ".join(w for w in words if w) + ("   " + mention if mention else "")))
    head = {"type": "header", "block_id": look.bid("title"),
            "text": {"type": "plain_text", "text": clip("{} {} · {}".format(siren_for(g(sev, "label")) if look.on("siren") else g(sev, "emoji"), g(sev, "label"),
                                                                             g(f, "recipe_name")), SL_HEADER), "emoji": True}}
    if look.on("headers"):
        head["level"] = 1
    status = status_block(f, look)
    return [(0, {"type": "context", "block_id": look.bid("brand"), "elements": brand[:10]}), (0, head), (0, status)]


def status_open(pro=False):
    return "*Open*  ·  Nobody has taken this yet" if pro else "🆕 *Open*  ·  nobody has picked this up yet"


def status_block(f, look):
    """The status line under the title. With the job known and the button on, a section with a "Take it" button: a click puts
    "🙋 @name is looking into it" here instead (error_click), so everyone sees who has it. Otherwise a plain line."""
    master = g(f, "master") or g(f, "job_handle")
    if look.has("acknowledge") and master and g(f, "recipe_id"):
        return {"type": "section", "block_id": STATUS_BLOCK_ID, "text": mrk(status_open(look.on("professional"))), "expand": True,
                "accessory": {"type": "button", "text": pt("Take it" if look.on("professional") else "🙋 Take it"),
                              "action_id": ACT_ACK, "value": button_context(f)}}
    return {"type": "context", "block_id": STATUS_BLOCK_ID, "elements": [mrk(status_open(look.on("professional")))]}


def pills_line(f, cfg, chips=False):
    cat, h = g(f, "category", {}), g(f, "history") or {}
    parts = []
    if not chips:
        parts.append("{} {}".format(g(cat, "icon"), sx(g(cat, "label"))))
        if h:
            if h.get("week_total", 0) >= 2:
                parts.append("🔁 {}× in 7 days".format(h["week_total"]))
            elif h.get("same"):
                parts.append("🔁 {} in {} days".format(ordinal(h["occurrence"]), h["days"]))
            else:
                parts.append("✨ First in {} days".format(h["days"]))
        count = g(g(f, "rec", {}), "count", 0)
        if f.get("failed") is not None and f.get("total"):
            parts.append("🧾 {} of {} failed".format(fmt_int(f["failed"]), fmt_int(f["total"])))
        elif count:
            parts.append("🧾 {}".format(plural(count, "failed record")))
    if g(f, "cross"):
        parts.append("🌐 +{} other {}".format(f["cross"], "recipe" if f["cross"] == 1 else "recipes"))
    parts.append("⏰ " + sx(g(f, "error_time")))
    parts.append(mono_s("#" + g(f, "signature")))
    return "  ·  ".join(parts)


def b_business(f, look, cfg):
    """1. The business message: what happened in plain words, then the impact. The raw error comes later."""
    story = g(f, "story", {})
    lines = []
    if g(f, "headline"):
        lines.append("*{}*".format(sx(clip(f["headline"], 300))))
    if g(story, "functional"):
        lines.append(sx(clip(story["functional"], 600)))
    lines.append("📉 " + sx(impact_line(f)))
    if g(f, "mail_msg"):
        lines.append("💬 _{}_".format(sx(clip(mask(cfg, f["mail_msg"]), 300))))
    out = [(0, sl_section("\n".join(lines), expand=True, block_id=look.bid("business")))]
    out.append((0, sl_context(pills_line(f, cfg, look.on("chips")))))
    retry = g(f, "retry", {})
    if retry:
        out.append((0, sl_context("{} *{}*  ·  {}".format(g(retry, "icon"), sx(g(retry, "head")), sx(clip(g(retry, "detail"), 200))))))
    return out


def card(look, title, audience, key, body, buttons=None):
    c = {"type": "card", "block_id": look.bid("card"), "title": mrk(clip(title, SL_CARD_TEXT)),
         "subtitle": mrk(clip("{}{}".format(AUDIENCE[audience], " · " + key if key else ""), SL_CARD_TEXT)),
         "body": mrk(clip(body, SL_CARD_BODY))}
    if buttons:
        c["actions"] = buttons[:3]
    return c


def numbered(items, n=3, each=70):
    return "\n".join("{}. {}".format(i + 1, sx(clip(s, each))) for i, s in enumerate(items[:n]))


def numbered_raw(items, n=3, each=70):
    """Same as numbered(), unescaped: for a rich_text element, which wants the plain string, not mrkdwn-escaped."""
    return "\n".join("{}. {}".format(i + 1, clip(s, each)) for i, s in enumerate(items[:n]))


def cards_for(f, look, cfg):
    """[(priority, section order, card)]: the order is business, alert, statistics, then the developer cards."""
    story, h, rec = g(f, "story", {}), g(f, "history") or {}, g(f, "rec", {})
    cat, retry, dec = g(f, "category", {}), g(f, "retry", {}), g(f, "decision", {})
    links, cards = g(f, "links", {}), []

    def add(prio, order, c):
        cards.append((prio, order, c))

    if g(story, "steps"):
        add(1, 10, card(look, "✅ What to do next", "business", "", numbered(story["steps"], 3, 80)))
    # alert details: the error, where it broke, the failed records
    d = g(f, "details", {})
    facts = ["{} {}".format(sx(k), "*{}*".format(fmt_int(to_int(NUMBER_RE.match(v).group(1)))) if NUMBER_RE.match(v) else sx(clip(mask(cfg, v), 40)))
             for k, v in g(d, "facts", [])[:4]]
    err_lines = []
    if g(d, "headline") and d.get("facts"):
        err_lines.append("*{}*".format(sx(clip(mask(cfg, d["headline"]), 80))))
    elif g(f, "error_plain"):
        err_lines.append(sx(clip(mask(cfg, f["error_plain"]), 150)))
    if facts:
        err_lines.append(" · ".join(facts))
    if g(f, "codes"):
        err_lines.append("  ".join("`{}`{}".format(c, " ×{}".format(n) if n > 1 else "") for c, n in f["codes"][:3]))
    add(0, 20, card(look, "🧯 The error", "alert", g(cat, "label"), "\n".join(err_lines) or "No error message was passed."))
    if g(f, "source") or g(f, "target"):
        failing = g(f, "failing")
        step = "Step " + f["step"] if g(f, "step") else "Recipe"
        action = " › ".join(x for x in (g(f, "errored_app"), g(f, "errored_action")) if x) or g(f, "step_title")
        nodes = (("🔴 " if failing == "source" else "") + "*{}*".format(sx(g(f, "source") or "—")),
                 ("🔴 " if failing == "workato" else "") + "*Workato* › {}".format(sx(step)),
                 ("🔴 " if failing == "target" else "") + "*{}*".format(sx(g(f, "target") or "—")))
        sub = "\n".join(x for x in (
            "{} ➜ {} ➜ {}".format(*nodes), sx(clip(action, 60)),
            " · ".join(x for x in (sx(g(f, "source_obj")), sx(g(f, "target_obj"))) if x)) if x)
        add(2, 21, card(look, "🧭 Where it broke", "alert", "failed at {}".format(failing or "?"), sub))
    if g(f, "rows"):
        codes = g(rec, "codes", [])
        body = "{}{}".format(plural(rec.get("count") or len(f["rows"]), "failed record"),
                             "\n" + "  ".join("`{}` ×{}".format(c, n) for c, n in codes[:3]) if codes else "")
        add(1, 22, card(look, "🧾 Failed records", "alert", "table below", body))
    # statistics
    if h:
        bits = []
        bits.append("{} of the same kind in {} days".format(h["same"], h["days"]) if h.get("same") else "Nothing of this kind in {} days".format(h["days"]))
        if h.get("week_total", 0) >= 2:
            bits.append("{}× in the last 7 days".format(h["week_total"]))
        if h.get("trend"):
            bits.append("trend: " + h["trend"])
        if h.get("last_seen"):
            bits.append("last seen " + h["last_seen"])
        if h.get("reprocessed") or h.get("failed_again"):
            bits.append("retried before: {} fixed, {} failed again".format(h["reprocessed"], h["failed_again"]))
        add(2, 30, card(look, "📊 How often", "stats", ordinal(h["occurrence"]) + " time" if h.get("occurrence") else "", " · ".join(sx(b) for b in bits)))
    tiles = g(f, "tiles", [])
    if tiles and not look.on("tiles"):
        add(3, 31, card(look, "📈 Run health", "stats", "", "\n".join("*{}* {}".format(sx(t["value"]), sx(t["label"])) for t in tiles[:4])))
    signals = g(f, "signals", [])
    if signals:
        add(4, 32, card(look, "💡 Worth knowing", "stats", TONE_LABEL.get(signals[0].get("tone"), "Good to know"),
                        "\n".join("{} {}".format(s["icon"], sx(clip(s["text"], 90))) for s in signals[:2])))
    # for the developer
    if g(story, "technical"):
        add(2, 40, card(look, "🛠 Under the hood", "tech", g(story, "source") == "ai" and "AI analysis" or "playbook",
                        sx(clip(story["technical"].replace("`", ""), 200))))
    ids = []
    if g(f, "recipe_id"):
        ids.append("Recipe {}".format(mono_s(f["recipe_id"])))
    if g(f, "master") and f["master"] != g(f, "job_handle"):
        ids.append("Master {}".format(mono_s(f["master"])))
    if g(f, "job_handle") or g(f, "master"):
        ids.append("Job {}".format(mono_s(g(f, "job_handle") or f["master"])))
    if g(f, "step"):
        ids.append("Step {}".format(sx(f["step"])))
    if g(f, "errored_app") or g(f, "errored_action"):
        ids.append(sx(" › ".join(x for x in (g(f, "errored_app"), g(f, "errored_action")) if x)))
    buttons = link_buttons([x for x in link_list(f) if x[0] in ("View job", "Open recipe")], look, "ids")
    add(1, 41, card(look, "🆔 Where to look", "tech", "ids and links", "\n".join(ids) or "No ids were passed.", buttons))
    handling = ["{} *{}*".format(g(retry, "icon"), sx(g(retry, "head")))] if g(retry, "head") else []
    if g(dec, "source") not in ("", "off", "none"):
        how = ", ".join(x for x in (DECISION_NAMES.get(dec["source"], dec["source"]), g(dec, "confidence") if dec["source"] != "input" else "") if x)
        handling.append("Reprocessable: *{}*{}".format("yes" if dec.get("reprocessable") else "no", " (" + sx(how) + ")" if how else ""))
    if g(f, "logged_status"):
        handling.append("Logged as {}".format(sx(f["logged_status"])))
    if f.get("frequency") is not None or f.get("error_limit") is not None:
        handling.append("Deferred: every {} days / over {}".format(f.get("frequency", "—"), f.get("error_limit", "—")))
    if handling:
        add(3, 42, card(look, "♻️ Handling", "tech", "retry and log", "\n".join(handling),
                    link_buttons([x for x in link_list(f) if x[0] == "Runbook"], look, "run")))
    if len(cards) > SL_CAROUSEL:                                    # over ten: the least important go
        keep = sorted(range(len(cards)), key=lambda i: (cards[i][0], i))[:SL_CAROUSEL]
        cards = [cards[i] for i in sorted(keep)]
    return [(order, c) for _, order, c in sorted(cards, key=lambda x: x[1])]


DECISION_NAMES = {"ai": "AI", "ai+rules": "AI + rules", "rules": "rules", "input": "caller"}


def b_cards(f, look, cfg):
    if look.on("cards"):
        cards = [c for _, c in cards_for(f, look, cfg)]
        return [(3, {"type": "carousel", "elements": cards})] if cards else []
    # without cards: the same words, in one section per audience
    out = []
    for _, c in cards_for(f, look, cfg):
        out.append((3, sl_section("*{}*  ·  _{}_\n{}".format(c["title"]["text"], c["subtitle"]["text"], c["body"]["text"]))))
    return out


def table_cells(f, cfg):
    """The failed records as rows of cell dicts: text (masked, clipped), bold, url, dot, code."""
    rec, cols = g(f, "rec", {}), g(f, "cols", [])
    rows = f.get("rows", [])[:min(cfg["max_table_rows"], SL_TABLE_ROWS)]
    out = []
    for row in rows:
        cells = []
        for col in cols[:SL_TABLE_COLS]:
            cell = row[col["i"] - 1]
            text = clip(mask(cfg, cell["value"]), SL_CELL).strip()
            code = ""
            if col["i"] == rec.get("err_col"):
                match = re.match(r"^\s*([A-Z][A-Z_]{3,})\s*:\s*(.*)$", text, re.S)
                if match:
                    code, text = match.group(1), match.group(2)
            bold = bool(cell["bold"]) and text_of(cell["bold"]).lower() not in ("no", "n", "false", "0")
            cells.append({"text": text, "code": code, "bold": bold, "url": sl_url(cell["url"]), "dot": color_dot(cell["color"]),
                          "id": col["i"] in g(rec, "id_cols", [])})
        out.append(cells)
    return out


def cell_label(cell):
    return ((cell["dot"] + " " if cell["dot"] else "") + (cell["code"] + ": " if cell["code"] else "") + cell["text"]).strip() or " "


def rich_cell_of(cell, bold=False):
    elements = []
    if cell["dot"]:
        elements.append({"type": "text", "text": cell["dot"] + " "})
    if cell["code"]:
        elements.append({"type": "text", "text": cell["code"], "style": {"bold": True, "code": True}})
        elements.append({"type": "text", "text": " "})
    element = ({"type": "link", "url": cell["url"], "text": cell["text"] or cell["url"]} if cell["url"]
               else {"type": "text", "text": cell["text"] or " "})
    if bold or cell["bold"]:
        element["style"] = {"bold": True}
    elements.append(element)
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": elements}]}


def b_records(f, look, cfg):
    """3. The failed records, folded, as a table with page navigation (data_table; then table; then a text grid)."""
    if not (g(f, "cols") and g(f, "rows")):
        return []
    cols = f["cols"][:SL_TABLE_COLS]
    headers = [clip(c["name"], 60) for c in cols]
    grid, used = [], sum(len(h) for h in headers)
    for row in table_cells(f, cfg):
        size = sum(len(cell_label(c)) + len(c["url"]) for c in row)
        if grid and used + size > SL_TABLE_CHARS:
            break
        grid.append(row)
        used += size
    count = g(g(f, "rec", {}), "count", len(f["rows"])) or len(f["rows"])
    numeric = []
    for n in range(len(cols)):
        values = [row[n]["text"].replace(",", "") for row in grid]
        numeric.append(bool(values) and not grid[0][n]["id"] and all(re.match(r"^-?\d{1,12}(\.\d+)?$", v) for v in values)
                       and not any(row[n]["url"] or row[n]["bold"] or row[n]["dot"] for row in grid))
    if look.on("datatables"):
        rows = [[{"type": "raw_text", "text": h or " "} for h in headers]]
        for row in grid:
            cells = []
            for n, cell in enumerate(row[:len(cols)]):
                if numeric[n]:
                    value = float(cell["text"].replace(",", ""))
                    cells.append({"type": "raw_number", "value": int(value) if value == int(value) else value, "text": cell["text"]})
                elif cell["url"] or cell["bold"] or cell["code"] or cell["dot"]:
                    cells.append(rich_cell_of(cell))
                else:
                    cells.append({"type": "raw_text", "text": cell_label(cell)})
            rows.append(cells)
        table = {"type": "data_table", "caption": "Failed records", "rows": rows}
    elif look.on("tables"):
        rows = [[rich_cell_of({"text": h or " ", "code": "", "bold": True, "url": "", "dot": ""}, bold=True) for h in headers]]
        rows += [[rich_cell_of(c) for c in row[:len(cols)]] for row in grid]
        table = {"type": "table", "rows": rows, "column_settings": [{"align": "left", "is_wrapped": True} for _ in cols]}
    else:
        widths = [min(34, max([len(headers[n])] + [len(cell_label(r[n])) for r in grid])) for n in range(len(cols))]
        lines = ["  ".join(headers[n].ljust(widths[n]) for n in range(len(cols))).rstrip()]
        lines += ["  ".join(clip(cell_label(r[n]), widths[n]).ljust(widths[n]) for n in range(len(cols))).rstrip() for r in grid]
        table = (rich_block(preformatted("\n".join(lines), 2800)) if look.on("rich")
                 else sl_section("```{}```".format("\n".join(lines).replace("```", "'''"))))
    notes = []
    if g(g(f, "rec", {}), "codes"):
        notes.append("  ".join("`{}` ×{}".format(c, n) for c, n in f["rec"]["codes"][:6]))
    if len(grid) < count:
        notes.append("Showing the first {} of {}{}".format(len(grid), fmt_int(count),
                     ": the full list is in the error file." if g(g(f, "links", {}), "error_file") else "."))
    kids = [table] + ([sl_context(*notes)] if notes else [])
    if look.on("panels"):
        return [(2, sl_panel(look, "Failed records · {}".format(plural(count, "row")), kids, subtitle="Open to page through them",
                             kind="records"))]
    return [(2, sl_section("🧾 *Failed records*  ·  {}".format(plural(count, "row"))))] + [(2, k) for k in kids]


def b_technical(f, look, cfg):
    """4. The technical details, folded: everything the email's technical details and job card say."""
    inp, d, rec = f, g(f, "decision", {}), g(f, "repeat", {})
    where = " · ".join(x for x in ("Line {}".format(f["step"]) if g(f, "step") else "",
                                   " › ".join(x for x in (g(f, "errored_app"), g(f, "errored_action")) if x)) if x)
    groups = [("Failure", [("Failed at", sx(where)), ("Error time", sx(g(f, "error_time"))),
                           ("Retries", fmt_int(f["retry_count"]) if f.get("retry_count") is not None else ""),
                           ("Priority", sx(g(f, "priority_raw")) + (" → " + g(g(f, "sev", {}), "label") if f.get("priority_changed") else "")
                            if g(f, "priority_raw") else sx(g(g(f, "sev", {}), "label"))),
                           ("Environment", sx(g(f, "env")))])]
    master, handle = g(f, "master"), g(f, "job_handle")
    ids = [("Recipe", sl_link(g(f, "recipe_name"), g(f, "recipe_url"))), ("Recipe ID", mono_s(g(f, "recipe_id")))]
    if master and handle and master != handle:
        ids += [("Child job", sl_link(handle, g(f, "job_url"))), ("Parent job", mono_s(master))]
    elif handle or master:
        ids.append(("Job", sl_link(handle or master, g(f, "job_url"))))
    for label, key in (("Owner", "developer"), ("Last updated by", "last_updater")):
        if g(f, key):
            ids.append((label, sx(f[key])))
    groups.append(("Workato", ids))
    groups.append(("Systems", [(label, "*{}*{}".format(sx(system) or "—", " › " + sx(obj) if obj else ""))
                               for label, system, obj in (("Source", g(f, "source"), g(f, "source_obj")),
                                                          ("Target", g(f, "target"), g(f, "target_obj"))) if system or obj]))
    retry = g(f, "retry", {})
    handling = [("Logged as", sx(g(f, "logged_status"))), ("Retry", "*{}*".format(sx(g(retry, "head"))))]
    if f.get("frequency") is not None or f.get("error_limit") is not None:
        handling.append(("Notify", sx(" or ".join(x for x in ("every {}".format(plural(f["frequency"], "day")) if f.get("frequency") is not None else "",
                                                               "over {}".format(plural(f["error_limit"], "error")) if f.get("error_limit") is not None else "") if x))))
    if g(d, "source") not in ("", "off", "none"):
        how = ", ".join(x for x in (DECISION_NAMES.get(d["source"], d["source"]), g(d, "confidence") if d["source"] != "input" else "") if x)
        handling.append(("Reprocessable", "*{}*{}".format("Yes" if d.get("reprocessable") else "No", " · " + sx(how) if how else "")))
    if rec.get("enqueued"):
        handling.append(("Auto-retry", "Queued" + (" as " + mono_s(rec["job_id"]) if g(rec, "job_id") else "")))
    elif rec.get("attempted"):
        handling.append(("Auto-retry", "Failed: " + sx(clip(g(rec, "error"), 160))))
    flags = [n for n, on in (("Scheduled run", f.get("sch_run")), ("Repeated alert", f.get("is_repeated"))) if on]
    if flags:
        handling.append(("Run type", sx(", ".join(flags))))
    handling.append(("Reference", mono_s("#{} · {}".format(g(f, "signature"), g(g(f, "category", {}), "key")))))
    groups.append(("Handling", handling))
    job, recipe = g(f, "job") or {}, g(f, "recipe") or {}
    jobinfo = []
    if job:
        jobinfo += [("Status now", sx(g(job, "status") or "unknown")), ("Started", sx(g(job, "started"))), ("Ran for", sx(g(job, "duration"))),
                    ("Steps run", fmt_int(job["steps"]) if job.get("steps") is not None else ""), ("Failed at", sx(g(job, "failed_at"))),
                    ("Error type", sx(g(job, "error_type"))), ("Slowest step", sx(g(job, "slowest")))]
    if recipe:
        jobinfo += [("Recipe state", "🟢 Running" if recipe.get("running") is True else "🔴 Stopped" if recipe.get("running") is False else ""),
                    ("Version", sx(" · ".join(x for x in ("v{}".format(recipe["version"]) if recipe.get("version") else "",
                                                          "changed " + recipe["changed"] if g(recipe, "changed") else "") if x))),
                    ("Changed by", sx(g(recipe, "editor"))), ("Apps", sx(g(recipe, "apps")))]
    groups.append(("Job & recipe", jobinfo))
    files = [("File name", mono_s(g(f, "file_name"))), ("Error file path", mono_s(g(f, "error_file_path"))),
             ("Link expires", sx(g(f, "error_file_expires"))),
             ("Error file", sl_link("Open the file", g(g(f, "links", {}), "error_file")) if g(g(f, "links", {}), "error_file") else "")]
    groups.append(("Files", files))
    groups.append(("Notification", [("Subject", sx(clip(mask(cfg, g(f, "subject_in")), 200))), ("Alert address", sx(mask(cfg, g(f, "to_email")))),
                                    ("Time zone", sx(g(f, "timezone")))]))
    kids = []
    raw = mask(cfg, g(f, "error_plain"))
    if raw and (len(raw) > 150 or not g(g(f, "details", {}), "facts")):      # the message shows the start of it, or its facts
        text = clip(raw, min(g(f, "max_error_chars", 3000), 2800))
        kids.append(rich_block(rich_lines("Full error message", ""), preformatted(text)) if look.on("rich")
                    else sl_section("*Full error message*\n```{}```".format(text.replace("```", "'''"))))
    for title, pairs in groups:
        kids.extend(sl_fields([p for p in pairs if text_of(p[1]).strip()], head="*{}*".format(title))
                    if any(text_of(p[1]).strip() for p in pairs) else [])
    if g(f, "last_jobs"):
        squares = {"ok": "🟩", "fail": "🟥", "pending": "⬜"}
        kids.append(sl_context("*Last {} jobs* (newest first)  {}".format(len(f["last_jobs"]), "".join(squares.get(s, "⬜") for s in f["last_jobs"]))))
    content = text_of(g(f, "file_content"))
    if content.strip():
        shown = clip(mask(cfg, content), 1500)
        kids.append(rich_block(rich_lines("File content (preview)", ""), preformatted(shown, 1500)) if look.on("rich")
                    else sl_section("*File content (preview)*\n```{}```".format(shown.replace("```", "'''"))))
    if not kids:
        return []
    if look.on("panels"):
        return [(4, sl_panel(look, "Technical details", kids, subtitle="Ids, systems, handling, job, files, the full error", kind="tech"))]
    return [(4, sl_section("🛠️ *Technical details*"))] + [(4, k) for k in kids]


def b_actions(f, look, cfg):
    """5. Last: the buttons. Links first, then the ones that do something (they start with ACTION_PREFIX, so one trigger filter
    catches them all), then thumbs on the AI analysis."""
    out = []
    links = link_list(f)
    if links:
        out.append((0, {"type": "actions", "block_id": look.bid("links"), "elements": link_buttons(links[:6], look, "bar")}))
    master = g(f, "master") or g(f, "job_handle")
    if look.buttons and master and g(f, "recipe_id"):
        value = button_context(f)
        gated = gated_value(f, "au", "allowed_users")
        elements = []
        if look.has("reprocess") and not g(g(f, "repeat", {}), "enqueued", False):     # a retry already queued: a second would run the job twice
            dec = g(f, "decision", {})
            likely = bool(dec.get("reprocessable"))
            note = ("The analysis says a re-run should work." if likely else
                    "The AI advised against a re-run: fix the cause first." if g(dec, "source") in ("ai", "ai+rules") else
                    "It was not retried automatically: make sure the cause is fixed.")
            pro = look.on("professional")
            button = {"type": "button", "text": pt("Reprocess" if pro else "♻️ Reprocess"), "action_id": ACT_REPROCESS, "value": gated,
                      "confirm": {"title": pt("Reprocess this job?", 100),
                                  "text": mrk(clip("This repeats master job `{}` of *{}* through the Workato API. {}".format(
                                      sx(master), sx(clip(g(f, "recipe_name"), 80)), note), 300)),
                                  "confirm": pt("Yes, reprocess", 30), "deny": pt("Cancel", 30)}}
            if likely:
                button["style"] = "primary"
            elements.append(button)
        if look.has("resolve"):
            elements.append({"type": "button", "text": pt("Mark resolved" if look.on("professional") else "✅ Mark resolved"),
                             "action_id": ACT_RESOLVE, "value": gated,
                             "confirm": {"title": pt("Mark as resolved?", 100), "text": mrk("This records that the error has been dealt with."),
                                         "confirm": pt("Yes, resolved", 30), "deny": pt("Cancel", 30)}})
        if look.has("diagnose"):      # read-only: it asks the AI to explain the failure, so it stays after a resolve and a reprocess
            elements.append({"type": "button", "text": pt(DIAGNOSE_LABEL if look.on("professional") else "{} {}".format(AI_ICON, DIAGNOSE_LABEL)),
                             "action_id": ACT_GENIE, "value": value})
        if show_jira_button(f, look):
            elements.append(jira_button(f, look))
        issue = g(f, "jira_issue")
        if isinstance(issue, dict) and issue.get("key") and safe_url(issue.get("url")):     # made already (auto): a link to it
            elements.append(jira_link_button(issue))
        if look.has("assign"):
            elements.append({"type": "users_select", "action_id": ACT_ASSIGN,
                             "placeholder": pt("Assign to…" if look.on("professional") else "🙋 Assign to…", 150)})
        if elements:      # the block id carries the job, because a users_select has no value to carry it
            out.append((0, {"type": "actions", "block_id": "{}|{}|{}".format(ACTIONS_BLOCK_ID, master, g(f, "recipe_id"))[:250],
                            "elements": elements}))
    story = g(f, "story", {})
    if look.on("feedback") and look.buttons and g(story, "source") == "ai":
        out.append((8, {"type": "context_actions", "block_id": look.bid("feedback"), "elements": [{
            "type": "feedback_buttons", "action_id": ACT_FEEDBACK,
            "positive_button": {"text": pt("Helpful analysis", 75), "value": "positive"},
            "negative_button": {"text": pt("Not helpful", 75), "value": "negative"}}]}))
    return out


def b_footer(f, look, cfg):
    team, links = g(f, "team", {}), []
    if g(team, "alert_email"):
        links.append(sl_link("Email the team", "mailto:" + team["alert_email"]))
    for label, key in (("ServiceNow", "servicenow_url"), ("Slack", "slack_url"), ("Team Charter", "charter_url")):
        if safe_url(g(team, key)):
            links.append(sl_link(label, team[key]))
    note = "Automated alert from Workato integration monitoring · error_v2 {} · #{} · {}".format(
        g(f, "version"), g(f, "signature"), g(f, "now_text"))
    return [(0, sl_context(*([" · ".join(links)] if links else []), sx(note)))]


# ---- parts you can switch on (slack_features): chips, tiles, charts, the recent-failures table


def b_chips(f, look, cfg):
    """Buttons that only show a fact. Their action ids are not ones the trigger passes, so a click does nothing."""
    h, chips, cat = g(f, "history") or {}, [], g(f, "category", {})
    chips.append(("{} {}".format(g(cat, "icon"), g(cat, "label")), "danger" if g(g(f, "sev", {}), "label") in ("Critical", "High") else None))
    if f.get("failed") is not None:
        chips.append(("🧾 {} failed".format(fmt_int(f["failed"])), "danger"))
    if g(f, "rate_text"):
        chips.append(("✅ {} ok".format(f["rate_text"]), "primary" if (f.get("rate") or 0) >= 99 else None))
    if h:
        chips.append(("🔁 {}× this week".format(h["week_total"]) if h.get("same") else "✨ New error", "danger" if h.get("trend") == "rising" else None))
    if f.get("retry_count") is not None:
        chips.append(("🔂 {} retries".format(f["retry_count"]), None))
    if g(f, "step"):
        chips.append(("📍 Step {}".format(clip(f["step"], 6)), None))
    elements = []
    for n, (text, style) in enumerate(chips[:5], 1):
        button = {"type": "button", "text": pt(text), "action_id": "{}{}".format(INFO_PREFIX, n), "value": "info"}
        if style:
            button["style"] = style
        elements.append(button)
    return [(4, {"type": "actions", "block_id": look.bid("chips"), "elements": elements})] if elements else []


def b_tiles(f, look, cfg):
    tiles = g(f, "tiles", [])
    if not tiles:
        return []

    def text(t):
        return "*{}*\n{}{}".format(sx(t["value"]), sx(t["label"]), " · " + sx(t["sub"]) if t.get("sub") else "")
    per_row = 4 if len(tiles) == 4 else 3
    rows = [{"items": [{"block": {"type": "section", "block_id": look.bid("tile"), "text": mrk(clip(text(t), 600)), "expand": True},
                        "width": "standard", "horizontal_alignment": "center"} for t in tiles[s:s + per_row]]}
            for s in range(0, len(tiles), per_row)]
    grid = {"type": "layout", "block_id": look.bid("tiles"), "label": "Run health", "is_label_visible": True, "grid_lines": "outer", "rows": rows}
    compact = {"type": "section", "block_id": look.bid("tilefields"), "fields": [mrk(clip(text(t), SL_FIELD)) for t in tiles[:10]]}
    if look.on("adaptive"):
        return [(4, {"type": "condition", "cases": [{"conditions": [{"type": "client", "op": "=", "value": "desktop"}], "blocks": [grid]}],
                     "default": [compact]})]
    return [(4, grid)]


def b_charts(f, look, cfg):
    h = g(f, "history") or {}
    if not h or not h.get("chart"):
        return []
    out, chart = [], h["chart"]
    labels = [c[0] for c in chart]
    if look.on("charts") and any(c[1] or c[2] for c in chart):
        series = [{"name": "Same error", "data": [{"label": c[0], "value": c[1]} for c in chart]}]
        if any(c[2] for c in chart):
            series.append({"name": "Other errors", "data": [{"label": c[0], "value": c[2]} for c in chart]})
        out.append((6, {"type": "data_visualization", "block_id": look.bid("trend"), "title": "Failures in the last {} days".format(len(chart)),
                        "chart": {"type": "bar", "series": series, "axis_config": {"categories": labels, "x_label": "Day", "y_label": "Errors"}}}))
        if len(h.get("top", [])) >= 2:
            out.append((7, {"type": "data_visualization", "block_id": look.bid("mix"), "title": "What else fails in this recipe",
                            "chart": {"type": "pie", "segments": [{"label": k, "value": n} for k, n in h["top"][:4]]}}))
    if look.on("markdown") and h.get("recent"):
        rows = ["| When | Status | Job |", "|---|---|---|"]
        rows += ["| {} | {} | `{}` |".format(r["when"], r["status"] or "—", clip(r["job"] or "—", 30)) for r in h["recent"]]
        out.append((6, {"type": "markdown", "text": "**Recent similar failures**\n\n" + "\n".join(rows)}))
    return out


def slack_text(f, cfg):
    """The text a notification shows (and what is posted when no block is accepted)."""
    retry, sev = g(f, "retry", {}), g(f, "sev", {})
    mention = cfg["slack_mention"] + " " if cfg["slack_mention"] and g(sev, "label") in ("Critical", "High") else ""
    parts = [mention + sx(clip(g(f, "subject") or "Error in " + g(f, "recipe_name"), 300)), sx(clip(g(f, "headline"), 300)),
             "{} {}".format(g(retry, "icon"), g(retry, "head")) if retry else ""]
    if safe_url(g(f, "job_url")):
        parts.append(sl_link("View job", f["job_url"]))
    return clip("\n".join(p for p in parts if p.strip()), 3000)


def fit_blocks(items, max_blocks=SL_MAX_BLOCKS, max_bytes=SL_MAX_BYTES):
    """Drop the least important blocks (the highest priority numbers, from the bottom) until the message fits."""
    def tidy(seq):
        out = []
        for prio, block in seq:
            if block.get("type") == "divider" and (not out or out[-1][1].get("type") == "divider"):
                continue
            out.append((prio, block))
        while out and out[-1][1].get("type") == "divider":
            out.pop()
        return out
    items = tidy(items)
    while len(items) > max_blocks or len(json.dumps([b for _, b in items]).encode("utf-8")) > max_bytes:
        worst = max(p for p, _ in items)
        if worst == 0:
            break
        del items[max(i for i, (p, _) in enumerate(items) if p == worst)]
        items = tidy(items)
    return [b for _, b in items]


def build_slack(f, look, cfg):
    """The new look: (blocks, text). A part that fails to build is left out, not fatal."""
    parts = []
    names = ["b_top", "b_business", "b_chips" if look.on("chips") else "", "b_cards", "b_tiles" if look.on("tiles") else "",
             "b_charts" if (look.on("charts") or look.on("markdown")) else "", "b_records", "b_technical", "b_actions", "b_footer"]
    for name in [n for n in names if n]:
        try:
            parts.extend(globals()[name](f, look, cfg))
        except Exception as exc:  # noqa: BLE001
            look.notes.append("{} left out: {}: {}".format(name, type(exc).__name__, clip(str(exc), 120)))
    return fit_blocks(parts), slack_text(f, cfg)


def short_cards(f, look, cfg):
    """The three cards of the short look: what happened, the impact, what to do next. Business words only; the buttons sit
    in the cards: View job, the error file (or the recipe), and on the last one the buttons that do something."""
    story, h, retry, cat = g(f, "story", {}), g(f, "history") or {}, g(f, "retry", {}), g(f, "category", {})
    links = {label: (url, style) for label, url, style in link_list(f)}

    def link(label, primary=False):
        if label not in links:
            return []
        button = {"type": "button", "text": pt(label), "url": sl_url(links[label][0]), "action_id": "{}card_{}".format(
            LINK_PREFIX, re.sub(r"\W+", "_", label.lower()))}
        if primary:
            button["style"] = "primary"
        return [button]

    def body_of(raw):
        """(escaped mrkdwn, raw) for a card body, each held to SL_CARD_BODY. Escaping (&, <, >) can only lengthen the text, so
        the mrkdwn copy is clipped again after it, to keep Slack's hard limit on a card's body."""
        raw = clip(raw, SL_CARD_BODY)
        return mrk(clip(sx(raw), SL_CARD_BODY)), raw

    what = g(story, "functional") or g(f, "headline") or clip(g(f, "error_plain"), 200)
    what_body, what_raw = body_of(mask(cfg, what) or "The recipe stopped with an error.")
    pro = look.on("professional")                       # no emoji in any title; the category is its words only
    plain = pro or not look.on("card_icons")            # What happened and Impact: words only unless +card_icons asks for the icons
    first = {"type": "card", "block_id": look.bid("card"), "title": mrk("*What happened*" if plain else "📣 *What happened*"),
             "subtitle": mrk(clip((g(cat, "label") if plain else "{} {}".format(g(cat, "icon"), g(cat, "label"))).strip() or "Recipe error", SL_CARD_TEXT)),
             "body": what_body, "raw_body": what_raw, "actions": link("View job", True)}
    if not g(story, "functional") and repeats_error(what, f, cfg):
        first["repeat"] = True                          # nothing new to say: the plain sections and the grid leave the card out
    often = ("{}× in the last 7 days".format(h["week_total"]) if h.get("week_total", 0) >= 2 else
             "{} time in {} days".format(ordinal(h["occurrence"]), h["days"]) if h.get("same") else
             "First time in {} days".format(h["days"]) if h else "")
    impact_raw = impact_line(f)
    if g(f, "rate_text"):
        impact_raw += " {} of the run went through.".format(f["rate_text"])
    impact_body, impact_raw = body_of(impact_raw)
    second = {"type": "card", "block_id": look.bid("card"), "title": mrk("*Impact*" if plain else "📉 *Impact*"),
              "subtitle": mrk(clip(often or (g(f, "target") and "Target: " + g(f, "target")) or "This run", SL_CARD_TEXT)),
              "body": impact_body, "raw_body": impact_raw, "actions": link("Error file") or link("Open recipe")}
    steps = g(story, "steps", [])
    next_body, next_raw = body_of(numbered_raw(steps, 2, 90) if steps else clip(g(retry, "detail"), 200) or "Look at the job in Workato.")
    third = {"type": "card", "title": mrk("*What to do next*" if pro else "✅ *What to do next*"), "subtitle": mrk(""),  # the retry verdict is already in the top line
             "body": next_body, "raw_body": next_raw}
    # up to four: Reprocess, Mark resolved, Diagnosis and the Jira button (or its link); the row of plain sections takes six in all
    buttons = [e for _, block in b_actions(f, look, cfg) if block.get("block_id", "").startswith(ACTIONS_BLOCK_ID)
               for e in block["elements"] if e["type"] == "button"][:4]
    master = g(f, "master") or g(f, "job_handle")
    if buttons:
        third["block_id"] = "{}|{}|{}".format(ACTIONS_BLOCK_ID, master, g(f, "recipe_id"))[:250]   # a click finds the job here too
        third["actions"] = buttons
    else:
        third["block_id"] = look.bid("card")
        third["actions"] = link("Runbook") or link("Open recipe")
    cards = [first, second, third]
    for card in cards:
        if not card.get("actions"):
            card.pop("actions", None)
    return cards


def squash(text):
    """Letters and digits only, lower case: two texts that differ in spaces, quotes or a trailing ellipsis compare equal."""
    return re.sub(r"[^0-9a-z]+", "", text_of(text).casefold())


def repeats_error(what, f, cfg):
    """True when `what` (the What happened text) only says again what the Error block already shows (user, 2026-12-09: with AI off
    the card was the raw message a second time, "or have nothing new to display"). Not when it holds something the block lacks."""
    shown, mine = squash(error_text(f, cfg)), squash(what)
    return bool(mine) and (mine == shown or (len(mine) >= 12 and mine in shown))     # a short text only counts when it IS the error


def new_codes(codes, text):
    """The codes of the chip that the error text does not already contain (user, 2026-12-09: "HTTP 422" over a message that starts
    "422 Unprocessable Entity"). A code counts as shown when its words, without a leading HTTP, stand in the text on their own."""
    seen = text_of(text).casefold()
    out = []
    for code, n in codes:
        bare = re.sub(r"^http\s+", "", text_of(code).strip(), flags=re.I).casefold()
        if bare and re.search(r"(?<![\w.,])" + re.escape(bare) + r"(?![\w])", seen):
            continue
        out.append((code, n))
    return out


def error_text(f, cfg, limit=900):
    """The error as it reads in a code block: its first line, then each fact on a line of its own with the labels lined up
    (Total Records : 35,909), then what else it said. Without facts: the message itself."""
    d = g(f, "details", {})
    facts = [(text_of(k), text_of(v)) for k, v in g(d, "facts", [])]
    if facts:
        width = min(28, max(len(k) for k, _ in facts))
        lines = [text_of(g(d, "headline")).strip()] if text_of(g(d, "headline")).strip() else []
        for k, v in facts:
            match = NUMBER_RE.match(v)
            lines.append("{} : {}".format(k.ljust(width), fmt_int(to_int(match.group(1))) if match else v.strip()))
        lines += [text_of(x).strip() for x in g(d, "extra", [])[:3] if text_of(x).strip()]
        text = "\n".join(lines)
    else:
        text = text_of(g(f, "error_plain")).strip()
    return clip(mask(cfg, text), limit) if text else ""


def error_block(f, look, cfg):
    """The main error, outside the cards, in a code block under a red label, so it reads as the error at a glance."""
    text = error_text(f, cfg)
    if not text:
        return None
    codes = "  ".join("{}{}".format(c, " ×{}".format(n) if n > 1 else "") for c, n in new_codes(g(f, "codes", []), text)[:3])
    if look.on("rich"):
        label = ([{"type": "text", "text": "Error", "style": {"bold": True}}] if look.on("professional") or look.on("siren") else
                 [{"type": "emoji", "name": "rotating_light"}, {"type": "text", "text": " Error", "style": {"bold": True}}])
        if codes:
            label += [{"type": "text", "text": "   "}, {"type": "text", "text": codes, "style": {"code": True}}]
        return {"type": "rich_text", "block_id": look.bid("error"), "elements": [
            {"type": "rich_text_section", "elements": label}, preformatted(text, 900)]}
    return sl_section("{}*Error*{}\n```{}```".format("" if look.on("professional") or look.on("siren") else "🚨 ", "   `" + codes + "`" if codes else "",
                                                     text.replace("```", "\'\'\'")))


FLOW_ORDER = ("source", "workato", "target")
FLOW_IDLE = {"source": "📤", "workato": "⚙️", "target": "📥"}      # no verdict to give: just what each box is
FLOW_OK, FLOW_FAILED, FLOW_UNREACHED = "✅", "❌", "⚪"


def flow_block(f, look, cfg):
    """'Where it broke' (the card of the full look, drawn for the short one) as a small grey context block: the source, Workato and
    the target as one line, with a mark in front of each -- a cross on the system that failed, a tick on those before it (they did
    their part), a white dot on those after it (never reached, so nothing can be said about them) -- then, in the same grey, what
    each was doing: the source object, the failed step, the target object. No legend line: the marks speak for themselves (user,
    2026-11-21: "remove this, no need this legend"). Which system failed is the notifier's `failing`; when it
    says nothing the boxes get no verdict, only an icon. Without a source and a target there is nothing to draw: None."""
    source, target = text_of(g(f, "source")).strip(), text_of(g(f, "target")).strip()
    if not (source or target):
        return None
    failing = g(f, "failing")
    names = {"source": source or "Source system", "workato": "Workato", "target": target or "Target system"}
    at = FLOW_ORDER.index(failing) if failing in FLOW_ORDER else -1
    pro = look.on("professional")
    icons = look.on("flow_icons") and not pro          # the decorative ones: the compass, an icon per box, an icon per detail
    nodes = []
    for i, key in enumerate(FLOW_ORDER):
        # The tick, cross and white dot always stay (user, 2026-11-22: "that green tick and cross was good"): they say which system
        # failed. Only the icons that merely decorate (a box with no verdict, the compass, the detail line's) come with +flow_icons.
        mark = (FLOW_IDLE[key] if icons else "") if at < 0 else FLOW_OK if i < at else FLOW_FAILED if i == at else FLOW_UNREACHED
        name = sx(clip(names[key].replace("*", ""), 60))
        nodes.append("{} {}".format(mark, "*{}*".format(name) if i == at else name).strip())
    step = "Step " + text_of(g(f, "step")).strip() if text_of(g(f, "step")).strip() else ""
    action = " › ".join(text_of(x).strip() for x in (g(f, "errored_app"), g(f, "errored_action")) if text_of(x).strip()) \
        or text_of(g(f, "step_title")).strip()
    doing = (("📤" if icons else "Source object:", g(f, "source_obj")), ("🔧" if icons else "", " · ".join(x for x in (step, action) if x)),
             ("📥" if icons else "Target object:", g(f, "target_obj")))
    detail = "   ·   ".join("{} {}".format(icon, sx(clip(mask(cfg, text), 70))).strip() for icon, text in doing if text_of(text).strip())
    lines = ["🧭 *Where it broke*" if icons else "*Where it broke*", "   ➜   ".join(nodes)] + ([detail] if detail else [])
    return {"type": "context", "block_id": look.bid("flow"), "elements": [mrk("\n".join(lines))]}


def grid_block(f, look, cfg):
    """The short look's 2 x 2 grid (a layout of small containers): What happened | Impact, then What to do next with Reprocess
    and Mark resolved | Open with the links. Packed and narrow: each box holds a few lines."""
    cards = short_cards(f, look, cfg)
    what, impact, nxt = cards
    links = [b for c in (what, impact) for b in c.get("actions", [])]
    links += [b for b in link_buttons([x for x in link_list(f) if x[0] in ("Open recipe", "Error file", "Runbook")], look, "grid")
              if b["url"] not in {x["url"] for x in links}]
    links += [b for b in nxt.get("actions", []) if "url" in b and b["action_id"] == JIRA_LINK_ID]     # the ticket, when there is one

    def box(card, kind, buttons=None, block_id=None):
        # a section's text folds behind "Show more" inside a container even with expand: true (confirmed live, 2026-11-21): a
        # rich_text body never does, so that is what a box uses by default; a plain section is the fallback once rich is off.
        raw = card.get("raw_body", card["body"]["text"])
        if look.on("rich"):
            body_block = {"type": "rich_text", "block_id": look.bid(kind + "_text"),
                         "elements": [{"type": "rich_text_section", "elements": rich_inline(raw)}]}
        else:
            body_block = {"type": "section", "block_id": look.bid(kind + "_text"), "text": mrk(card["body"]["text"]), "expand": True}
        kids = [body_block]
        if buttons:
            kids.append({"type": "actions", "block_id": block_id or look.bid(kind + "_buttons"), "elements": buttons[:4]})
        title_text = strip_lead_emoji(re.sub(r"[*_]", "", card["title"]["text"]))
        block = {"type": "container", "block_id": look.bid(kind), "title": pt(title_text, 150), "child_blocks": kids}
        sub = re.sub(r"[*_`]", "", card["subtitle"]["text"]).strip()
        if sub:
            block["subtitle"] = pt(sub, 150)
        return block

    actions = [a for a in nxt.get("actions", []) if "url" not in a]
    first = [{"block": box(impact, "impact"), "width": "standard"}] if what.get("repeat") else [
        {"block": box(what, "what"), "width": "standard"}, {"block": box(impact, "impact"), "width": "standard"}]
    second = [{"block": box(nxt, "next", actions, nxt.get("block_id") if actions else None) if actions else
               box(dict(nxt), "next", nxt.get("actions")), "width": "standard"}]
    if links:
        open_card = {"title": {"text": "🔗 Open"}, "subtitle": {"text": "the job, the recipe, the file"},
                     "body": {"text": "Everything else is in the email."}}
        second.append({"block": box(open_card, "open", links), "width": "standard"})
    return {"type": "layout", "block_id": look.bid("grid"), "label": "Error summary", "is_label_visible": False,
            "rows": [{"items": first}, {"items": second}]}


def build_slack_short(f, look, cfg):
    """The short look (the default). With `+professional` (off by default) it reads summary first, details after, and a divider
    between the parts:
        title, one grey headline, a meta line (retry verdict, time in each reader's own time zone, environment)
        status with Take it
        ---  What happened / Impact / What to do next (plain sections, or the 2 x 2 grid), the buttons
        ---  where it broke: source, Workato and target, a cross on the one that failed (feature flow)
        ---  the error, in a code block
        ---  the failed records as a table
        and, only with +footer, one footer line.
    Without `professional` it is the layout as it was, with the old emojis: the meta line, the error, the failed records (feature
    records_after_error; without it they close the message), the flow, then the three
    sections and the buttons, then the status with Take it (feature status_last; without it the status sits between the flow and
    the three sections as it used to). Dividers, flow and headline still apply. Nothing technical beyond that: the email has it. No carousel anywhere: without the
    grid (refused, or switched off) the same come as plain sections with one row of buttons."""
    pro = look.on("professional")
    sev, retry = g(f, "sev", {}), g(f, "retry", {})
    top = [b for _, b in b_top(f, look, cfg)]
    top.pop(0)                                                         # no logo row: every line counts
    title, status = top[0], top[-1]
    blocks = [title]

    def rule():
        """A divider between two sections: never two in a row, and none until something is above it."""
        if look.on("dividers") and len(blocks) > 1 and blocks[-1].get("type") != "divider":
            blocks.append({"type": "divider", "block_id": look.bid("divider")})

    team, env = g(f, "team", {}), g(f, "env")
    mention = cfg["slack_mention"] if g(sev, "label") in ("Critical", "High") else ""
    h = g(f, "history") or {}
    if pro:
        # the time is drawn in each reader's own time zone (a global audience); without a time the notifier's own text is used
        when = parse_when(f.get("now"))
        when_text = slack_when(when) if when else sx(g(f, "error_time"))
        often = "{}× in 7 days".format(h["week_total"]) if h.get("week_total", 0) >= 2 else ""
        line = "  ·  ".join(x for x in ("*{}*".format(sx(g(retry, "head"))) if g(retry, "head") else "", often, when_text, sx(env), mention) if x)
    else:
        often = "🔁 {}× in 7 days".format(h["week_total"]) if h.get("week_total", 0) >= 2 else ""
        line = "  ·  ".join(x for x in ("{} *{}*".format(g(retry, "icon"), sx(g(retry, "head"))) if retry else "", often,
                                         ("⏰ " if look.on("clock_icon") else "") + sx(g(f, "error_time")) if g(f, "error_time") else "",
                                         env.upper(), mention) if x)
    headline = g(f, "headline") or clip(g(f, "error_plain"), 200)
    said = sx(clip(mask(cfg, headline), 280))
    heading, meta = [], []
    if look.on("headline") and said.strip():
        if look.on("headline_line"):
            heading.append({"type": "context", "block_id": look.bid("headline"), "elements": [mrk(said)]})
        if line and look.on("meta_context"):                           # small grey text, like the headline above it
            meta.append({"type": "context", "block_id": look.bid("meta"), "elements": [mrk(clip(line, 2900))]})
        elif line:
            meta.append(sl_section(line))
        if pro or not look.on("meta_after_records"):                   # under the headline, as it was
            heading, meta = heading + meta, []
    else:
        heading.append(sl_section("*{}*".format(said) + ("\n" + line if line else "")))
    error = error_block(f, look, cfg)
    flow = flow_block(f, look, cfg) if look.on("flow") else None
    cards = short_cards(f, look, cfg)
    summary = []                                                       # What happened / Impact / What to do next, and the buttons
    if look.on("grid"):
        summary.append(grid_block(f, look, cfg))
    else:                                                              # refused or switched off: plain sections, never a carousel
        for card in cards:
            if card.get("repeat"):
                continue                                                # its buttons still go in the row below
            sub = card["subtitle"]["text"].strip()
            head = "{}  ·  _{}_".format(card["title"]["text"], sub) if sub else card["title"]["text"]
            summary.append(sl_section("{}\n{}".format(head, card["body"]["text"])))
        buttons = [e for c in cards for e in c.get("actions", [])][:6]
        if buttons:
            summary.append({"type": "actions", "block_id": "{}|{}|{}".format(ACTIONS_BLOCK_ID, g(f, "master") or g(f, "job_handle"),
                                                                            g(f, "recipe_id"))[:250], "elements": buttons})
    table = []
    if g(f, "cols") and g(f, "rows") and (look.on("datatables") or look.on("tables")):
        # the failed records as a table with page navigation: short however many rows there are
        table = [b for _, b in b_records(f, look.without(["panels"]), cfg) if b["type"] != "section"]
    records_up = look.on("records_after_error")
    footer = sl_context("Full details are in the email{}  ·  `#{}`".format(
        " to " + sx(g(team, "name")) if g(team, "name") else "", g(f, "signature")))

    if pro:
        blocks += heading
        blocks.append(status)                                           # who has it, right under the title
        rule()
        blocks += summary
        technical = [x for x in (flow, error) if x]
        if technical or table:
            rule()
        for number, block in enumerate(technical):
            if number:
                rule()
            blocks.append(block)
        if table:
            if technical:
                rule()
            blocks.extend(table)
    elif look.on("status_last"):
        blocks += heading
        if error:
            rule()
            blocks.append(error)                                        # the error itself, outside the cards
        if table and records_up:
            rule()
            blocks.extend(table)                                        # the failed records, right under the error
        if meta:
            rule()
            blocks += meta                                              # retry / time / environment, after the error (meta_after_records)
        if flow:
            rule()
            blocks.append(flow)
        rule()
        blocks += summary                                               # What happened / Impact / What to do next, the buttons
        rule()
        blocks.append(status)                                           # then who has it, with Take it
        if table and not records_up:
            rule()
            blocks.extend(table)
    else:
        blocks += heading
        if error:
            rule()
            blocks.append(error)                                        # the error itself, outside the cards
        if table and records_up:
            rule()
            blocks.extend(table)                                        # the failed records, right under the error
        if meta:
            rule()
            blocks += meta                                              # retry / time / environment, after the error (meta_after_records)
        if flow:
            rule()
            blocks.append(flow)
        rule()
        blocks.append(status)                                           # Take it
        rule()
        blocks += summary
        if table and not records_up:
            blocks.extend(table)
    if look.on("footer"):
        blocks.append(footer)
    return blocks, slack_text(f, cfg)


def build_slack_old(f, look, cfg):
    """The plain card: sections, fields, context and buttons only, in one attachment with a bar in the priority's colour."""
    sev, retry = g(f, "sev", {}), g(f, "retry", {})
    blocks = [sl_section("{} *{} priority*  ·  {}{}".format(g(sev, "emoji"), g(sev, "label"), sx(g(f, "recipe_name")),
                                                            "  ·  " + g(f, "env").upper() if g(f, "env") else "")),
              status_block(f, look),
              sl_section("\n".join(x for x in ("*{}*".format(sx(clip(g(f, "headline"), 300))),       # no write-up (ai off): no blank line
                                                sx(clip(g(g(f, "story", {}), "functional"), 500)), "📉 " + sx(impact_line(f))) if x)),
              sl_context(pills_line(f, cfg)),
              sl_section("{} *{}*\n{}".format(g(retry, "icon"), sx(g(retry, "head")), sx(clip(g(retry, "detail"), 300))))]
    shown = clip(mask(cfg, g(f, "error_plain")) or "No error message was passed.", 1500)
    blocks.append(sl_section("```{}```".format(shown.replace("```", "'''"))))
    fields = [("Source", "*{}*{}".format(sx(g(f, "source")) or "—", " › " + sx(g(f, "source_obj")) if g(f, "source_obj") else "")),
              ("Target", "*{}*{}".format(sx(g(f, "target")) or "—", " › " + sx(g(f, "target_obj")) if g(f, "target_obj") else "")),
              ("Failed at", sx(" · ".join(x for x in ("Step " + f["step"] if g(f, "step") else "", g(f, "errored_action")) if x))),
              ("Retries", fmt_int(f["retry_count"]) if f.get("retry_count") is not None else "")]
    blocks.extend(sl_fields(fields))
    if g(f, "rows") and g(f, "cols"):
        lines = [" | ".join(cell_label(c) for c in row) for row in table_cells(f, cfg)[:5]]
        blocks.append(sl_section("*{}*\n```{}```".format(" | ".join(c["name"] for c in f["cols"]).replace("*", ""),
                                                          "\n".join(lines).replace("```", "'''")), limit=2800))
    for _, block in b_actions(f, look, cfg):
        if block["type"] == "actions":
            blocks.append(block)
    blocks.append(sl_context(sx("error_v2 {} · #{} · {}".format(g(f, "version"), g(f, "signature"), g(f, "now_text")))))
    return [{"color": g(sev, "color") or "#64748B", "fallback": clip(slack_text(f, cfg), 300), "blocks": blocks}]


def minimal_facts(inp):
    """When alert_json is missing (the notifier failed or was not mapped): enough to say that something broke."""
    sev = {"label": "High", "emoji": "❗", "color": "#EA580C"}
    raw = text_of(inp.get("priority")).strip().lower()
    for label, emoji, color in (("Critical", "🚨", "#DC2626"), ("High", "❗", "#EA580C"), ("Medium", "⚠️", "#D97706"), ("Low", "ℹ️", "#2563EB"),
                                 ("Info", "🟢", "#16A34A")):
        if raw.startswith(label.lower()):
            sev = {"label": label, "emoji": emoji, "color": color}
    job = text_of(inp.get("job_url")).strip()
    match = re.search(r"/recipes/(\d+)", job)
    handle = re.search(r"/job/([\w-]+)", job)
    error = re.sub(r"<[^>]+>", " ", text_of(inp.get("error_details")))
    return {"v": 0, "version": VERSION, "sev": sev, "recipe_name": text_of(inp.get("recipe_name")) or "Unnamed recipe",
            "recipe_id": match.group(1) if match else "", "job_url": job, "job_handle": handle.group(1) if handle else "",
            "master": text_of(inp.get("calling_master_job_id")).strip() or (handle.group(1) if handle else ""),
            "subject": text_of(inp.get("subject")), "headline": clip(re.sub(r"\s+", " ", error).strip(), 200),
            "error_plain": re.sub(r"[ \t]+", " ", error).strip(), "env": "", "signature": "", "now_text": "", "error_time": "",
            "category": {}, "story": {}, "retry": {}, "send_email": True, "details": {"facts": []}, "links": {}, "team": {}}


# ---- posting


def refused_features(error, blocks, look):
    """The features Slack named in an invalid_blocks error (json pointers like /blocks/15/..), else the next in SL_PEEL."""
    found = []
    for match in re.finditer(r"/blocks/(\d+)", error):
        index = int(match.group(1))
        if index >= len(blocks):
            continue
        block = blocks[index]
        kind = block.get("type")
        feature = "headers" if kind == "header" and "level" in block else SL_FEATURE_OF.get(kind)
        if kind == "layout" and look.on("grid"):
            feature = "grid"                                    # the short look's grid of containers
        if feature and look.on(feature) and feature not in found:
            found.append(feature)
    if found:
        return found
    for feature in SL_PEEL:
        if look.on(feature):
            return [feature]
    return []


def get_permalink(cfg, channel, ts, deadline):
    if not (channel and ts):
        return "", ""
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        return "", str(exc)
    url = SLACK_API + "chat.getPermalink?" + urllib_parse.urlencode({"channel": channel, "message_ts": ts})
    body, err = http_json("GET", url, {"Authorization": "Bearer " + cfg["slack_bot_token"]}, None, timeout)
    if err:
        return "", err
    if not isinstance(body, dict) or not body.get("ok"):
        return "", text_of(as_dict(body).get("error") or "unknown")
    return text_of(body.get("permalink")), ""


def read_facts(inp, warnings):
    raw = inp.get("alert_json")
    if isinstance(raw, dict):
        return raw
    if text_of(raw).strip():
        try:
            data = json.loads(text_of(raw))
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
        warnings.append("alert_json is not valid JSON: a short alert was posted instead")
    return None


def summary_table(f, cfg, native):
    """The recipe's errors as a table: Slack's data_table, or (when that is refused) a text grid."""
    headers = ["When", "Error", "Records", "Job"]
    rows, used = [], 0
    for e in f.get("table") or []:
        cells = [text_of(e.get("when")), clip(mask(cfg, e.get("error")), 160), text_of(e.get("records")) or "—",
                 text_of(e.get("job_id")) or "job"]
        used += sum(len(c) for c in cells) + len(text_of(e.get("job_url")))
        if rows and (used > SL_TABLE_CHARS or len(rows) >= min(cfg["max_table_rows"], SL_TABLE_ROWS)):
            break
        rows.append((cells, sl_url(e.get("job_url"))))
    if native:
        data = [[{"type": "raw_text", "text": h} for h in headers]]
        for cells, url in rows:
            row = [{"type": "raw_text", "text": c or " "} for c in cells[:3]]
            row.append(rich_cell_of({"text": cells[3], "url": url, "code": "", "dot": "", "bold": False}) if url
                       else {"type": "raw_text", "text": cells[3]})
            data.append(row)
        return {"type": "data_table", "caption": "Errors", "rows": data}, len(rows)
    lines = ["{}  {}  {}".format(c[0], clip(c[1], 70), c[2]) for c, _ in rows]
    return sl_section("```{}```".format(clip("\n".join(lines).replace("```", "'''"), 2700))), len(rows)


def build_summary(f, look, cfg, native):
    """One recipe's deferred errors: how many, why now, the table, and one Create Jira ticket button for all of them."""
    count, env = to_int(f.get("count"), 0), text_of(f.get("env")).upper()
    span = text_of(f.get("first")) if f.get("first") == f.get("last") else "{} – {}".format(g(f, "first"), g(f, "last"))
    title = "{} {} · {}".format(g(g(f, "sev", {}), "emoji"), plural(count, "error"), g(f, "recipe_name"))
    why = sl_section("*{}*  ·  {}".format(sx(g(f, "reason")), "  ·  ".join(x for x in (sx(span), sx(env)) if x)))
    # user, 2026-12-02: the errors first, then why they are here (feature meta_after_records, as on the alert;
    # "-meta_after_records" puts the line back under the title)
    after = look.on("meta_after_records")
    blocks = [{"type": "header", "text": pt(title, SL_HEADER)}] + ([] if after else [why])
    table, shown = summary_table(f, cfg, native)
    blocks.append(table)
    link = g(g(f, "file", {}), "url")
    if shown < count:
        blocks.append(sl_context("Showing the newest {} of {}{}".format(shown, fmt_int(count),
                                 ": the CSV has them all." if link else ".")))
    if after:
        rule = [{"type": "divider"}] if look.on("dividers") else []
        blocks += rule + [why] + rule
    buttons = [jira_button(f, look)] if show_jira_button(f, look) else []
    log = g(g(f, "links", {}), "error_log") if look.on("error_log_button") else ""
    for icon, label, url, key in (("📄", "All errors (CSV)", link, "csv"), ("⚙️", "View recipe", g(f, "recipe_url"), "recipe"),
                                  ("📋", "Error log", log, "log")):
        if sl_url(url):
            text = label if look.on("professional") else "{} {}".format(icon, label)
            buttons.append({"type": "button", "text": pt(text), "url": sl_url(url), "action_id": LINK_PREFIX + key})
    if buttons:
        blocks.append({"type": "actions", "block_id": "{}|{}|{}".format(ACTIONS_BLOCK_ID, g(f, "master"), g(f, "recipe_id")),
                       "elements": buttons})
    blocks.append(sl_context(sx("Daily error summary · error_v2 {} · {}".format(g(f, "version"), g(f, "now_text")))))
    return blocks


def post_summary(f, inp, cfg, result, warnings, deadline):
    """Post one summary message: the table, then a text grid if Slack refuses the table, then text only."""
    if not cfg["slack_bot_token"]:
        result["error"] = "no slack_bot_token"
        return
    f = dict(f)
    url, path = safe_url(inp.get("error_file_url")), text_of(inp.get("error_file_path")).strip()
    f["file"] = {"url": url, "path": path}
    if not (url or path):
        warnings.append("no error_file_url / error_file_path: the message and a ticket from it have no CSV")
    look = SlackLook(slack_choice(cfg["slack_features"], SLACK_FEATURES, DEFAULT_FEATURES),
                     slack_choice(cfg["slack_buttons"], SLACK_BUTTONS, SLACK_BUTTONS), False)
    text = "{} in {}: {}".format(plural(to_int(f.get("count"), 0), "error"), g(f, "recipe_name"), g(f, "reason"))
    payload = {"channel": cfg["slack_channel_id"], "unfurl_links": False, "unfurl_media": False}
    body, error, blocks, used = None, "", [], ""
    for used in ("summary", "summary (text table)", "text"):
        if used == "text":
            blocks, sent = [], dict(payload, text=text + ("\n" + url if url else ""))
        else:
            blocks = build_summary(f, look, cfg, used == "summary")
            sent = dict(payload, attachments=[{"color": BAR_COLOR, "fallback": clip(text, 300), "blocks": blocks}])
        LAST_SENT.clear()
        LAST_SENT.update({k: v for k, v in sent.items() if k in ("blocks", "attachments")})
        body, error = slack_call(cfg, "chat.postMessage", sent, deadline)
        if body is not None or not ("invalid_blocks" in error or "invalid_attachments" in error):
            break
        warnings.append("Slack refused the {} ({}); sent a simpler one".format(used, clip(error, 200)))
    if body is None:
        result["error"] = clip(error, 400)
        warnings.append("Slack not posted: " + clip(error, 240))
        return
    channel, ts = text_of(body.get("channel") or cfg["slack_channel_id"]), text_of(body.get("ts"))
    result.update({"posted": True, "channel": channel, "message_ts": ts, "look_used": used, "text": text, "blocks": len(blocks),
                   "blocks_json": json.dumps(blocks, ensure_ascii=False) if blocks else "",
                   "master_job_id": text_of(f.get("master")), "recipe_id": text_of(f.get("recipe_id"))})
    link, why = get_permalink(cfg, channel, ts, deadline)
    if link:
        result["permalink"] = link
    elif why:
        warnings.append("Slack link not read: " + clip(why, 160))


def earlier_post(cfg, stored):
    """(channel, ts) of the post this job already has, from the error log row, or None. A row without a message ts has none, and one
    that was posted to another channel than this call's is not the same post."""
    ts = text_of(stored.get(TRACK_COLUMNS["slack_ts"])).strip()
    channel = text_of(stored.get(TRACK_COLUMNS["slack_channel"])).strip() or cfg["slack_channel_id"]
    if not ts or channel.upper() != text_of(cfg["slack_channel_id"]).strip().upper():
        return None
    return channel, ts


def finish_update(result, cfg, stored_url, channel, ts, retries):
    result.update({"alert_updated": True, "posted": False, "channel": channel, "message_ts": ts, "retries": retries,
                   "permalink": text_of(stored_url)})


def put_count(cfg, f, earlier, retries, what, fresh, result, warnings, deadline, now):
    """The post this job already has gets its retry count (and nothing else changes): "Retried 2 times · retry queued Dec 4 at 11:42".
    True when the post was edited."""
    channel, ts = earlier
    message, err = fetch_message(cfg, channel, ts, deadline)
    if message is None:
        warnings.append("the earlier post was not updated: its message could not be read ({}). Slack needs the app's "
                        "channels:history / groups:history scope for that".format(err))
        return False
    touched = []
    top, attachments = edit_message(message, lambda blocks: touched.append(put_retry_line(blocks, retry_line(retries, what, slack_when(now)))))
    if not any(touched):
        warnings.append("the earlier post was not updated: its message has no title block")
        return False
    ok, err, _ = send_edited(cfg, channel, ts, message, top, attachments, deadline)
    if not ok:
        warnings.append("the earlier post was not updated: " + clip(err, 200))
        return False
    finish_update(result, cfg, "", channel, ts, retries)
    result["skipped"] = "not posted again: the earlier post says the retry was queued"
    return True


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def fetch_replies(cfg, channel, ts, deadline):
    """(messages, error): the replies in a thread (the parent first). Same scope as fetch_message."""
    try:
        timeout = call_timeout(cfg, deadline)
    except FetchError as exc:
        return None, str(exc)
    url = SLACK_API + "conversations.replies?" + urllib_parse.urlencode({"channel": channel, "ts": ts, "limit": 100})
    body, err = http_json("GET", url, {"Authorization": "Bearer " + cfg["slack_bot_token"]}, None, timeout)
    if err or not isinstance(body, dict) or not body.get("ok"):
        return None, clip(err or text_of(as_dict(body).get("error")) or "unknown", 160)
    return [m for m in body.get("messages") or [] if isinstance(m, dict)], None


def follow_up_in_thread(cfg, f, channel, ts, count, result, warnings, deadline, now):
    """The same job failed again and the alert was edited, but Slack does not notify anyone about an edit (the user's live test, 2026-12-04:
    only the email arrived). So the failure is also told in the alert's thread, and with repeat_notice = channel (the default) that reply is
    shown in the channel too, which is what notifies. If a reprocess left a check reply in the thread that still says the job is being
    checked or finished (the error recipe is slower than any wait), it now says it failed again. A check reply that already says Failed again
    (the wait loop saw it and posted its own notice) means the thread was told: nothing more is posted. repeat_notice = thread posts the
    reply without showing it in the channel; none posts nothing. Best effort."""
    mode = cfg["repeat_notice"]
    if mode == "none":
        return
    messages, err = fetch_replies(cfg, channel, ts, deadline)
    if messages is None:
        warnings.append("the thread was not updated: its replies could not be read ({})".format(err))
        return
    check = next((m for m in reversed(messages) if any(isinstance(b, dict) and b.get("block_id") == CHECK_BLOCK_ID for b in m.get("blocks") or [])), None)
    if check is not None:
        blocks = [dict(b) for b in check["blocks"]]
        at = next(n for n, b in enumerate(blocks) if b.get("block_id") == CHECK_BLOCK_ID)
        if "Failed again" in text_of((blocks[at].get("text") or {}).get("text")):
            # Failed again from an older reprocess is not this failure (the user's live test: the second failure got no reply because the
            # first one's check reply still said so). Only a reply written or edited moments ago means the wait loop just told the thread.
            stamp = to_float(as_dict(check.get("edited")).get("ts")) or to_float(check.get("ts"))
            if stamp and clock() - stamp < FRESH_NOTICE:
                return
        else:
            job = text_of(f.get("job_handle") or f.get("master"))
            blocks[at]["text"] = mrk("{} *Failed again*\nJob `{}` · {}".format(ERROR_ICON, job, slack_when(now)))
            blocks[at].pop("accessory", None)
            body, err = slack_call(cfg, "chat.update", {"channel": channel, "ts": text_of(check.get("ts")), "text": text_of(check.get("text")) or "Failed again",
                                                        "blocks": blocks}, deadline)
            if err:
                warnings.append("the thread's check reply was not updated: " + clip(err, 200))
    error = error_text(f, cfg, 2800) or "(no error text)"
    payload = {"channel": channel, "thread_ts": ts, "unfurl_links": False,
               "text": "*The {}job failed again* · retry {}\n```{}```".format("reprocessed " if check is not None else "", count, error.replace("```", "'''"))}
    if mode == "channel":
        payload["reply_broadcast"] = True
    body, err = slack_call(cfg, "chat.postMessage", payload, deadline)
    if err:
        warnings.append("the failed-again notice was not posted in the thread: " + clip(err, 200))
    else:
        result["thread_posted"] = True


def update_for_repeat(cfg, f, look, earlier, retries, result, warnings, deadline, now):
    """The same job failed again and its first post is still there: that post is edited instead of a second one made. Its title is a
    siren again (it may have said Resolved), it says "Failed again" with the number of retries, and the buttons a click took away
    (Reprocess, Mark resolved, Take it) are back. True when it was edited; False (the reason in the warnings) sends a new post."""
    channel, ts = earlier
    message, err = fetch_message(cfg, channel, ts, deadline)
    if message is None:
        warnings.append("the earlier post was not updated, a new one was posted: its message could not be read ({}). Slack needs "
                        "the app's channels:history / groups:history scope for that".format(err))
        return False
    try:
        fresh, _ = (build_slack if cfg["slack_look"] == "full" else build_slack_short)(f, look, cfg)
    except Exception as exc:  # noqa: BLE001 - the buttons are a nicety; the edit goes on without them
        fresh = []
        warnings.append("buttons not restored on the earlier post: {}: {}".format(type(exc).__name__, clip(str(exc), 120)))
    every = [b for block in fresh for b in nested(block)]
    # A failure of a repeat is at least one more retry than the post says. The log's Reprocess Count only counts a Reprocess click and a retry
    # the notifier queued, so a job repeated some other way (Repeat job in Workato, an outside retry) failed again with the same count
    # (the user's live test: "Retried 12 times" three failures in a row). So the count on the post leads: its number plus one.
    held = {"count": retries or 1}
    touched = []

    def edit(blocks):
        said = posted_retries(blocks)
        held["count"] = max(retries, said + 1, 1)
        count = held["count"]
        if reopen_blocks(blocks, "*Failed again* · {} · {}".format(plural(count, "retry", "retries"), slack_when(now)), every):
            touched.append(put_retry_line(blocks, retry_line(count, "failed again", slack_when(now))))
    top, attachments = edit_message(message, edit)
    if not any(touched):
        warnings.append("the earlier post was not updated, a new one was posted: its message has no title block")
        return False
    ok, err, _ = send_edited(cfg, channel, ts, message, top, attachments, deadline)
    if not ok:
        warnings.append("the earlier post was not updated, a new one was posted: " + clip(err, 200))
        return False
    count = held["count"]
    finish_update(result, cfg, "", channel, ts, count)
    try:
        follow_up_in_thread(cfg, f, channel, ts, count, result, warnings, deadline, now)
    except Exception as exc:  # noqa: BLE001 - the alert is already updated; the thread is a nicety
        warnings.append("the thread was not updated: {}: {}".format(type(exc).__name__, clip(str(exc), 120)))
    return True


def post_alert(inp, cfg, result, warnings, deadline, now):
    """Post the alert to slack_channel_id. Never raises: a failure is in `error` and the warnings.

    Three stages, each one only when the one before was refused as invalid: the new look (a refused feature is taken out and the
    message sent again, one at a time), the plain card, then text only. Any other answer (not_in_channel, channel_not_found,
    invalid_auth, ratelimited) is final: it would be the same for every look."""
    f = read_facts(inp, warnings)
    if f is None:
        f = minimal_facts(inp)
        result["alert_source"] = "inputs"
        if not text_of(inp.get("alert_json")).strip():
            warnings.append("no alert_json: a short alert was posted from the recipe's own inputs")
    else:
        result["alert_source"] = "alert_json"
    # who else may press the gated buttons: the step's own lists, and (a summary) the list stored with the logged errors
    stored = allowed_by_channel(f.get("allowed_jira_user_ids"))
    jira_people = dict(cfg["allowed_jira"], **{"*": set(cfg["allowed_jira"].get("*", ())) | set(ids_for(stored, cfg["slack_channel_id"]).split(",")) - {""}})
    f = dict(f, allowed_users=ids_for(cfg["allowed"], cfg["slack_channel_id"]),
             allowed_jira=ids_for(jira_people, cfg["slack_channel_id"]))
    if f.get("kind") == "summary":
        return post_summary(f, inp, cfg, result, warnings, deadline)
    key = text_of(inp.get("jira_issue_key")).strip()
    if key:                                             # the recipe made the ticket already (auto_create_jira_ticket): link to it
        f["jira_issue"] = {"key": key, "url": jira_browse_url(key, inp.get("jira_issue_self"), inp.get("jira_issue_url"), cfg["jira_host"])}
        result.update({"jira_issue_key": key, "jira_issue_url": f["jira_issue"]["url"]})
    if f.get("deferred"):
        result["skipped"] = "not notified: the call asked for deferral (frequency / error_limit)"
        return
    if text_of(f.get("notify_via")).lower() == "email":          # user, 2026-12-07: the caller asked for email only
        result["skipped"] = "not posted: notify_via is email (email only)"
        return
    # The error log row of this job (one per master job, the same for every retry) knows whether it has a post already, and how often
    # the job was retried (Reprocess Count: the notifier counts an automatic retry, a Reprocess click counts its own).
    master = text_of(f.get("master"))
    row = None
    if cfg["workato_api_token"] and cfg["slack_bot_token"] and master:
        try:
            row = find_row(cfg, BASE_COLUMNS["master_job_id"], master, deadline)
        except Exception as exc:  # noqa: BLE001 - the post goes on without the row
            warnings.append("error log not read before posting: " + clip(str(exc), 200))
    stored_fields = row[1] if row else {}
    retries = max(0, to_int(stored_fields.get(BASE_COLUMNS["reprocess_count"]), 0) or 0)
    earlier = earlier_post(cfg, stored_fields) if cfg["merge_repeats"] and not cfg["slack_thread_ts"] else None
    if not f.get("send_email", True):
        # A retry the notifier queued: nothing new is posted. If the job already has a post, its count of retries goes up instead.
        if earlier and retries and put_count(cfg, f, earlier, retries, "retry queued", None, result, warnings, deadline, now):
            return
        result["skipped"] = "not notified: the error is being retried"
        return
    if not cfg["slack_bot_token"]:
        result["error"] = "no slack_bot_token"
        warnings.append("Slack skipped: no slack_bot_token")
        return
    asked = SlackLook(slack_choice(cfg["slack_features"], SLACK_FEATURES, DEFAULT_FEATURES),
                      slack_choice(cfg["slack_buttons"], SLACK_BUTTONS, SLACK_BUTTONS), cfg["slack_look"] == "old")
    if cfg["slack_look"] == "full":
        asked = asked.without(["grid", "bar"])          # the grid and the red bar belong to the short look
    if f.get("reprocess_via_slack") is False:            # the notifier's reprocess_via_slack = false: no Reprocess button
        asked = asked.without(buttons=["reprocess"])
    if not asked.on("error_log_button"):                 # the link leaves the facts, so no look can draw the button
        f = dict(f, links=dict(g(f, "links", {}), error_log=""))
    stage = "old" if asked.old else "new"
    look, notes, blocks, body, error = asked, [], [], None, ""
    text = slack_text(f, cfg)
    result["retries"] = retries
    if earlier and not asked.old and update_for_repeat(cfg, f, asked, earlier, retries, result, warnings, deadline, now):
        if result["retries"] > retries and row:          # the post counted a retry the log did not: the log agrees from now on
            try:
                save_row(cfg, row, master, {}, {BASE_COLUMNS["reprocess_count"]: result["retries"]}, deadline)
            except Exception as exc:  # noqa: BLE001 - the post is right; the log is a nicety
                warnings.append("Reprocess Count not saved to the error log: " + clip(str(exc), 160))
        return                                           # the same job failed again: its post was updated, no new one
    payload = {"channel": cfg["slack_channel_id"], "unfurl_links": False, "unfurl_media": False}
    if cfg["slack_thread_ts"]:
        payload["thread_ts"] = cfg["slack_thread_ts"]
    for _ in range(24):
        sent = None
        try:
            if stage == "text":
                blocks, sent = [], dict(payload, text=text)
            elif stage == "old":
                attachments = build_slack_old(f, look, cfg)
                blocks, sent = attachments[0]["blocks"], dict(payload, attachments=attachments)
            else:
                blocks, text = (build_slack if cfg["slack_look"] == "full" else build_slack_short)(f, look, cfg)
                if retries:                              # an error that comes with retries behind it says so under its title
                    put_retry_line(blocks, retry_line(retries, "failed again", slack_when(now)))
                if cfg["slack_look"] != "full" and look.on("bar"):
                    # no top-level text with an attachment: Slack would show it above the card (the genie responder's lesson)
                    sent = dict(payload, attachments=[{"color": BAR_COLOR, "fallback": clip(text, 300), "blocks": blocks}])
                else:
                    sent = dict(payload, text=text, blocks=blocks)
        except Exception as exc:  # noqa: BLE001 - a building bug must not cost the alert
            error = "building the Slack message failed: {}: {}".format(type(exc).__name__, clip(str(exc), 200))
        if sent is not None:
            LAST_SENT.clear()
            LAST_SENT.update({k: v for k, v in sent.items() if k in ("blocks", "attachments")})
            body, error = slack_call(cfg, "chat.postMessage", sent, deadline)
            if body is not None:
                break
        refused = sent is None or "invalid_blocks" in error or "invalid_attachments" in error
        if stage == "new" and sent is not None and ("invalid_blocks" in error or "invalid_attachments" in error):
            features = [x for x in refused_features(error, blocks, look) if x]
            if features:
                notes.append("Slack refused {} ({}); sent again without it".format(", ".join(features), clip(error, 200)))
                look = look.without(features=features)
                continue
        if stage == "new" and refused:
            notes.append("the new Slack look was refused ({}); sent the plain card".format(clip(error, 200)))
            stage, look = "old", SlackLook((), asked.buttons, True)
            continue
        if stage == "old" and refused:
            notes.append("the plain Slack card was refused ({}); sent text only".format(clip(error, 200)))
            stage = "text"
            continue
        break
    warnings.extend(notes + look.notes)
    if body is None:
        result["error"] = clip(error, 400)
        warnings.append("Slack not posted: " + clip(error, 240))
        return
    dropped = [x for x in SLACK_FEATURES if x in asked.features and x not in look.features]
    used = {"text": "text", "old": "old"}.get(stage) or ("new" if not dropped else "new (without {})".format(", ".join(dropped)))
    channel, ts = text_of(body.get("channel") or cfg["slack_channel_id"]), text_of(body.get("ts"))
    result.update({"posted": True, "channel": channel, "message_ts": ts, "look_used": used, "text": text, "blocks": len(blocks),
                   "blocks_json": json.dumps(blocks, ensure_ascii=False) if blocks else ""})
    link, why = get_permalink(cfg, channel, ts, deadline)
    if link:
        result["permalink"] = link
    elif why:
        warnings.append("Slack link not read: " + clip(why, 160))
    # what only the post knows goes to the error log row the notifier wrote: where the message is, and when. With several channels
    # only the first one's post is saved (the row has one place for it); the others are plain extra copies.
    if cfg["workato_api_token"] and master and cfg.get("primary_channel", True):
        try:
            found = row or find_row(cfg, BASE_COLUMNS["master_job_id"], master, deadline)
            if not found:
                warnings.append("Slack message not saved to the error log: there is no row for this job yet")
            else:
                emailed = f.get("send_email", True) and text_of(f.get("notify_via")).lower() != "slack"
                fields = {TRACK_COLUMNS["notified_via"]: "Email + Slack" if emailed else "Slack",
                          TRACK_COLUMNS["slack_channel"]: channel, TRACK_COLUMNS["slack_ts"]: ts,
                          TRACK_COLUMNS["slack_url"]: link or None, TRACK_COLUMNS["notified_at"]: now.isoformat()}
                action, rid, note = save_row(cfg, found, master, {k: v for k, v in fields.items() if v is not None}, {}, deadline)
                result.update({"row_action": action, "row_record_id": rid})
                if note:
                    warnings.append(note)
        except Exception as exc:  # noqa: BLE001
            result.update({"row_action": "failed", "row_error": clip(str(exc), 300)})
            warnings.append("Slack message not saved to the error log: " + clip(str(exc), 200))


# ------------------------------------------------------------------------------------------------ entry point


def click_flow(inp, cfg, result, warnings, now, deadline):
    """A click on a button: parse it, do the action, write it down, say it in Slack."""
    checked, bad = verify_signature(cfg, inp, now)
    result["signature_checked"] = checked
    if bad:
        result.update({"ok": False, "refused": "bad signature", "error": "request refused: " + bad})
        return

    click = parse_click(inp)
    result.update({"channel": click["channel"], "message_ts": click["message_ts"], "user_id": click["user_id"]})
    action_id = click["action_id"]
    if action_id.startswith((INFO_PREFIX, LINK_PREFIX)):
        result.update({"ok": True, "action": "noop", "result": "nothing to do: a link or a fact"})
        return
    if not action_id.startswith(ACTION_PREFIX):
        result.update({"ok": True, "action": "ignored", "result": "not an error alert action: {!r}".format(clip(action_id, 80))})
        return
    name = ACTIONS.get(action_id)
    if not name:
        result.update({"ok": True, "action": "unknown", "result": "no such action: {!r}".format(clip(action_id, 80))})
        return
    result["action"] = name
    widen_allowed(cfg, click["value"])                    # the extra people this button was posted with

    # Someone not on the Who may reprocess list: say so with a pop-up and an Okay button. This comes before the user lookup and the
    # error log read on purpose: the pop-up's trigger_id expires ~3 seconds after the click and those calls are slow.
    if name == "reprocess" and not_allowed_to_reprocess(cfg, click["user_id"], click["channel"]):
        who = {"id": click["user_id"], "name": click["user_name"] or click["user_id"], "email": "", "note": ""}
        early = Run(cfg, click, {"master": "", "recipe_id": "", "job_id": "", "recipe_name": "", "environment": "",
                                 "priority": "", "signature": "", "table": ""}, who, now, result, warnings, deadline)
        result.update({"refused": "not allowed", "result": NO_REPROCESS_RIGHT, "handled": True, "ok": True, "user_name": who["name"]})
        early.popup("Reprocess", NO_REPROCESS_RIGHT)
        return

    # Create Jira ticket is for the same kind of short list (allowed_jira_user_ids): checked first as well, for the same reason.
    if name == "create_jira" and not may_create_jira(cfg, click["user_id"], click["channel"]):
        who = {"id": click["user_id"], "name": click["user_name"] or click["user_id"], "email": "", "note": ""}
        early = Run(cfg, click, {"master": "", "recipe_id": "", "job_id": "", "recipe_name": "", "environment": "",
                                 "priority": "", "signature": "", "table": ""}, who, now, result, warnings, deadline)
        result.update({"refused": "not allowed", "result": NO_JIRA_RIGHT, "handled": True, "ok": True, "user_name": who["name"]})
        early.popup("Create Jira ticket", NO_JIRA_RIGHT)
        return

    job = job_context(click)
    if job.get("table"):
        cfg["data_table_id"] = job["table"]
    user = slack_user(cfg, click["user_id"], click["user_name"], deadline)
    if user["note"]:
        warnings.append("user not looked up: " + user["note"])
    result.update({"user_name": user["name"], "user_email": user["email"]})
    run = Run(cfg, click, job or {"master": "", "recipe_id": "", "job_id": "", "recipe_name": "", "environment": "",
                                   "priority": "", "signature": "", "table": ""}, user, now, result, warnings, deadline)
    run.load_row()
    if not job and run.row:                                   # the click did not say which job: the row for this message does
        fields = run.row[1]
        run.job = {"master": text_of(fields.get(BASE_COLUMNS["master_job_id"])), "recipe_id": text_of(fields.get(BASE_COLUMNS["recipe_id"])),
                   "job_id": text_of(fields.get(BASE_COLUMNS["job_id"])), "recipe_name": text_of(fields.get(BASE_COLUMNS["recipe_name"])),
                   "environment": "", "priority": "", "signature": "", "table": ""}
    result.update({"master_job_id": run.job["master"], "recipe_id": run.job["recipe_id"]})
    if not run.job["master"] and name != "feedback":
        refuse(run, "no job", "I could not tell which job this message is about, so nothing was done.")
    else:
        HANDLERS[name](run)
    result["ok"] = not result["error"]
    if result["refused"]:
        result["ok"] = True                                   # a refusal is an answer, not a failure


def detect_mode(inp, cfg):
    forced = text_of(inp.get("mode")).strip().lower()
    if forced in ("post", "click", "genie", "jira"):
        return forced
    if text_of(inp.get("genie_response")).strip() or text_of(inp.get("genie_error")).strip():
        return "genie"                                        # the second call of Diagnose with AI: the genie has answered
    if text_of(inp.get("payload")).strip() or text_of(inp.get("action_id")).strip():
        return "click"
    if text_of(inp.get("genie_context")).strip():
        return "genie"
    if text_of(inp.get("jira_context")).strip():
        return "jira"                                         # the second call of Create Jira ticket: the recipe's Jira step has run
    if cfg["slack_channel_id"] or text_of(inp.get("alert_json")).strip():
        return "post"
    return ""


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    started = time.time()
    result = {k: (list(v) if isinstance(v, list) else v) for k, v in OUTPUT_DEFAULTS}
    warnings = result["warnings"]
    inp = input if isinstance(input, dict) else {}
    try:
        cfg = settings(inp)
        now = datetime.now(timezone.utc)
        if text_of(inp.get("now")).strip():
            now = parse_when(inp.get("now")) or now
        now = now.astimezone(get_tz(cfg["timezone"]))
        deadline = started + cfg["time_budget"]
        result["mode"] = detect_mode(inp, cfg)
        if result["mode"] == "click":
            click_flow(inp, cfg, result, warnings, now, deadline)
        elif result["mode"] == "genie":
            genie_flow(inp, cfg, result, warnings, now, deadline)
            result["ok"] = not result["error"]
        elif result["mode"] == "jira":
            jira_flow(inp, cfg, result, warnings, now, deadline)
            result["ok"] = not result["error"]
        elif result["mode"] == "post":
            channels = split_channels(cfg["slack_channel_id"])
            if not channels:
                result["error"] = "slack_channel_id is required to post"
            else:
                post_to_channels(inp, cfg, channels, result, warnings, deadline, now)
            result["ok"] = not result["error"]
        else:
            result["error"] = "nothing to do: pass slack_channel_id (to post the alert) or payload / action_id (for a click)"
    except Exception as exc:  # noqa: BLE001 - the recipe must still finish
        result["error"] = "{}: {}".format(type(exc).__name__, clip(str(exc), 300))
        result["ok"] = False
    return finish(result, started)


def split_channels(raw):
    """slack_channel_id as a list: one ID, or several separated by commas (user, 2026-12-07). Repeats are dropped."""
    return list(dict.fromkeys(c for c in re.split(r"[\s,;]+", text_of(raw).strip()) if c))


def post_to_channels(inp, cfg, channels, result, warnings, deadline, now):
    """Post the alert to every channel. The first is the main one: its post goes to the error log row (a repeat failure edits
    it) and its answer fills the outputs; the others get the same alert, and their answers are in channels_posted / warnings."""
    posted, failed = [], []
    for i, channel in enumerate(channels):
        if i and time.time() > deadline - 2:
            failed.append(channel)
            warnings.append("Slack: no time left to post to {}".format(channel))
            continue
        one = cfg if len(channels) == 1 else dict(cfg, slack_channel_id=channel, primary_channel=(i == 0))
        out = result if i == 0 else {k: (list(v) if isinstance(v, list) else v) for k, v in OUTPUT_DEFAULTS}
        notes = warnings if i == 0 else out["warnings"]
        post_alert(inp, one, out, notes, deadline, now)
        if i:
            warnings.extend("{}: {}".format(channel, w) for w in notes)
            if out.get("error"):
                warnings.append("Slack not posted to {}: {}".format(channel, clip(out["error"], 200)))
        (posted if out.get("posted") else failed).append(channel)
    result["channels_posted"] = ",".join(posted)
    if len(channels) > 1 and result.get("error") and posted:     # the main channel failed, another worked: the alert still went out
        warnings.append("Slack not posted to {}: {}".format(channels[0], clip(result["error"], 200)))
        result["error"] = ""


def finish(result, started):
    result["elapsed_ms"] = int((time.time() - started) * 1000)
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run the Slack step on a JSON file of inputs.")
    parser.add_argument("input_json")
    parser.add_argument("--slack-out", help="post mode: write {blocks} here for Slack's Block Kit Builder; nothing is posted")
    args = parser.parse_args()
    with open(args.input_json, encoding="utf-8") as handle:
        data = json.load(handle)
    if args.slack_out:
        def preview(method, url, headers, payload=None, timeout=12):
            if url.startswith(SLACK_API):
                return {"ok": True, "ts": "1700000000.000100", "channel": "CPREVIEW",
                        "permalink": "https://example.slack.com/archives/CPREVIEW/p1700000000000100"}, None
            return None, "preview: no network"
        http_json = preview
        data.setdefault("slack_channel_id", "CPREVIEW")
        data["slack_bot_token"], data["workato_api_token"] = "preview", ""
    else:
        data.setdefault("slack_bot_token", os.environ.get("SLACK_BOT_TOKEN", ""))
        data.setdefault("workato_api_token", os.environ.get("WORKATO_API_TOKEN", ""))
    out = main(data)
    if args.slack_out:
        with open(args.slack_out, "w", encoding="utf-8") as handle:
            # Block Kit Builder takes blocks only (it does not show an attachment): the message's blocks, without the red bar
            sent = LAST_SENT.get("blocks") or (LAST_SENT.get("attachments") or [{}])[0].get("blocks") or []
            json.dump({"blocks": sent}, handle, indent=2, ensure_ascii=False)
    json.dump({k: v for k, v in out.items() if k != "blocks_json"}, sys.stdout, indent=2, ensure_ascii=False, default=str)
    sys.stdout.write("\n")
