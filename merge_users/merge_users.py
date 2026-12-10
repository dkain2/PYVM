"""Move a person's history from their OLD Slack id to their NEW one, for everyone at once.

Run by hand, not a Workato step. Standard library only; it imports spotter.py (same folder) so
streaks, tiers and the table writes are done by Spotter's own code, not a copy of it.

    python3 merge_users.py --members-file slack_members.json          # dry run: changes nothing
    python3 merge_users.py --slack-token-env SLACK_BOT_TOKEN          # dry run, members from Slack
    python3 merge_users.py --members-file ... --apply                 # do it
    python3 merge_users.py --members-file ... --apply --only "Idil Hanhan"    # one person

Needs the table token in the environment (WORKATO_API_TOKEN, or --table-token-env NAME).

AS A WORKATO STEP
  `python3 build_merge_step.py` writes merge_users_step.py: this file with the pieces of Spotter it
  uses inlined, one file to paste into a Python step (inputs/outputs: merge_users_input_schema.json,
  merge_users_output_schema.json). A step is stopped at 90 seconds, so a run works for
  `time_budget` seconds, stops cleanly between steps and says what is left; run it again until
  `finished`. It returns `undo_json`, which puts that run back when passed to a later run.

HOW PEOPLE ARE MATCHED
  The current members (from Slack, or from a file) say who is here now and what their name is.
  A table id is an OLD id when a row's saved name equals a current member's name but the id is
  not theirs. A name shared by two current members, or an old id that is itself a current
  member, is never touched: it is listed as skipped. Names are compared without accents or
  capitals ("İdil Hanhan" = "idil hanhan").

WHAT HAPPENS TO EACH ROW OF AN OLD ID  (every row type; the old row is never deleted)
  A. ONE ROW PER PERSON  -- merged, because boards and totals read them
       activity rows (step_users ... gratitude_users)   sessions, days, totals, bests, streak, tier,
                                                          weekly goals: Spotter's own rules
       game rows (math_*_user, *_memory_user)            best score (then time), games played, last
                                                          score, points, weekly goals
       anything else                                     copied when the new id has none
     The new id has no such row -> a copy is created. It has one -> the two are merged INTO it.
     The old row is then marked inactive: MARKER_COLUMN = "merged_into:<new id>", and
     leaderboard_optout = true, which every board and summary already honours, so the old row
     drops out of them. The old row's own optout is carried to the new row first.
  B. ONE ROW PER EVENT   -- moved in place: weekly goals, daily games, tambola games / players /
       wins, story picks, challenges, event entries. A copy would be counted twice by anything
       that tallies them, so the row's person columns (id / group_id / member_name / name), its
       record_key and any copy of the old id inside `content` are changed to the new id, and
       MARKER_COLUMN = "moved_from:<old id>" says where it came from. Two rows that would land
       on the same record_key (the same goal taken under both ids): the new one is kept and the
       old one is only marked.
  C. SESSIONS (the game in progress) -- only marked; they are throw-away state.
     PROFILE ROW (plank_you_very_much_user, the monthly summary's saved name/email/photo) -- only
     marked, never copied: it holds the old email, and the monthly summary asks Slack afresh
     for anyone with no row.
  D. A row of an unknown type the new id already has: listed as MANUAL and left untouched.
  Rows that only MENTION an old id (leaderboard snapshots, story packs) are listed, not changed:
  their own steps rebuild them.

SAFETY
  Dry run by default. --apply first saves every row it will touch to merge_backups/, re-reads
  each person just before writing, writes the new row before marking the old one, and stops at
  the first failed write. Every step can be run again: a marked old row is never used again and
  a moved row no longer carries the old id. It is safest with the Spotter, iMath, iMemory,
  tambola and weekly-challenge recipes stopped while it runs.
"""

import argparse
import csv
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import time

HERE = os.path.dirname(os.path.abspath(__file__))              # BUILD: removed
sys.path.insert(0, os.path.join(HERE, "..", "spotter"))      # BUILD: removed (spotter's code is inlined)
import spotter  # noqa: E402                                  # BUILD: removed
SPOTTER_NS = vars(spotter)                                    # BUILD: SPOTTER_NS = globals()


class MergeError(Exception):
    """Something the person running this has to fix (a missing token, a Slack error)."""

# A column nothing uses: empty in every row of the table and named by no PYVM step.
MARKER_COLUMN = "data_type"
MARKER_UUID = "df7b78a3-1157-465d-9f9f-b695e2e95f2e"
MARKER_PREFIX = "merged_into:"      # an old row, now inactive
MOVED_PREFIX = "moved_from:"        # an event row that was moved to the new id in place
TABLE_SCHEMA_URL = "https://app.workato.com/api/data_tables/{}"

# Used only if the live schema cannot be read (every column is normally learnt from it).
EXTRA_COLUMNS = {
    MARKER_COLUMN: (MARKER_UUID, "string"),
    "status": ("863a9d40-87a7-49ff-ba40-32858e62cd48", "string"),
    "member_name": ("bc214e7f-c007-4fd7-ac0e-6367b1e4098f", "string"),
    "created_at": ("d0b48b75-2fbf-44db-a36a-cc0a1e46036c", "date"),
    "week_key": ("e9659bdd-c36c-486b-a531-e7b5a38252f6", "string"),
    "slack_channel_id": ("7101072d-867b-4104-a1e4-ef6611adaaa9", "string"),
    "day": ("5cfe9bc1-cc32-4a5b-9cc6-4f6682cb7a4b", "string"),
    "source_ref": ("e530be4a-68dc-4e9a-ad1f-2dbb8af3abf1", "string"),
}
for _name, (_uuid, _kind) in EXTRA_COLUMNS.items():
    spotter.COLUMNS.setdefault(_name, _uuid)
    spotter.COLUMN_TYPES.setdefault(_name, _kind)

ROW_TYPE_KEYWORD = {a["row_type"]: key for key, a in spotter.ACTIVITIES.items()}
PROFILE_ROW = "plank_you_very_much_user"
SLACK_ID = re.compile(r"^[UW][A-Z0-9]{7,}$")
SLACK_API = "https://slack.com/api/"
REPLAY_TS = "merge"          # not a Slack timestamp: never equals a row's last_processed_ts

# --- what kind of row is it? -------------------------------------------------------------
ACTIVITY_TYPES = set(ROW_TYPE_KEYWORD) | {"gratitude_users"}
GAME_USER = re.compile(r"^(math_[a-z]+_((medium|hard|very_hard)_)?user|[a-z]+_memory_user)$")
EVENT_TYPES = {"weekly_accept", "tambola_game", "tambola_player", "tambola_win", "story_pick",
               "challenge", "event_member", "event_entry"}
# Where the person sits in a row. Everything else: `id`.
GROUP_PERSON = {"weekly_accept": ("group_id",), "story_pick": ("group_id",),
                "tambola_game": ("group_id",), "tambola_player": ("group_id",),
                "tambola_win": ("group_id",), "challenge": ("id", "group_id")}
# Columns that name the person, as {column: when the person is in this column}.
NAME_COLUMNS = {"id": ("name",), "group_id": ("member_name",)}
GROUP_NAME_TYPES = ("weekly_accept", "story_pick")      # their `name` is the person in group_id too
STATE, EVENT, SESSION, PROFILE, OTHER = "state", "event", "session", "profile", "other"


def kind_of(row_type):
    """activity | game | profile | session | event | other."""
    row_type = str(row_type or "")
    if row_type in ACTIVITY_TYPES:
        return "activity"
    if GAME_USER.match(row_type):
        return "game"
    if row_type == PROFILE_ROW:
        return PROFILE
    if row_type.endswith("_session"):
        return SESSION
    if row_type.endswith("_daily") or row_type in EVENT_TYPES:
        return EVENT
    return OTHER


# Rows that carry a slack_channel_id belong to the workspace or channel they were written in; an
# id there can be a person's id in ANOTHER workspace, and that one is still live. When set (by
# --row-channel), only rows with no channel or one of these are looked at.
ROW_CHANNELS = set()


def in_scope(row):
    channel = str(row.get("slack_channel_id") or "")
    return not ROW_CHANNELS or not channel or channel in ROW_CHANNELS


def person_columns(row_type):
    return GROUP_PERSON.get(row_type, ("id",))


def belongs(row, uid):
    """Is this row one of `uid`'s?"""
    return any(row.get(col) == uid for col in person_columns(row.get("row_type")))


def load_schema(token, table_id, notes):
    """Every column of the table, by name, from the live schema (read only). Anything not
    already known to spotter.py is added to its column map, so a copy loses nothing. A failure
    is noted, not fatal: the columns Spotter knows are enough for its own rows."""
    request = urllib.request.Request(TABLE_SCHEMA_URL.format(table_id), headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(request, timeout=spotter.HTTP_TIMEOUT) as response:
            schema = json.loads(response.read().decode("utf-8"))["data"]["schema"]
    except Exception as error:                                   # noqa: BLE001
        notes.append("could not read the table schema ({}): only the columns Spotter knows are copied".format(
            type(error).__name__))
        return 0
    for field in schema:
        if field.get("multivalue"):
            continue
        spotter.COLUMNS.setdefault(field["name"], field["field_id"])
        kind = field.get("type")
        spotter.COLUMN_TYPES.setdefault(field["name"], kind if kind in ("integer", "number", "boolean", "date") else "string")
    return len(schema)


# --------------------------------------------------------------------------
# Names and members
# --------------------------------------------------------------------------

def normalize_name(text):
    """'İdil  Hanhan' -> 'idil hanhan': no accents, no capitals, one space between words."""
    text = str(text or "").replace("İ", "i").replace("ı", "i")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().split())


def member_from(raw):
    """One member as {"id", "name", "names", "active"} from a Slack user object or a plain
    {"id", "name"} entry. None when it has no usable id or name (a bot, an empty line)."""
    if not isinstance(raw, dict):
        return None
    profile = raw.get("profile") or {}
    uid = str(raw.get("id") or raw.get("user_id") or "").strip()
    names = [profile.get("real_name"), raw.get("real_name"), raw.get("name"),
             profile.get("display_name"), raw.get("display_name")]
    names = [n for n in names if n and str(n).strip()]
    if not SLACK_ID.match(uid) or not names or raw.get("is_bot") or uid == "USLACKBOT":
        return None
    # The first name is the one Spotter itself saves (real_name over display_name).
    return {"id": uid, "name": str(names[0]).strip(),
            "names": {normalize_name(n) for n in names},
            "active": not raw.get("deleted"),
            "email": str(profile.get("email") or raw.get("email") or "").strip().lower(),
            "photo": photo_of(profile or raw)}


def photo_of(profile):
    """The person's own small profile photo, or '' (Slack's grey stand-in, or anything an email
    should not carry), by the same rule the monthly summary applies when it saves a profile."""
    url = str(profile.get("image_72") or profile.get("image_48") or profile.get("photo") or "").strip()
    stand_in = profile.get("is_custom_image") is False or \
        (profile.get("is_custom_image") is None and ("gravatar.com" in url or "/img/avatars/" in url))
    if stand_in or not url.startswith("https://") or len(url) > 500 or re.search(r'["<>\s]', url):
        return ""
    return url


def members_from_raw(raw):
    """Members from a parsed JSON value: a list, or Slack's {"members": [...]}."""
    raw = raw.get("members", raw) if isinstance(raw, dict) else raw
    return [m for m in (member_from(r) for r in raw) if m]


def load_members_file(path):
    """JSON (a list, or Slack's {"members": [...]}) or CSV with an id column and a name column
    (name, real_name or display_name). A row marked deleted/inactive is not a current member."""
    with open(path, encoding="utf-8-sig") as handle:
        text = handle.read()
    if path.lower().endswith(".csv"):
        raw = list(csv.DictReader(text.splitlines()))
        for row in raw:
            if str(row.get("deleted") or row.get("inactive") or "").strip().lower() in ("1", "true", "yes"):
                row["deleted"] = True
        return members_from_raw(raw)
    return members_from_raw(json.loads(text))


def slack_get(token, method, params):
    url = SLACK_API + method + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(request, timeout=spotter.HTTP_TIMEOUT) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not body.get("ok"):
        raise MergeError("Slack {} failed: {}".format(method, body.get("error")))
    return body


def load_members_slack(token, channel=""):
    """Every workspace member from users.list (needs the users:read scope). With `channel`,
    only those in that channel (conversations.members) count as current; the rest are still
    read, as inactive, so an old account is recognised as old."""
    members, cursor = [], ""
    while True:
        body = slack_get(token, "users.list", {"limit": 500, "cursor": cursor})
        members += [m for m in (member_from(u) for u in body.get("members", [])) if m]
        cursor = (body.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    if channel:
        inside, cursor = set(), ""
        while True:
            body = slack_get(token, "conversations.members",
                             {"channel": channel, "limit": 500, "cursor": cursor})
            inside.update(body.get("members", []))
            cursor = (body.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                break
        for m in members:
            m["active"] = m["active"] and m["id"] in inside
    return members


# --------------------------------------------------------------------------
# Who is old and who is new
# --------------------------------------------------------------------------

def is_marked(row):
    return str(row.get(MARKER_COLUMN) or "").startswith(MARKER_PREFIX)


def person_ids(row):
    """[(slack id, name)] for the people a row belongs to."""
    out = []
    kind = row.get("row_type")
    for col in person_columns(kind):
        uid = str(row.get(col) or "")
        if SLACK_ID.match(uid) and in_scope(row):
            names = [row.get(c) for c in NAME_COLUMNS[col]] if col in NAME_COLUMNS else []
            if col == "group_id" and kind in GROUP_NAME_TYPES:
                names.append(row.get("name"))
            name = next((n for n in names if n), "")
            out.append((uid, name))
    return out


def find_pairs(rows, members):
    """(pairs, skipped). A pair is {"name", "new_id", "old_ids", "old_in_slack"}; skipped is
    [(reason, text)]. Any kind of row can name a person; a row already marked inactive does not.
    """
    current = [m for m in members if m["active"]]
    current_ids = {m["id"] for m in current}
    known_ids = {m["id"] for m in members}

    by_name = {}
    for m in current:
        for n in m["names"]:
            by_name.setdefault(n, set()).add(m["id"])

    seen = {}                                   # table id -> normalized names it was saved under
    for row in rows:
        if is_marked(row):
            continue
        for uid, name in person_ids(row):
            name = normalize_name(name)
            if name:
                seen.setdefault(uid, set()).add(name)

    pairs, skipped = [], []
    old_for = {}
    for uid, names in sorted(seen.items()):
        if uid in current_ids:
            continue
        owners = set()
        for n in names:
            owners |= by_name.get(n, set())
        if len(owners) == 1:
            old_for.setdefault(next(iter(owners)), []).append(uid)
        elif len(owners) > 1:
            skipped.append(("name shared by {} current members".format(len(owners)),
                            "{} ({})".format(sorted(names)[0], uid)))
    by_id = {m["id"]: m for m in current}
    for new_id, olds in sorted(old_for.items(), key=lambda kv: by_id[kv[0]]["name"]):
        pairs.append({"name": by_id[new_id]["name"], "new_id": new_id, "old_ids": sorted(olds),
                      "old_in_slack": [o in known_ids for o in sorted(olds)]})
    return pairs, skipped


# --------------------------------------------------------------------------
# Merging two activity rows (pure)
# --------------------------------------------------------------------------

def join_list(*parts):
    return ",".join(p for p in (str(x or "").strip(",").strip() for x in parts) if p)


def date_union(*blobs):
    days = set()
    for blob in blobs:
        days.update(d for d in spotter.split_dates(blob))
    return sorted(days)[-spotter.HEATMAP_KEEP_DAYS:]


def merge_content(old_raw, new_raw, old_total=0, old_games=0):
    """The `content` of the merged row, or None when either side holds something that is not a
    json object (then the new row's own text is kept and the caller warns).

    Goals taken on under the new id were measured against the new row's small figures (`base`);
    the merged row starts with the old ones, so each base moves up by what the old row held:
    an activity goal by the old running total, a "plays" game goal by the old games played, a
    "score" goal not at all. The same weekly post on both sides keeps the old (the first
    answer). iMath's "pts" (every correct answer ever) adds up.
    """
    old_doc, new_doc = spotter.weekly_document(old_raw), spotter.weekly_document(new_raw)
    if old_doc is None or new_doc is None:
        return None
    entries = {}
    for entry in spotter.weekly_entries(json.dumps({spotter.WEEKLY_KEY: new_doc.get(spotter.WEEKLY_KEY) or []})):
        moved = dict(entry)
        kind = moved.get("kind")
        if kind == "plays":
            moved["base"] = int(moved["base"]) + int(old_games)
        elif kind != "score":
            moved["base"] = int(moved["base"]) + int(old_total)
        entries[moved["post"]] = moved
    for entry in spotter.weekly_entries(json.dumps({spotter.WEEKLY_KEY: old_doc.get(spotter.WEEKLY_KEY) or []})):
        entries[entry["post"]] = entry
    ordered = sorted(entries.values(), key=lambda e: (e["from"], e["post"]))

    document = dict(new_doc)
    document.update(old_doc)
    document[spotter.WEEKLY_KEY] = ordered[-spotter.WEEKLY_KEEP:]
    accepted_o, cleared_o = spotter.weekly_counts(old_raw)
    accepted_n, cleared_n = spotter.weekly_counts(new_raw)
    if accepted_o + accepted_n or cleared_o + cleared_n:
        document[spotter.WEEKLY_COUNTS_KEY] = {"accepted": accepted_o + accepted_n,
                                               "cleared": cleared_o + cleared_n}
    if "pts" in old_doc or "pts" in new_doc:
        document["pts"] = as_int(old_doc.get("pts")) + as_int(new_doc.get("pts"))
    if not document.get(spotter.WEEKLY_KEY):
        document.pop(spotter.WEEKLY_KEY, None)
    return json.dumps(document, separators=(",", ":")) if document else ""


def replay_streak(base, other, keyword):
    """The streak after the days of `other` that `base` does not have are played onto `base`,
    through Spotter's own classify() and next_row(), so a gap, a weekend or a freeze credit is
    judged exactly as it would have been for one person. Returns the streak columns."""
    working = {k: base.get(k) for k in ("heatmap_dates", "updated_at", "current_streak",
                                        "longest_streak", "freeze_credits", "daily_post_count",
                                        "plank_tier", "total", "current_value", "total_planks",
                                        "week_count", "personal_best_single_set", "plank_duration",
                                        "direct_grant_count", "max_of_this_set", "golden_dates",
                                        "last_golden_date", "last_processed_ts")}
    have = set(spotter.split_dates(base.get("heatmap_dates")))
    days = sorted(d for d in (spotter.as_date(x) for x in spotter.split_dates(other.get("heatmap_dates")))
                  if d and d.isoformat() not in have)
    tier = base.get("plank_tier") or ""
    ctx = {"keyword": keyword, "row_type": base.get("row_type"), "user_id": "", "user_name": "",
           "count": 0, "max_of_this_set": 0, "new_tier": tier, "message_ts": REPLAY_TS, "source": ""}
    for day in days:
        event = spotter.classify(working, 0, REPLAY_TS, day, tier)
        step = dict(ctx)
        step["today"] = day
        written = spotter.next_row(working, event, step)
        working.update({k: written[k] for k in ("heatmap_dates", "updated_at", "current_streak",
                                                "longest_streak", "freeze_credits", "daily_post_count")
                        if k in written})
        working["last_processed_ts"] = ""
    return {k: working.get(k) for k in ("current_streak", "longest_streak", "updated_at",
                                        "freeze_credits", "daily_post_count")}


def as_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def merge_rows(old, new, keyword):
    """The columns of the NEW row to write so that it holds both histories.

    The earlier row (by last update) is the base the other is played onto; the later row
    supplies "today" figures (current_value, max_of_this_set, daily_post_count). Returns
    (fields, warnings). `fields` holds only columns that change.
    """
    warnings = []
    old_last, new_last = spotter.as_date(old.get("updated_at")), spotter.as_date(new.get("updated_at"))
    old_first = spotter.as_date(old.get("first_seen")) or old_last
    new_first = spotter.as_date(new.get("first_seen")) or new_last
    old_when, new_when = old_last or old_first, new_last or new_first
    old_is_earlier = old_when is None or new_when is None or old_when <= new_when
    base, other = (old, new) if old_is_earlier else (new, old)

    old_lists_first = old_first is None or new_first is None or old_first <= new_first
    sessions_first, sessions_second = (old, new) if old_lists_first else (new, old)
    total_text = join_list(sessions_first.get("total"), sessions_second.get("total"))

    streak = replay_streak(base, other, keyword)
    longest = max(as_int(old.get("longest_streak")), as_int(new.get("longest_streak")),
                  as_int(streak.get("longest_streak")))
    dates = [d for d in (old_first, new_first) if d]
    updates = [d for d in (old_last, new_last, spotter.as_date(streak.get("updated_at"))) if d]
    golden = date_union(old.get("golden_dates"), new.get("golden_dates"))
    golden_last = [d for d in (spotter.as_date(old.get("last_golden_date")),
                               spotter.as_date(new.get("last_golden_date"))) if d]

    sessions = spotter.split_numbers(total_text)
    last_count = int(sessions[-1]) if sessions else 0
    prior_text = ",".join(str(spotter.tidy(x)) for x in sessions[:-1])
    tier = spotter.tier_for(keyword, spotter.tier_value({"total": prior_text}, last_count))

    credits = as_int(old.get("freeze_credits"))
    if tier != spotter.RENAMED_TIERS.get(str(old.get("plank_tier") or ""), str(old.get("plank_tier") or "")):
        credits = 1                      # a tier change grants one, as Spotter does

    old_sum = int(sum(spotter.split_numbers(old.get("total"))))
    weekly = merge_content(old.get("content"), new.get("content"), old_sum, 0)
    if weekly is None:
        warnings.append("weekly goals column is not json on one side: the new row's was kept")

    fields = {
        "total": total_text,
        "heatmap_dates": ",".join(date_union(old.get("heatmap_dates"), new.get("heatmap_dates"))),
        "direct_grant_count": as_int(old.get("direct_grant_count")) + as_int(new.get("direct_grant_count")),
        "total_planks": as_int(old.get("total_planks")) + as_int(new.get("total_planks")),
        "week_count": as_int(old.get("week_count")) + as_int(new.get("week_count")),
        "personal_best_single_set": max(as_int(old.get("personal_best_single_set")),
                                        as_int(new.get("personal_best_single_set"))),
        "plank_duration": max(as_int(old.get("plank_duration")), as_int(new.get("plank_duration"))),
        "plank_tier": tier,
        "freeze_credits": credits,
        "current_streak": as_int(streak.get("current_streak")),
        "longest_streak": longest,
        "daily_post_count": as_int(streak.get("daily_post_count")) or as_int(other.get("daily_post_count")),
        "leaderboard_optout": bool(old.get("leaderboard_optout") or new.get("leaderboard_optout")),
        "is_private": bool(old.get("is_private") or new.get("is_private")),
    }
    if dates:
        fields["first_seen"] = min(dates).isoformat()
    if updates:
        fields["updated_at"] = max(updates).isoformat()
    if golden:
        fields["golden_dates"] = ",".join(golden)
    if golden_last:
        fields["last_golden_date"] = max(golden_last).isoformat()
    if weekly is not None and weekly:
        fields["content"] = weekly
    return fields, warnings


def merge_game_rows(old, new):
    """The columns of the NEW game row (iMath, iMemory, iMatch) to write so it holds both.

    A game row keeps the best score (higher wins, then the lower time), the time of that run
    (`total`, seconds as text), the games played (`total_planks`) and the last score
    (`current_value`). Returns (fields, warnings).
    """
    warnings = []

    def run(row):
        score = as_int(row.get("personal_best_single_set"))
        try:
            secs = float(row.get("total") or 0)
        except (TypeError, ValueError):
            secs = 0.0
        return score, secs

    (old_score, old_secs), (new_score, new_secs) = run(old), run(new)
    new_is_better = new_score > old_score or (new_score == old_score and new_score > 0
                                              and 0 < new_secs < old_secs)
    best_score, best_secs = (new_score, new_secs) if new_is_better or not old_score else (old_score, old_secs)
    if not new_score and old_score:
        best_score, best_secs = old_score, old_secs

    old_last, new_last = spotter.as_date(old.get("updated_at")), spotter.as_date(new.get("updated_at"))
    old_when, new_when = old_last or spotter.as_date(old.get("first_seen")), new_last or spotter.as_date(new.get("first_seen"))
    newer = new if (old_when is None or new_when is None or new_when >= old_when) else old
    firsts = [d for d in (spotter.as_date(old.get("first_seen")), spotter.as_date(new.get("first_seen"))) if d]
    lasts = [d for d in (old_last, new_last) if d]

    old_games = as_int(old.get("total_planks"))
    content = merge_content(old.get("content"), new.get("content"), 0, old_games)
    if content is None:
        warnings.append("content column is not json on one side: the new row's was kept")
    fields = {
        "personal_best_single_set": best_score,
        "total": "{:.1f}".format(best_secs),
        "total_planks": old_games + as_int(new.get("total_planks")),
        "current_value": str(newer.get("current_value") if newer.get("current_value") not in (None, "") else ""),
        "leaderboard_optout": bool(old.get("leaderboard_optout") or new.get("leaderboard_optout")),
    }
    if firsts:
        fields["first_seen"] = min(firsts).isoformat()
    if lasts:
        fields["updated_at"] = max(lasts).isoformat()
    if content:
        fields["content"] = content
    return fields, warnings


def raw_total(row):
    """The `total` column as stored. The table reader joins `total` with the columns Spotter
    spreads a long session list over (plank_photo, current_weight, ...); on a row where those
    columns hold something else (a photo, a weight list) that join is wrong, so it is undone."""
    total = str(row.get("total") or "")
    if kind_of(row.get("row_type")) in ("activity", "game"):
        return total
    extra = ",".join(str(row.get(c) or "") for c in spotter.TOTAL_COLUMNS[1:] if str(row.get(c) or "").strip())
    if extra and total.endswith("," + extra):
        return total[:-len(extra) - 1]
    return total


def copy_fields(old, new_id, new_name, old_id):
    """A copy of an old row for the new id: every column it holds, id and name replaced, and
    the old id replaced by the new one inside record_key."""
    kind = old.get("row_type")
    overflow = set(spotter.TOTAL_COLUMNS[1:])          # the rest of the session list: part of `total`
    fields = {}
    for column in spotter.COLUMNS:
        value = old.get(column)
        if column in (MARKER_COLUMN, "total") or value in (None, "") or isinstance(value, list):
            continue
        if column in overflow and kind_of(kind) in ("activity", "game"):
            continue
        fields[column] = value
    if old.get("total") not in (None, ""):
        fields["total"] = raw_total(old)
    if old.get("leaderboard_optout") is not None:
        fields["leaderboard_optout"] = bool(old.get("leaderboard_optout"))
    fields["record_key"] = str(old.get("record_key") or "").replace(old_id, new_id)
    fields["id"] = new_id
    if old.get("name"):
        fields["name"] = new_name
    return fields


def move_fields(row, old_id, new_id, new_name):
    """The columns of an event row that change when it moves, in place, to the new id."""
    fields = {}
    for column in person_columns(row.get("row_type")):
        if row.get(column) == old_id:
            fields[column] = new_id
            for name_column in NAME_COLUMNS.get(column, ()):
                if row.get(name_column):
                    fields[name_column] = new_name
            if column == "group_id" and row.get("row_type") in GROUP_NAME_TYPES and row.get("name"):
                fields["name"] = new_name
    if old_id in str(row.get("record_key") or ""):
        fields["record_key"] = str(row["record_key"]).replace(old_id, new_id)
    if old_id in str(row.get("content") or ""):
        fields["content"] = str(row["content"]).replace(old_id, new_id)
    fields[MARKER_COLUMN] = MOVED_PREFIX + old_id
    return fields


# --------------------------------------------------------------------------
# The plan for one person
# --------------------------------------------------------------------------

def plan_person(pair, old_id, rows_by_old, rows_by_new):
    """What to do for one old id -> new id: (steps, left_alone, warnings).

    A step is {"do": merge | copy | move | mark | manual, "kind", "type", "old": row,
    "new": row | None, "fields": {...}, "note"}. Order: state rows first, then moves, then marks.
    """
    steps, warnings = [], []
    new_id, new_name = pair["new_id"], pair["name"]
    new_rows = [r for r in rows_by_new if belongs(r, new_id)]
    new_keys = {r.get("record_key") for r in rows_by_new}

    def new_row_of(row_type):
        return next((r for r in new_rows if r.get("row_type") == row_type and r.get("id") == new_id), None)

    def count(row):
        return len(spotter.split_numbers(row.get("total")))

    for old in rows_by_old:
        if is_marked(old) or not belongs(old, old_id) or not in_scope(old):
            continue
        row_type = old.get("row_type")
        kind = kind_of(row_type)
        base = {"type": row_type, "kind": kind, "old": old, "new": None, "fields": {}, "note": ""}
        if kind == "activity":
            new = new_row_of(row_type)
            if new is None:
                steps.append(dict(base, do="copy", fields=copy_fields(old, new_id, new_name, old_id),
                                  note="{} sessions".format(count(old))))
            else:
                fields, warn = merge_rows(old, new, ROW_TYPE_KEYWORD.get(row_type))
                warnings += ["{}: {}".format(row_type, w) for w in warn]
                steps.append(dict(base, do="merge", new=new, fields=fields,
                                  note="{} + {} sessions -> {}".format(count(old), count(new), count(fields))))
        elif kind == "game":
            new = new_row_of(row_type)
            if new is None:
                steps.append(dict(base, do="copy", fields=copy_fields(old, new_id, new_name, old_id),
                                  note="{} games".format(as_int(old.get("total_planks")))))
            else:
                fields, warn = merge_game_rows(old, new)
                warnings += ["{}: {}".format(row_type, w) for w in warn]
                steps.append(dict(base, do="merge", new=new, fields=fields,
                                  note="{} + {} games, best {}".format(
                                      as_int(old.get("total_planks")), as_int(new.get("total_planks")),
                                      fields["personal_best_single_set"])))
        elif kind == SESSION:
            steps.append(dict(base, do="mark", note="throw-away game state"))
        elif kind == EVENT:
            moved = move_fields(old, old_id, new_id, new_name)
            target = moved.get("record_key", old.get("record_key"))
            if target != old.get("record_key") and target in new_keys:
                steps.append(dict(base, do="mark", note="the new id already has it: kept the new one"))
            else:
                steps.append(dict(base, do="move", fields=moved, note=str(old.get("week_key") or old.get("day") or old.get("grant_type") or "")))
        elif kind == PROFILE:
            # Not copied: it holds the OLD email, and the monthly summary asks Slack only about
            # people with no profile row, so a copy would keep that address for good. With none,
            # it asks Slack about the new id and saves what Slack says now.
            steps.append(dict(base, do="mark", note="not copied: the monthly summary asks Slack again for the new id"))
        else:                                    # any row type this script does not know
            new = new_row_of(row_type)
            if new is None and len(raw_total(old)) > spotter.COLUMN_CHUNK:
                steps.append(dict(base, do="manual", note="its text is too long to copy safely"))
            elif new is None:
                steps.append(dict(base, do="copy", fields=copy_fields(old, new_id, new_name, old_id),
                                  note="copied as it is"))
            else:
                steps.append(dict(base, do="manual", note="both ids have one and this row type has no merge rule"))
    order = {"merge": 0, "copy": 0, "move": 1, "mark": 2, "manual": 3}
    steps.sort(key=lambda step: order[step["do"]])
    return steps, warnings


def other_mentions(rows, old_id, handled_ids):
    """Rows that merely MENTION the old id somewhere (leaderboard snapshots, story packs):
    {row_type: count}. They are rebuilt by their own steps and are not changed here."""
    found = {}
    for row in rows:
        if row.get("$record_id") in handled_ids:
            continue
        if any(isinstance(v, str) and old_id in v for k, v in row.items() if not k.startswith("$")):
            found[row.get("row_type")] = found.get(row.get("row_type"), 0) + 1
    return found


def mark_fields(new_id, state):
    fields = {MARKER_COLUMN: MARKER_PREFIX + new_id}
    if state:
        fields["leaderboard_optout"] = True      # what every board and summary already skips
    return fields


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------

# What finding people needs: nothing heavy, so the whole table reads in a few pages.
DISCOVERY_COLUMNS = ["record_key", "row_type", "id", "group_id", "name", "member_name",
                     "slack_channel_id", MARKER_COLUMN]


class MergeTable(spotter.Table):
    """spotter.Table plus the one thing Spotter never needs: removing a row (undo only)."""

    def delete(self, record_id):
        body, error = spotter._send_json(spotter.TABLE_RECORD_URL.format(record_id), self.headers, {}, "DELETE")
        if error:
            self.errors.append("table.delete " + error)
            return False
        return True


def point_at_table(table_id):
    """Aim spotter's table code at another table (the production one, say)."""
    base = "https://data-tables.workato.com/api/v1/tables/{}".format(table_id)
    SPOTTER_NS["TABLE_ID"] = table_id
    SPOTTER_NS["TABLE_QUERY_URL"] = base + "/query"
    SPOTTER_NS["TABLE_RECORDS_URL"] = base + "/records"
    SPOTTER_NS["TABLE_RECORD_URL"] = base + "/records/{}"


def read_person_rows(table, uid):
    """Every row that carries `uid` as id or group_id (read fresh, all columns)."""
    rows = table.query({"id": {"$eq": uid}}, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the rows of " + uid)
    more = table.query({"group_id": {"$eq": uid}}, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the rows of " + uid)
    seen = {r["$record_id"] for r in rows}
    return rows + [r for r in more if r["$record_id"] not in seen]


# Row types of the Workato governance reports that share the table: no Slack people in them, and
# they are most of its rows. Leaving them out takes the read from ~13 pages to ~4 (a page is 200
# rows and 3-4 seconds), which matters in a step that is stopped at 90 seconds.
NOISE_ROW_TYPES = ("workato_recipe", "recipe_security", "workato_projects", "member", "puzzle_member",
                   "puzzle_thread", "puzzle_round", "puzzle_game", "puzzle_team", "group_member",
                   "group_project_grant", "project_role", "environment_role", "user_group")


def read_everything(table, select=None, skip=()):
    where = {"$and": [{"row_type": {"$ne": t}} for t in skip]} if skip else {"row_type": {"$ne": "zz_none"}}
    rows = table.query(where, select=select, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the table: " + "; ".join(table.errors[-2:]))
    return rows


def plan_light(pair, old_id, rows):
    """The same decisions as plan_person, made from the slim discovery rows alone (no extra
    reads), for a dry run over many people. Merge figures are not worked out."""
    new_id = pair["new_id"]
    have = {(r.get("row_type")) for r in rows if r.get("id") == new_id}
    keys = {r.get("record_key") for r in rows if belongs(r, new_id)}
    steps = []
    for old in rows:
        if is_marked(old) or not belongs(old, old_id) or not in_scope(old):
            continue
        row_type, kind = old.get("row_type"), kind_of(old.get("row_type"))
        step = {"type": row_type, "kind": kind, "old": old, "new": None, "fields": {}, "note": ""}
        if kind in ("activity", "game"):
            step["do"] = "merge" if row_type in have else "copy"
        elif kind in (SESSION, PROFILE):
            step["do"] = "mark"
        elif kind == EVENT:
            target = str(old.get("record_key") or "").replace(old_id, new_id)
            step["do"] = "mark" if target != old.get("record_key") and target in keys else "move"
        elif row_type not in have:
            step["do"] = "copy"
        else:
            step["do"] = "manual"
        steps.append(step)
    order = {"merge": 0, "copy": 0, "move": 1, "mark": 2, "manual": 3}
    steps.sort(key=lambda step: order[step["do"]])
    return steps


def undo_for(step, new_id, parts_after=1):
    """What puts a step back: a restore of the columns it changed, or the removal of a row it
    made. Built from the rows as they were read, before the write."""
    do = step["do"]
    if do == "copy":
        return {"op": "delete", "row_type": step["type"], "record_key": step["fields"].get("record_key")}
    row = step["new"] if do == "merge" else step["old"]
    columns = list(step["fields"]) if do in ("merge", "move") else [MARKER_COLUMN, "leaderboard_optout"]
    parts = max(int(row.get("_total_parts") or 1), parts_after)
    return {"op": "update", "row_type": step["type"], "record_id": row["$record_id"],
            "restore": {c: row.get(c) for c in columns}, "parts": parts}


def apply_person(table, pair, old_id, steps, undo, deadline=None, backup=None):
    """Write one person. For each step the new row is written before the old one is marked, and
    the clock is looked at only BETWEEN steps, so a step is never left half done.

    Returns (errors, paused, done): errors empty on success; paused is True when the deadline
    came first (run it again, it carries on); done is the steps that were completed.
    """
    touched = [s["old"] for s in steps] + [s["new"] for s in steps if s["new"]]
    if backup and touched:
        backup(pair, old_id, touched)
    new_id = pair["new_id"]
    done = []
    for step in steps:
        if step["do"] == "manual":
            continue
        if deadline and time.time() > deadline:
            return [], True, done
        old_row, do = step["old"], step["do"]
        state = step["kind"] in ("activity", "game", "other")
        parts_after = len(spotter.split_sessions(step["fields"].get("total"))[0]) if "total" in step["fields"] else 1
        op = undo_for(step, new_id, parts_after) if do != "mark" else None
        if do == "merge":
            ok = table.update(step["new"]["$record_id"], dict(step["fields"]),
                              parts_before=int(step["new"].get("_total_parts") or 1))
        elif do == "copy":
            ok = table.create(dict(step["fields"]))
        elif do == "move":
            ok = table.update(old_row["$record_id"], dict(step["fields"]),
                              parts_before=int(old_row.get("_total_parts") or 1))
        else:
            ok = True
        if not ok:
            return ["{} {}: write failed ({})".format(step["type"], do, table.errors[-1:])], False, done
        if op:
            undo.append(op)
        if do in ("merge", "copy", "mark"):
            mark_op = {"op": "update", "row_type": step["type"], "record_id": old_row["$record_id"],
                       "restore": {MARKER_COLUMN: old_row.get(MARKER_COLUMN),
                                   "leaderboard_optout": old_row.get("leaderboard_optout")},
                       "parts": 1}
            if not table.update(old_row["$record_id"], mark_fields(new_id, state and do != "mark"),
                                parts_before=int(old_row.get("_total_parts") or 1)):
                return ["{}: new row saved but the old row could NOT be marked ({}). Mark it by hand "
                        "({} = {}{}) before running again, or it will be merged twice.".format(
                            step["type"], table.errors[-1:], MARKER_COLUMN, MARKER_PREFIX, new_id)], False, done
            undo.append(mark_op)
        done.append(step)
    return [], False, done


def run_undo(table, ops, deadline=None):
    """Put back what an earlier run did, newest first. Returns (done, left): `left` are the ops
    not reached (deadline) or that failed; feed them back in to carry on."""
    left = list(ops)
    done = 0
    while left:
        if deadline and time.time() > deadline:
            break
        op = left[-1]
        if op.get("op") == "delete":
            found = table.query({"record_key": {"$eq": op.get("record_key")}}, limit=5)
            if table.read_failed:
                break
            ok = all(table.delete(r["$record_id"]) for r in found if r.get("row_type") == op.get("row_type"))
        else:
            ok = table.update(op["record_id"], dict(op.get("restore") or {}), parts_before=int(op.get("parts") or 1))
        if not ok:
            break
        left.pop()
        done += 1
    return done, left


# --------------------------------------------------------------------------
# Emails: one saved profile row per person, kept right
# --------------------------------------------------------------------------
#
# OPT-IN (sync_emails = yes). Spotter itself saves each person's email on the row they log (its
# `save_email` switch); this is something else: the MONTHLY SUMMARY's own saved profile rows.
#
# The monthly summary keeps each person's Slack name, email and photo in a row of the table
# (row_type plank_you_very_much_user; id, name, total = the email, plank_photo, updated_at) and
# asks Slack only about people with no row. It never refreshes one, so an address that changed
# (the merge moved people from udemy.com to coursera) stays wrong until the row is deleted.
# This brings every current member's row in line with what Slack says now.

PROFILE_SELECT = ["record_key", "row_type", "id", "name", "total", "plank_photo", "updated_at", MARKER_COLUMN]


def plan_emails(table, members, only="", today=""):
    """The profile-row changes that make the table agree with Slack: [{"do": create | update,
    "name", "was", "email", "fields", "row"}], plus {"unchanged": n, "missing": n}."""
    rows = table.query({"row_type": {"$eq": PROFILE_ROW}}, select=PROFILE_SELECT, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the saved profiles")
    saved = {}
    for row in rows:
        if not is_marked(row) and row.get("id"):
            saved.setdefault(row["id"], row)
    changes, unchanged, missing = [], 0, 0
    for member in members:
        if not member["active"] or (only and normalize_name(member["name"]) != normalize_name(only)):
            continue
        email = member.get("email") or ""
        if not email:
            missing += 1
            continue
        row = saved.get(member["id"])
        if row is None:
            fields = {"record_key": "{}_{}".format(PROFILE_ROW, member["id"]), "row_type": PROFILE_ROW,
                      "id": member["id"], "name": member["name"], "total": email, "updated_at": today}
            if member.get("photo"):
                fields["plank_photo"] = member["photo"]
            changes.append({"do": "create", "name": member["name"], "was": "", "email": email, "fields": fields, "row": None})
            continue
        was = raw_total(row).strip().lower()
        if was == email:
            unchanged += 1
            continue
        fields = {"total": email, "updated_at": today}
        if member.get("photo") and not str(row.get("plank_photo") or "").strip():
            fields["plank_photo"] = member["photo"]
        changes.append({"do": "update", "name": member["name"], "was": was, "email": email, "fields": fields, "row": row})
    return changes, {"unchanged": unchanged, "missing": missing}


def apply_emails(table, changes, undo, deadline=None):
    """Write the profile changes, one call each. Returns (done, errors); done is how many were
    written, and fewer than len(changes) with no error means the deadline came first."""
    done = 0
    for change in changes:
        if deadline and time.time() > deadline:
            break
        row = change["row"]
        if change["do"] == "create":
            ok = table.create(dict(change["fields"]))
            op = {"op": "delete", "row_type": PROFILE_ROW, "record_key": change["fields"]["record_key"]}
        else:
            # parts_before=1: the reader joins the email and the photo column into one text, and
            # asking the writer to clear "the rest" would wipe the photo.
            ok = table.update(row["$record_id"], dict(change["fields"]), parts_before=1)
            op = {"op": "update", "row_type": PROFILE_ROW, "record_id": row["$record_id"], "parts": 1,
                  "restore": {c: (raw_total(row) if c == "total" else row.get(c)) for c in change["fields"]}}
        if not ok:
            return done, ["profile {} for {}: write failed ({})".format(change["do"], change["name"], table.errors[-1:])]
        undo.append(op)
        done += 1
    return done, []


# --------------------------------------------------------------------------
# One run: find the people, plan, and (with apply) write -- shared by the command line and Workato
# --------------------------------------------------------------------------

ORDER = ["merge", "copy", "move", "mark", "manual"]


def describe(pair, old_id, steps, mentions, warnings, detailed=True):
    lines = ["{}   {} -> {}".format(pair["name"], old_id, pair["new_id"])]
    groups = {}
    for s in steps:
        groups.setdefault((s["do"], s["type"]), []).append(s["note"])
    for (do, row_type), notes in sorted(groups.items(), key=lambda kv: (ORDER.index(kv[0][0]), kv[0][1])):
        shown = [n for n in notes if n]
        text = "; ".join(shown) if len(shown) <= 2 else "{} ... {}".format(shown[0], shown[-1])
        lines.append("    {:6s} {:28s} x{:<3d} {}".format(do, row_type, len(notes), text))
    channels = sorted({str(s["old"].get("slack_channel_id")) for s in steps if s["old"].get("slack_channel_id")})
    if channels:
        lines.append("    rows written in channel(s): " + ", ".join(channels))
    if not steps:
        lines.append("    (nothing to move)")
    if mentions:
        lines.append("    only mentioned in (left as they are): " + ", ".join(
            "{} x{}".format(k, v) for k, v in sorted(mentions.items())))
    for w in warnings:
        lines.append("    WARNING " + w)
    return lines


def run_merge(table, members, apply=False, only="", row_channels=(), deadline=None,
              scan_mentions=False, backup=None, skip_row_types=NOISE_ROW_TYPES,
              sync_emails=False, today=""):
    """Everything one run does. Returns a dict:

      lines      the per-person report            counts     {merge, copy, move, mark, manual}
      people     people with an old id           finished   people whose rows are all done
      remaining  names still to do (deadline)    skipped    [(reason, text)]
      failures   what stopped the run            undo       [op, ...] to put this run back
      notes      anything worth saying
    """
    ROW_CHANNELS.clear()
    ROW_CHANNELS.update(c for c in row_channels if c)
    rows = read_everything(table, None if scan_mentions else DISCOVERY_COLUMNS,
                           () if scan_mentions else tuple(skip_row_types))
    pairs, skipped = find_pairs(rows, members)
    if only:
        pairs = [p for p in pairs if normalize_name(p["name"]) == normalize_name(only)]
    result = {"lines": [], "counts": {k: 0 for k in ORDER}, "people": len(pairs), "finished": 0,
              "remaining": [], "skipped": skipped, "failures": [], "undo": [], "notes": [],
              "emails": {"create": 0, "update": 0, "unchanged": 0, "missing": 0, "left": 0}}
    detailed = apply or bool(only)           # full rows are read for each person only when they matter
    for index, pair in enumerate(pairs):
        if apply and deadline and time.time() > deadline:
            result["remaining"] = [p["name"] for p in pairs[index:]]
            break
        complete = True
        new_rows = read_person_rows(table, pair["new_id"]) if detailed else rows
        for old_id, known in zip(pair["old_ids"], pair["old_in_slack"]):
            if detailed:
                old_rows = read_person_rows(table, old_id)
                steps, warnings = plan_person(pair, old_id, old_rows, new_rows)
                mentions = other_mentions(rows, old_id, {r["$record_id"] for r in old_rows}) if scan_mentions else {}
            else:
                steps, warnings, mentions = plan_light(pair, old_id, rows), [], {}
            result["lines"] += describe(pair, old_id, steps, mentions, warnings, detailed)
            if not known:
                result["lines"].append("    note: the old id is not in the Slack list (matched on the name only)")
            if apply and steps:
                errors, paused, done = apply_person(table, pair, old_id, steps, result["undo"], deadline, backup)
                for s in done:
                    result["counts"][s["do"]] += 1
                result["counts"]["manual"] += sum(1 for s in steps if s["do"] == "manual")
                if errors:
                    result["failures"] = errors
                    result["lines"] += ["    FAILED " + e for e in errors]
                    result["remaining"] = [p["name"] for p in pairs[index:]]
                    return result
                if paused:
                    complete = False
                    result["lines"].append("    paused: out of time, run again to carry on")
                    break
                new_rows = read_person_rows(table, pair["new_id"])      # the next old id merges onto this
            else:
                for s in steps:
                    result["counts"][s["do"]] += 1
            result["lines"].append("")
        if apply and not complete:
            result["remaining"] = [p["name"] for p in pairs[index:]]
            break
        result["finished"] += 1
    if sync_emails and not result["remaining"] and not result["failures"]:
        email_stage(table, members, only, apply, deadline, result, today or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    return result


def email_stage(table, members, only, apply, deadline, result, today):
    """Bring the saved profile rows' emails in line with Slack (see plan_emails)."""
    changes, counts = plan_emails(table, members, only, today)
    stats = result["emails"]
    stats["unchanged"], stats["missing"] = counts["unchanged"], counts["missing"]
    if counts["missing"] and not counts["unchanged"] and not changes:
        result["notes"].append("Slack gave no email address for anyone: the token needs the users:read.email scope "
                               "(or members_json needs an email for each person)")
    done = len(changes)
    if apply:
        done, errors = apply_emails(table, changes, result["undo"], deadline)
        if errors:
            result["failures"] += errors
    for index, change in enumerate(changes):
        if apply and index >= done:
            stats["left"] += 1
            continue
        stats[change["do"]] += 1
    for change in changes:
        result["lines"].append("    email  {:6s} {}  {}{}".format(
            change["do"], change["name"], (change["was"] + " -> ") if change["was"] else "", change["email"]))


def summarize(result, apply):
    """The text a person reads first."""
    counts = result["counts"]
    out = ["{}: {} people have an old Slack id; {} {}.".format(
        "APPLIED" if apply else "DRY RUN, nothing was written", result["people"], result["finished"],
        "finished" if apply else "listed")]
    out.append("Rows {}: {} merged, {} copied, {} moved in place, {} marked inactive only, {} left for you (manual).".format(
        "written" if apply else "planned", counts["merge"], counts["copy"], counts["move"], counts["mark"], counts["manual"]))
    emails = result["emails"]
    if emails["create"] or emails["update"] or emails["unchanged"] or emails["missing"]:
        out.append("Emails {}: {} saved for the first time, {} changed to what Slack says now, {} already right{}.".format(
            "written" if apply else "planned", emails["create"], emails["update"], emails["unchanged"],
            ", {} with no address in Slack".format(emails["missing"]) if emails["missing"] else ""))
    if result["remaining"]:
        out.append("NOT FINISHED: {} still to do ({}). Run it again with the same inputs; it carries on.".format(
            len(result["remaining"]), ", ".join(result["remaining"][:8]) + (" ..." if len(result["remaining"]) > 8 else "")))
    elif emails["left"]:
        out.append("NOT FINISHED: {} email(s) still to write. Run it again with the same inputs; it carries on.".format(emails["left"]))
    if result["failures"]:
        out.append("STOPPED: " + " | ".join(result["failures"]))
    if counts["manual"]:
        out.append("MANUAL rows were not touched: both ids have a row of a type this script has no merge rule for.")
    if result["skipped"]:
        out.append("Skipped ({}): ".format(len(result["skipped"])) + "; ".join("{} ({})".format(t, r) for r, t in result["skipped"][:10]))
    if not apply and result["people"]:
        out.append("To write it, run again with apply = yes.")
    out += result["notes"]
    return "\n".join(out)


# --------------------------------------------------------------------------
# The Workato step
# --------------------------------------------------------------------------

DEFAULT_TIME_BUDGET = 65     # seconds: a Workato Python step is stopped at 90


def words(text):
    return [w for w in re.split(r"[,\s]+", str(text or "")) if w]


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    started = time.time()
    inp = input if isinstance(input, dict) else {}
    result = {"ok": True, "error": "", "mode": "dry_run", "finished": False, "summary": "", "report": "",
              "people": 0, "people_finished": 0, "people_remaining": 0, "rows_merged": 0, "rows_copied": 0,
              "rows_moved": 0, "rows_marked": 0, "rows_manual": 0, "emails_created": 0, "emails_updated": 0,
              "emails_unchanged": 0, "emails_missing": 0, "emails_left": 0, "skipped": [], "undo_json": "",
              "notes": [], "seconds": 0}
    try:
        try:
            budget = max(20, min(80, int(str(inp.get("time_budget") or DEFAULT_TIME_BUDGET).strip())))
        except ValueError:
            budget = DEFAULT_TIME_BUDGET
        deadline = started + budget
        token = str(inp.get("workato_key") or "").strip()
        if not token:
            raise MergeError("workato_key is empty: it is the API token that can read and write the data table")
        table_id = str(inp.get("table_id") or "").strip() or SPOTTER_NS["TABLE_ID"]
        point_at_table(table_id)
        undo_text = str(inp.get("undo_json") or "").strip()
        apply = str(inp.get("apply") or "").strip().lower() in ("yes", "true", "1", "y", "apply")
        table = MergeTable(token)
        if undo_text:
            result["mode"] = "undo"
            ops = json.loads(undo_text)
            done, left = run_undo(table, ops, deadline)
            result["finished"] = not left
            result["undo_json"] = json.dumps(left, ensure_ascii=False, separators=(",", ":")) if left else ""
            result["summary"] = "UNDO: {} step(s) put back, {} left{}.{}".format(
                done, len(left), "" if not left else " Run it again with undo_json set to the undo_json output",
                " Errors: " + "; ".join(table.errors[-2:]) if table.errors else "")
            result["ok"] = not (left and table.errors)
            return finish(result, started)

        load_schema(token, table_id, result["notes"])
        if str(inp.get("members_json") or "").strip():
            members = members_from_raw(json.loads(inp["members_json"]))
        else:
            slack = str(inp.get("slack_token") or "").strip()
            if not slack:
                raise MergeError("give slack_token (needs users:read) or members_json")
            members = load_members_slack(slack, str(inp.get("channel") or "").strip())
        channel = str(inp.get("channel") or "").strip()
        row_channels = words(inp.get("row_channels")) or ([channel] if channel else [])
        if not row_channels:
            result["notes"].append("row_channels is empty: rows of EVERY channel are used, which can move an id that is "
                                   "still live in another workspace. Set channel or row_channels.")
        result["mode"] = "apply" if apply else "dry_run"
        skip = words(inp.get("skip_row_types"))
        skip = () if skip == ["none"] else (tuple(skip) if skip else NOISE_ROW_TYPES)
        run = run_merge(table, members, apply=apply, only=str(inp.get("only") or "").strip(),
                        row_channels=row_channels, deadline=deadline, skip_row_types=skip,
                        sync_emails=str(inp.get("sync_emails") or "").strip().lower() in ("yes", "true", "1", "y", "on"))
        counts = run["counts"]
        result.update({"people": run["people"], "people_finished": run["finished"],
                       "people_remaining": len(run["remaining"]),
                       "rows_merged": counts["merge"], "rows_copied": counts["copy"], "rows_moved": counts["move"],
                       "rows_marked": counts["mark"], "rows_manual": counts["manual"],
                       "emails_created": run["emails"]["create"], "emails_updated": run["emails"]["update"],
                       "emails_unchanged": run["emails"]["unchanged"], "emails_missing": run["emails"]["missing"],
                       "emails_left": run["emails"]["left"],
                       "skipped": ["{}: {}".format(t, r) for r, t in run["skipped"]],
                       "report": "\n".join(run["lines"]),
                       "finished": not run["remaining"] and not run["failures"] and not run["emails"]["left"]})
        result["notes"] += run["notes"]
        if run["undo"]:
            result["undo_json"] = json.dumps(run["undo"], ensure_ascii=False, separators=(",", ":"))
        if run["failures"]:
            result["ok"], result["error"] = False, " | ".join(run["failures"])
        result["summary"] = summarize(dict(run, notes=result["notes"]), apply)
    except MergeError as error:
        result["ok"], result["error"] = False, str(error)
    except Exception as error:                                      # noqa: BLE001 - the recipe gets an answer
        result["ok"], result["error"] = False, "{}: {}".format(type(error).__name__, str(error)[:300])
    return finish(result, started)


def finish(result, started):
    result["seconds"] = int(time.time() - started)
    if result["error"] and not result["summary"]:
        result["summary"] = "FAILED: " + result["error"]
    return result


# ==== COMMAND LINE: everything below is left out of the Workato step ====

def cli_main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--members-file", help="JSON or CSV of the current members (id + name)")
    ap.add_argument("--slack-token-env", help="name of the environment variable holding a Slack token (users:read)")
    ap.add_argument("--channel", default="", help="with a Slack token: only this channel's members are current")
    ap.add_argument("--row-channel", action="append", default=[],
                    help="only rows written in this channel (or with no channel) are used; repeat for several. "
                         "Without it every channel's rows are used, which moves an id that is still live in "
                         "another workspace")
    ap.add_argument("--only", default="", help="only this person (a name, as in the report)")
    ap.add_argument("--table-id", default="", help="another table than Spotter's")
    ap.add_argument("--table-token-env", default="WORKATO_API_TOKEN")
    ap.add_argument("--sync-profile-emails", action="store_true",
                    help="also bring the monthly summary's saved profile emails in line with Slack")
    ap.add_argument("--apply", action="store_true", help="write the changes (default is a dry run)")
    ap.add_argument("--backup-dir", default=os.path.join(HERE, "merge_backups"))
    args = ap.parse_args(argv)

    if bool(args.members_file) == bool(args.slack_token_env):
        raise SystemExit("give exactly one of --members-file or --slack-token-env")
    try:
        if args.members_file:
            members = load_members_file(args.members_file)
        else:
            token = os.environ.get(args.slack_token_env, "")
            if not token:
                raise SystemExit("environment variable {} is empty".format(args.slack_token_env))
            members = load_members_slack(token, args.channel)
        token = os.environ.get(args.table_token_env, "")
        if not token:
            raise SystemExit("environment variable {} is empty".format(args.table_token_env))
        table_id = args.table_id or SPOTTER_NS["TABLE_ID"]
        point_at_table(table_id)
        notes = []
        load_schema(token, table_id, notes)
        for note in notes:
            print("note: " + note)
        table = MergeTable(token)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

        def backup(pair, old_id, touched):
            os.makedirs(args.backup_dir, exist_ok=True)
            path = os.path.join(args.backup_dir, "merge_{}_{}.json".format(stamp, old_id))
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"pair": pair, "rows": touched}, handle, ensure_ascii=False, indent=1, default=str)

        print("{} members ({} current)".format(len(members), sum(1 for m in members if m["active"])))
        result = run_merge(table, members, apply=args.apply, only=args.only,
                           row_channels=args.row_channel or ([args.channel] if args.channel else []),
                           scan_mentions=True, backup=backup, sync_emails=args.sync_profile_emails)
    except MergeError as error:
        raise SystemExit(str(error))
    print("\n".join(result["lines"]))
    print(summarize(result, args.apply))
    return 1 if result["failures"] else 0


if __name__ == "__main__":
    sys.exit(cli_main())
