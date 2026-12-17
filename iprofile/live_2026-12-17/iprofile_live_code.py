"""
Slack slash command -- a user's activity profile from `workato_governance_unified`.

The table holds one row per person per activity, keyed by
record_key = "<activity>_users_<slack id>", e.g. "plank_users_U0BCYH6TJD6".

Input schema:
    workato_dev_api    : Workato API token
    user_id            : Slack user id, e.g. "U0BCYH6TJD6"
    activity           : "plank", "pushup", "step", ...  "all" or blank for no preference
    user_image_url     : Slack profile image, shown beside the header (optional)
    trigger_id         : Slack trigger_id from the slash command, for views.open (optional)
    activity_image_urls: Optional banner images shown above each activity's
                         section, replacing its text heading. A JSON object
                         keyed by activity, e.g. {"plank": "https://...",
                         "meditate": "https://..."}. Missing keys fall back to
                         DEFAULT_ACTIVITY_IMAGES; an empty string turns that
                         activity's banner off and restores the text heading.

Output: one object per activity (plank, pushup, step, swim, yoga), each with
`found` so the shape stays stable whether or not the person logged that activity,
and a `records` block holding the all-user bests for that activity.

Column meanings (legacy plank-era names, verified against live rows):
    current_value             latest logged value          == last entry of `total`
    plank_duration            best single log              == max entry of `total`
    total                     comma-separated log of every entry
    direct_grant_count        sum of `total`               -- drifts, recomputed here
    total_planks              count of `total`             -- drifts, recomputed here
    max_of_this_set           best set within the last log (null on ~60% of rows)
    personal_best_single_set  best single set all-time     (zero on ~60% of rows)
    heatmap_dates             DISTINCT days logged -- fewer entries than `total`
                              when someone logs twice in a day
    plank_tier                current tier / leaderboard rank
    first_seen                unreliable -- earliest heatmap date is used instead

Local testing:
    export WORKATO_API_TOKEN=...
    python3 data_profile.py U0BCYH6TJD6 plank
"""

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

TABLE_URL = "https://data-tables.workato.com/api/v1/tables/0b863cb1-4712-416b-a9d5-7bf7f2f9b059/query"

# Objects emitted for every response, so the Workato output schema never changes.
# Each of these gets its own named object in the output. Workato's output schema
# is static, so add a new activity here when one appears -- but any row_type the
# person actually has is picked up dynamically too and shows in `activities`.
ACTIVITIES = ["plank", "pushup", "step", "swim", "yoga", "meditate"]
ROW_TYPES = [name + "_users" for name in ACTIVITIES]

# Chart series only. Lifetime stats (total, log_count, personal best, records)
# always cover all time -- windowing here just keeps the graph readable and the
# payload small as history piles up. Set CHART_WINDOW_DAYS to 0 for all time.
CHART_WINDOW_DAYS = 90

# Seconds east of UTC, used only when the recipe passes no tz_offset. Zero keeps
# the old UTC behaviour rather than silently guessing somebody's timezone.
DEFAULT_TZ_OFFSET = 0
CHART_MAX_POINTS = 60

# Filler for the chart's Name axis. The chart action needs two fields per point
# but only the value matters here. Set to "" to label points 1, 2, 3... instead.
CHART_LABEL = "-"

COLUMNS = [
    "record_key", "row_type", "id", "name", "current_value", "plank_duration",
    "total", "direct_grant_count", "max_of_this_set", "personal_best_single_set",
    "total_planks", "heatmap_dates", "plank_tier", "first_seen", "updated_at",
    "current_streak", "longest_streak", "leaderboard_optout",
    # the rest of a person's session list, once `total` is full (see session_list)
    "plank_photo", "current_weight", "current_fat", "current_muscle",
]


# --------------------------------------------------------------------- fetch

def fetch_rows(token, where, select=None):
    """POST to the query endpoint, following continuation tokens.

    select defaults to the activity columns; challenge rows need their own set,
    which shares only record_key, row_type, id and name with the activity ones.
    """
    rows = []
    continuation_token = None

    while True:
        payload = {"where": where, "select": select or COLUMNS, "limit": 200}
        if continuation_token:
            payload["continuation_token"] = continuation_token

        response = requests.post(
            TABLE_URL,
            headers={
                "Authorization": "Bearer {}".format(token),
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30,
        )
        if response.status_code >= 400:
            raise ConnectionError(
                "Workato {}: {}".format(response.status_code, response.text[:400])
            )

        body = response.json()

        # schema is [[metafields], [fields]] and each data row is [[meta], [values]]
        columns = [f.get("name") for group in body.get("schema", []) for f in group]
        for row in body.get("data", []):
            rows.append(dict(zip(columns, [v for group in row for v in group])))

        continuation_token = body.get("continuation_token")
        if not continuation_token:
            break

    return rows


# ------------------------------------------------------------------- parsing

def activity_name(row_type):
    """'plank_users' -> 'plank'"""
    return str(row_type or "").replace("_users", "")


# What people type for an activity whose row type is not what they call it.
TYPED_AS = {"pranayama": "breathe", "prayanam": "breathe", "prayanama": "breathe",
            "iprayanam": "breathe", "iprayanama": "breathe"}

# What a person reads for an activity whose row type is not what they call it. Anything not
# listed is its row type, title-cased.
LABELS = {"breathe": "Pranayama"}

# Tiers that have been renamed in spotter, old name -> current name. A row keeps the name it
# was last written with until its next log, so the profile says the current one.
RENAMED_TIERS = {
    "First Breath": "First Pause",
    "Steady Breath": "Steady Practice",
    "Breath Keeper": "Prana Keeper",
}


def label(activity):
    return LABELS.get(activity, activity.title())


def row_type_for(activity):
    """'plank', 'planks' and 'plank_users' all become 'plank_users'.

    Slash command input is typed by hand, so accept the plural too, and the words people
    use for an activity whose row type does not spell it (TYPED_AS)."""
    name = activity.strip().lower().replace(" ", "")
    name = TYPED_AS.get(name, name)
    if name.endswith("_users"):
        return name
    if name.endswith("_user"):
        return name + "s"
    return name.rstrip("s") + "_users"


def _tidy(number):
    """60.0 -> 60, so numbers render cleanly in Slack and in charts."""
    return int(number) if float(number).is_integer() else round(number, 2)


# Where a person's session list lives. `total` is the first column and, once it is full,
# the list carries on in the others, in this order (spotter.py writes it; see TOTAL_COLUMNS
# there). Anything that reads a person's sessions must join them or it sees only the first
# ~9,500 characters and under-counts. Keep this tuple identical to spotter.py's.
TOTAL_COLUMNS = ("total", "plank_photo", "current_weight", "current_fat", "current_muscle")


def session_list(row):
    """The whole comma-separated session list of an activity row."""
    return ",".join(str(row.get(c) or "") for c in TOTAL_COLUMNS if str(row.get(c) or "").strip())


def _numbers(value):
    out = []
    for part in str(value or "").split(","):
        try:
            out.append(float(part.strip()))
        except ValueError:
            pass
    return out


def _dates(value):
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _points(values):
    """Wrap a flat list as chart points. The chart action needs an array of
    objects with a Name field and a Value field, so pair each value with a
    filler label -- the X axis carries no meaning here."""
    return [
        {"label": CHART_LABEL or str(i + 1), "value": value}
        for i, value in enumerate(values)
    ]


def _window(sessions, dates, today):
    """Trim the chart series to the recent window.

    Lifetime figures are computed before this is called, so totals and records
    are unaffected -- only what the graph plots gets shortened."""
    original_sessions, original_dates = sessions, dates

    if CHART_WINDOW_DAYS and dates:
        try:
            cutoff = (datetime.strptime(today, "%Y-%m-%d")
                      - timedelta(days=CHART_WINDOW_DAYS)).strftime("%Y-%m-%d")
        except ValueError:
            cutoff = ""
        if cutoff:
            if len(dates) == len(sessions):
                kept = [(v, d) for v, d in zip(sessions, dates) if d >= cutoff]
                sessions = [v for v, _ in kept]
                dates = [d for _, d in kept]
            else:
                # Counts already disagree, so the two series are trimmed apart.
                dates = [d for d in dates if d >= cutoff]

    # Someone dormant longer than the window would otherwise get an empty graph.
    # Show their most recent history instead of nothing.
    if not sessions:
        sessions = original_sessions
    if not dates:
        dates = original_dates

    return sessions[-CHART_MAX_POINTS:], dates[-CHART_MAX_POINTS:]


def _sane_set(value, session_best):
    """Drop a set figure that exceeds the best logged session -- it cannot be real."""
    if not value:
        return 0
    return value if value <= session_best else 0


def _days_between(start, end):
    fmt = "%Y-%m-%d"
    try:
        return (datetime.strptime(end, fmt) - datetime.strptime(start, fmt)).days
    except (ValueError, TypeError):
        return None


# ------------------------------------------------------------------- records

# Challenge rows, written by challenge_announce.py and settled by spotter.py.
# Read-only here.
CHALLENGE_ROW = "challenge"
CHALLENGE_FIELDS = ["record_key", "row_type", "id", "name", "group_id",
                    "member_name", "description", "grant_type", "min_planks",
                    "status", "day"]


def challenge_summary(rows, user_id, activities):
    """Their challenges: the open ones with progress, and how many are done.

    Progress is measured against the same figure that set the bar -- the best
    single session -- so it agrees with what spotter announces when one is
    cleared.
    """
    open_ones, done = [], 0
    for row in rows:
        if row.get("row_type") != CHALLENGE_ROW or row.get("id") != user_id:
            continue
        status = (row.get("status") or "").lower()
        if status == "done":
            done += 1
            continue
        if status != "open":
            continue
        name = activity_name(row.get("description"))
        stats = activities.get(name) or {}
        try:
            target = int(row.get("min_planks") or 0)
        except (TypeError, ValueError):
            target = 0
        best = int(stats.get("personal_best") or 0)
        open_ones.append({
            "activity": name, "from_name": row.get("member_name") or "",
            "target": target, "best": best,
            "to_go": max(0, target - best) if target else 0,
            "judgeable": target > 0, "deadline": row.get("day") or ""})
    return {"open": open_ones, "done": done}


def challenge_blocks(summary):
    """One section, only when they have something to show."""
    if not summary["open"] and not summary["done"]:
        return []
    lines = []
    for item in summary["open"]:
        icon = ICONS.get(item["activity"], "")
        who = item["from_name"] or "a teammate"
        if not item["judgeable"]:
            lines.append("{}  open challenge from *{}* in {}".format(
                icon, who, label(item["activity"])))
            continue
        # A NEW session has to reach the bar -- an old personal best does not
        # settle it. So the line says what is needed, not the gap from a best
        # that was set weeks ago.
        line = "{}  *{}*'s challenge in {} — *{}* in one session".format(
            icon, who, label(item["activity"]),
            humanize(item["target"], item["activity"]))
        if item["best"]:
            line += "\n_your best is {}_".format(
                humanize(item["best"], item["activity"]))
        lines.append(line)
    if summary["done"]:
        lines.append("_{} challenge{} answered so far._".format(
            summary["done"], "" if summary["done"] == 1 else "s"))
    return [{"type": "divider"},
            {"type": "section", "text": {"type": "mrkdwn",
             "text": ":crossed_swords:  *Challenges*\n" + "\n".join(lines)}}]


def local_today(tz_offset=None):
    """Today's date in the viewer's own timezone.

    Activity is written with the poster's local date, so reading the profile in
    UTC skews the day for everyone outside it -- someone in Los Angeles logging
    at 6pm gets told to "log today" because UTC has already rolled over, and
    someone in India gets a last-logged date in the future. tz_offset comes from
    Slack users.info in seconds east of UTC, with DST already applied.
    """
    try:
        offset = int(tz_offset)
    except (TypeError, ValueError):
        offset = DEFAULT_TZ_OFFSET
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return (now + timedelta(seconds=offset)).strftime("%Y-%m-%d")


def blank_records():
    return {
        "participants": 0,
        "best": 0, "best_by": "",
        "total": 0, "total_by": "",
        "logs": 0, "logs_by": "",
        "streak": 0, "streak_by": "",
        "single_set": 0, "single_set_by": "",
        "my_rank_by_total": 0, "my_rank_by_best": 0,
        "my_rank_by_single_set": 0, "my_rank_by_logs": 0,
        "single_set_participants": 0,
        "holds_best": False, "holds_total": False, "holds_single_set": False,
        "next_rank_gap": 0, "next_rank_name": "",
        "lead_gap": 0, "lead_name": "",
    }


def records_for(rows, user_id):
    """All-user records for one activity, compared across every logged row.

    Anyone with leaderboard_optout set is left out of records and rankings."""
    entries = []
    for row in rows:
        if row.get("leaderboard_optout"):
            continue
        values = _numbers(session_list(row))
        if not values:
            continue
        entries.append({
            "id": row.get("id") or "",
            "name": row.get("name") or "",
            "best": _tidy(max(values)),
            "total": _tidy(sum(values)),
            "logs": len(values),
            "streak": row.get("longest_streak") or 0,
            # Same guard as summarize(): a set cannot beat its own session.
            "single_set": _sane_set(row.get("personal_best_single_set"), max(values)),
        })

    if not entries:
        return blank_records()

    def leader(key):
        winner = max(entries, key=lambda e: e[key])
        return winner[key], winner["name"], winner["id"]

    best, best_by, best_id = leader("best")
    total, total_by, total_id = leader("total")
    logs, logs_by, _ = leader("logs")
    streak, streak_by, _ = leader("streak")
    single, single_by, single_id = leader("single_set")

    def rank(key):
        """Place among everyone with a positive value for this metric.

        Zero means "not ranked" -- either they do not log this activity, or the
        metric is missing for them, and last place would misrepresent that."""
        pool = sorted([e for e in entries if e[key]], key=lambda e: e[key], reverse=True)
        for position, entry in enumerate(pool, start=1):
            if entry["id"] == user_id:
                return position
        return 0

    # How much more volume would overtake the person one place above.
    by_total = sorted(entries, key=lambda e: e["total"], reverse=True)
    my_place = rank("total")
    gap, gap_name = 0, ""
    if my_place > 1:
        ahead = by_total[my_place - 2]
        gap = _tidy(ahead["total"] - by_total[my_place - 1]["total"])
        gap_name = ahead["name"]

    # And, for whoever is on top, how much of a lead there is to lose.
    lead, lead_name = 0, ""
    if my_place == 1 and len(by_total) > 1:
        lead = _tidy(by_total[0]["total"] - by_total[1]["total"])
        lead_name = by_total[1]["name"]

    return {
        "participants": len(entries),
        "best": best, "best_by": best_by,
        "total": total, "total_by": total_by,
        "logs": logs, "logs_by": logs_by,
        "streak": streak, "streak_by": streak_by,
        "single_set": single, "single_set_by": single_by,
        "my_rank_by_total": my_place,
        "my_rank_by_best": rank("best"),
        "my_rank_by_single_set": rank("single_set"),
        "my_rank_by_logs": rank("logs"),
        "single_set_participants": len([e for e in entries if e["single_set"]]),
        "holds_best": best_id == user_id,
        "holds_total": total_id == user_id,
        "holds_single_set": single_id == user_id and bool(single),
        "next_rank_gap": gap,
        "next_rank_name": gap_name,
        "lead_gap": lead,
        "lead_name": lead_name,
    }


# ------------------------------------------------------------------- metrics

def blank(activity):
    """Empty object for an activity the user has never logged."""
    return {
        "activity": activity, "found": False, "record_key": "", "name": "",
        "latest": 0, "personal_best": 0, "best_single_set": 0, "last_set_max": 0,
        "total": 0, "log_count": 0, "active_days": 0, "average": 0,
        "first_logged": "", "last_logged": "", "days_since_last": -1,
        "span_days": 0, "consistency_pct": 0, "improvement": 0,
        "tier": "", "current_streak": 0, "longest_streak": 0,
        "sessions": [], "dates": [], "chart_window_days": CHART_WINDOW_DAYS,
        "records": blank_records(),
    }


def summarize(row, today=None):
    """Build one activity object from one table row.

    Sum and count are recomputed from `total` rather than read from
    direct_grant_count / total_planks, which disagree on some live rows."""
    sessions = _numbers(session_list(row))
    activity = activity_name(row.get("row_type"))

    if not sessions:
        return blank(activity)

    dates = _dates(row.get("heatmap_dates"))
    total = sum(sessions)

    first_logged = min(dates) if dates else ""
    last_logged = max(dates) if dates else ""
    span = _days_between(first_logged, last_logged) if dates else None

    today = today or local_today()
    since = _days_between(last_logged, today) if last_logged else None
    # A log dated ahead of "today" means the clocks disagree, not that they
    # logged in the future. Treat it as today rather than letting -1 collide
    # with the -1 that blank() uses for "never logged".
    if since is not None and since < 0:
        since = 0

    shown_sessions, shown_dates = _window(sessions, dates, today)

    return {
        "activity": activity,
        "found": True,
        "record_key": row.get("record_key") or "",
        "name": row.get("name") or "",

        "latest": _tidy(sessions[-1]),
        "personal_best": _tidy(max(sessions)),
        # A single set cannot beat the session it belongs to. Values above that
        # are impossible -- usually a hand-edited cell -- so treat them as unknown
        # rather than reporting a best nobody achieved.
        "best_single_set": _sane_set(row.get("personal_best_single_set"), max(sessions)),
        "last_set_max": _sane_set(row.get("max_of_this_set"), max(sessions)),

        "total": _tidy(total),
        "log_count": len(sessions),
        "active_days": len(set(dates)),
        "average": round(total / len(sessions), 1),

        "first_logged": first_logged,
        "last_logged": last_logged,
        "days_since_last": since if since is not None else -1,
        "span_days": (span + 1) if span is not None else 0,
        "consistency_pct": (
            round(100.0 * len(set(dates)) / (span + 1), 1) if span is not None and span >= 0 else 0
        ),
        "improvement": _tidy(sessions[-1] - sessions[0]),

        "tier": RENAMED_TIERS.get(row.get("plank_tier"), row.get("plank_tier") or ""),
        "current_streak": row.get("current_streak") or 0,
        "longest_streak": row.get("longest_streak") or 0,

        # Chart-ready, trimmed to the recent window. Two independent series --
        # `dates` holds distinct days and is often shorter than `sessions`, so
        # they are not meant to be zipped.
        "sessions": _points([_tidy(v) for v in shown_sessions]),
        "dates": _points(shown_dates),
        "chart_window_days": CHART_WINDOW_DAYS,

        "records": blank_records(),   # filled in by main() once all rows are known
    }


# ------------------------------------------------------- Slack modal (Block Kit)

# How each activity's numbers should read. "seconds" and "minutes" get formatted
# as durations; anything unlisted stays a plain count (reps, steps).
UNITS = {"plank": "seconds", "swim": "minutes", "yoga": "minutes", "meditate": "minutes"}

# Mirrors ICONS in spotter.py so a profile shows the same emoji the bot
# reacts with on the post. Covers every activity spotter knows, not just
# the six with rows today, so a newly added one is never iconless.
ICONS = {
    "plank": ":plank-4:", "pushup": ":plank-3:", "step": ":athletic_shoe:",
    "pullup": ":muscle:", "squat": ":leg:", "run": ":runner:",
    "swim": ":swimmer:", "stairs": ":stairs:", "dance": ":dancer:",
    "yoga": ":person_in_lotus_position:", "meditate": ":brain:",
    "solitude": ":crescent_moon:", "journal": ":writing_hand:",
    "read": ":books:", "breathe": ":wind_blowing_face:",
    "gratitude": ":pray:", "hydrate": ":droplet:", "sleep": ":sleeping:",
    "learn": ":bulb:", "cardio": ":heartpulse:", "workout": ":weight_lifter:",
    "cycle": ":bicyclist::skin-tone-4:",
}

MEDALS = {1: ":first_place_medal:", 2: ":second_place_medal:", 3: ":third_place_medal:"}


# ------------------------------------------------------------- activity banners
#
# A banner image sits above an activity's section, in place of the text heading
# -- the banner already carries the activity name and styling, so repeating
# ":brain: *Meditate*" underneath it is noise. The per-viewer rank line has no
# home on a shared image, so it drops to a small line beneath the banner.
#
# Override per run with `activity_image_urls`, a JSON object keyed by activity.
# A key that is absent falls back to the default below; a key set to "" turns
# that activity's banner off and restores the plain text heading.

_DEFAULT_ACTIVITY_IMAGES = {
    "meditate": "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0GCWPDML/meditation_banner.png",
    "workout":  "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0GCXAUGN/workout_banner.png",
    "read":     "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0JA6EHRQ/reading.png",
    "write":    "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0C3ZSWH1/writing.png",
    "chant":    "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0L8WNBK3/chanting.png",
    "journal":  "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0DSS5LHK/journaling.png",
    "cardio":   "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C030B0DPZ/cardio.png",
    "pushup":   "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0C41KNP5/pushups.png",
    "plank":    "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0N192QBW/plank-banner.png",
    "step":     "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0N1BT3DJ/steps.png",
    "yoga":     "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0DSW2LH3/yoga_banner.png",
    "swim":     "https://coursera.enterprise.slack.com/files/U038ZCDAY6P/F0C0C43V9S7/swimming.png",
}

# The table's row_type may spell an activity out in full ("meditation_users")
# or plural ("steps_users"); fold those onto the canonical key the rest of the
# module uses so the banner is still found either way.
_ACTIVITY_IMAGE_ALIASES = {
    "meditation": "meditate", "steps": "step", "pushups": "pushup",
    "swimming": "swim", "writing": "write", "chanting": "chant",
    "journaling": "journal", "journalling": "journal", "reading": "read",
    "workouts": "workout",
}

DEFAULT_ACTIVITY_IMAGES = dict(_DEFAULT_ACTIVITY_IMAGES)
for _alias, _canon in _ACTIVITY_IMAGE_ALIASES.items():
    if _canon in _DEFAULT_ACTIVITY_IMAGES:
        DEFAULT_ACTIVITY_IMAGES.setdefault(_alias, _DEFAULT_ACTIVITY_IMAGES[_canon])


def _canonical_activity(name):
    """'Meditation', 'steps_users', 'push-ups' -> the module's canonical key."""
    key = str(name or "").strip().lower().replace(" ", "").replace("-", "")
    if key.endswith("_users"):
        key = key[:-6]
    return _ACTIVITY_IMAGE_ALIASES.get(key, key)


def resolve_activity_images(raw):
    """Merge caller overrides onto the defaults.

    `raw` is a dict, or a JSON object as a string -- Workato often hands objects
    through as text. Keys are activity names in any reasonable spelling; a value
    of "" turns that activity's banner off."""
    images = dict(DEFAULT_ACTIVITY_IMAGES)

    if isinstance(raw, str):
        raw = raw.strip()
        try:
            raw = json.loads(raw) if raw else {}
        except ValueError:
            raw = {}

    if isinstance(raw, dict):
        for name, url in raw.items():
            canon = _canonical_activity(name)
            url = str(url or "").strip()
            keys = {canon} | {a for a, c in _ACTIVITY_IMAGE_ALIASES.items() if c == canon}
            for key in keys:
                images[key] = url

    return images


def activity_banner(images, activity):
    """A validated http(s) banner URL for this activity, or ''.

    Slack rejects a non-http(s) image_url outright, so a blank or malformed
    value has to be dropped rather than passed through."""
    if not images:
        return ""
    url = (images.get(activity)
           or images.get(_canonical_activity(activity)) or "").strip()
    if not url.startswith(("http://", "https://")) or len(url) > 3000:
        return ""
    return url

# `plank_duration` is the best single LOG. For a plank that log is one hold; for
# pushups it may be several sets added up.
BEST_LABEL = {"plank": "Best day", "swim": "Longest swim", "step": "Best day",
              "yoga": "Longest session", "meditate": "Longest sit"}

# How to name an activity's cumulative total in a sentence.
TOTAL_NOUN = {"plank": "plank time", "pushup": "pushups", "step": "steps",
              "swim": "swim time", "yoga": "yoga time", "meditate": "meditation time",
              "breathe": "pranayama time"}

# Only rep-based activities have sets, so only they get a best-single-set figure.
# personal_best_single_set is populated on 13/13 pushup rows, 0/9 step, 1/15 plank.
SET_BASED = {"pushup", "plank"}

# What the per-set figure is called. A plank set is a hold, not a set, and
# for both activities this is a different number from the daily total.
SET_LABEL = {"pushup": "Best single set", "plank": "Longest hold"}

SPARK = "\u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588"


# Slack mrkdwn has no colour control. The one thing that changes the sparkline's
# colour is whether it is code-formatted: inline backticks render crimson, plain
# text renders in the surrounding ink (grey inside a context block). Those are
# the only two options -- set this to False for the muted version.
SPARK_AS_CODE = True


def sparkline(values, width=30):
    """Tiny inline bar chart of the most recent sessions."""
    values = values[-width:]
    if not values:
        return ""
    low, high = min(values), max(values)
    if high == low:
        return SPARK[3] * len(values)
    step = (high - low) / (len(SPARK) - 1.0)
    return "".join(SPARK[int((v - low) / step)] for v in values)


def humanize(value, activity):
    """2142 seconds -> '35m 42s'; 90 minutes -> '1h 30m'; 10016 steps -> '10,016'."""
    unit = UNITS.get(activity)
    if not unit:
        return "{:,}".format(int(value)) if float(value).is_integer() else str(value)

    if unit == "minutes":
        minutes = int(value)
        hours, mins = divmod(minutes, 60)
        if hours:
            return "{}h {}m".format(hours, mins) if mins else "{}h".format(hours)
        return "{}m".format(mins)

    seconds = int(value)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return "{}h {}m".format(hours, minutes)
    if minutes:
        return "{}m {}s".format(minutes, secs) if secs else "{}m".format(minutes)
    return "{}s".format(secs)


def pretty_date(iso):
    """'2026-08-03' -> '3 Aug 2026'"""
    try:
        parsed = datetime.strptime(iso, "%Y-%m-%d")
    except (ValueError, TypeError):
        return iso or ""
    return "{} {} {}".format(parsed.day, parsed.strftime("%b"), parsed.year)


def avatar(image_url, name):
    """Section accessory for the profile photo, or None when there is no usable URL.

    Slack rejects anything that is not an http(s) URL, so a blank or malformed
    value has to be dropped rather than passed through."""
    url = (image_url or "").strip()
    if not url.startswith(("http://", "https://")) or len(url) > 3000:
        return None
    return {"type": "image", "image_url": url, "alt_text": (name or "profile photo")[:2000]}


def momentum_line(stats):
    """The emotional hook: streak first, dormancy second, freshness third."""
    streak, since = stats["current_streak"], stats["days_since_last"]

    # A streak only counts as live if they logged today or yesterday.
    if streak >= 2 and since <= 1:
        line = ":fire: *{}-day streak*".format(streak)
        return line + (" \u00b7 logged today, keep it alive" if since == 0
                       else " \u00b7 log today to keep it alive")

    if since == 0:
        return ":white_check_mark: Logged today"
    if since == 1:
        return "Last logged yesterday"

    line = ("Last logged {} days ago".format(since) if since <= 3 else
            ":sleeping: {} days since your last one \u2014 time to jump back in".format(since))
    if streak >= 2:
        line += " \u00b7 your {}-day streak has lapsed".format(streak)
    return line


def records_block(stats):
    """Team records, one per line.

    These used to run together separated by a middot, which broke apart at
    arbitrary points when Slack wrapped the line. One record per line means each
    reads on its own, and the labels say which record is which."""
    records = stats["records"]
    activity = stats["activity"]
    lines = []

    def entry(label, value, holder, mine):
        who = ":trophy: *yours*" if mine else holder
        return "{}  *{}*  \u00b7  {}".format(label, humanize(value, activity), who)

    if records["best"]:
        lines.append(entry(BEST_LABEL.get(activity, "Best single session"),
                           records["best"],
                           records["best_by"], records["holds_best"]))

    # Same idea as the stat grid, but a different holder makes it worth a line
    # even when the numbers happen to match.
    if (activity in SET_BASED and records["single_set"]
            and (records["single_set"] != records["best"]
                 or records["single_set_by"] != records["best_by"])):
        lines.append(entry(SET_LABEL.get(activity, "Best single set"),
                           records["single_set"],
                           records["single_set_by"], records["holds_single_set"]))

    if records["total"]:
        lines.append(entry("Most {} overall".format(TOTAL_NOUN.get(activity, activity)),
                           records["total"], records["total_by"], records["holds_total"]))

    # The one actionable line: what it would take to move up a place. Someone
    # already at #1 has nobody above them, so they get the lead to defend
    # instead -- otherwise the whole block reads as finished business.
    if records["next_rank_gap"]:
        lines.append(":dart: *{}* behind {} for #{}".format(
            humanize(records["next_rank_gap"], activity),
            records["next_rank_name"], records["my_rank_by_total"] - 1))
    elif records["lead_gap"] and records["lead_name"]:
        lines.append(":dart: *{}* is {} behind you".format(
            records["lead_name"], humanize(records["lead_gap"], activity)))

    if not lines:
        return None

    return {"type": "context", "elements": [
        {"type": "mrkdwn", "text": "*Team records*\n" + "\n".join(lines)}]}


def activity_blocks(stats, images=None):
    """One activity's section of the modal.

    `images` maps an activity to a banner URL. When one is set, the banner
    replaces the text heading -- it already names the activity -- and the
    per-viewer rank line moves to a small line beneath it."""
    activity = stats["activity"]
    values = [point["value"] for point in stats["sessions"]]

    # Tier is deliberately not shown. The modal is already dense, and the tier
    # names mean little to people who never opted into the idea. The value is
    # still returned in the payload for anything downstream that wants it.

    # Rank is by cumulative total, which is not the same as holding the best
    # single session -- say so, or "#1" next to someone else's record confuses.
    # Spelled out because the header counts everyone with any log while this
    # counts only the people who log this activity -- two different denominators
    # side by side otherwise read as an inconsistency.
    place = stats["records"]["my_rank_by_total"]
    rank_tag = ""
    if place:
        rank_tag = "{}`#{} of {} who log {}`".format(
            MEDALS.get(place, "") + " " if place in MEDALS else "",
            place, stats["records"]["participants"], activity)

    banner = activity_banner(images, activity)
    if banner:
        blocks = [{"type": "image", "image_url": banner,
                   "alt_text": "{} banner".format(label(activity))}]
        if rank_tag:
            blocks.append({"type": "context",
                           "elements": [{"type": "mrkdwn", "text": rank_tag}]})
    else:
        heading = "{}  *{}*".format(ICONS.get(activity, ""), label(activity))
        if rank_tag:
            heading += "  " + rank_tag
        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": heading}}]

    blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": momentum_line(stats)}})

    if len(values) > 1:
        window = ("last {} days".format(stats["chart_window_days"])
                  if stats["chart_window_days"] else "all time")
        chart = sparkline(values)
        if SPARK_AS_CODE:
            chart = "`{}`".format(chart)
        caption = "{}  _{} \u00b7 {} logs \u00b7 first {} \u2192 latest {}_".format(
            chart, window, len(values),
            humanize(values[0], activity), humanize(values[-1], activity))
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": caption}]})

    records = stats["records"]

    def stat(label, value, place=0, pool=0):
        """One field, with its own rank so every figure is a competition."""
        text = "*{}*\n{}".format(label, value)
        if place and pool > 1:
            text += "   _#{} of {}_".format(place, pool)
        return {"type": "mrkdwn", "text": text}

    people = records["participants"]
    fields = [
        stat(BEST_LABEL.get(activity, "Best session"),
             humanize(stats["personal_best"], activity),
             records["my_rank_by_best"], people),
    ]
    # Only worth its own row when it differs from the figure above it. Someone
    # who holds one long plank has the same number for both, and repeating it
    # adds a line without adding a fact.
    if (activity in SET_BASED and stats["best_single_set"]
            and stats["best_single_set"] != stats["personal_best"]):
        fields.append(stat(SET_LABEL.get(activity, "Best single set"),
                           humanize(stats["best_single_set"], activity),
                           records["my_rank_by_single_set"],
                           records["single_set_participants"]))
    fields += [
        stat("Total", humanize(stats["total"], activity),
             records["my_rank_by_total"], people),
        stat("Times logged", stats["log_count"],
             records["my_rank_by_logs"], people),
        stat("Active days", "{}  ({}% consistent)".format(
            stats["active_days"], _tidy(stats["consistency_pct"]))),
    ]
    blocks.append({"type": "section", "fields": fields})

    block = records_block(stats)
    if block:
        blocks.append(block)

    return blocks


def modal_view(result):
    """Full Block Kit view, ready to hand to Slack views.open."""
    blocks = []

    photo = avatar(result.get("user_image_url"), result.get("name"))

    if not result["found"]:
        header = {"type": "section", "text": {"type": "mrkdwn", "text":
            ":wave: *Nothing logged yet.*\n\nLog a {} in the channel and your "
            "profile will fill up here \u2014 streaks, records and all."
            .format(" or ".join([", ".join(ACTIVITIES[:-1]), ACTIVITIES[-1]]))}}
        if photo:
            header["accessory"] = photo
        blocks = [header]
    else:
        # Name and summary share one section so the photo can sit beside them --
        # an accessory only attaches to a section, not to a context block.
        summary = "{} {} \u00b7 {} {}".format(
            result["activity_count"],
            "activity" if result["activity_count"] == 1 else "activities",
            result["total_logs"],
            "log" if result["total_logs"] == 1 else "logs")
        if result["most_active_rank"] and result["most_active_of"] > 1:
            summary += " \u00b7 *#{}* most active of {} members".format(
                result["most_active_rank"], result["most_active_of"])

        # Facts that belong to the whole profile rather than any one activity.
        lines = [":sports_medal: *{}*".format(result["name"] or "Your profile"), summary, ""]

        if result["records_held"]:
            lines.append(":trophy: Holding *{} team record{}*".format(
                result["records_held"], "" if result["records_held"] == 1 else "s"))
        if result["best_streak"]:
            lines.append(":fire: Best live streak *{} days* \u00b7 {}".format(
                result["best_streak"], result["best_streak_activity"]))
        if result["member_since"]:
            lines.append(":calendar: Going since {} \u00b7 *{} days*".format(
                pretty_date(result["member_since"]), result["days_active"]))

        header = {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}
        if photo:
            header["accessory"] = photo
        blocks.append(header)

        # Most-done activity first, least at the end. Ranked on log_count rather
        # than `total`, because totals are not comparable across activities --
        # a step count would always outrank a plank in seconds. Ties break on
        # recency, then name, so the order is stable between runs.
        # Challenges first when there are any: an open one is the thing they
        # can act on today, and it should not be buried under six activities.
        blocks.extend(challenge_blocks(result.get("challenges") or
                                       {"open": [], "done": 0}))

        images = result.get("activity_images") or {}
        ordered = sorted(result["activities"],
                         key=lambda s: (-s["log_count"], s["days_since_last"], s["activity"]))
        for stats in ordered:
            blocks.append({"type": "divider"})
            blocks.extend(activity_blocks(stats, images))

        # Badges close the profile, after a divider like every other section: people open
        # it for their activities, and the badges are the extra at the bottom.
        blocks.append({"type": "divider"})
        blocks.extend(badge_blocks(result.get("badge_info")))

    return {
        "type": "modal",
        "title": {"type": "plain_text", "text": "Your profile"},
        "close": {"type": "plain_text", "text": "Close"},
        "blocks": blocks,
    }


def _summarize_profile(result, rows, user_id, today=None):
    """Cross-activity figures for the header.

    Volume cannot be compared across activities -- steps would always beat
    plank seconds -- so the only fair overall ranking is by number of logs."""
    logs_by_user = {}
    for row in rows:
        if row.get("leaderboard_optout"):
            continue
        entries = _numbers(session_list(row))
        if not entries:
            continue
        key = row.get("id") or ""
        logs_by_user[key] = logs_by_user.get(key, 0) + len(entries)

    ordered = sorted(logs_by_user.items(), key=lambda kv: -kv[1])
    result["most_active_of"] = len(ordered)
    result["most_active_rank"] = next(
        (i for i, (uid, _) in enumerate(ordered, start=1) if uid == user_id), 0)

    result["records_held"] = sum(
        bool(s["records"]["holds_best"]) + bool(s["records"]["holds_total"])
        + bool(s["records"]["holds_single_set"])
        for s in result["activities"])

    starts = [s["first_logged"] for s in result["activities"] if s["first_logged"]]
    if starts:
        today = today or local_today()
        result["member_since"] = min(starts)
        span = _days_between(result["member_since"], today)
        result["days_active"] = (span + 1) if span is not None and span >= 0 else 1

    # A streak only counts as live if they logged today or yesterday. Ties go to
    # the activity they log most, rather than whatever sorts last by name.
    live = [(s["current_streak"], s["log_count"], s["activity"]) for s in result["activities"]
            if s["current_streak"] >= 2 and s["days_since_last"] <= 1]
    if live:
        streak, _, activity = max(live)
        result["best_streak"], result["best_streak_activity"] = streak, activity


def _attach_modal(result, trigger_id):
    """Attach both forms of the modal payload.

    `modal_json` is the view on its own -- drop it into the `view` field of a
    Slack connector action. `views_open_body` is the complete request body for
    POST https://slack.com/api/views.open, which needs the view nested under a
    `view` key alongside the trigger_id."""
    view = modal_view(result)
    result["modal_json"] = json.dumps(view)
    result["views_open_body"] = json.dumps({"trigger_id": trigger_id, "view": view})


# ------------------------------------------------ monthly review (DM broadcast)
#
# The same profile, pushed instead of pulled. Once a month every person who
# logged something DURING that month gets ONE direct message containing exactly
# the block payload the slash command puts in the modal, with a short header on
# top. Anyone who was quiet for the whole month is left alone.
#
# Monthly is the CADENCE, not the SCOPE. The month decides who hears from us;
# what they are shown is everything they have logged since they started. The
# copy has to carry that distinction, or a member reads a year of work as a
# report on four weeks.
#
# Nothing here re-implements the profile. compute_profile() below is the single
# source of the message for both modes, so a change to the modal changes the DM
# too and the two can never drift.

SLACK_API = "https://slack.com/api/{}"

# chat.postMessage accepts at most 50 blocks; a modal accepts 100. Someone
# logging a dozen activities overflows, so the DM is trimmed rather than
# rejected outright.
MESSAGE_BLOCK_LIMIT = 50

# Slack's per-channel post limit is roughly one message a second. A whole
# workspace is a few dozen DMs, so pacing costs under a minute and keeps the
# run clear of 429s entirely.
SLACK_PAUSE_SECONDS = 1.0

# Errors worth trying again. Anything else -- a deactivated account, a bad
# token -- will fail identically on a retry, so it is recorded and skipped.
SLACK_RETRYABLE = {"ratelimited", "internal_error", "service_unavailable",
                   "fatal_error", "request_timeout"}
SLACK_RETRIES = 2

# Whether to prepend the month header and the active-days recap. False sends
# the profile blocks verbatim, with no month framing at all.
MONTHLY_INCLUDE_RECAP = True

# The channel the review is about. The id renders as a real, clickable channel
# link -- "<#C0BLM486NH2>" -- which the plain "#name" form does not; Slack only
# linkifies the id. This is the live channel; C0ASWC1C11Q, which appears as a
# default in weekly_steps.py and in spotter's fixtures, is the TEST channel and
# must not be used here. Overridable per run with the `channel_id` input; clear
# the id to fall back to the plain name.
REVIEW_CHANNEL_ID = "C0BLM486NH2"
REVIEW_CHANNEL_NAME = "plank-you-very-much"

# The line under the greeting. Pulled out as a constant because it is the one
# piece of copy most likely to be retuned, and it should be editable without
# reading the function around it. {channel} is a channel link and {month} the
# bare month name ("August"), available but deliberately unused: the monthly
# CADENCE is not the monthly SCOPE. Everything below the header is lifetime
# data, so naming a month here would promise a report this is not.
REVIEW_INTRO = ("Another month down — here's the work you've stacked up at "
                "{channel} so far. None of it went unnoticed.")

# Closing note, in small print. The DM is unsolicited and arrives once a month;
# saying how to pull the same thing on demand turns it from a thing that
# happens to them into a thing they own. {channel} and {command} are filled in.
SELF_SERVE_HINT = "You can pull this up any time with `{command}` in {channel}."
PROFILE_COMMAND = "/iprofile"

# A hard ceiling on one run, so a bad filter can never fan out further than
# this. Raise it if the workspace outgrows it.
MONTHLY_MAX_USERS = 500


def _truthy(value):
    """Workato hands booleans through as strings often enough to matter."""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "y", "on")


def parse_user_list(value):
    """Slack ids out of whatever the test field was filled in with.

    Accepts a single id, a comma or space separated list, and the mention forms
    Slack substitutes when someone types @name into a recipe field --
    "<@U123|dev>" and "<@U123>" both reduce to "U123"."""
    text = str(value or "")
    ids = []
    for raw in re.split(r"[\s,;]+", text):
        token = raw.strip().strip("<>@")
        if "|" in token:
            token = token.split("|", 1)[0]
        if token:
            ids.append(token)
    seen, out = set(), []
    for uid in ids:
        if uid not in seen:
            seen.add(uid)
            out.append(uid)
    return out


def previous_month(today_iso):
    """'2026-09-01' -> '2026-08'. The month a review posted today covers."""
    try:
        day_one = datetime.strptime(today_iso, "%Y-%m-%d").replace(day=1)
    except (ValueError, TypeError):
        day_one = datetime.now(timezone.utc).replace(tzinfo=None, day=1)
    return (day_one - timedelta(days=1)).strftime("%Y-%m")


def month_bounds(month):
    """'2026-08' -> ('2026-08-01', '2026-08-31', 'August 2026')."""
    start = datetime.strptime(month + "-01", "%Y-%m-%d")
    following = (start.replace(year=start.year + 1, month=1) if start.month == 12
                 else start.replace(month=start.month + 1))
    end = following - timedelta(days=1)
    return (start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"),
            start.strftime("%B %Y"))


def activity_days(rows, start="", end=""):
    """Days logged, overall and per activity. All time unless a window is given.

    Called twice per person and for two different jobs: with the month window
    to decide whether they were active enough to be sent anything, and with no
    window for the figure actually shown to them.

    Read straight off heatmap_dates rather than off the chart series, which is
    trimmed to a rolling window and a point cap. Days are the only honest
    monthly figure available: heatmap_dates holds DISTINCT days while `total`
    holds every entry, so the two cannot be zipped to attribute volume to a
    month."""
    per_activity, all_days = [], set()
    for row in rows:
        days = sorted({d for d in _dates(row.get("heatmap_dates"))
                       if (not start or d >= start) and (not end or d <= end)})
        if not days:
            continue
        all_days.update(days)
        per_activity.append({"activity": activity_name(row.get("row_type")),
                             "days": len(days),
                             "last": days[-1]})
    per_activity.sort(key=lambda a: (-a["days"], a["activity"]))
    return {"active_days": len(all_days), "activities": per_activity}


def channel_ref(channel_id=""):
    """A clickable channel mention, or the bare name when no id is configured."""
    cid = (channel_id or REVIEW_CHANNEL_ID or "").strip()
    return "<#{}>".format(cid) if cid else "#" + REVIEW_CHANNEL_NAME


def review_header_blocks(name, label, recap, channel_id=""):
    """The only thing the DM adds to the modal payload.

    The DM arrives unprompted, in a different place from the channel it is
    about, so it opens by saying where it came from and why it turned up today.
    Greeting and context share one block: they are one thought, and splitting
    them puts a paragraph break in the middle of a sentence-and-a-half.

    Nothing here names the month. The job runs monthly, but every figure it
    shows -- here and in the profile below -- is lifetime, so a month in the
    heading would read as "this is what you did in August" and undersell a
    year of work as four weeks of it. `label` is still taken so the caller can
    reintroduce it if the scope ever really does become the month.
    """
    greeting = ":calendar:  *Your progress so far*"
    if name:
        greeting = ":calendar:  *{}, here's everything you've stacked up*".format(
            name.split()[0])
    greeting += "\n" + REVIEW_INTRO.format(channel=channel_ref(channel_id),
                                           month=label.split()[0])

    # Distinct days across every activity, all time. Worth its own line because
    # the profile below counts days per activity and never adds them up, and
    # because it is the figure that grows every month the job runs.
    line = "You've logged on *{} day{}* in total.".format(
        recap["active_days"], "" if recap["active_days"] == 1 else "s")
    # An activity with no icon yet must not leave a stray leading space, so the
    # pieces are joined rather than formatted into a fixed slot.
    breakdown = "  ".join(
        " ".join(p for p in (ICONS.get(a["activity"], ""),
                             label(a["activity"]),
                             "*{}*".format(a["days"])) if p)
        for a in recap["activities"][:6])
    if breakdown:
        line += "\n" + breakdown

    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": greeting}},
        {"type": "section", "text": {"type": "mrkdwn", "text": line}},
        {"type": "divider"},
    ]


def footer_blocks(channel_id=""):
    """Closing note. Appended last, after the profile, and after any trimming.

    It sits at the end because it is the one thing to do once the message has
    been read, not something to get past on the way in."""
    return [
        {"type": "divider"},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            SELF_SERVE_HINT.format(command=PROFILE_COMMAND,
                                   channel=channel_ref(channel_id))}]},
    ]


def strip_profile_name(blocks, name):
    """Drop the name headline from the profile's opening block.

    The modal needs it -- it opens cold, with nothing above it. The DM has
    already said their name in the greeting two blocks up, so repeating it here
    reads as a template seam. Only the exact headline the modal builds is
    removed, and only when it is the first line; anything else is left alone.
    """
    if not blocks or blocks[0].get("type") != "section":
        return blocks
    first = blocks[0]
    text = (first.get("text") or {}).get("text") or ""
    headline = ":sports_medal: *{}*\n".format(name or "Your profile")
    if not text.startswith(headline):
        return blocks
    out = list(blocks)
    out[0] = dict(first, text=dict(first["text"],
                                   text=text[len(headline):].lstrip("\n")))
    return out


def to_message_blocks(blocks, reserve=0):
    """Modal blocks as a message payload, inside Slack's block ceiling.

    Every block the modal uses -- section, divider, context -- is valid in a
    message, so nothing is rewritten; the list is only shortened when it is too
    long, and never mid-activity if a divider offers a cleaner cut. `reserve`
    holds space for blocks appended afterwards, so a footer added after the
    trim cannot push the message back over the limit."""
    limit = MESSAGE_BLOCK_LIMIT - reserve
    if len(blocks) <= limit:
        return blocks
    kept = list(blocks[:limit - 1])
    while kept and kept[-1].get("type") == "divider":
        kept.pop()
    kept.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                 "_Trimmed to fit Slack's message limit — run the profile "
                 "command for the full view._"}]})
    return kept


def slack_call(token, method, payload):
    """One Slack Web API call, with a retry on the failures worth retrying.

    Returns the parsed body either way. Slack answers 200 with ok=false for
    application errors, so the status code alone never tells you if it worked.
    """
    body = {"ok": False, "error": "not_attempted"}
    for attempt in range(SLACK_RETRIES + 1):
        try:
            response = requests.post(
                SLACK_API.format(method),
                headers={"Authorization": "Bearer {}".format(token),
                         "Content-Type": "application/json; charset=utf-8"},
                json=payload, timeout=30)
        except Exception as error:                       # network, DNS, timeout
            body = {"ok": False, "error": "request_failed: {}".format(error)}
            if attempt < SLACK_RETRIES:
                time.sleep(1 + attempt)
                continue
            return body

        if response.status_code == 429:
            time.sleep(min(int(response.headers.get("Retry-After") or 1), 30))
            continue

        try:
            body = response.json()
        except ValueError:
            return {"ok": False,
                    "error": "bad_response_{}".format(response.status_code)}

        if body.get("ok") or body.get("error") not in SLACK_RETRYABLE:
            return body
        if attempt < SLACK_RETRIES:
            time.sleep(1 + attempt)
    return body


def open_dm(token, user_id):
    """The IM channel id for this person, opening one if it does not exist.

    chat.postMessage does accept a user id in `channel`, but going through
    conversations.open separates "cannot reach this person" -- deactivated,
    a bot, outside the workspace -- from "the message itself was rejected",
    which matters when the run is reporting per-user failures."""
    body = slack_call(token, "conversations.open", {"users": user_id})
    if not body.get("ok"):
        return "", body.get("error") or "conversations.open failed"
    return (body.get("channel") or {}).get("id") or "", ""


def post_dm(token, channel, blocks, text):
    body = slack_call(token, "chat.postMessage",
                      {"channel": channel, "blocks": blocks, "text": text,
                       "unfurl_links": False, "unfurl_media": False})
    if not body.get("ok"):
        return "", body.get("error") or "chat.postMessage failed"
    return body.get("ts") or "", ""


def monthly_recipients(rows):
    """Everyone with something to review, in a stable order.

    A row with no parsable entries in `total` would produce an empty profile,
    so those people are left out rather than sent a message about nothing."""
    people = {}
    for row in rows:
        user_id = str(row.get("id") or "").strip()
        if not user_id or not _numbers(session_list(row)):
            continue
        people.setdefault(user_id, row.get("name") or "")
        if not people[user_id]:
            people[user_id] = row.get("name") or ""
    return sorted(people.items())


# ----------------------------------------------------------------------------- badges
#
# Collectable recognition, worked out from the days a person logged and nothing else --
# no new input, no stored state. KEEP THIS SECTION IDENTICAL in channel_summary.py and
# iprofile/data_profile.py (a Workato step is one file, so it is copied, and a test fails
# if the two drift).
#
# What a badge is NOT: a volume or a rank. Every one is about showing up -- turning up
# day after day, week after week, trying more things -- so someone who walks 3,000 steps
# a day earns the same badges as someone who walks 30,000. (Round numbers of volume are
# the personal milestones, which spotter celebrates; they are deliberately not repeated
# here.) Tiers are separate badges in a family, and a person's profile shows the highest
# of each.
#
#   person = {"days": set of dates logged (any activity),
#             "rows": [{"activity": name, "days": [dates logged]}, ...]}
#
# (family, emoji, [(threshold, name, what it takes), ...]) -- order is the display order.
BADGE_FAMILIES = (
    ("streak", ":fire:", (
        (5, "Five in a Row", "logged on 5 working days in a row"),
        (10, "Two Weeks Strong", "logged on 10 working days in a row"),
        (20, "Month of Momentum", "logged on 20 working days in a row"),
        (50, "Unstoppable", "logged on 50 working days in a row"))),
    ("steady", ":repeat:", (
        (4, "Habit Forming", "logged in 4 weeks in a row"),
        (8, "Eight-Week Rhythm", "logged in 8 weeks in a row"),
        (12, "Quarter Strong", "logged in 12 weeks in a row"),
        (26, "Half-Year Regular", "logged in 26 weeks in a row"))),
    ("perfect", ":white_check_mark:", (
        (1, "Perfect Week", "logged on every working day of a week"),
        (4, "Four Perfect Weeks", "four weeks with every working day logged"),
        (12, "Twelve Perfect Weeks", "twelve weeks with every working day logged"))),
    ("weekend", ":sunny:", (
        (1, "Weekend Warrior", "logged on both Saturday and Sunday"),
        (5, "Weekend Regular", "five weekends logged on both days"))),
    ("allround", ":jigsaw:", (
        (3, "All-Rounder", "3 different activities in one week"),
        (5, "Renaissance", "5 different activities in one week"))),
    ("triple", ":trident:", (
        (1, "Triple Threat", "steps, pushups and plank all in one week"),)),
    ("explorer", ":compass:", (
        (5, "Explorer", "tried 5 different activities"),
        (10, "Adventurer", "tried 10 different activities"),
        (15, "Trailblazer", "tried 15 different activities"))),
    ("month", ":calendar:", (
        (15, "Month Strong", "logged on 15 days in one month"),
        (20, "Full Month", "logged on 20 days in one month"))),
    ("first", ":seedling:", (
        (1, "First Step", "logged for the very first time"),)),
    ("founding", ":star:", (
        (1, "Founding Member", "joined in the channel's first four weeks"),)),
)
FOUNDING_DAYS = 28
TRIPLE = ("step", "pushup", "plank")

BADGES = {}
for _order, (_family, _emoji, _tiers) in enumerate(BADGE_FAMILIES):
    for _tier, (_need, _name, _about) in enumerate(_tiers):
        BADGES["{}_{}".format(_family, _need)] = {
            "id": "{}_{}".format(_family, _need), "family": _family, "emoji": _emoji,
            "need": _need, "name": _name, "about": _about, "tier": _tier,
            "order": _order, "prestige": _tier * 100 + (100 - _order)}


def _monday(day):
    return day - timedelta(days=day.weekday())


def badge_dates(person, today, channel_first=None):
    """{badge id: the day it was earned} for everything this person has earned by `today`.

    A badge is dated to the day the last thing it needed happened -- the Friday that
    completes a Perfect Week, the Sunday that completes a Weekend Warrior -- so it can be
    announced the moment that log is made. "New since last time" is answered from the
    badges the last post stored, not from these dates, so a log made after the last post
    is never missed.
    """
    days = sorted(d for d in person["days"] if d <= today)
    if not days:
        return {}
    earned = {}

    def award(family, need, when):
        key = "{}_{}".format(family, need)
        if key in BADGES and (key not in earned or when < earned[key]):
            earned[key] = when

    def needs(family):
        return [need for need, _name, _about in
                next(t for f, _e, t in BADGE_FAMILIES if f == family)]

    logged = set(days)
    award("first", 1, days[0])
    if channel_first is not None and days[0] <= channel_first + timedelta(days=FOUNDING_DAYS - 1):
        award("founding", 1, days[0])

    # Working days in a row. Weekends are neutral: they neither extend a run nor break it.
    run, day = 0, days[0]
    while day <= today:
        if day.weekday() < 5:
            if day in logged:
                run += 1
                for need in needs("streak"):
                    if run == need:
                        award("streak", need, day)
            else:
                run = 0
        day += timedelta(days=1)

    by_week = {}
    for day in days:
        by_week.setdefault(_monday(day), []).append(day)

    # Weeks in a row with at least one log; a week is a Monday-to-Sunday calendar week.
    run, previous = 0, None
    for monday in sorted(by_week):
        run = run + 1 if previous is not None and monday - previous == timedelta(days=7) else 1
        for need in needs("steady"):
            if run == need:
                award("steady", need, min(by_week[monday]))
        previous = monday

    perfect, weekends = [], []
    for monday in sorted(by_week):
        weekdays = {d.weekday() for d in by_week[monday]}
        if {0, 1, 2, 3, 4} <= weekdays and monday + timedelta(days=4) <= today:
            perfect.append(monday + timedelta(days=4))
        if {5, 6} <= weekdays:
            weekends.append(monday + timedelta(days=6))
    for count, when in enumerate(perfect, start=1):
        for need in needs("perfect"):
            if count == need:
                award("perfect", need, when)
    for count, when in enumerate(weekends, start=1):
        for need in needs("weekend"):
            if count == need:
                award("weekend", need, when)

    # Variety inside one week: how many different activities, and the three that are the
    # channel's headline.
    first_in_week = {}
    first_ever = {}
    for entry in person["rows"]:
        for day in entry["days"]:
            if day > today:
                continue
            seen = first_in_week.setdefault(_monday(day), {})
            if entry["activity"] not in seen or day < seen[entry["activity"]]:
                seen[entry["activity"]] = day
            if entry["activity"] not in first_ever or day < first_ever[entry["activity"]]:
                first_ever[entry["activity"]] = day
    for firsts in first_in_week.values():
        ordered = sorted(firsts.values())
        for need in needs("allround"):
            if len(ordered) >= need:
                award("allround", need, ordered[need - 1])
        if all(a in firsts for a in TRIPLE):
            award("triple", 1, max(firsts[a] for a in TRIPLE))

    ordered = sorted(first_ever.values())
    for need in needs("explorer"):
        if len(ordered) >= need:
            award("explorer", need, ordered[need - 1])

    by_month = {}
    for day in days:
        by_month.setdefault((day.year, day.month), []).append(day)
    for month_days in by_month.values():
        for need in needs("month"):
            if len(month_days) >= need:
                award("month", need, month_days[need - 1])
    return earned


def badge_counts(person, today, channel_first=None):
    """{badge id: how many times it has been earned} for everything earned by `today`.

    A badge that can be won again counts each win: every run of 5 working days is a Five
    in a Row, every flawless week a Perfect Week, every month with 15 days a Month
    Strong. Cumulative tiers count how many times the bar was cleared (Four Perfect Weeks
    is 7 perfect weeks // 4 = once). One-off badges are always 1.
    """
    counts = {badge_id: 1 for badge_id in badge_dates(person, today, channel_first)}
    days = sorted(d for d in person["days"] if d <= today)
    if not counts:
        return counts

    def needs(family):
        return [need for need, _name, _about in
                next(t for f, _e, t in BADGE_FAMILIES if f == family)]

    def put(family, need, times):
        key = "{}_{}".format(family, need)
        if key in counts:
            counts[key] = max(1, times)

    logged = set(days)
    runs = {need: 0 for need in needs("streak")}
    run, day = 0, days[0]
    while day <= today:
        if day.weekday() < 5:
            if day in logged:
                run += 1
                if run in runs:
                    runs[run] += 1
            else:
                run = 0
        day += timedelta(days=1)
    for need, times in runs.items():
        put("streak", need, times)

    by_week = {}
    for day in days:
        by_week.setdefault(_monday(day), []).append(day)
    weeks = {need: 0 for need in needs("steady")}
    run, previous = 0, None
    for monday in sorted(by_week):
        run = run + 1 if previous is not None and monday - previous == timedelta(days=7) else 1
        if run in weeks:
            weeks[run] += 1
        previous = monday
    for need, times in weeks.items():
        put("steady", need, times)

    perfect = weekends = 0
    for monday, week_days in by_week.items():
        weekdays = {d.weekday() for d in week_days}
        if {0, 1, 2, 3, 4} <= weekdays and monday + timedelta(days=4) <= today:
            perfect += 1
        if {5, 6} <= weekdays:
            weekends += 1
    for need in needs("perfect"):
        put("perfect", need, perfect // need)
    for need in needs("weekend"):
        put("weekend", need, weekends // need)

    seen_in_week = {}
    for entry in person["rows"]:
        for day in entry["days"]:
            if day <= today:
                seen_in_week.setdefault(_monday(day), set()).add(entry["activity"])
    for need in needs("allround"):
        put("allround", need, sum(1 for seen in seen_in_week.values() if len(seen) >= need))
    put("triple", 1, sum(1 for seen in seen_in_week.values() if all(a in seen for a in TRIPLE)))

    by_month = {}
    for day in days:
        by_month[(day.year, day.month)] = by_month.get((day.year, day.month), 0) + 1
    for need in needs("month"):
        put("month", need, sum(1 for n in by_month.values() if n >= need))
    return counts


def top_badges(ids):
    """The highest tier of each family among `ids`, in display order."""
    best = {}
    for badge_id in ids:
        badge = BADGES.get(badge_id)
        if badge and (badge["family"] not in best or badge["tier"] > best[badge["family"]]["tier"]):
            best[badge["family"]] = badge
    return sorted(best.values(), key=lambda b: b["order"])


def badge_progress(person, today):
    """Where the families that can be chased stand right now:
    {"streak": live run of working days, "steady": live run of weeks,
     "explorer": activities tried, "month": days logged this calendar month}."""
    days = {d for d in person["days"] if d <= today}
    # a run is live until a working day passes without a log, so today not being
    # logged yet does not end it
    streak, day = 0, today
    while day >= today - timedelta(days=400):
        if day.weekday() < 5:
            if day in days:
                streak += 1
            elif day != today:
                break
        day -= timedelta(days=1)
    weeks, monday = 0, _monday(today)
    in_week = {_monday(d) for d in days}
    if monday not in in_week:
        monday -= timedelta(days=7)
    while monday in in_week:
        weeks += 1
        monday -= timedelta(days=7)
    tried = {e["activity"] for e in person["rows"] if any(d <= today for d in e["days"])}
    month = len([d for d in days if (d.year, d.month) == (today.year, today.month)])
    return {"streak": streak, "steady": weeks, "explorer": len(tried), "month": month}


BADGE_CHASE = {"streak": "more working days in a row", "steady": "more weeks in a row",
               "explorer": "more activities to try", "month": "more days this month"}


def next_badges(person, today, earned, limit=2):
    """[(badge, remaining, phrase)] -- the nearest badges that can be chased, nearest
    first. Only families somebody is partway through: nothing is shown for a run that
    is not going."""
    progress = badge_progress(person, today)
    held = {b["family"]: b["tier"] for b in top_badges(earned)}
    options = []
    for family in BADGE_CHASE:
        value = progress.get(family, 0)
        if value <= 0:
            continue
        ahead = [b for b in BADGES.values()
                 if b["family"] == family and b["need"] > value
                 and b["tier"] > held.get(family, -1)]
        if not ahead:
            continue
        badge = min(ahead, key=lambda b: b["need"])
        options.append((badge["need"] - value, -badge["need"], badge))
    options.sort(key=lambda o: (o[0], o[1]))
    return [(b, remaining, BADGE_CHASE[b["family"]]) for remaining, _n, b in options[:limit]]


# ----------------------------------------------------------- badges, on the profile

def _badge_day(text):
    try:
        return datetime.strptime(str(text or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def badge_person(rows, user_id):
    """The badge engine's view of one person: every day they logged, and the days for
    each activity, read from their rows."""
    person = {"days": set(), "rows": []}
    for row in rows:
        if row.get("id") != user_id:
            continue
        days = [d for d in (_badge_day(x) for x in _dates(row.get("heatmap_dates"))) if d]
        if not days:
            continue
        person["days"].update(days)
        person["rows"].append({"activity": activity_name(row.get("row_type")), "days": days})
    return person


def channel_first_day(rows):
    """The earliest day anyone logged -- what "joined in the first four weeks" is
    measured from."""
    firsts = []
    for row in rows:
        if row.get("leaderboard_optout"):
            continue
        days = [d for d in (_badge_day(x) for x in _dates(row.get("heatmap_dates"))) if d]
        if days:
            firsts.append(min(days))
    return min(firsts) if firsts else None


def badges_for_profile(rows, user_id, today):
    """What the profile shows: the highest badge of each family, how many were earned in
    all, the latest, and the nearest ones to chase. `today` is a date or "YYYY-MM-DD"."""
    if not hasattr(today, "weekday"):
        today = _badge_day(today) or datetime.now(timezone.utc).date()
    person = badge_person(rows, user_id)
    blank = {"earned": [], "count": 0, "latest": None, "next": []}
    if not person["days"]:
        return blank
    first_day = channel_first_day(rows)
    dates = badge_dates(person, today, first_day)
    counts = badge_counts(person, today, first_day)
    top = top_badges(dates)
    latest = max(dates, key=lambda i: (dates[i], BADGES[i]["prestige"])) if dates else None
    return {
        "earned": [{"id": b["id"], "name": b["name"], "emoji": b["emoji"], "about": b["about"],
                    "earned_on": dates[b["id"]].isoformat(),
                    "times": counts.get(b["id"], 1)} for b in top],
        "count": len(dates),
        "latest": ({"id": latest, "name": BADGES[latest]["name"], "about": BADGES[latest]["about"],
                    "earned_on": dates[latest].isoformat()} if latest else None),
        "next": [{"id": b["id"], "name": b["name"], "emoji": b["emoji"],
                  "remaining": remaining, "phrase": phrase}
                 for b, remaining, phrase in next_badges(person, today, dates)],
    }


def badge_blocks(info):
    """The profile's badge section: a line of what has been earned, the latest one with
    what it took, and what is within reach. A profile with none yet says how to start."""
    info = info or {}
    if not info.get("earned"):
        return [{"type": "section", "text": {"type": "mrkdwn", "text":
                 ":medal:  *Badges*\nNone yet \u2014 log on {} working days in a row "
                 "and *{}* is yours.".format(BADGES["streak_5"]["need"], BADGES["streak_5"]["name"])}}]
    # Two columns, one badge a cell: the name (with how many times, when more than once)
    # over what it took. Slack lays fields out in rows of two and allows ten a section.
    cells = []
    for b in info["earned"]:
        times = int(b.get("times") or 1)
        cells.append({"type": "mrkdwn", "text": "{} *{}*{}\n_{}_".format(
            b["emoji"], b["name"], "  \u00d7{}".format(times) if times > 1 else "", b["about"])})
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text":
               ":medal:  *Badges*  \u00b7  {} earned".format(info["count"])}}]
    for start in range(0, len(cells), 10):
        blocks.append({"type": "section", "fields": cells[start:start + 10]})
    notes = []
    latest = info.get("latest")
    if latest:
        when = _badge_day(latest["earned_on"])
        notes.append("Latest: *{}* \u2014 {}{}".format(
            latest["name"], latest["about"],
            " ({} {})".format(when.day, when.strftime("%b")) if when else ""))
    if info.get("next"):
        notes.append("Next: " + "  \u00b7  ".join(
            "{} *{}* \u2014 {} {}".format(n["emoji"], n["name"], n["remaining"], n["phrase"])
            for n in info["next"]))
    if notes:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(notes)}]})
    return blocks


# --------------------------------------------------------------- entry point

def compute_profile(rows, challenge_rows, wanted, user_id, today,
                    user_image_url="", trigger_id="", activity_images=None):
    """The whole profile for one person, from rows already in memory.

    Shared by both modes on purpose. The slash command fetches the rows it
    needs and hands them in; the monthly run fetches the table once and hands
    the same list in for every person. Neither owns the message.
    """
    result = {
        "user_id": user_id, "name": "", "found": False,
        "requested_activity": "all",
        "activities": [], "activity_count": 0, "total_logs": 0,
        "modal_json": "", "views_open_body": "",
        "known_activities": list(wanted),
        "user_image_url": user_image_url,
        "most_active_rank": 0, "most_active_of": 0, "records_held": 0,
        "member_since": "", "days_active": 0,
        "best_streak": 0, "best_streak_activity": "",
        "challenges": {"open": [], "done": 0},
        "challenges_open": 0, "challenges_done": 0,
        "badges": [], "badges_earned": 0, "badge_info": {},
        "trigger_id": trigger_id,
        "activity_images": resolve_activity_images(activity_images),
    }
    for name in ACTIVITIES:
        result[name] = blank(name)

    for name in wanted:
        activity_rows = [r for r in rows if r.get("row_type") == name + "_users"]
        if not activity_rows:
            continue

        records = records_for(activity_rows, user_id)
        ours = [r for r in activity_rows if r.get("id") == user_id]

        stats = summarize(ours[0], today) if ours else blank(name)
        stats["records"] = records

        # Only configured activities get a named object -- the output schema is
        # static. Anything else still reaches the modal via `activities`.
        if name in ACTIVITIES:
            result[name] = stats

        if not stats["found"]:
            continue

        result["activities"].append(stats)
        result["found"] = True
        result["total_logs"] += stats["log_count"]
        if not result["name"]:
            result["name"] = stats["name"]

    result["activity_count"] = len(result["activities"])

    by_name = {s["activity"]: s for s in result["activities"]}
    result["challenges"] = challenge_summary(challenge_rows, user_id, by_name)
    result["challenges_open"] = len(result["challenges"]["open"])
    result["challenges_done"] = result["challenges"]["done"]

    _summarize_profile(result, rows, user_id, today)

    info = badges_for_profile(rows, user_id, today) if user_id else {}
    result["badge_info"] = info
    result["badges"] = (info or {}).get("earned", [])
    result["badges_earned"] = (info or {}).get("count", 0)

    _attach_modal(result, trigger_id)
    return result


def run_profile(input):
    """Slash command mode -- unchanged behaviour, one person, a modal back."""
    token = input["workato_dev_api"]
    user_id = (input.get("user_id") or "").strip()
    activity = (input.get("activity") or "").strip()
    trigger_id = (input.get("trigger_id") or "").strip()
    user_image_url = (input.get("user_image_url") or "").strip()
    activity_images = input.get("activity_image_urls")
    # Same users.info response that supplies user_image_url carries tz_offset.
    today = local_today(input.get("tz_offset"))
    wants_all = activity.lower() in ("", "all")
    requested = "all" if wants_all else activity_name(row_type_for(activity))

    if not user_id:
        result = compute_profile([], [], list(ACTIVITIES), "", today,
                                 user_image_url, trigger_id, activity_images)
        result["requested_activity"] = requested
        result["known_activities"] = list(ACTIVITIES)
        result["activities"] = []
        _attach_modal(result, trigger_id)
        return result

    # First, the person's own rows with no row_type filter. This is a handful of
    # rows and it discovers activities that were added to the table but not yet
    # to ACTIVITIES, so a new one is never silently dropped.
    mine = [
        r for r in fetch_rows(token, {"id": {"$eq": user_id}})
        if str(r.get("row_type") or "").endswith("_users")
        and r.get("plank_duration") is not None
    ]
    discovered = {activity_name(r.get("row_type")) for r in mine}
    wanted = sorted(set(ACTIVITIES) | discovered)

    # Then every participant's rows for those activities, to compare records against.
    rows = [
        r for r in fetch_rows(token, {"row_type": {"$in": [n + "_users" for n in wanted]}})
        if r.get("plank_duration") is not None
    ]

    # One extra query, and only the challenge rows -- the activity fetch above
    # filters to *_users row types and would never see them.
    challenge_rows = fetch_rows(token, {"$and": [
        {"row_type": {"$eq": CHALLENGE_ROW}}, {"id": {"$eq": user_id}}]},
        select=CHALLENGE_FIELDS)

    result = compute_profile(rows, challenge_rows, wanted, user_id, today,
                             user_image_url, trigger_id, activity_images)
    result["requested_activity"] = requested
    return result


def run_monthly(input):
    """Monthly mode -- one consolidated DM per person, the same blocks as the modal.

    The table is read three times for the whole run, not three times per
    person: all activity rows, all challenge rows, and nothing else. Everything
    after that is in memory.
    """
    token = input["workato_dev_api"]
    slack_token = (input.get("slack_token") or "").strip()
    only = parse_user_list(input.get("user_id"))
    dry_run = _truthy(input.get("dry_run"))
    today = local_today(input.get("tz_offset"))
    month = (input.get("month") or "").strip() or previous_month(today)
    channel_id = (input.get("channel_id") or "").strip()

    try:
        start, end, label = month_bounds(month)
    except ValueError:
        start, end, label = month_bounds(previous_month(today))
        month = previous_month(today)

    result = {
        "mode": "monthly",
        "month": month, "month_label": label,
        "month_start": start, "month_end": end,
        "dry_run": dry_run,
        "channel_id": channel_id or REVIEW_CHANNEL_ID,
        "test_mode": bool(only),
        "requested_users": only,
        "candidates": 0, "attempted": 0,
        "sent": 0, "skipped": 0, "failed": 0,
        "results": [], "errors": [],
    }

    if not slack_token and not dry_run:
        result["errors"].append(
            "slack_token is required to send. Pass dry_run=true to render "
            "without posting.")
        return result

    # Everything, once. A per-person fetch would be one full table scan per
    # recipient, and records are computed against the whole population anyway.
    rows = [r for r in fetch_rows(token, {})
            if str(r.get("row_type") or "").endswith("_users")
            and r.get("plank_duration") is not None]
    challenge_rows = fetch_rows(
        token, {"row_type": {"$eq": CHALLENGE_ROW}}, select=CHALLENGE_FIELDS)

    people = monthly_recipients(rows)
    result["candidates"] = len(people)

    # The test field narrows the run to the ids given. An id with no rows is
    # reported rather than silently dropped -- a typo in a test field should be
    # visible, not look like a successful run over nobody.
    if only:
        known = dict(people)
        people = [(uid, known.get(uid, "")) for uid in only]

    if len(people) > MONTHLY_MAX_USERS:
        result["errors"].append(
            "{} recipients exceeds MONTHLY_MAX_USERS ({}); truncated.".format(
                len(people), MONTHLY_MAX_USERS))
        people = people[:MONTHLY_MAX_USERS]

    rows_by_user = {}
    for row in rows:
        rows_by_user.setdefault(str(row.get("id") or ""), []).append(row)
    challenges_by_user = {}
    for row in challenge_rows:
        challenges_by_user.setdefault(str(row.get("id") or ""), []).append(row)

    for index, (user_id, name) in enumerate(people):
        entry = {"user_id": user_id, "name": name, "ok": False, "sent": False,
                 "channel": "", "ts": "", "blocks": 0, "active_days": 0,
                 "lifetime_days": 0, "activities": 0, "error": "",
                 "skipped_reason": ""}

        mine = rows_by_user.get(user_id) or []
        if not mine:
            entry["skipped_reason"] = "no rows for this id"
            result["skipped"] += 1
            result["results"].append(entry)
            continue

        # Did they log anything at all inside the month? Checked off
        # heatmap_dates before anything else is built, because someone who was
        # quiet gets no message and there is no reason to compute their
        # profile. Note this asks whether ANY log falls in the month, not
        # whether their most recent one does -- someone who logged through
        # August and again in September is an active August member.
        month = activity_days(mine, start, end)
        entry["active_days"] = month["active_days"]
        if not month["active_days"]:
            entry["skipped_reason"] = "no activity in " + label
            result["skipped"] += 1
            result["results"].append(entry)
            continue

        # Scoped exactly as the slash command scopes it: the activities this
        # person logs, plus the configured ones, and only the rows belonging to
        # those. Widening it to the whole table would quietly change the "most
        # active of N members" denominator and the DM would stop matching the
        # modal. Same slice in, same blocks out.
        wanted = sorted(set(ACTIVITIES)
                        | {activity_name(r.get("row_type")) for r in mine})
        row_types = {n + "_users" for n in wanted}
        scoped = [r for r in rows if r.get("row_type") in row_types]

        profile = compute_profile(scoped, challenges_by_user.get(user_id) or [],
                                  wanted, user_id, today,
                                  activity_images=input.get("activity_image_urls"))
        if not profile["found"]:
            entry["skipped_reason"] = "nothing logged"
            result["skipped"] += 1
            result["results"].append(entry)
            continue

        entry["activities"] = profile["activity_count"]
        entry["name"] = profile["name"] or name

        # What they are shown is everything they have ever logged. The month
        # window above only decided whether to write to them at all.
        lifetime = activity_days(mine)
        entry["lifetime_days"] = lifetime["active_days"]

        # The modal's blocks, less the name headline the greeting already
        # covers, between the review header and the closing note. The footer is
        # appended after trimming so it survives a long profile.
        body = strip_profile_name(
            json.loads(profile["modal_json"])["blocks"], profile["name"])
        footer = footer_blocks(channel_id)
        if MONTHLY_INCLUDE_RECAP:
            body = review_header_blocks(entry["name"], label, lifetime,
                                        channel_id) + body
        blocks = to_message_blocks(body, reserve=len(footer)) + footer
        entry["blocks"] = len(blocks)

        text = "Your progress at {} so far".format(
            "#" + REVIEW_CHANNEL_NAME)

        result["attempted"] += 1

        if dry_run:
            entry["ok"] = True
            entry["skipped_reason"] = "dry run"
            result["skipped"] += 1
            result["results"].append(entry)
            continue

        channel, error = open_dm(slack_token, user_id)
        if error:
            entry["error"] = error
            result["failed"] += 1
            result["errors"].append("{}: {}".format(user_id, error))
            result["results"].append(entry)
            continue
        entry["channel"] = channel

        ts, error = post_dm(slack_token, channel, blocks, text)
        if error:
            entry["error"] = error
            result["failed"] += 1
            result["errors"].append("{}: {}".format(user_id, error))
        else:
            entry["ok"] = True
            entry["sent"] = True
            entry["ts"] = ts
            result["sent"] += 1

        result["results"].append(entry)

        if SLACK_PAUSE_SECONDS and index < len(people) - 1:
            time.sleep(SLACK_PAUSE_SECONDS)

    return result


def monthly_mode(input):
    """Which mode this call is.

    `mode` decides it when given. Otherwise a bot token is the tell: the slash
    command has a trigger_id and no bot token, the monthly job has a bot token
    and no trigger_id, so the two inputs never look alike by accident.
    """
    mode = str(input.get("mode") or "").strip().lower()
    if mode in ("monthly", "review", "broadcast", "digest"):
        return True
    if mode in ("profile", "slash", "modal"):
        return False
    return bool((input.get("slack_token") or "").strip()
                and not (input.get("trigger_id") or "").strip())


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema

    Two modes, two output schemas -- give the monthly recipe its own Python
    step, since Workato's output schema is static per step.
    """
    return run_monthly(input) if monthly_mode(input) else run_profile(input)


if __name__ == "__main__":
    api_token = os.environ.get("WORKATO_API_TOKEN")
    if not api_token:
        sys.exit("Set WORKATO_API_TOKEN first.")

    args = sys.argv[1:]

    if args and args[0] == "monthly":
        # Dry run unless --send is passed, so nobody DMs the workspace by
        # fat-fingering an argument.
        send = "--send" in args
        rest = [a for a in args[1:] if not a.startswith("--")]
        print(json.dumps(main({
            "mode": "monthly",
            "workato_dev_api": api_token,
            "slack_token": os.environ.get("SLACK_BOT_TOKEN", ""),
            "user_id": rest[0] if rest else "",
            "month": rest[1] if len(rest) > 1 else "",
            "dry_run": not send,
        }), indent=2))
    else:
        print(json.dumps(main({
            "workato_dev_api": api_token,
            "user_id": args[0] if args else "",
            "activity": args[1] if len(args) > 1 else "all",
        }), indent=2))
