"""
Crew Guide -- the /info slash command, rebuilt: a small guide that opens as a Slack modal, answers a button press, and
welcomes new members. ONE Python step; three kinds of caller send it ONE input, `payload`, the trigger's whole output:

    /info typed in Slack     Workbot "New command" output (has context.user and context.trigger_id)   -> kind slash
    a button was pressed     Workbot "New event" block_actions:button, action_id starts `crewguide_`    -> kind click
    someone joined           Workbot "New event" member_joined_channel (or a message with subtype channel_join)  -> kind join
    iwelcome @name typed     the same message event, text starts with the welcome word                  -> kind typed
    (blank mode = the step works out which of the four it was from the payload; `mode` forces one.)

WHAT THE PERSON SEES  (less text, more buttons)
    The guide opens at once as a "Loading" modal (so Slack's 3 second trigger_id can never run out), and is then filled in.
      BUTTONS   Every page starts with the whole menu as two rows of buttons (Home, Start here, What to log, Scoring, Big moments,
                Journeys, The week, Games, Commands). The one you are on is blue. A press edits the modal in place: the
                buttons stay, the content below them changes. There is no carousel.
      HOME      The same page for everyone: "Welcome to the Crew", three tiles (log it, get a reply, keep going), one line of
                facts and a hint to tap a button. Nothing personal on it (home_stats = yes brings back the person's own
                streak, activities tried and badges, for those who want them).
      SECTIONS  Start here (a first log, and the tricks: several at once, sets, other days, catching up), What to log (every
                word, with its emoji and unit), Scoring (streaks, freezes, tiers), Big moments (records, golden logs,
                milestones, reactions, the Great Walk), Journeys, The week (Monday challenges, boards, the Friday post,
                Story Relay), Games, Commands.
      LEADERBOARD  A button after Big moments opens a menu with a button for every activity. A board is not shown until 3 people are ranked on it (board_min_people); everyone who has logged is ranked (board_min_days), top ten with photos. Pressing one opens that activity's
                board: the current leader, THIS WEEK'S TOP 3 as a podium (what each added since the
                board was last posted a week ago, from its saved runs), the TOP TEN with each person's Slack photo and a
                bar, and your own place.
                Previous / next buttons walk the activities. It is read from the same table, with the leaderboard step's own
                code (who is ranked, ties, the weekly top three), copied word for word and held equal by tests.
      JOURNEYS  The shape of Slack's own "My Journeys": a filter (All / In progress / Completed), then a card per journey:
                a progress bar, "2 / 4", a tick list of badges, Live / Completed, and a View details button. A journey is a
                family of Spotter's badges (streak, weekly habit, explorer, month, all-rounder, perfect weeks, weekend,
                triple) plus "Getting started". The page also draws your last 12 weeks (days logged per week). Start here
                carries the Getting started checklist. These two are the only parts that read the person's rows.
    WHERE THE WORDS COME FROM
      Written from how Spotter actually behaves, not from the old guide. Every figure (streak milestones, golden odds, the
      record kinds, milestone ladders, the Great Walk route and length, the tier ladders, the activity list) is read from
      Spotter's own constants, copied word for word into this file (see sync_from_spotter.py; test_info.py fails if the
      copy drifts). A new activity, a retuned ladder or a longer route changes the guide with the next sync.
      The lines on /igratitude, /iweight and "Ask Planky" are the only ones not from code in this repo: their steps are not
      here, so they say what the old guide said.

WELCOMING PEOPLE
    A new member (kind join) gets a message with an "Open the guide" button and three shortcuts (Start here, What to log,
    My journeys). `welcome_where` says where it goes: dm (the default), channel, or off. Someone who already logs is not
    welcomed again (welcome_skip_active). The owner can also send one by hand: type `iwelcome @name` (or just `iwelcome`
    for a preview to yourself) in the channel; the button appears in a thread under it, for that person. `admin_ids`
    limits who may do that (blank = anyone).

THE SWITCHES  (all text; blank = the default; see INPUT_HELP)
    look      new | old.  old opens exactly the guide the recipe used to open ("How to use"), nothing else.
    nav       buttons | scroll.  scroll puts every section on one long page and uses no buttons inside the modal: for the
              case that Slack's button presses inside a modal never reach the click recipe.
    features  the newer blocks: headers tiles charts. A view Slack refuses is sent again without the block it names,
              down to a plain view of headers, sections, context and buttons, which always goes. `look_used` says what
              was left. Blank = all three; "-tiles" takes one away; "none" is the plain view.
    personal  on | off.  off draws no personal part and reads no table.
    home_stats yes | no.  yes shows the person's own numbers on the home page. Blank = no.

IF SOMETHING GOES WRONG the person still gets something: a refused view is repeated plainer; a trigger_id that is too old
becomes a message with an Open button; a step that crashes returns ok false and says why in `error`.

VERIFIED LIVE (2026-12-17): Slack takes tiles (layout) and buttons in a modal, and a press inside the modal reaches the click
recipe. NOT YET SEEN: a chart (data_visualization) in a modal (the peel-down above handles a no); that the "message" event
carries channel_join messages in the channel the Welcome recipe watches; a DM from chat.postMessage to a user id.

Run it locally, no network:   python3 info.py [section] [rows.json]     -> blocks for Block Kit Builder
Schemas:                      python3 info.py --write-schemas
Tests:                        python3 test_info.py
"""

import json
import math
import re
import sys
import time
import urllib.error
import urllib.request
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

VERSION = "1.3.0"

SLACK_API = "https://slack.com/api/"
DATA_TABLES_API = "https://data-tables.workato.com/api/v1/tables/"
DEFAULT_TABLE_ID = "0b863cb1-4712-416b-a9d5-7bf7f2f9b059"        # the table Spotter writes: spotter.py TABLE_ID
HTTP_TIMEOUT = 10
TIME_BUDGET = 60

# --------------------------------------------------------------------------------------------- what the buttons are called

ACTION_PREFIX = "crewguide_"             # the click recipe's filter: every button here starts so
ACT_OPEN = ACTION_PREFIX + "open_"       # + section
ACT_FILTER = ACTION_PREFIX + "filter_"   # + all | live | done
ACT_JOURNEY = ACTION_PREFIX + "journey_" # + journey key
ACT_BOARD = ACTION_PREFIX + "board_"     # + the activity's word (isteps): opens that activity's leaderboard
MODAL_TITLE = "Crew Guide"
WELCOME_WORD = "iwelcome"

# key, button label. Every page shows all of them as two rows of buttons at the top; the one you are on is blue.
SECTIONS = (
    ("home", ":house: Home"),
    ("start", ":rocket: Start here"),
    ("log", ":muscle: What to log"),
    ("score", ":fire: Scoring"),
    ("moments", ":sparkles: Big moments"),
    ("leaderboard", ":bar_chart: Leaderboard"),
    ("journeys", ":trophy: Journeys"),
    ("week", ":calendar: The week"),
    ("play", ":video_game: Games"),
    ("commands", ":keyboard: Commands"),
)
NAV_PER_ROW = 4                         # the modal shows two buttons to a line, so rows of four are two tidy lines
# Buttons in a modal that was opened (or a welcome message that was sent) before a section was renamed keep working.
SECTION_ALIASES = {"game": "score", "weight": "commands", "board": "leaderboard", "boards": "leaderboard"}
SECTION_KEYS = tuple(key for key, _label in SECTIONS)
FILTERS = (("all", "All"), ("live", "In progress"), ("done", "Completed"))

# --------------------------------------------------------------------------------------------- blocks and features

FEATURES = ("headers", "tiles", "charts")
DEFAULT_FEATURES = FEATURES
PEEL = ("charts", "tiles", "headers")                  # likeliest refused first
FEATURE_OF = {"data_visualization": "charts", "layout": "tiles"}
MAX_BLOCKS = 100
TILES_PER_ROW = 3                                               # Slack refuses a layout row of more
SECTION_MAX, FIELD_MAX, BUTTON_MAX = 2900, 1900, 75
BAR_CELLS = 10
WEEKS_SHOWN = 12


# ============================================================================================= small helpers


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


def word_of(value):
    return text_of(value).strip().lower()


def to_int(value, default):
    try:
        return int(float(text_of(value).strip()))
    except (TypeError, ValueError):
        return default


def as_ts(value):
    try:
        return float(text_of(value).strip())
    except ValueError:
        return 0.0


def sx(text):
    """Slack's escapes for text that is shown as written."""
    return text_of(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt_int(n):
    return "{:,}".format(int(n))


def mrk(text):
    return {"type": "mrkdwn", "text": text}


def pt(text, limit=BUTTON_MAX):
    return {"type": "plain_text", "text": clip(text, limit) or " ", "emoji": True}


def as_dict(value):
    return value if isinstance(value, dict) else {}


def parse_json(value, default):
    if isinstance(value, (dict, list)):
        return value
    text = text_of(value).strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def id_list(value):
    """'U1, U2;U3' -> {'U1', 'U2', 'U3'}"""
    return {t for t in re.split(r"[\s,;]+", text_of(value).strip().upper()) if t}


def choice(value, universe, default):
    """Blank = the default set; names = exactly those; 'all'; '+name' adds; '-name' takes away; 'none' = nothing."""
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


def ruby_to_json(text):
    """A Ruby hash as Workato prints one ({"a"=>1, "b"=>nil}) as JSON text. Only => and nil outside strings change."""
    out, quote, i = [], "", 0
    while i < len(text):
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == '"':
            quote = ch
            out.append(ch)
        elif text.startswith("=>", i):
            out.append(":")
            i += 1
        elif text.startswith("nil", i) and not (text[i - 1:i].isalnum() or text[i + 3:i + 4].isalnum()):
            out.append("null")
            i += 2
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def loose_object(raw):
    """Whatever the recipe mapped, as a dict or list: an object already, JSON, form-encoded payload=..., a Ruby hash
    ("=>", nil) or a Python repr (single quotes, None, False). None when it is none of them."""
    if isinstance(raw, (dict, list)):
        return raw
    text = text_of(raw).strip()
    if not text:
        return None
    if text.startswith("payload="):
        from urllib.parse import parse_qs
        text = (parse_qs(text).get("payload") or [""])[0].strip()
    for attempt in (lambda t: json.loads(t), lambda t: json.loads(ruby_to_json(t))):
        try:
            return attempt(text)
        except ValueError:
            pass
    try:
        import ast
        value = ast.literal_eval(text)
        return value if isinstance(value, (dict, list)) else None
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return None


def find_dict(value, wanted, depth=0):
    """The first dict, searched breadth first a few levels down, for which wanted(dict) is true; {} when none. Text that
    holds an object (JSON, a Ruby hash) is opened on the way."""
    if depth > 5:
        return {}
    if not isinstance(value, (dict, list)):
        value = loose_object(value)
    if isinstance(value, dict):
        if wanted(value):
            return value
        for child in value.values():
            if isinstance(child, (dict, list)):
                found = find_dict(child, wanted, depth + 1)
                if found:
                    return found
        for child in value.values():
            if isinstance(child, str) and (child.strip()[:1] in ("{", "[") or child.strip().startswith("payload=")):
                found = find_dict(child, wanted, depth + 1)
                if found:
                    return found
    elif isinstance(value, list):
        for child in value[:5]:
            found = find_dict(child, wanted, depth + 1)
            if found:
                return found
    return {}


# ============================================================================================= the network


def _send_json(url, headers, payload=None, method="POST", timeout=HTTP_TIMEOUT):
    """(body, error). Never raises. A payload of None sends no body."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
        return (json.loads(raw) if raw.strip() else {}), None
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        return None, "HTTP {} {}: {}".format(error.code, url.split("/")[2], detail)
    except Exception as error:                                          # noqa: BLE001 - timeouts, DNS, TLS, bad JSON
        return None, "{}: {}".format(type(error).__name__, clip(str(error), 200))


def slack(token, method, payload):
    """(body, error) of a Slack Web API call; error is Slack's own word (invalid_arguments, expired_trigger_id ...) plus
    its detail lines."""
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json; charset=utf-8"}
    body, error = _send_json(SLACK_API + method, headers, payload)
    if error:
        return None, "{}: {}".format(method, error)
    if not isinstance(body, dict) or not body.get("ok"):
        body = as_dict(body)
        notes = "; ".join(text_of(m) for m in (as_dict(body.get("response_metadata")).get("messages") or [])[:3])
        return None, "{}: {}{}".format(method, body.get("error") or "unknown", " [{}]".format(clip(notes, 400)) if notes else "")
    return body, None


def slack_user(token, user_id):
    """Name, time zone and whether it is a bot, from users.info. {} when it cannot be read (the guide goes on without)."""
    if not (token and user_id):
        return {}
    headers = {"Authorization": "Bearer " + token}
    body, error = _send_json(SLACK_API + "users.info?user=" + user_id, headers, None, "GET")
    if error or not isinstance(body, dict) or not body.get("ok"):
        return {}
    user = as_dict(body.get("user"))
    profile = as_dict(user.get("profile"))
    name = text_of(profile.get("real_name") or user.get("real_name") or profile.get("display_name") or user.get("name")).strip()
    return {"name": name, "first": name.split(" ")[0] if name else "", "tz_offset": to_int(user.get("tz_offset"), DEFAULT_TZ_OFFSET),
            "image": text_of(profile.get("image_192") or profile.get("image_72")),
            "is_bot": bool(user.get("is_bot") or user.get("is_app_user")), "ok": True}


# >>> SYNCED FROM spotter/spotter.py AND leaderboard/leaderboard.py -- do not edit by hand: python3 sync_from_spotter.py --write >>>

# ---- from spotter/spotter.py

DEFAULT_TZ_OFFSET = -7 * 3600

GOLDEN_TS_CUTOFF = 6

GOLDEN_COOLDOWN_DAYS = 7

STREAK_MILESTONES = (7, 14, 21, 30, 50, 100)

SET_BASED = {"IPUSHUP", "IPULLUP", "ISQUAT", "IPLANKED"}

FIXED_COUNT = {"ICOLDSHOWER": 1}

MAX_LOG_CHARS = 600

QUIET_VERB = {
    "IMEDITATE": ("sat in silence for", "sit"),
    "IYOGA": ("was on the mat for", "practice"),
    "ISOLITUDE": ("took", "stretch of quiet"),
    "IPRAYANAM": ("did pranayama for", "session"),
    "ICHANT": ("chanted for", "chant"),
    "EYEPUSHUPS": ("did eye pushups for", "session"),
    "IJOURNAL": ("wrote for", "sitting"),
    "IWRITE": ("wrote", "draft"),
    "ISKETCH": ("sketched for", "sketch"),
    "IPAINT": ("painted for", "session"),
}

def local_now(tz_offset, now_utc=None):
    """The poster's wall-clock time, from Slack's tz_offset in seconds."""
    now_utc = now_utc or datetime.utcnow()
    try:
        offset = int(tz_offset)
    except (TypeError, ValueError):
        offset = DEFAULT_TZ_OFFSET
    return now_utc + timedelta(seconds=offset)


def local_today(tz_offset, now_utc=None):
    """The poster's local date -- the only date this code should ever store."""
    return local_now(tz_offset, now_utc).date()


def as_date(value):
    """Parse whatever the table hands back into a date, or None."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(text[:len(fmt) + 6], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def split_dates(value):
    return [p.strip() for p in str(value or "").split(",") if p.strip()]


TRIGGER_ALIASES = {
    "IPILATES": "IWORKOUT",
    "IBOOTCAMP": "IWORKOUT",  # ibootcamp, ibootcamped, ibootcamping
    "IPLANK": "IPLANKED",     # the key is the longer word, so "iplank" and "iplanking" miss it
    "IWALK": "ISTEPS",
}

CHANNEL_LADDERS = {
    "step_users":   {"cycle": 1000000,
                     "rungs": [250000, 500000, 750000, 1000000]},
    "pushup_users": {"cycle": 5000,
                     "rungs": [1000, 2000, 3000, 4000, 5000]},
    "plank_users":  {"cycle": 18000,
                     "rungs": [3600, 7200, 10800, 14400, 18000]},
}

CHANNEL_MILESTONE_MIN_PEOPLE = 4

NO_MILESTONE = {"ISLEEP", "IFAST"}

def _hours(*hours):
    return tuple(h * 60 for h in hours)


PERSONAL_MARKS = {
    # strength
    "pushup": (100, 250, 500, 1000, 2000, 3000, 5000, 7500, 10000, 15000,
               20000),                                       # ~30 a day; then every 5,000
    "pullup": (25, 50, 100, 250, 500, 750, 1000, 1500, 2000, 3000, 4000,
               5000),                                        # ~8 a day; then every 1,000
    "squat": (100, 250, 500, 1000, 2000, 3000, 5000, 7500, 10000, 15000,
              20000),                                        # ~30 a day; then every 5,000
    "plank": (10, 30) + _hours(1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20,
                               25),                          # 1-2 min a day; then every 5h
    "workout": _hours(5, 10, 25, 50, 75, 100, 150, 200, 250, 300),   # ~45 min, 3 a week; 50h
    # endurance
    "run": _hours(3, 5, 10, 15, 25, 50, 75, 100, 125, 150),  # ~30 min, 3 a week; every 25h
    "cycle": _hours(5, 10, 25, 50, 75, 100, 150, 200, 250, 300),     # ~45 min, 3 a week; 50h
    "swim": _hours(3, 5, 10, 20, 30, 50, 75, 100),           # ~40 min, 2 a week; every 25h
    "cardio": _hours(3, 5, 10, 15, 25, 50, 75, 100),         # ~25 min, 3 a week; every 25h
    # everyday movement
    "step": (50000, 100000, 250000, 500000, 750000, 1000000, 1500000, 2000000, 3000000,
             4000000, 5000000),                              # ~8,000 a day; then every 1,000,000
    "stairs": (50, 100, 250, 500, 1000, 1500, 2000, 3000, 4000,
               5000),                                        # ~10 flights a day; every 1,000
    "dance": _hours(2, 5, 10, 20, 30, 50, 75, 100),          # ~30 min, 1-2 a week; every 25h
    # stillness -- short sittings, so the first stops are low
    "yoga": _hours(3, 5, 10, 20, 30, 50, 75, 100),           # ~30 min, 3 a week; every 25h
    "meditate": _hours(1, 3, 5, 10, 20, 30, 50, 75, 100),    # ~12 min a day; every 25h
    "breathe": (30,) + _hours(1, 2, 3, 5, 10, 15, 20, 30, 40, 50),   # ~6 min a day; every 10h
    "chant": _hours(1, 3, 5, 10, 20, 30, 50, 75, 100),       # ~15 min, most days; every 25h
    "eyepushups": (30,) + _hours(1, 2, 3, 5, 8, 12, 16, 20, 25),     # ~3 min a day; every 5h
    "solitude": _hours(2, 5, 10, 20, 30, 50, 75, 100),       # ~20 min, 3 a week; every 25h
    # mind and making
    "read": (100, 250, 500, 1000, 2000, 3000, 5000, 7500, 10000, 12500,
             15000),                                         # ~20 pages a day; every 2,500
    "write": (10, 25, 50, 100, 150, 250, 500, 750, 1000, 1250),      # ~2 pages; every 250
    "journal": _hours(1, 3, 5, 10, 20, 30, 50, 75, 100),     # ~10 min a day; every 25h
    "learn": _hours(3, 5, 10, 25, 50, 75, 100),              # ~30 min, 3 a week; every 25h
    "sketch": _hours(2, 5, 10, 20, 30, 50, 75, 100),         # ~25 min, 2 a week; every 25h
    "paint": _hours(3, 5, 10, 25, 50, 75, 100),              # ~45 min, weekly; every 25h
    # habits -- a week, a month and a year of them are the numbers that mean something
    "hydrate": (50, 100, 250, 500, 1000, 1500, 2000, 3000, 4000,
                5000),                                       # ~7 glasses a day; every 1,000
    "cold_shower": (7, 15, 30, 50, 75, 100, 150, 200, 250, 365, 500, 750,
                    1000),                                   # one a day; then every 250
}

JOURNEY_NAME = "The Great Walk"

JOURNEY_STRIDE_M = 0.715

ROUTE = (
    ("Mountain View", ":flag-us:", 37.3861, -122.0839, "where we set off"),
    ("Las Vegas", ":flag-us:", 36.1699, -115.1398, "bright lights, long road"),
    ("the Grand Canyon", ":flag-us:", 36.1069, -112.1129, "nearly 450 km of canyon"),
    ("Denver", ":flag-us:", 39.7392, -104.9903, "the Mile High City"),
    ("Chicago", ":flag-us:", 41.8781, -87.6298, "on the shore of Lake Michigan"),
    ("New York", ":flag-us:", 40.7128, -74.0060, "the city that never sleeps"),
    ("Reykjavik", ":flag-is:", 64.1466, -21.9426, "the world's northernmost capital"),
    ("London", ":flag-gb:", 51.5074, -0.1278, "mind the gap"),
    ("Paris", ":flag-fr:", 48.8566, 2.3522, "under the Eiffel Tower"),
    ("Rome", ":flag-it:", 41.9028, 12.4964, "where every road leads"),
    ("Cairo", ":flag-eg:", 30.0444, 31.2357, "the pyramids of Giza next door"),
    ("Dubai", ":flag-ae:", 25.2048, 55.2708, "home of the world's tallest building"),
    ("Mumbai", ":flag-in:", 19.0760, 72.8777, "by the Gateway of India"),
    ("Delhi", ":flag-in:", 28.6139, 77.2090, "at India Gate"),
    ("Bengaluru", ":flag-in:", 12.9716, 77.5946, "India's Silicon Valley"),
    ("Bangkok", ":flag-th:", 13.7563, 100.5018, "temples and street food"),
    ("Singapore", ":flag-sg:", 1.3521, 103.8198, "the garden city"),
    ("Hong Kong", ":flag-hk:", 22.3193, 114.1694, "below Victoria Peak"),
    ("Tokyo", ":flag-jp:", 35.6762, 139.6503, "at Shibuya Crossing"),
    ("Honolulu", ":flag-us:", 21.3069, -157.8583, "aloha"),
    ("Mountain View", ":flag-us:", 37.3861, -122.0839, "full circle"),
)

def _great_circle_km(a, b):
    """Haversine distance between two ROUTE entries, in km (Earth radius 6,371 km)."""
    lat1, lon1, lat2, lon2 = [math.radians(v) for v in (a[2], a[3], b[2], b[3])]
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))


LEG_KM = [_great_circle_km(ROUTE[i], ROUTE[i + 1]) for i in range(len(ROUTE) - 1)]

STOP_KM = [sum(LEG_KM[:i]) for i in range(len(ROUTE))]

LAP_KM = STOP_KM[-1]

def steps_to_km(steps):
    return int(steps or 0) * JOURNEY_STRIDE_M / 1000.0


def km_to_steps(km):
    return int(round(km * 1000.0 / JOURNEY_STRIDE_M))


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


def badge_person(rows):
    """The badge engine's view of a person, from their activity rows."""
    person = {"days": set(), "rows": []}
    for row in rows:
        activity = str(row.get("row_type") or "").replace("_users", "")
        days = [d for d in (as_date(x) for x in split_dates(row.get("heatmap_dates"))) if d]
        if not activity or not days:
            continue
        person["days"].update(days)
        person["rows"].append({"activity": activity, "days": days})
    return person


NIGHT_HOURS = (23, 0, 1, 2, 3)

EARLY_HOURS = (4, 5, 6)

AMOUNT_REACTIONS = {
    "ISTEPS": ((10000, "blob_salute"), (15000, "mountie-salute"), (20000, "salute"),
               (25000, "faint")),
}

# One entry per trigger word, from ACTIVITIES and ICONS: name, unit (plural, singular), family, emoji, tier
# ladder (threshold, name; lowest rung first). Generated: do not edit.
ACTIVITY_FACTS = {
    'IPUSHUP': {
        "name": 'Pushup', "unit": 'reps', "unit1": 'rep', "family": 'strength', "icon": ':plank-3:',
        "row_type": 'pushup_users',
        "tiers": [(1, 'First Push'), (20, 'Building Force'), (50, 'Ground Punisher'), (100, 'Iron Will'), (250, 'Steel Nerve'), (500, 'Chest of Steel'), (1000, 'The Unbroken'), (1500, 'The Feared'), (3000, 'Obsidian Force'), (5000, 'The Floor Fears You')]},
    'IPULLUP': {
        "name": 'Pullup', "unit": 'reps', "unit1": 'rep', "family": 'strength', "icon": ':muscle:',
        "row_type": 'pullup_users',
        "tiers": [(1, 'First Pull'), (5, 'Hang Tough'), (20, 'Rising Force'), (40, 'Iron Grip'), (75, 'Steel Grip'), (150, 'Bar Conqueror'), (300, 'The Relentless'), (500, 'The Immovable'), (750, 'Titan of the Bar'), (1000, 'Gravity')]},
    'ISQUAT': {
        "name": 'Squat', "unit": 'reps', "unit1": 'rep', "family": 'strength', "icon": ':leg:',
        "row_type": 'squat_users',
        "tiers": [(1, 'First Drop'), (15, 'Getting Low'), (50, 'Low & Loaded'), (100, 'Deep Dropper'), (200, 'Iron Legs'), (400, 'Steel Quads'), (750, 'The Unshaken'), (1500, 'Foundation Breaker'), (2000, 'Obsidian Stance'), (3000, 'Earthquake')]},
    'IWORKOUT': {
        "name": 'Workout', "unit": 'minutes', "unit1": 'minute', "family": 'strength', "icon": ':weight_lifter:',
        "row_type": 'workout_users',
        "tiers": [(10, 'First Session'), (30, 'Getting Going'), (100, 'Warmed Up'), (200, 'Building the Habit'), (500, 'Gym Regular'), (1500, 'Session Machine'), (2500, 'Forged in Reps'), (5000, 'The Relentless'), (10000, 'Training Legend'), (20000, 'Iron Immortal')]},
    'IRUN': {
        "name": 'Run', "unit": 'minutes', "unit1": 'minute', "family": 'endurance', "icon": ':runner:',
        "row_type": 'run_users',
        "tiers": [(1, 'First Mile'), (3, 'Pace Finder'), (10, 'Trail Starter'), (25, 'Steady Strider'), (50, 'Distance Eater'), (100, 'Road Warrior'), (250, 'Endurance Forged'), (500, 'Ultra Relentless'), (1000, 'Marathon Legend'), (2000, 'Eternal Runner')]},
    'ISWAM': {
        "name": 'Swim', "unit": 'minutes', "unit1": 'minutes', "family": 'endurance', "icon": ':swimmer:',
        "row_type": 'swim_users',
        "tiers": [(1, 'First Splash'), (50, 'Finding Flow'), (200, 'Steady Swimmer'), (500, 'Current Breaker'), (1000, 'Wave Rider'), (2500, 'Tide Tamer'), (5000, 'Deep Current Master'), (10000, 'Leviathan'), (25000, 'Ocean Sovereign'), (50000, 'Poseidon')]},
    'ICARDIO': {
        "name": 'Cardio', "unit": 'minutes', "unit1": 'minute', "family": 'endurance', "icon": ':heartpulse:',
        "row_type": 'cardio_users',
        "tiers": [(10, 'First Sweat'), (30, 'Heart Rate Up'), (100, 'Warmed Up'), (200, 'Finding Rhythm'), (500, 'Cardio Regular'), (1500, 'Steady Engine'), (2500, 'Endurance Forged'), (5000, 'Furnace'), (10000, 'Heartbeat Legend'), (20000, 'Engine Eternal')]},
    'ICYCLE': {
        "name": 'Cycling', "unit": 'minutes', "unit1": 'minute', "family": 'endurance', "icon": ':bicyclist::skin-tone-4:',
        "row_type": 'cycle_users',
        "tiers": [(10, 'First Ride'), (30, 'Warming the Legs'), (100, 'Wheels Rolling'), (200, 'Finding Cadence'), (500, 'Steady Spinner'), (1500, 'Road Regular'), (2500, 'Endless Saddle'), (5000, 'Mountain Conqueror'), (10000, 'Peloton Legend'), (20000, 'Eternal Rider')]},
    'ISTEPS': {
        "name": 'Steps', "unit": 'steps', "unit1": 'step', "family": 'habit', "icon": ':athletic_shoe:',
        "row_type": 'step_users',
        "tiers": [(5000, 'First Thousand'), (20000, 'Step Committed'), (50000, 'Fifty Thousand Strong'), (100000, 'Lakh Club'), (250000, 'Quarter-Million Strider'), (500000, 'Five Lakh Legacy'), (1000000, 'Millionaire Steps'), (2000000, 'Two Million Titan'), (5000000, 'Half-Crore Hero'), (10000000, 'Crore Crusher')]},
    'ISTAIRS': {
        "name": 'Stairs', "unit": 'flights', "unit1": 'flight', "family": 'habit', "icon": ':stairs:',
        "row_type": 'stairs_users',
        "tiers": [(10, 'First Flight'), (30, 'Step Up Starter'), (100, 'Stair Regular'), (200, 'Floor Crusher'), (500, 'Elevator'), (1500, 'Vertical Voyager'), (2500, 'Tower Conqueror'), (5000, 'Skyline Climber'), (10000, 'Summit Legend'), (20000, 'Cloud Walker')]},
    'IDANCE': {
        "name": 'Dance', "unit": 'minutes', "unit1": 'minute', "family": 'habit', "icon": ':dancer:',
        "row_type": 'dance_users',
        "tiers": [(10, 'First Move'), (30, 'Beat Curious'), (100, 'Groove Starter'), (200, 'Groove Finder'), (500, 'Rhythm Regular'), (1500, 'Dance Floor Royalty'), (2500, 'Rhythm Royalty'), (5000, 'Full-Body DJ'), (10000, 'Legendary Mover'), (20000, 'Dance Immortal')]},
    'IPLANKED': {
        "name": 'Plank', "unit": 'seconds', "unit1": 'second', "family": 'strength', "icon": ':plank-4:',
        "row_type": 'plank_users',
        "tiers": [(1, 'Enrolled'), (3, 'Plank 101'), (10, 'Plank 201'), (25, 'Plank 301'), (50, 'Plank 401'), (100, 'Plank 501'), (150, 'Plank Professor'), (200, 'Core Faculty'), (300, 'Dean'), (500, 'Time Stops For You')]},
    'IYOGA': {
        "name": 'Yoga', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':person_in_lotus_position:',
        "row_type": 'yoga_users',
        "tiers": [(10, 'First Pose'), (30, 'Finding Balance'), (100, 'Mat Regular'), (200, 'Steady Practice'), (500, 'Rooted Flow'), (1500, 'Still Warrior'), (2500, 'Inner Architect'), (5000, 'Quiet Master'), (10000, 'The Grounded One'), (20000, 'Transcendent')]},
    'IMEDITATE': {
        "name": 'Meditation', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':brain:',
        "row_type": 'meditate_users',
        "tiers": [(5, 'Eye Closed'), (10, 'First Long Sit'), (30, 'Finding Stillness'), (100, 'Mindful Regular'), (200, 'Quiet Mind'), (500, 'Steady Stillness'), (1500, 'Deep Calm'), (2500, 'Thought Transcender'), (5000, 'The Unshaken Mind'), (10000, 'Silence Itself'), (20000, 'The Void')]},
    'ISOLITUDE': {
        "name": 'Solitude', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':crescent_moon:',
        "row_type": 'solitude_users',
        "tiers": []},
    'IJOURNAL': {
        "name": 'Journaling', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':writing_hand:',
        "row_type": 'journal_users',
        "tiers": [(10, 'First Entry'), (30, 'Warming the Pen'), (100, 'Journal Regular'), (200, 'Finding Words'), (500, 'Daily Ink'), (1500, 'Steady Pen'), (2500, 'Deep Reflection'), (5000, 'Ink Unbroken'), (10000, 'The Archivist'), (20000, 'The Chronicler')]},
    'IWRITE': {
        "name": 'Writing', "unit": 'pages', "unit1": 'page', "family": 'stillness', "icon": ':lower_left_fountain_pen:',
        "row_type": 'write_users',
        "tiers": [(1, 'First Page'), (10, 'First Chapter'), (25, 'Pages Taking Shape'), (50, 'Finding the Line'), (100, 'Writing Regular'), (250, 'Steady Draft'), (500, 'Page Builder'), (1000, 'Ink River'), (2500, 'The Scribe'), (5000, 'The Manuscript')]},
    'IREAD': {
        "name": 'Reading', "unit": 'pages', "unit1": 'page', "family": 'habit', "icon": ':books:',
        "row_type": 'read_users',
        "tiers": [(10, 'First Pages'), (50, 'First Chapters'), (150, 'Getting Into It'), (400, 'Page Regular'), (1000, 'Steady Reader'), (2500, 'Chapter Devourer'), (5000, 'Bookworm Ascendant'), (10000, 'Voracious'), (25000, 'Shelf Conqueror'), (50000, 'The Library')]},
    'IPRAYANAM': {
        "name": 'Pranayama', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':wind_blowing_face:',
        "row_type": 'breathe_users',
        "tiers": [(10, 'First Pause'), (30, 'Slowing Down'), (100, 'Steady Practice'), (200, 'Easy Rhythm'), (500, 'Calm Anchor'), (1500, 'Deep Exhale'), (2500, 'Still Water'), (5000, 'Prana Keeper'), (10000, 'The Quiet Between'), (20000, 'Unhurried')]},
    'ICHANT': {
        "name": 'Chanting', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':winter_singing:',
        "row_type": 'chant_users',
        "tiers": [(10, 'First Chant'), (30, 'First Repetition'), (100, 'Voice Returning'), (200, 'Finding Rhythm'), (500, 'Chant Regular'), (1500, 'Focused Sound'), (2500, 'Deep Repetition'), (5000, 'Mantra Keeper'), (10000, 'The Steady Voice'), (20000, 'Resonance')]},
    'EYEPUSHUPS': {
        "name": 'Eye Pushups', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':eye:',
        "row_type": 'eyepushups_users',
        "tiers": [(10, 'First Focus'), (30, 'Left and Right'), (75, 'Near and Far'), (150, 'Soft Gaze'), (300, 'Easy Focus'), (600, 'Sharp Focus'), (1000, 'Steady Gaze'), (2000, 'Far Horizon'), (4000, 'The Long View'), (8000, 'Clear Sight')]},
    'IHYDRATE': {
        "name": 'Hydration', "unit": 'glasses', "unit1": 'glass', "family": 'habit', "icon": ':droplet:',
        "row_type": 'hydrate_users',
        "tiers": []},
    'ISLEEP': {
        "name": 'Sleep', "unit": 'hours', "unit1": 'hour', "family": 'habit', "icon": ':sleeping:',
        "row_type": 'sleep_users',
        "tiers": []},
    'ILEARN': {
        "name": 'Learning', "unit": 'minutes', "unit1": 'minute', "family": 'habit', "icon": ':bulb:',
        "row_type": 'learn_users',
        "tiers": []},
    'ISKETCH': {
        "name": 'Sketching', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':pencil2:',
        "row_type": 'sketch_users',
        "tiers": [(10, 'First Lines'), (30, 'Warming the Hand'), (100, 'Sketch Regular'), (200, 'Finding the Line'), (500, 'Daily Lines'), (1500, 'Steady Hand'), (2500, 'Deep Practice'), (5000, 'Line Unbroken'), (10000, 'The Illustrator'), (20000, 'Master of Line')]},
    'IPAINT': {
        "name": 'Painting', "unit": 'minutes', "unit1": 'minute', "family": 'stillness', "icon": ':art:',
        "row_type": 'paint_users',
        "tiers": [(10, 'First Strokes'), (30, 'Warming the Brush'), (100, 'Studio Regular'), (200, 'Finding the Palette'), (500, 'Daily Canvas'), (1500, 'Steady Brush'), (2500, 'Deep Colour'), (5000, 'Canvas Unbroken'), (10000, 'The Painter'), (20000, 'The Master')]},
    'IFAST': {
        "name": 'Fasting', "unit": 'hours', "unit1": 'hour', "family": 'habit', "icon": ':empty_battery:',
        "row_type": 'fast_users',
        "tiers": [(12, 'First Window'), (48, 'Settling In'), (100, 'Window Keeper'), (200, 'Finding the Rhythm'), (500, 'Clockwork'), (1500, 'Steady Window'), (2500, 'Deep Routine'), (5000, 'Locked Rhythm'), (10000, 'The Practiced'), (20000, 'Effortless Rhythm')]},
    'ICOLDSHOWER': {
        "name": 'Cold Shower', "unit": 'showers', "unit1": 'shower', "family": 'habit', "icon": ':cold_face:',
        "row_type": 'cold_shower_users',
        "tiers": [(1, 'First Plunge'), (3, 'First Week'), (5, 'Warming to It'), (10, 'Finding the Cold'), (25, 'Cold Regular'), (50, 'Steady Chill'), (100, 'Frost Forged'), (250, 'Deep Freeze'), (500, 'Ice Discipline'), (1000, 'Absolute Zero')]},
}


# ---- from leaderboard/leaderboard.py

MIN_DAYS = 5

SNAPSHOT_SUFFIX = "_leaderboard"

STORE_COLUMNS = (
    "golden_dates", "heatmap_dates", "total", "plank_photo",
    "current_weight", "current_fat", "current_muscle",
)

RANK, TOTAL, BEST, BEST_SET, DAYS = range(5)

SERIES = (("r", RANK), ("t", TOTAL), ("b", BEST), ("s", BEST_SET), ("d", DAYS))

MEDALS = {1: ":first_place_medal:", 2: ":second_place_medal:", 3: ":third_place_medal:"}

WEEK_DAYS = 7

WEEK_TOLERANCE_DAYS = 1

WEEKLY_TOP = 3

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
    return [p.strip() for p in str(value or "").split(",") if p.strip()]


def humanize(value, config):
    unit = config["unit"]
    if not unit:
        return "{:,}".format(int(value))

    if unit == "minutes":
        hours, mins = divmod(int(value), 60)
        if hours:
            return "{}h {:02d}m".format(hours, mins) if mins else "{}h".format(hours)
        return "{}m".format(mins)

    if unit == "seconds":
        hours, rest = divmod(int(value), 3600)
        mins, secs = divmod(rest, 60)
        if hours:
            return "{}h {:02d}m".format(hours, mins) if mins else "{}h".format(hours)
        if mins:
            return "{}m {:02d}s".format(mins, secs) if secs else "{}m".format(mins)
        return "{}s".format(secs)

    return "{:,} {}".format(int(value), unit)


def assign_ranks(entries):
    """Competition ranking on a list sorted by total: 1, 2, 2, 4.

    Equal totals share a rank and are marked tied, so the table can show T2.
    """
    previous_total, rank = None, 0
    for place, entry in enumerate(entries, start=1):
        # Game entries also carry a time, which settles a tie in score; activity
        # entries have none, so for them this is the total alone.
        mark = (entry["total"], entry.get("rank_key", entry.get("time")))
        if mark != previous_total:
            rank, previous_total = place, mark
        entry["rank"] = rank
    shared = {}
    for entry in entries:
        shared[entry["rank"]] = shared.get(entry["rank"], 0) + 1
    for entry in entries:
        entry["tied"] = shared[entry["rank"]] > 1


def rank_text(entry):
    return "{}{}".format("T" if entry.get("tied") else "", entry["rank"])


def qualify(board, config):
    """Everyone with enough logged days, ranked. Opted-out people never get here."""
    qualified = [entry for entry in board if entry["days"] >= config["min_days"]]
    assign_ranks(qualified)
    return qualified


def getting_started(full_board, qualified):
    """People logging but not yet ranked, closest to qualifying first."""
    ranked = {person_key(entry) for entry in qualified}
    return sorted(
        (entry for entry in full_board if person_key(entry) not in ranked),
        key=lambda entry: (-entry["days"], -entry["total"], entry["name"]),
    )


def person_key(entry):
    return entry["id"] or entry["name"]


def parse_snapshot(text):
    """{"people": {key: {"r", "t", ...}}, "history": [{"at", "p": {key: [rank, total, best, set, days]}}]}, or None.

    Reads the current layout and the earlier ones: version 3 (rank then one
    total per run), version 2 (people plus [rank, total] history) and version 1
    (people only, counted as one earlier run). Facts an old version never saved
    come back as None.
    """
    try:
        data = json.loads(text) if text else None
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None

    packed, stamps = data.get("p"), data.get("at")
    if isinstance(packed, dict) and isinstance(stamps, list):
        width = len(stamps)
        series_by_person = {}
        for key, value in packed.items():
            if isinstance(value, dict):                       # version 4
                series = {name: value.get(name) for name, _ in SERIES}
                if series["t"] is None or any(
                        isinstance(series[name], list) and len(series[name]) != width for name in series):
                    continue
                series_by_person[key] = {
                    name: (series[name] if isinstance(series[name], list) else [None] * width)
                    for name, _ in SERIES
                }
            elif isinstance(value, list) and len(value) == width + 1:   # version 3
                series_by_person[key] = {
                    "r": [None] * (width - 1) + [value[0]], "t": value[1:],
                    "b": [None] * width, "s": [None] * width, "d": [None] * width,
                }
        names = data.get("n") if isinstance(data.get("n"), dict) else {}
        people, history = {}, []
        for key, series in series_by_person.items():
            if series["t"][-1] is not None:
                people[key] = {"n": names.get(key, ""), **{name: series[name][-1] for name, _ in SERIES}}
        for index, stamp in enumerate(stamps):
            run = {}
            for key, series in series_by_person.items():
                if series["t"][index] is not None:
                    run[key] = [series[name][index] for name, _ in SERIES]
            history.append({"at": stamp, "p": run})
        return {"people": people, "history": history} if people else None

    people = data.get("people")
    if not isinstance(people, dict) or not people:
        return None
    history = data.get("history")
    if not isinstance(history, list):
        history = [{
            "at": data.get("at") or "",
            "p": {key: [info.get("r", 0), info.get("t", 0)] for key, info in people.items()},
        }]
    return {"people": people, "history": [run for run in history if isinstance(run, dict)]}


def run_gains(totals):
    """What was added between consecutive runs; None marks a run they were not in."""
    return [
        None if before is None or after is None else max(0, after - before)
        for before, after in zip(totals, totals[1:])
    ]


def weekly_applies(config):
    """Weekly gains add up on an activity, the challenge board and a points game; a best score does not."""
    return not config["walk"] and (config["challenge"] or config["points"] or not config["game"])


def _run_time_of(run):
    try:
        return datetime.strptime(run.get("at") or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def weekly_baseline(history, now):
    """(time, run) the week is measured from, or None.

    The latest run at least a week old (less a day of slack); with none that old yet,
    the oldest run there is, so the first week still gets a board.
    """
    runs = [(stamp, run) for run in history for stamp in [_run_time_of(run)] if stamp]
    if not runs:
        return None
    cutoff = now - timedelta(days=WEEK_DAYS - WEEK_TOLERANCE_DAYS)
    old_enough = [item for item in runs if item[0] <= cutoff]
    return max(old_enough, key=lambda item: item[0]) if old_enough else min(runs, key=lambda item: item[0])


def _saved(before, index):
    """A fact an earlier run kept about someone, or None (they were not on it, or it did not keep it)."""
    return before[index] if before and len(before) > index and before[index] is not None else None


def boards_in_a_row(entry, history):
    """On how many boards in a row, up to this one, they added something."""
    key = person_key(entry)
    totals = [_saved((past.get("p") or {}).get(key), TOTAL) for past in history] + [entry["total"]]
    streak = 0
    for gain in reversed(run_gains(totals)):
        if gain and gain > 0:
            streak += 1
        else:
            break
    return streak


def compute_weekly(entries, ranked_keys, history, config, now=None):
    """The week's top three and the crew's week, or None when there is no week to show
    (no history, a board that does not add up, or nobody active in the week).

    `entries` is everyone the channel can see: the ranked board and the people still getting
    started, so someone who joined this week can top it. Gain is the total now less the total
    in the run a week ago; anyone not in that run joined since, and their whole total is theirs.
    """
    if not weekly_applies(config) or not history:
        return None
    now = now or datetime.now(timezone.utc)
    baseline = weekly_baseline(history, now)
    if baseline is None:
        return None
    since, run = baseline
    window_days = max(1, (now - since).days + 1)
    plain = not config["game"] and not config["challenge"]

    people = []
    for entry in entries:
        before = run["p"].get(person_key(entry))
        if _saved(before, TOTAL) is not None:
            gain, joined = entry["total"] - before[TOTAL], False
            was_days = _saved(before, DAYS)
            active = None if was_days is None else entry["days"] - was_days
        elif plain and entry["days"] > window_days + 1:
            continue        # logged on more days than the window holds: not new, just not in the snapshot
        else:
            gain, joined, active = entry["total"], True, entry["days"]
        was_best, was_rank = _saved(before, BEST), _saved(before, RANK)
        people.append({
            "entry": entry, "gain": gain, "joined": joined,
            "active": None if active is None else max(0, active),
            # a new best day: only on boards where a best day means something, and not for someone
            # who is new (everything they have done is a best)
            "pb": bool(plain and not joined and was_best and entry["best"] > was_best),
            "move": was_rank - entry["rank"] if was_rank and person_key(entry) in ranked_keys else 0,
        })

    positive = [item for item in people if item["gain"] > 0]
    positive.sort(key=lambda item: (-item["gain"], -item["entry"]["total"], item["entry"]["name"]))
    if not positive:
        return None         # nobody was active this week: no weekly board at all
    crew = sum(item["gain"] for item in positive)
    climbs = [item for item in people if item["move"] > 0]
    climber = max(climbs, key=lambda item: (item["move"], item["gain"])) if climbs else None
    return {
        "top": [{"entry": item["entry"], "gain": item["gain"], "active": item["active"], "pb": item["pb"],
                 "new": item["joined"] or person_key(item["entry"]) not in ranked_keys,
                 "streak": boards_in_a_row(item["entry"], history),
                 "share": 100.0 * item["gain"] / crew}
                for item in positive[:WEEKLY_TOP]],
        "newcomers": [(item["entry"], item["gain"]) for item in positive if item["joined"]],
        "crew": crew,
        "climber": {"entry": climber["entry"], "move": climber["move"]} if climber else None,
        "label": "this week" if (now - since).days <= WEEK_DAYS + 2 else "since {}".format(since.strftime("%b %-d")),
    }


SEAL = re.compile(r"^~(\d+):([0-9a-f]{8})~")

def unseal(stored):
    """(snapshot text, error). Text without a header is an earlier version, saved before sealing."""
    match = SEAL.match(stored)
    if not match:
        return stored, None
    body = stored[match.end():]
    if len(body) != int(match.group(1)) or "{:08x}".format(zlib.crc32(body.encode("utf-8")) & 0xFFFFFFFF) != match.group(2):
        return None, "failed its integrity check"
    return body, None


def read_snapshot(text):
    """(snapshot, error). Empty text is just no snapshot yet; text that is damaged
    or does not parse is an error, so it is never mistaken for a first run."""
    if not str(text or "").strip():
        return None, None
    body, error = unseal(text)
    snapshot = parse_snapshot(body) if body is not None else None
    if snapshot is None:
        return None, "snapshot row exists but is unreadable ({}); left as it is".format(
            error or "corrupt or cut off")
    return snapshot, None


# <<< SYNCED FROM spotter/spotter.py AND leaderboard/leaderboard.py <<<


# ============================================================================================= what the table gives

def decode(body):
    """The query endpoint returns schema and data as arrays-of-arrays."""
    columns = [f.get("name") for group in as_dict(body).get("schema", []) for f in group]
    rows = []
    for row in as_dict(body).get("data", []):
        rows.append(dict(zip(columns, [v for group in row for v in group])))
    return rows


def read_rows(cfg, user_id, warnings):
    """The person's activity rows (one per activity they log), or None when they could not be read. A person who logs
    nothing is [] -- not the same thing. Only the days are read: a row's `total` can be 47,000 characters."""
    if cfg["preview"]:
        return [r for r in cfg["rows"] if isinstance(r, dict) and text_of(r.get("row_type")).endswith("_users")]
    if not cfg["workato_api_token"]:
        warnings.append("no workato_api_token: the guide has no personal part")
        return None
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Content-Type": "application/json"}
    url = DATA_TABLES_API + cfg["table_id"] + "/query"
    payload = {"where": {"id": {"$eq": user_id}}, "select": ["row_type", "id", "name", "heatmap_dates"], "limit": 200}
    rows = []
    for _page in range(5):
        body, error = _send_json(url, headers, payload)
        if error:
            warnings.append("table read failed: " + clip(error, 200))
            return None
        rows += decode(body)
        token = as_dict(body).get("continuation_token")
        if not token:
            break
        payload["continuation_token"] = token
    return [r for r in rows if text_of(r.get("row_type")).endswith("_users")]


def person_stats(rows, today):
    """The guide's view of a person: badges, progress, next step, the last weeks."""
    person = badge_person(rows or [])
    counts = badge_counts(person, today)
    dates = badge_dates(person, today)
    progress = badge_progress(person, today)
    ahead = next_badges(person, today, set(counts))
    monday = _monday(today)
    per_week = Counter(_monday(d) for d in person["days"] if d <= today)
    weeks = [(monday - timedelta(days=7 * back), per_week.get(monday - timedelta(days=7 * back), 0))
             for back in range(WEEKS_SHOWN - 1, -1, -1)]
    return {"person": person, "counts": counts, "dates": dates, "progress": progress, "ahead": ahead, "weeks": weeks,
            "days": len(person["days"]), "badges": len(counts), "streak": progress["streak"], "explored": progress["explorer"]}


# ============================================================================================= journeys

JOURNEY_FAMILIES = (("streak", "Streak Builder", ":fire:"), ("steady", "Habit Builder", ":repeat:"),
                    ("explorer", "Explorer", ":compass:"), ("month", "Month Mover", ":calendar:"),
                    ("allround", "All-Rounder", ":jigsaw:"), ("perfect", "Perfect Weeks", ":white_check_mark:"),
                    ("weekend", "Weekend Warrior", ":sunny:"), ("triple", "Triple Threat", ":trident:"))
JOURNEY_UNIT = {"streak": "working days in a row", "steady": "weeks in a row", "explorer": "activities tried", "month": "days this month"}
STATUS_LINE = {"done": "🏅 Completed", "live": "🟢 Live", "new": "⚪ Not started"}


def journeys_of(stats):
    """[journey]: Getting started, then one per badge family. A journey is
    {key, name, emoji, steps: [{label, about, done, when, left}], done, total, status, now}. stats None = no personal data:
    every step is open and `known` is False."""
    known = stats is not None
    counts = stats["counts"] if known else {}
    dates = stats["dates"] if known else {}
    progress = stats["progress"] if known else {}
    out = []
    first = [("Log your first activity", "a post like `iplanked 60`", known and stats["days"] >= 1),
             ("Log on 3 different days", "any activity, any days", known and stats["days"] >= 3),
             ("Try 3 different activities", "steps, yoga, pushups, reading", known and progress.get("explorer", 0) >= 3),
             ("Reach 5 working days in a row", "weekends never break it", known and "streak_5" in counts)]
    steps = [{"label": l, "about": a, "done": bool(d), "when": None, "left": ""} for l, a, d in first]
    out.append(make_journey("start", "Getting started", ":seedling:", steps, ""))
    for family, name, emoji in JOURNEY_FAMILIES:
        tiers = next((t for f, _e, t in BADGE_FAMILIES if f == family), ())
        steps = []
        value = progress.get(family) if family in BADGE_CHASE else None
        for need, badge, about in tiers:
            badge_id = "{}_{}".format(family, need)
            left = ""
            if value is not None and badge_id not in counts and need > value:
                left = "{} {}".format(need - value, BADGE_CHASE[family])
            steps.append({"label": badge, "about": about, "done": badge_id in counts, "when": dates.get(badge_id), "left": left})
        now = ""
        if known and value:
            now = "Now {} {}".format(value, JOURNEY_UNIT[family])
        out.append(make_journey(family, name, emoji, steps, now))
    return out


def make_journey(key, name, emoji, steps, now):
    done = sum(1 for s in steps if s["done"])
    live = bool(now) or done
    return {"key": key, "name": name, "emoji": emoji, "steps": steps, "done": done, "total": len(steps),
            "status": "done" if steps and done == len(steps) else "live" if live else "new", "now": now}


def order_journeys(journeys):
    rank = {"live": 0, "new": 1, "done": 2}
    return sorted(journeys, key=lambda j: (rank[j["status"]], -(j["done"] / j["total"] if j["total"] else 0)))


def bar(done, total, cells=BAR_CELLS):
    full = int(round(cells * done / total)) if total else 0
    return "▰" * full + "▱" * (cells - full)


def journey_text(j):
    """A journey as a card: name and status, the bar, a tick or an empty box per step, and one line on what is next."""
    marks = "\n".join("{} {}".format("✅" if s["done"] else "⬜", sx(s["label"])) for s in j["steps"])
    text = "*{} {}*   {}\n{}  {} / {}\n{}".format(j["emoji"], sx(j["name"]), STATUS_LINE[j["status"]],
                                                  bar(j["done"], j["total"]), j["done"], j["total"], marks)
    ahead = next((s for s in j["steps"] if not s["done"]), None)
    bits = [j["now"]] if j["now"] else []
    if ahead and ahead["about"] and j["key"] != "start":
        bits.append("next: " + ahead["about"])
    if bits:
        text += "\n_{}_".format(sx(" · ".join(bits)))
    return text


def day_text(day):
    return "{} {}".format(day.day, day.strftime("%b")) if day else ""


# ============================================================================================= the look


class Look(object):
    """Which features the view uses; hands out block ids that are the same on every run."""

    def __init__(self, features):
        self.features = frozenset(features)
        self._n = Counter()

    def on(self, feature):
        return feature in self.features

    def bid(self, kind):
        self._n[kind] += 1
        return "cg_{}_{}".format(kind, self._n[kind])

    def without(self, features):
        return Look(self.features - set(features))


def header(look, text, level=2):
    block = {"type": "header", "block_id": look.bid("head"), "text": pt(text, 150)}
    if look.on("headers"):
        block["level"] = level
    return block


def section(look, text, **extra):
    return dict({"type": "section", "block_id": look.bid("sec"), "text": mrk(clip(text, SECTION_MAX) or " ")}, **extra)


def context(look, *texts):
    return {"type": "context", "block_id": look.bid("ctx"), "elements": [mrk(clip(t, 2900)) for t in texts if t][:10]}


def divider(look):
    return {"type": "divider", "block_id": look.bid("div")}


def button(label, action_id, value="", primary=False):
    block = {"type": "button", "text": pt(label), "action_id": action_id, "value": clip(value or action_id, 1900)}
    if primary:
        block["style"] = "primary"
    return block


def actions(look, *elements):
    return {"type": "actions", "block_id": look.bid("act"), "elements": list(elements)[:25]}


def tiles(look, label, pairs):
    """Numbers side by side: a grid (layout) when tiles is on, fields otherwise. pairs = [(label, value, note)]."""
    pairs = [p for p in pairs if p]
    texts = ["*{}*\n{}{}".format(v, sx(l), "\n_{}_".format(sx(n)) if n else "") for l, v, n in pairs]
    fields = {"type": "section", "block_id": look.bid("fields"), "fields": [mrk(clip(t, FIELD_MAX)) for t in texts[:10]]}
    if not look.on("tiles"):
        return [fields]
    per_row = 2 if len(texts) in (4, 8) else TILES_PER_ROW
    rows = [{"items": [{"block": {"type": "section", "block_id": look.bid("tile"), "text": mrk(clip(t, 600))},
                        "width": "standard", "horizontal_alignment": "center"} for t in texts[s:s + per_row]]}
            for s in range(0, len(texts), per_row)]
    return [{"type": "layout", "block_id": look.bid("tiles"), "label": clip(label, 100), "is_label_visible": False,
             "grid_lines": "outer", "rows": rows}]


def nav_blocks(look, current):
    """The whole menu, as rows of buttons at the top of every page: the one you are on is blue."""
    buttons = [button(label, ACT_OPEN + key, key, key == current) for key, label in SECTIONS]
    return [actions(look, *buttons[i:i + NAV_PER_ROW]) for i in range(0, len(buttons), NAV_PER_ROW)]


# ============================================================================================= leaderboards
#
# A board is read from the same table, with the leaderboard step's own rules (the synced block): who is ranked (MIN_DAYS logged
# days), how ties are ranked, and the weekly top three, which is what each person added since the last board that was posted a
# week or more ago (compute_weekly, from the board's saved snapshot). Totals are live; only the week's starting line is the
# snapshot's. People who opted out are left off, as on the posted boards.

BOARD_TOP = 10                                   # rows of the standings
BOARD_MIN_PEOPLE = 3                             # a board is not shown until this many people are ranked


def board_key_of(value):
    """'isteps', 'ISTEPS' or 'steps' -> 'ISTEPS'; '' when it is no activity."""
    word = text_of(value).strip().upper()
    for key in (word, "I" + word):
        if key in ACTIVITY_FACTS:
            return key
    return ""


def board_config(key, min_days=1):
    """The leaderboard step's config for an activity: only what the functions copied from it read. min_days 1 ranks everyone who has
    logged, as iprofile.py's rankings do (the posted boards use MIN_DAYS, 5): board_min_days sets it."""
    facts = ACTIVITY_FACTS[key]
    return {"activity": facts["row_type"][:-len("_users")], "row_type": facts["row_type"],
            "unit": facts["unit"] if facts["unit"] in ("minutes", "seconds") else "", "noun": facts["unit"],
            "game": False, "challenge": False, "points": False, "walk": False, "min_days": min_days}


def activity_board(rows, config):
    """Everyone on an activity's board, biggest total first. leaderboard.build_board's rule for an activity (a test holds the two equal)."""
    board = []
    for row in rows:
        if row.get("row_type") != config["row_type"] or truthy(row.get("leaderboard_optout")):
            continue
        sessions = _numbers(session_list(row))
        if not sessions:
            continue
        dates = _dates(row.get("heatmap_dates"))
        best_day = int(max(sessions))
        best_set = int(row.get("personal_best_single_set") or 0)
        if not 0 < best_set <= best_day:
            best_set = best_day
        tier = str(row.get("plank_tier") or "").strip()
        if tier.lower() in ("none", "not started"):
            tier = ""
        board.append({"id": row.get("id") or "", "name": row.get("name") or "", "tier": tier, "total": int(sum(sessions)), "best": best_day,
                      "best_set": best_set, "logs": len(sessions), "days": len(set(dates)), "last": max(dates) if dates else ""})
    board.sort(key=lambda entry: (-entry["total"], entry["name"]))
    assign_ranks(board)
    return board


def query_rows(cfg, where, select, warnings, pages=30):
    """Rows of the activity table matching `where`, every page; None when a read failed."""
    headers = {"Authorization": "Bearer " + cfg["workato_api_token"], "Content-Type": "application/json"}
    url = DATA_TABLES_API + cfg["table_id"] + "/query"
    payload = {"where": where, "select": select, "limit": 200}
    rows = []
    for _page in range(pages):
        body, error = _send_json(url, headers, payload)
        if error:
            warnings.append("table read failed: " + clip(error, 200))
            return None
        rows += decode(body)
        token = as_dict(body).get("continuation_token")
        if not token:
            return rows
        payload["continuation_token"] = token
    warnings.append("the board has more people than {} pages hold".format(pages))
    return rows


def read_board_rows(cfg, config, warnings):
    if cfg["preview"]:
        return [r for r in cfg["rows"] if isinstance(r, dict) and r.get("row_type") == config["row_type"]]
    if not cfg["workato_api_token"]:
        warnings.append("no workato_api_token: the leaderboard cannot be read")
        return None
    select = ["row_type", "id", "name", "heatmap_dates", "plank_tier", "personal_best_single_set", "leaderboard_optout"]
    return query_rows(cfg, {"row_type": {"$eq": config["row_type"]}}, select + [c for c in TOTAL_COLUMNS if c not in select], warnings)


def read_history(cfg, config, warnings):
    """The runs the board has saved, oldest first ([] when there are none or they cannot be read: no weekly board then)."""
    if cfg["preview"]:
        stored = cfg["snapshot_text"]
    elif not cfg["workato_api_token"]:
        return []
    else:
        rows = query_rows(cfg, {"row_type": {"$eq": config["activity"] + SNAPSHOT_SUFFIX}}, list(STORE_COLUMNS), warnings, pages=1)
        stored = "".join(text_of(rows[0].get(c)) for c in STORE_COLUMNS) if rows else ""
    snapshot, error = read_snapshot(stored)
    if error:
        warnings.append("the board's saved runs could not be read: " + clip(error, 160))
    return snapshot["history"] if snapshot else []


def load_board(cfg, key, viewer, warnings, result):
    """What one activity's leaderboard page shows: {state: ok | empty | failed, ...}."""
    config = board_config(key, cfg["board_min_days"])
    rows = read_board_rows(cfg, config, warnings)
    if rows is None:
        return {"state": "failed", "config": config}
    board = activity_board(rows, config)
    qualified = qualify(board, config)
    starters = getting_started(board, qualified)
    everyone = list(qualified) + list(starters)
    now = datetime.fromtimestamp(cfg["now"] or _now(), timezone.utc)
    weekly = compute_weekly(everyone, {person_key(e) for e in qualified}, read_history(cfg, config, warnings), config, now) if everyone else None
    mine = next((e for e in everyone if viewer and e["id"] == viewer), None)
    images = avatars(cfg, [e["id"] for e in qualified[:BOARD_TOP]])
    result.update({"board": key, "board_people": len(everyone)})
    return {"state": "ok" if everyone else "empty", "min_people": cfg["board_min_people"], "config": config, "qualified": qualified, "starters": starters, "weekly": weekly,
            "people": len(everyone), "all_time": sum(e["total"] for e in everyone), "mine": mine, "ranked": mine in qualified if mine else False,
            "images": images}


def avatars(cfg, ids):
    """{person id: Slack photo URL} for the people shown, read side by side (users.info). A photo that cannot be read is just left out."""
    ids = [i for i in ids if i]
    if cfg["preview"] or not cfg["slack_bot_token"] or not ids:
        return {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        found = list(pool.map(lambda uid: slack_user(cfg["slack_bot_token"], uid).get("image", ""), ids))
    return {uid: url for uid, url in zip(ids, found) if text_of(url).startswith("https://")}


def rule_text(config):
    """'logged' / 'logged 5 days': what it takes to be on a board."""
    return "logged" if config["min_days"] <= 1 else "logged {} days".format(config["min_days"])


def amount(value, config):
    """1,200 steps / 2h 05m: the figure in the activity's own unit."""
    text = humanize(value, config)
    return text if config["unit"] else "{} {}".format(text, config["noun"])


def board_word(key):
    return key.lower()


# ============================================================================================= the sections


class Ctx(object):
    """Everything a section needs: who, when, what the table said."""

    def __init__(self, user_id="", first="", today=None, stats=None, rows=None, personal="none", filt="all", journey=""):
        self.user_id, self.first, self.today = user_id, first, today or date.today()
        self.scroll = False                                                  # True when every section is on one page
        self.home_stats = False                                              # True: the home page shows your own numbers
        self.board_key, self.board = "", None                                # the activity whose leaderboard is open, and what was read
        self.stats, self.rows, self.personal = stats, rows, personal          # personal: ok | off | failed | none
        self.filt, self.journey = filt if filt in dict(FILTERS) else "all", journey


# ---- what the guide says about the game. Every figure comes from Spotter's own constants (the synced block above), so
# ---- a retuned ladder, a new activity or a longer route changes the guide with the next sync and nobody retypes it.

FAMILY_TITLES = (("strength", ":muscle: Strength"), ("endurance", ":runner: Endurance"),
                 ("habit", ":athletic_shoe: Daily habits"), ("stillness", ":lotus: Stillness & making"))


def and_list(items):
    items = [text_of(i) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def plural_name(key):
    """pushups, planks, cold showers: the activity's name, lower case, in the plural."""
    name = ACTIVITY_FACTS[key]["name"].lower()
    return name if name.endswith("s") else name + "s"


def hour_label(hour):
    return "{}{}".format(hour % 12 or 12, "am" if hour % 24 < 12 else "pm")


def span_label(hours):
    """(23, 0, 1, 2, 3) -> '11pm and 4am': from the first hour to the end of the last."""
    return "{} and {}".format(hour_label(hours[0]), hour_label((hours[-1] + 1) % 24))


def usual_rungs():
    """How many rungs a tier ladder usually has (one activity has a longer one, so not the maximum)."""
    return Counter(len(f["tiers"]) for f in ACTIVITY_FACTS.values() if f["tiers"]).most_common(1)[0][0]


def a_rung_ladder(rungs):
    """'a 10-rung ladder', 'an 8-rung ladder'."""
    return "{} {}-rung ladder".format("an" if str(rungs)[0] == "8" or rungs in (11, 18) else "a", rungs)


def mark_text(activity, key):
    """The first round number on a person's own ladder: '100 pushups', '3 hours of yoga'."""
    value, facts = PERSONAL_MARKS[activity][0], ACTIVITY_FACTS[key]
    if facts["unit"] == "reps":
        return "{:,} {}".format(value, plural_name(key))
    if facts["unit"] in ("minutes", "seconds"):
        hours = value / 60.0
        return "{:g} {} of {}".format(hours, "hour" if hours == 1 else "hours", facts["name"].lower()) if hours >= 1 else \
            "{} minutes of {}".format(value, facts["name"].lower())
    return "{:,} {}".format(value, facts["unit"])


def ladder_line(key):
    facts = ACTIVITY_FACTS[key]
    return "*{}*   {}".format(sx(facts["name"]), sx(" → ".join(name for _t, name in facts["tiers"])))


def great_walk_facts():
    cities = []
    for stop in ROUTE:
        if stop[0] not in cities:
            cities.append(stop[0])
    return {"cities": len(cities), "km": int(round(LAP_KM)), "steps": km_to_steps(LAP_KM), "route": [s[0] for s in ROUTE]}


def facts_line():
    walk = great_walk_facts()
    rungs = usual_rungs()
    return "{} things to log  ·  {}-rung tier ladders  ·  {} badges  ·  a {:,} km walk round the world".format(
        len(ACTIVITY_FACTS), rungs, len(BADGES), walk["km"])


def log_menu(family):
    """One line per activity: its emoji, the word to type, its name and unit."""
    def line(key, f):
        note = "" if f["unit"].rstrip("s") in f["name"].lower() else " · " + sx(f["unit"])
        return "{} `{}`   {}{}".format(f["icon"] or ":small_blue_diamond:", key.lower(), sx(f["name"]), note)
    return "\n".join(line(key, f) for key, f in ACTIVITY_FACTS.items() if f["family"] == family)


def alias_line():
    by_target = {}
    for alias, target in TRIGGER_ALIASES.items():
        by_target.setdefault(target, []).append(alias.lower())
    parts = ["{} ({})".format(" and ".join("`{}`".format(a) for a in sorted(aliases)), ACTIVITY_FACTS[t]["name"].lower())
             for t, aliases in by_target.items() if t in ACTIVITY_FACTS]
    return "Also works: " + ", ".join(parts)


def weeks_blocks(look, stats):
    """Days logged in each of the last weeks: a bar chart, or a line of bars where charts is off."""
    weeks = stats["weeks"]
    if not any(v for _d, v in weeks):
        return []
    if look.on("charts"):
        labels = [day_text(d) for d, _v in weeks]
        return [{"type": "data_visualization", "block_id": look.bid("chart"), "title": "Days you logged, last {} weeks".format(WEEKS_SHOWN),
                 "chart": {"type": "bar", "series": [{"name": "Days", "data": [{"label": l, "value": v} for l, (_d, v) in zip(labels, weeks)]}],
                           "axis_config": {"categories": labels, "x_label": "Week of", "y_label": "Days"}}}]
    glyphs = "·▂▃▄▅▆▇█"                      # 0 days, then 1..7
    line = "".join(glyphs[min(7, v)] for _d, v in weeks)
    return [context(look, "*Last {} weeks*  {}  _(days logged per week)_".format(WEEKS_SHOWN, line))]


def your_numbers_blocks(look, ctx):
    """Your own three numbers and the next badge. Off unless home_stats is on: a welcome page is for everyone."""
    stats = ctx.stats
    if not (ctx.home_stats and stats and stats["days"]):
        return []
    blocks = tiles(look, "You so far", [("working days in a row", ":fire: {}".format(stats["streak"]), ""),
                                        ("activities tried", ":compass: {}".format(stats["explored"]), ""),
                                        ("badges earned", ":medal: {}".format(stats["badges"]), "")])
    if stats["ahead"]:
        badge, remaining, phrase = stats["ahead"][0]
        blocks.append(section(look, ":dart: *Next up*  {} {} for {} *{}*".format(remaining, phrase, badge["emoji"], sx(badge["name"]))))
    return blocks


def hub_blocks(look, ctx, scroll=False):
    """The first page, the same for everyone: what this is and how it works in three beats. The buttons above lead to the rest."""
    hello = "Hi {}. ".format(sx(ctx.first)) if ctx.first else ""
    blocks = [header(look, "Welcome to the Crew", 1),
              context(look, ":plank-3: {}Spotter counts what you do, cheers you on and keeps the score.".format(hello))]
    blocks += tiles(look, "How it works", [
        ("Type a word and a number", ":writing_hand: Log it", "isteps 8000"),
        ("Spotter answers in a thread", ":speech_balloon: Get a reply", "your streak, tier and any record"),
        ("Streaks, tiers and badges", ":fire: Keep going", "and a walk round the world")])
    blocks.append(context(look, facts_line()))
    blocks += your_numbers_blocks(look, ctx)
    if scroll:
        return blocks
    blocks.append(context(look, ":point_up: Tap a button above to explore. Type /info any time to open this again."))
    return blocks


def start_blocks(look, ctx):
    sets = and_list(sorted(plural_name(k) for k in SET_BASED))
    blocks = [header(look, ":rocket: Your first log", 2),
              section(look, ":one: *Pick a word*   every activity has one: `isteps` `iplanked` `iyoga` `iread` and the rest of the menu\n"
                            ":two: *Add a number*   `isteps 8000` · `iplanked 90` · `iyoga 20`\n"
                            ":three: *Post it in the channel*   Spotter reacts at once, then answers in the thread"),
              header(look, "Good to know", 2),
              section(look, ":busts_in_silhouette: *Several at once*   `isteps 8000 and iyoga 20`\n"
                            ":ballot_box_with_check: *Sets*   `ipushup 20, 20, 25`: list each set and Spotter adds them up ({})\n"
                            ":calendar: *Another day*   `iplanked 60 yesterday`, `on monday`, `3 days ago` or a date. No limit on how far back, "
                            "and it never disturbs a streak\n"
                            ":scroll: *Catching up*   one line per day, each with its date, in a single message\n"
                            ":question: *No number?*   Spotter asks you in the thread\n"
                            ":heavy_plus_sign: *Twice in a day*   the second log adds to the day".format(sx(sets))),
              context(look, "Your day follows your Slack time zone. A message over {} characters is not read as a log, so keep it short.".format(MAX_LOG_CHARS))]
    if ctx.personal != "off":
        blocks.append(divider(look))
        blocks.append(section(look, journey_text(journeys_of(ctx.stats)[0])))
        if ctx.personal == "failed":
            blocks.append(context(look, "Your progress could not be read just now."))
    return blocks


def log_blocks(look, ctx):
    blocks = [header(look, ":muscle: What you can log", 2)]
    for family, title in FAMILY_TITLES:
        menu = log_menu(family)
        if menu:
            blocks.append(section(look, "*{}*\n{}".format(sx(title), menu)))
    unranked = and_list(sorted(f["name"].lower() for f in ACTIVITY_FACTS.values() if not f["tiers"]))
    fixed = and_list(sorted(ACTIVITY_FACTS[k]["name"].lower() for k in FIXED_COUNT))
    blocks.append(context(look, alias_line()))
    blocks.append(context(look, "{}: each post counts as one, no number needed.   No tier ladder, tracked but not ranked: {}.".format(
        sx(fixed).capitalize(), sx(unranked))))
    return blocks


def score_blocks(look, ctx):
    rungs = usual_rungs()
    ranked = sum(1 for f in ACTIVITY_FACTS.values() if f["tiers"])
    return [header(look, ":fire: How you score", 2),
            section(look, ":fire: *Streaks*\nWorking days in a row, counted for each activity. Weekends never break a streak and never add to it. "
                          "Spotter celebrates streaks of {} days.".format(" · ".join(str(n) for n in STREAK_MILESTONES))),
            section(look, ":snowflake: *Freezes*\nReaching a new tier earns a freeze. If your next log comes after one missed working day, the freeze "
                          "covers it and the streak carries on. Without one the streak starts again at 1, and Spotter just welcomes you back."),
            section(look, ":trophy: *Tiers*\n{} activities have {}, set by everything you have ever logged. Tiers only go up.".format(
                ranked, a_rung_ladder(rungs))),
            section(look, ladder_line("ISTEPS") + "\n" + ladder_line("IPUSHUP")),
            section(look, ":calendar: *Filling in a day*\nA late log adds to your totals and your tiers, but never disturbs a streak that has moved on."),
            context(look, "A day is your day: Spotter uses your Slack time zone.")]


def moments_blocks(look, ctx):
    walk = great_walk_facts()
    quiet = and_list(sorted(ACTIVITY_FACTS[k]["name"].lower() for k in QUIET_VERB if k in ACTIVITY_FACTS))
    sets = and_list(sorted(plural_name(k) for k in SET_BASED))
    odds = int(round(100.0 / GOLDEN_TS_CUTOFF))
    channel = CHANNEL_LADDERS
    every = "steps every {:,}, pushups every {:,} and planks every {}".format(
        channel["step_users"]["rungs"][0], channel["pushup_users"]["rungs"][0],
        "hour" if channel["plank_users"]["rungs"][0] == 3600 else "{:,} seconds".format(channel["plank_users"]["rungs"][0]))
    steps_up = AMOUNT_REACTIONS["ISTEPS"]
    blocks = [header(look, ":sparkles: Big moments", 2),
              section(look, ":crown: *Records*\nSpotter watches four: the channel's best single day, the channel's best single set ({}), your best day "
                            "and your best set. Break the channel's and everyone hears about it, with a banner.\nThe quiet practices ({}) get their "
                            "records noted gently: no trophy, no margin.".format(sx(sets), sx(quiet))),
              section(look, ":star2: *Golden logs*\nAbout 1 log in {} turns golden. It is a surprise, and never twice within {} days.".format(
                  odds, GOLDEN_COOLDOWN_DAYS)),
              section(look, ":tada: *Milestones*\nYour own round numbers are celebrated the moment you pass them: {}, {}, {}. The first takes about a week of "
                            "doing it, and the ladder never runs out.\nThe channel has milestones too: {}. Anything else gets them once {} people do it.".format(
                                mark_text("pushup", "IPUSHUP"), mark_text("step", "ISTEPS"), mark_text("yoga", "IYOGA"), every,
                                CHANNEL_MILESTONE_MIN_PEOPLE)),
              section(look, ":medal: *Badges*\n{} badges in {} families, earned by showing up and never by volume. See My journeys.".format(
                  len(BADGES), len(BADGE_FAMILIES))),
              section(look, ":sparkles: *Reactions*\nEvery log gets an emoji straight away. Extra ones for a {:,}-step day (and {}), a record, a badge, a golden log, "
                            "a log between {} (night owls) or {} (early birds).".format(
                                steps_up[0][0], " · ".join("{:,}".format(n) for n, _e in steps_up[1:]), span_label(NIGHT_HOURS), span_label(EARLY_HOURS))),
              header(look, ":earth_africa: The {}".format(JOURNEY_NAME.replace("The ", "")), 2)]
    blocks += tiles(look, "The Great Walk", [("cities on the way", ":round_pushpin: {}".format(walk["cities"]), "and back to the start"),
                                             ("round the world", ":globe_with_meridians: {:,} km".format(walk["km"]), ""),
                                             ("steps for one lap", ":athletic_shoe: {:.1f} million".format(walk["steps"] / 1e6), "at {} m a step".format(JOURNEY_STRIDE_M))])
    blocks.append(section(look, "Everyone's steps are added together and walked round the world. Nobody is ranked. When the crew reaches a stop, the Friday "
                                "post says so.\n{}".format(sx(" → ".join(walk["route"])))))
    return blocks


def week_blocks(look, ctx):
    return [header(look, ":calendar: The week", 2),
            section(look, ":dart: *Monday: weekly challenges*\nOne goal for each activity the crew logs and two for each game, each with an Accept button. "
                          "Goals come from what the crew really does, so the first level (about 70% of a typical week) is comfortably within reach. "
                          "Accept it, log as usual, and Spotter tells you when you clear it."),
            section(look, ":bar_chart: *Boards*\nA leaderboard for each activity and each game, with rank changes and trends. The Great Walk gets a "
                          "dashboard instead, with nobody ranked."),
            section(look, ":newspaper: *Friday: the week in one post*\nA headline, the numbers, first logs, comebacks, personal bests, every badge earned, "
                          "who showed up when, one top contributor for each activity (the count starts from zero every week) and the next milestone. "
                          "No all-time league table."),
            section(look, ":sunrise: *Every morning*\nA short nudge about one activity, ending with the exact word to log it, and a Take a break row "
                          "of game buttons."),
            section(look, ":book: *Story Relay*\nOne true story a week. Monday to Thursday a chapter arrives with two plot twists to pick from; on Friday "
                          "you read the story the team built, and how it really ended."),
            context(look, "Once a month there is also an email with the crew's month: people active, check-ins and the Great Walk map.")]


def play_blocks(look, ctx):
    return [header(look, ":video_game: Games", 2),
            section(look, ":brain: *iMemory*   `imemory`\nA short-term memory game in a thread. Watch the list of words, then say whether a word was on it. "
                          "The list grows as you get it right.\n`imemoryimage` plays it with emoji pictures, `imatch` is a pairs game."),
            section(look, ":1234: *iMath*   `iadd` `isub` `imultiple` `iaverage` `idivide`\nTap the right answer before the clock runs out. Every right "
                          "answer makes the next one harder. Add `daily` for today's shared set: `iadd daily`."),
            section(look, ":wind_blowing_face: *iBoxBreath*   `iboxbreath`\nA guided breathing session in a thread, logged as pranayama minutes."),
            section(look, ":game_die: *Tambola*   `itambola`\nThe classic numbers game, played in the channel with your own ticket. Start one by typing "
                          "the word, or from the DiceUp home tab."),
            context(look, "Games have their own boards and weekly goals too.")]


def commands_blocks(look, ctx):
    return [header(look, ":keyboard: Commands", 2),
            section(look, ":bar_chart: */iprofile*\nYour own numbers: totals, personal bests, streaks, tiers and badges. Only you see it."),
            section(look, ":crossed_swords: */ichallenge*\nChallenge someone to hit a number. When one of their sessions reaches it, Spotter announces "
                          "the answer to the channel."),
            section(look, ":spiral_calendar_pad: */ievent*\nA dated challenge. An organiser picks a window and some activities, people press Join, and "
                          "every log inside the window counts towards that event's own boards."),
            section(look, ":pray: */igratitude*\nShare something you are grateful for. It is posted to the channel anonymously."),
            section(look, ":scales: */iweight*\nLog weight, body fat, muscle and meals, privately. Set a goal and Spotter celebrates when you hit it, "
                          "without naming you unless you choose."),
            section(look, ":information_source: */info*\nThis guide. Type `{} @name` in the channel to send someone a welcome button.".format(WELCOME_WORD)),
            section(look, ":speech_balloon: *Ask Planky*\nMention Planky with a question.")]


def journeys_blocks(look, ctx, scroll=False):
    journeys = order_journeys(journeys_of(ctx.stats))
    shown = [j for j in journeys if ctx.filt == "all" or (ctx.filt == "live" and j["status"] != "done") or (ctx.filt == "done" and j["status"] == "done")]
    blocks = [header(look, ":trophy: My journeys", 2), context(look, "Badges are earned by showing up (streaks, steady weeks, perfect weeks, variety), never by volume.")]
    if ctx.personal == "failed":
        blocks.append(context(look, "Your progress could not be read just now, so every step shows open. Try again in a minute."))
    elif ctx.personal == "off":
        blocks.append(context(look, "Progress is switched off here, so every step shows open."))
    if not scroll:
        blocks.append(actions(look, *[button(label, ACT_FILTER + key, key, key == ctx.filt) for key, label in FILTERS]))
    blocks.append(context(look, "Showing {} result(s).".format(len(shown)) if not scroll else "Nothing to do but show up."))
    if ctx.stats:
        blocks += weeks_blocks(look, ctx.stats)
    for j in shown:
        blocks.append(divider(look))
        extra = {} if scroll else {"accessory": button("View details", ACT_JOURNEY + j["key"], j["key"])}
        blocks.append(section(look, journey_text(j), **extra))
    if not shown:
        blocks.append(section(look, "Nothing here yet. Log something and come back."))
    return blocks


def journey_detail_blocks(look, ctx):
    journey = next((j for j in journeys_of(ctx.stats) if j["key"] == ctx.journey), None)
    if journey is None:
        return journeys_blocks(look, ctx)
    blocks = [header(look, "{} {}".format(journey["emoji"], journey["name"]), 2),
              context(look, "{}   ·   {} of {} done".format(STATUS_LINE[journey["status"]], journey["done"], journey["total"])),
              section(look, "{}  {} / {}".format(bar(journey["done"], journey["total"]), journey["done"], journey["total"]))]
    for s in journey["steps"]:
        if s["done"]:
            note = "earned {}".format(day_text(s["when"])) if s["when"] else "earned"
        else:
            note = s["left"] or "not yet"
        blocks.append(section(look, "{} *{}*\n{}\n_{}_".format("✅" if s["done"] else "⬜", sx(s["label"]), sx(s["about"]), sx(note))))
    if journey["now"]:
        blocks.append(context(look, journey["now"]))
    blocks.append(actions(look, button("← All journeys", ACT_OPEN + "journeys", "journeys")))
    return blocks


def leaderboard_blocks(look, ctx):
    """The menu: one button for every activity, grouped the way the log menu is."""
    blocks = [header(look, ":bar_chart: Leaderboards", 2),
              context(look, "Pick an activity: its board shows the current leader, this week's top 3 and the top ten, with photos.")]
    for family, title in FAMILY_TITLES:
        buttons = [button("{} {}".format(f["icon"] or ":small_blue_diamond:", f["name"]), ACT_BOARD + board_word(key), board_word(key))
                   for key, f in ACTIVITY_FACTS.items() if f["family"] == family]
        if buttons:
            blocks.append(section(look, "*{}*".format(sx(title))))
            blocks.append(actions(look, *buttons))
    blocks.append(context(look, "Everyone who has logged an activity is ranked on its board. Totals are live. Anyone who opted out is left off."))
    return blocks


def board_nav(look, key):
    """Back to the menu, the activities either side, and a refresh."""
    keys = list(ACTIVITY_FACTS)
    at = keys.index(key)
    before, after = keys[(at - 1) % len(keys)], keys[(at + 1) % len(keys)]
    return actions(look, button("← All boards", ACT_OPEN + "leaderboard", "leaderboard"),
                   button("‹ {}".format(ACTIVITY_FACTS[before]["name"]), ACT_BOARD + board_word(before), board_word(before)),
                   button("{} ›".format(ACTIVITY_FACTS[after]["name"]), ACT_BOARD + board_word(after), board_word(after)),
                   button("Refresh", ACT_BOARD + board_word(key), board_word(key)))


def leader_block(look, board):
    config, qualified = board["config"], board["qualified"]
    leader = qualified[0]
    tied = [e for e in qualified if e["rank"] == 1]
    days = max(1, leader["days"])
    lines = [":crown: *CURRENT LEADER*", "*{}*   {}".format(sx(clip(leader["name"] or "?", 40)), amount(leader["total"], config)),
             "{} days logged  ·  {} a day  ·  best day {}".format(leader["days"], amount(leader["total"] // days, config), amount(leader["best"], config))]
    if len(tied) > 1:
        lines.append("_shares the lead with {}_".format(sx(and_list([clip(e["name"], 24) for e in tied[1:4]]))))
    elif len(qualified) > 1:
        lines.append("_{} ahead of {}_".format(amount(leader["total"] - qualified[1]["total"], config), sx(clip(qualified[1]["name"], 24))))
    if leader["tier"]:
        lines.append(":sparkles: {}".format(sx(leader["tier"])))
    return section(look, "\n".join(lines))


def weekly_blocks_for_page(look, board):
    config, weekly = board["config"], board["weekly"]
    if not weekly:
        return [section(look, ":trophy: *THIS WEEK'S TOP 3*"),
                context(look, "No weekly board yet. It appears once this board has been posted a week apart and someone has added to it.")]
    blocks = [section(look, ":trophy: *THIS WEEK'S TOP 3*   _{}_".format(sx(weekly["label"])))]
    pairs = []
    for place, item in enumerate(weekly["top"], start=1):
        entry = item["entry"]
        bits = []
        if item["active"] is not None:
            bits.append("{} of {} days".format(item["active"], WEEK_DAYS))
        bits.append("new" if item["new"] else "#{} overall".format(rank_text(entry)))
        if item["pb"]:
            bits.append("new best day")
        pairs.append(("+{}".format(amount(item["gain"], config)), "{} {}".format(MEDALS.get(place, ""), sx(clip(entry["name"] or "?", 16))), " · ".join(bits)))
    blocks += tiles(look, "This week's top 3", pairs)
    crew = "The crew added *{}* this week.".format(amount(weekly["crew"], config))
    if weekly["climber"]:
        crew += "  :rocket: Biggest climb: *{}* (up {}).".format(sx(clip(weekly["climber"]["entry"]["name"], 24)), weekly["climber"]["move"])
    if weekly["newcomers"]:
        crew += "  :wave: New: {}.".format(sx(and_list([clip(e["name"], 20) for e, _g in weekly["newcomers"][:4]])))
    blocks.append(context(look, crew))
    return blocks


def top_ten_blocks(look, board, viewer=""):
    """The ten biggest totals, one row each as on iprofile's leaders page: medal or place, name, the stats (total, best day, logs), the
    person's Slack photo on the right, and a divider after each profile."""
    config, qualified, images = board["config"], board["qualified"], board["images"]
    blocks = [section(look, ":bar_chart: *THE TOP {}*   _by total_".format(min(BOARD_TOP, len(qualified))))]
    for entry in qualified[:BOARD_TOP]:
        mark = MEDALS.get(entry["rank"]) if not entry.get("tied") else None
        you = "  :point_left: you" if viewer and entry["id"] == viewer else ""
        text = "{}  *{}*{}\n{} total  ·  best {}  ·  {} log{}".format(
            mark or "`#{}`".format(rank_text(entry)), sx(clip(entry["name"] or "?", 26)), you, amount(entry["total"], config),
            amount(entry["best"], config), entry["logs"], "" if entry["logs"] == 1 else "s")
        extra = {"accessory": {"type": "image", "image_url": images[entry["id"]], "alt_text": clip(entry["name"] or "profile photo", 100)}} \
            if entry["id"] in images else {}
        blocks.append(section(look, text, **extra))
        blocks.append(divider(look))
    if len(qualified) > BOARD_TOP:
        blocks.append(context(look, "and {} more ranked".format(len(qualified) - BOARD_TOP)))
    return blocks


def you_line(board, key):
    mine, config = board["mine"], board["config"]
    if mine is None:
        return ":wave: *You*   not on this board yet. Log `{}` to join it.".format(board_word(key))
    if board["ranked"]:
        return ":wave: *You*   #{} of {}  ·  {}  ·  {} days".format(rank_text(mine), len(board["qualified"]), amount(mine["total"], config), mine["days"])
    return ":wave: *You*   getting started: {} of {} days to join the ranking".format(mine["days"], config["min_days"])


def board_blocks(look, ctx):
    """One activity's board: the leader, the week's top three, the standings and where you stand."""
    key, board = ctx.board_key, ctx.board
    facts = ACTIVITY_FACTS[key]
    blocks = [header(look, "{} {} leaderboard".format(facts["icon"] or ":bar_chart:", facts["name"]), 2)]
    if board is None or board["state"] == "failed":
        blocks.append(context(look, "The board could not be read just now. Press Refresh to try again."))
    elif board["state"] == "empty":
        blocks.append(section(look, "Nobody is on the {} board yet. A board opens once {} people have {}. Log `{}` and be the first.".format(
            sx(facts["name"].lower()), board["min_people"], rule_text(board["config"]), board_word(key))))
    elif len(board["qualified"]) < board["min_people"]:
        blocks.append(section(look, ":hourglass_flowing_sand: *Not enough people yet*\nThe {} board opens once {} people have {}. Right now: {} ranked{}.".format(
            sx(facts["name"].lower()), board["min_people"], rule_text(board["config"]), len(board["qualified"]),
            ", {} getting started".format(len(board["starters"])) if board["starters"] else "")))
        blocks.append(section(look, you_line(board, key)))
    else:
        blocks.append(leader_block(look, board))
        blocks += weekly_blocks_for_page(look, board)
        blocks += top_ten_blocks(look, board, ctx.user_id)
        blocks.append(section(look, you_line(board, key)))
        notes = ["{} people  ·  {} all together".format(board["people"], amount(board["all_time"], board["config"]))]
        if board["starters"]:
            notes.append("{} still getting started".format(len(board["starters"])))
        blocks.append(context(look, "   ·   ".join(notes)))
    blocks.append(board_nav(look, key))
    return blocks


def loading_view(section_key, ctx, info, text):
    """A plain view with the menu on top and a waiting line: shown while a slower page is read."""
    look = Look(())
    return {"type": "modal", "title": pt(MODAL_TITLE, 24), "close": pt("Close", 24), "private_metadata": meta_text(section_key, ctx, info),
            "blocks": nav_blocks(look, section_key) + [context(look, ":hourglass_flowing_sand: " + text)]}


BUILDERS = {"home": hub_blocks, "start": start_blocks, "log": log_blocks, "score": score_blocks, "moments": moments_blocks,
            "journeys": journeys_blocks, "week": week_blocks, "play": play_blocks, "commands": commands_blocks,
            "leaderboard": leaderboard_blocks}
NEEDS_ROWS = ("start", "journeys")           # sections that read the person's rows (home too, when home_stats is on)


def fit(look, blocks):
    """At most MAX_BLOCKS: the end goes first, with a note."""
    if len(blocks) <= MAX_BLOCKS:
        return blocks
    return blocks[:MAX_BLOCKS - 1] + [context(look, "There is more than one page holds.")]


def meta_text(section_key, ctx, info):
    return json.dumps({"s": section_key, "f": ctx.filt, "j": ctx.journey, "b": ctx.board_key, "tz": info.get("tz_offset", ""), "n": info.get("first", "")},
                      separators=(",", ":"), ensure_ascii=False)[:3000]


def build_view(look, section_key, ctx, info, nav="buttons"):
    """The modal for a section: the buttons on top, the section's content below. nav scroll = every section on one page and no
    buttons that need a click."""
    ctx.scroll = nav == "scroll"
    if nav == "scroll":
        blocks = hub_blocks(look, ctx, scroll=True)
        for key, _label in SECTIONS:
            if key in ("home", "leaderboard"):             # a menu of buttons has no place on a page with none
                continue
            blocks.append(divider(look))
            blocks += journeys_blocks(look, ctx, scroll=True) if key == "journeys" else BUILDERS[key](look, ctx)
    elif section_key == "journeys" and ctx.journey:
        blocks = nav_blocks(look, "journeys") + journey_detail_blocks(look, ctx)
    elif section_key == "leaderboard" and ctx.board_key:
        blocks = nav_blocks(look, "leaderboard") + board_blocks(look, ctx)
    else:
        blocks = nav_blocks(look, section_key) + BUILDERS[section_key](look, ctx)
    return {"type": "modal", "title": pt(MODAL_TITLE, 24), "close": pt("Close", 24),
            "private_metadata": meta_text(section_key, ctx, info), "blocks": fit(look, blocks)}


def skeleton_view(section_key, ctx, info):
    """What opens first: plain blocks only, so Slack always takes it, and it is gone in a second. The buttons are already there."""
    look = Look(())
    return {"type": "modal", "title": pt(MODAL_TITLE, 24), "close": pt("Close", 24), "private_metadata": meta_text(section_key, ctx, info),
            "blocks": nav_blocks(look, section_key) + [header(look, "Welcome to the Crew", 1),
                                                       context(look, ":hourglass_flowing_sand: Opening your guide…")]}


# ============================================================================================= the old guide

def old_view():
    """The guide this recipe opened before (recipe step "Open modal 'How to use'"), word for word."""
    look = Look(())
    blocks = []
    for kind, text in OLD_GUIDE:
        if kind == "divider":
            blocks.append(divider(look))
        elif kind == "context":
            blocks.append(context(look, sx(text)))
        else:
            blocks.append(section(look, sx(text)))
    return {"type": "modal", "title": pt("How to use", 24), "close": pt("Close", 24), "blocks": blocks}


OLD_GUIDE = (
    ('section', "*:plank-3: Welcome to the Crew!*\n(We started as a plank channel. We've grown a lot since.)\n\n*:point_right: THE BASICS — START HERE*\n\n:camera_with_flash: Log it — iplanked 90, isteps 8000, iyoga 20\n:fire: Stack it — Show up again tomorrow and build your streak.\n:calendar: Backfill it — Forgot a day? Add yesterday, on monday, etc.\n:snowflake: Miss a day? — Freeze tokens protect your streak. Weekends don't break it.\nMultiple logs work too — iplanked 60 and 30 ipushup.\n\n "),
    ('section', '*:point_right: WHAT YOU CAN LOG — FITNESS*\n\n*:muscle: Strength*\nipushup · ipullup · isquat — reps\niworkout — minutes\niplanked — seconds\n\n*:runner: Endurance*\nirun · iswam · icardio · icycle — minutes\n\n'),
    ('context', 'Every trigger takes a number in the unit shown. No number? Send the trigger anyway — the bot will ask you.'),
    ('section', '*:point_right: MORE WAYS TO SHOW UP*\n\n*:athletic_shoe: Movement & Daily Habits*\nisteps — steps\nidance — minutes\niread — pages\nifast — hours\n\n*:lotus: Stillness & Creativity*\nimeditate · iyoga · isolitude · ibreathe · ichant — minutes\nijournal — minutes\niwrite — pages\nisketch · ipaint — minutes\n\n'),
    ('section', "*:point_right: THE GAME — KEEP GOING*\n\n:trophy: Tiers — Every activity has its own 10-rung ladder based on your all-time total. Tiers only go up.\n\n*Plank:*\nEnrolled → Plank 101 → 201 → 301 → 401 → 501 → Plank Professor → Core Faculty → Dean → Time Stops For You\n:dart: Streak milestones — 7, 14, 21, 30, 50 & 100 days.\n:crown: Channel records — Beat the best-ever day and the channel gets a celebration. Personal bests are noted in your thread.\n:snowflake: Freeze credits — Earn one at every new tier and it protects your next missed day.\n\n*Weekly leaderboards reward consistency, not just big numbers.*\n:bar_chart: /iprofile — Your totals, PBs, streaks, tiers and channel rank. Only you see it.\n:crossed_swords: /ichallenge — Challenge someone and let the logs settle the result.\n:pray: /igratitude — Share something you're grateful for. Posted to the channel anonymously.\n:question: /info - whenever you want to get updated triggers and features in the chnnel\n\n*:point_right: BONUS*\n:brain: Daily facts — A fresh health fact every day.\n:muscle: Weekly challenge — A new challenge every Monday.\n:question: Ask anything — Mention Planky with a question.\n\nDo the thing :muscle::skin-tone-4: → log it :right_anger_bubble: → repeat :repeat:\n\nThe floor, the pool, the mat, the sketchbook — it's yours. :plank-3:\n"),
    ('divider', ''),
    ('section', '*/iweight slash command*\n'),
    ('divider', ''),
    ('section', "*:rocket: Introducing /iweight - make your personal progress count as a team win*\n\nYour smart weighing machine already tracks your weight, body fat, and muscle. Most of that progress stays private and disappears into a chart only you ever see.\nWith /iweight, you can keep it private and still turn milestones into something the team can celebrate.\n\n*How it works*\n• /iweight → log your weight, body fat %, muscle %, and meals. Takes 15-20 sec.\n• Record the healthiest and least healthy thing you ate that day\n• Over time, spot patterns between what you eat and how your weight, body fat, and muscle are trending\n• See which food choices seem to move you closer to your goals — and which ones may be pulling you away\n• Set a target for weight, body fat, or muscle and watch your trend build over time\n• Hit a goal → Spotter automatically celebrates it in the channel :tada:\n\nStart small. Build momentum.\nDon't begin with a huge target.\n\nProgress becomes much easier to stick with when you're collecting achievable wins instead of waiting months for one big finish line. :dart:\n\n*:alarm_clock: We'll remind you, gently*\nOnce a week, Spotter drops you a quiet nudge — your trend so far, and one tap to log today's numbers. No pressure, no streak-shaming.\n• :white_check_mark: Check weight → opens your check-in right there, no need to remember the command\n• :alarm_clock: Remind me later → snoozes it, no hard feelings, we'll ask again next week\n• :no_bell: Don't remind me → turns weekly reminders off whenever you want; /iweight still works anytime you want to log yourself\n\n*Anonymous by design*\nNo name. No hints. No public stats attached to you.\nThe channel might simply see:\n:dart: Someone just hit their weight goal.\nEveryone can celebrate. Only you get the option to reveal who it was — immediately, later, or never.\nQuiet win or public win — always your choice.\n\n*Ready to start?*\n:point_right: /iweight"),
)


# ============================================================================================= welcoming people


def welcome_blocks(user_id, typed=False):
    """The message that carries the buttons. Plain blocks only: a message is no place to find out what Slack refuses."""
    look = Look(())
    lead = "<@{}> welcome to the Crew! :wave:".format(user_id) if user_id else "Welcome to the Crew! :wave:"
    return [
        {"type": "section", "block_id": "cg_welcome", "text": mrk("{}\nLog a plank, a walk or a page. Spotter counts it, cheers you on and keeps your streak.\n*Tap a button to start.*".format(lead))},
        actions(look, button(":rocket: Open the guide", ACT_OPEN + "home", "home", True), button("Start here", ACT_OPEN + "start", "start"),
                button("What to log", ACT_OPEN + "log", "log"), button("How you score", ACT_OPEN + "score", "score")),
        context(look, "Type /info any time to open it again.")]


def retry_blocks():
    look = Look(())
    return [{"type": "section", "block_id": "cg_retry", "text": mrk("The guide took too long to open. Tap to try again.")},
            actions(look, button(":rocket: Open the guide", ACT_OPEN + "home", "home", True))]


# ============================================================================================= reading the request


def section_of(value):
    word = SECTION_ALIASES.get(word_of(value), word_of(value))
    return word if word in SECTION_KEYS else "home"


def settings(inp):
    where = word_of(inp.get("welcome_where"))
    return {
        "payload": inp.get("payload"),
        "mode": word_of(inp.get("mode")),
        "slack_bot_token": text_of(inp.get("slack_bot_token")).strip(),
        "workato_api_token": text_of(inp.get("workato_api_token")).strip(),
        "table_id": text_of(inp.get("table_id")).strip() or DEFAULT_TABLE_ID,
        "look": "old" if word_of(inp.get("look")) == "old" else "new",
        "nav": "scroll" if word_of(inp.get("nav")) == "scroll" else "buttons",
        "features": choice(inp.get("features"), FEATURES, DEFAULT_FEATURES),
        "personal": word_of(inp.get("personal")) not in ("off", "no", "false", "0"),
        "welcome_where": where if where in ("dm", "channel", "off") else "dm",
        "welcome_channels": id_list(inp.get("welcome_channels")),
        "welcome_skip_active": truthy(inp.get("welcome_skip_active"), True),
        "welcome_word": word_of(inp.get("welcome_word")) or WELCOME_WORD,
        "admin_ids": id_list(inp.get("admin_ids")),
        "section": section_of(inp.get("section")),
        "home_stats": truthy(inp.get("home_stats")),
        "board": board_key_of(inp.get("board")),
        "board_min_people": max(1, to_int(inp.get("board_min_people"), BOARD_MIN_PEOPLE)),
        "board_min_days": max(1, to_int(inp.get("board_min_days"), 1)),
        "snapshot_text": text_of(inp.get("snapshot_json")),
        "preview": truthy(inp.get("preview")),
        "rows": parse_json(inp.get("rows_json"), []),
        "now": as_ts(inp.get("now")),
        "return_view": truthy(inp.get("return_view")),
        "time_budget": max(10, min(85, to_int(inp.get("time_budget"), TIME_BUDGET))),
    }


def classify(cfg):
    """(kind, event). kind: click | slash | join | typed | unknown. The event is whatever that kind needs, already read."""
    raw = cfg["payload"]
    forced = cfg["mode"]
    if not text_of(raw).strip():
        return "unknown", {}
    if forced in ("", "click"):
        hit = find_dict(raw, lambda d: isinstance(d.get("actions"), list) or d.get("type") == "block_actions")
        if hit:
            return "click", parse_click(hit)
        if forced == "click":
            return "unknown", {}
    if forced in ("", "slash"):
        ctx = find_dict(raw, lambda d: "trigger_id" in d and ("user" in d or "user_id" in d))
        if ctx:
            return "slash", {"user": text_of(ctx.get("user") or ctx.get("user_id")), "channel": text_of(ctx.get("channel") or ctx.get("channel_id")),
                             "trigger_id": text_of(ctx.get("trigger_id")), "name": text_of(ctx.get("user_name"))}
    if forced in ("", "join"):
        # Workbot's own join event, as the Welcome recipe passes it: {"type": "member_joined_channel", "user": ..., "channel": ..., "event_ts": ...}
        joined = find_dict(raw, lambda d: d.get("type") == "member_joined_channel" and d.get("user"))
        if joined:
            return "join", {"user": text_of(joined.get("user")), "channel": text_of(joined.get("channel")), "ts": text_of(joined.get("event_ts")),
                            "thread_ts": "", "text": "", "subtype": "channel_join", "bot": False}
    if forced in ("", "join", "typed"):
        msg = find_dict(raw, lambda d: ("ts" in d or "event_ts" in d) and "channel" in d and ("user" in d or "subtype" in d or "text" in d))
        if msg:
            event = {"user": text_of(msg.get("user")), "channel": text_of(msg.get("channel")), "ts": text_of(msg.get("ts") or msg.get("event_ts")),
                     "thread_ts": text_of(msg.get("thread_ts")), "text": text_of(msg.get("text")), "subtype": text_of(msg.get("subtype")),
                     "bot": bool(msg.get("bot_id"))}
            if forced == "join" or (forced == "" and event["subtype"] == "channel_join"):
                return "join", event
            if forced == "typed" or re.match(r"^\s*{}\b".format(re.escape(cfg["welcome_word"])), event["text"], re.I):
                return "typed", event
            return "unknown", event
    return "unknown", {}


def parse_click(payload):
    actions_list = payload.get("actions") if isinstance(payload.get("actions"), list) else []
    action = as_dict(actions_list[0]) if actions_list else {}
    view = as_dict(payload.get("view"))
    container = as_dict(payload.get("container"))
    return {
        "action_id": text_of(action.get("action_id")).strip(),
        "value": text_of(action.get("value")).strip(),
        "user": text_of(as_dict(payload.get("user")).get("id")).strip(),
        "trigger_id": text_of(payload.get("trigger_id")).strip(),
        "view_id": text_of(view.get("id")).strip() if text_of(view.get("type") or "modal") == "modal" else "",
        "meta": as_dict(parse_json(view.get("private_metadata"), {})),
        "channel": text_of(as_dict(payload.get("channel")).get("id") or container.get("channel_id")).strip(),
    }


# ============================================================================================= sending views


def refused(error, blocks, look):
    """The features Slack named in an invalid_arguments error (json pointers like /view/blocks/7/...), else the next in PEEL."""
    found = []
    for match in re.finditer(r"/blocks/(\d+)", error):
        index = int(match.group(1))
        if index >= len(blocks):
            continue
        block = blocks[index]
        kind = block.get("type")
        feature = "headers" if kind == "header" and "level" in block else FEATURE_OF.get(kind)
        if feature and look.on(feature) and feature not in found:
            found.append(feature)
    return found or next(([f] for f in PEEL if look.on(f)), [])


def show(cfg, view_id, build, look, result, warnings):
    """views.update with the view `build(look)` makes, a refused feature taken out at a time, down to the plain view.
    True when Slack took one."""
    last = ""
    for _attempt in range(len(FEATURES) + 2):
        try:
            view = build(look)
        except Exception as error:                                       # noqa: BLE001 - a building bug must not cost the guide
            warnings.append("building the view failed ({}: {}); the plain view was tried".format(type(error).__name__, clip(str(error), 160)))
            if not look.features:
                result["error"] = "the guide could not be built"
                return False
            look = look.without(look.features)
            continue
        result["look_used"] = ",".join(f for f in FEATURES if look.on(f)) or "plain"
        result["blocks"] = len(view["blocks"])
        if cfg["return_view"] or cfg["preview"]:
            result["view_json"] = json.dumps(view, ensure_ascii=False)
        if cfg["preview"]:
            return True
        result["method"] = "views.update"
        body, error = slack(cfg["slack_bot_token"], "views.update", {"view_id": view_id, "view": view})
        if body is not None:
            return True
        last = error
        if "invalid_arguments" not in error and "invalid_blocks" not in error:
            break
        drop = refused(error, view["blocks"], look)
        if not drop:
            break
        warnings.append("Slack refused {} in the modal ({}); sent without it".format(", ".join(drop), clip(error, 220)))
        look = look.without(drop)
    result["error"] = "the guide was not updated: " + clip(last, 300)
    return False


def needs_data(section_key, cfg):
    """Whether this section shows the person's own rows. The home page does only when home_stats is on."""
    return cfg["nav"] == "scroll" or section_key in NEEDS_ROWS or (section_key == "home" and cfg["home_stats"])


def gather(cfg, user_id, section_key, info, filt, journey, warnings, result, board_key=""):
    """The Ctx for a section: reads the person's rows only when the section shows them."""
    today = datetime.fromtimestamp(cfg["now"] or _now(), timezone.utc).replace(tzinfo=None)
    today = local_today(info.get("tz_offset", DEFAULT_TZ_OFFSET), today)
    ctx = Ctx(user_id, info.get("first", ""), today, None, None, "none", filt, journey)
    ctx.home_stats = cfg["home_stats"]
    if section_key == "leaderboard" and board_key:
        ctx.board_key = board_key
        ctx.board = load_board(cfg, board_key, user_id, warnings, result)
        return ctx
    if not needs_data(section_key, cfg):
        return ctx
    if not cfg["personal"]:
        ctx.personal = "off"
        return ctx
    rows = read_rows(cfg, user_id, warnings)
    if rows is None:
        ctx.personal = "failed"
        result["personal"] = "failed"
        return ctx
    ctx.rows, ctx.personal = rows, "ok"
    ctx.stats = person_stats(rows, today)
    result.update({"personal": "ok", "streak": ctx.stats["streak"], "explored": ctx.stats["explored"], "badges": ctx.stats["badges"],
                   "journeys_done": sum(1 for j in journeys_of(ctx.stats) if j["status"] == "done")})
    return ctx


def open_guide(cfg, ev, section_key, result, warnings, board_key=""):
    """Opens the modal (a quick plain one, so the trigger_id is used at once), then fills it in."""
    user = ev["user"]
    info = slack_user(cfg["slack_bot_token"], user) if not cfg["preview"] else {}
    first_ctx = Ctx(user, info.get("first", ""))
    view_id = ""
    if not cfg["preview"]:
        result["method"] = "views.open"
        body, error = slack(cfg["slack_bot_token"], "views.open", {"trigger_id": ev["trigger_id"], "view": skeleton_view(section_key, first_ctx, info)})
        if body is None:
            warnings.append("the modal did not open: " + clip(error, 240))
            result["error"] = clip(error, 300)
            retry_by_message(cfg, user, result, warnings)
            return
        view_id = text_of(as_dict(body.get("view")).get("id"))
        result["view_id"] = view_id
    ctx = gather(cfg, user, section_key, info, "all", "", warnings, result, board_key)
    look = Look(cfg["features"])
    ok = show(cfg, view_id, lambda lk: build_view(lk, section_key, ctx, info, cfg["nav"]), look, result, warnings)
    result["delivered"] = ok
    result["ok"] = ok and not result["error"]
    if not ok:
        fall_back_to_old(cfg, view_id, result, warnings)


def fall_back_to_old(cfg, view_id, result, warnings):
    """The new guide could not be drawn: put the old one in the modal that is already open."""
    if cfg["preview"] or not view_id:
        return
    body, error = slack(cfg["slack_bot_token"], "views.update", {"view_id": view_id, "view": old_view()})
    if body is None:
        warnings.append("the old guide could not be shown either: " + clip(error, 200))
        return
    result["delivered"], result["fallback"] = True, "old guide"
    warnings.append("the new guide was refused, so the old one was shown")


def retry_by_message(cfg, user, result, warnings):
    """The modal would not open (the trigger_id was too old, usually): a message with an Open button instead."""
    if not (cfg["slack_bot_token"] and user):
        return
    body, error = slack(cfg["slack_bot_token"], "chat.postMessage",
                        {"channel": user, "text": "Open the Crew Guide", "blocks": retry_blocks(), "unfurl_links": False})
    if body is None:
        warnings.append("the retry message was not sent: " + clip(error, 200))
        return
    result["fallback"], result["delivered"] = "message", True


def do_click(cfg, ev, result, warnings):
    action = ev["action_id"]
    result["action"] = action
    if not action.startswith(ACTION_PREFIX):
        result.update({"ok": True, "skipped": "not a Crew Guide button: {!r}".format(clip(action, 80))})
        return
    meta = ev["meta"]
    filt, journey, section_key, board_key = text_of(meta.get("f") or "all"), "", text_of(meta.get("s") or "home"), ""
    if action.startswith(ACT_OPEN):
        section_key = SECTION_ALIASES.get(action[len(ACT_OPEN):], action[len(ACT_OPEN):])
        if section_key not in SECTION_KEYS:
            result.update({"ok": True, "skipped": "no such section: {!r}".format(clip(section_key, 40))})
            return
    elif action.startswith(ACT_FILTER):
        section_key, filt = "journeys", action[len(ACT_FILTER):]
    elif action.startswith(ACT_JOURNEY):
        section_key, journey = "journeys", action[len(ACT_JOURNEY):]
    elif action.startswith(ACT_BOARD):
        section_key, board_key = "leaderboard", board_key_of(action[len(ACT_BOARD):])
        if not board_key:
            result.update({"ok": True, "skipped": "no such activity: {!r}".format(clip(action, 80))})
            return
    else:
        result.update({"ok": True, "skipped": "no such action: {!r}".format(clip(action, 80))})
        return
    result["section"] = section_key
    if not ev["view_id"]:                                   # pressed on a message (the welcome): open the guide there
        if cfg["look"] == "old":
            return open_old(cfg, ev, result, warnings)
        return open_guide(cfg, ev, section_key, result, warnings, board_key)
    info = {"tz_offset": to_int(meta.get("tz"), DEFAULT_TZ_OFFSET), "first": text_of(meta.get("n"))}
    if meta.get("tz") in (None, "") and cfg["slack_bot_token"] and not cfg["preview"]:
        info = slack_user(cfg["slack_bot_token"], ev["user"]) or info
    if board_key and not cfg["preview"]:                    # a board takes a second to read: say so first
        slack(cfg["slack_bot_token"], "views.update", {"view_id": ev["view_id"], "view": loading_view(
            section_key, Ctx(ev["user"], info.get("first", "")), info, "Reading the {} board…".format(ACTIVITY_FACTS[board_key]["name"].lower()))})
    ctx = gather(cfg, ev["user"], section_key, info, filt, journey, warnings, result, board_key)
    look = Look(cfg["features"])
    ok = show(cfg, ev["view_id"], lambda lk: build_view(lk, section_key, ctx, info, cfg["nav"]), look, result, warnings)
    result["delivered"] = ok
    result["ok"] = ok and not result["error"]


def open_old(cfg, ev, result, warnings):
    """look = old: the old guide, opened straight away, nothing else."""
    result["look_used"] = "old"
    view = old_view()
    result["blocks"] = len(view["blocks"])
    if cfg["return_view"] or cfg["preview"]:
        result["view_json"] = json.dumps(view, ensure_ascii=False)
    if cfg["preview"]:
        result.update({"ok": True, "delivered": True})
        return
    result["method"] = "views.open"
    body, error = slack(cfg["slack_bot_token"], "views.open", {"trigger_id": ev["trigger_id"], "view": view})
    if body is None:
        result["error"] = clip(error, 300)
        return
    result.update({"ok": True, "delivered": True, "view_id": text_of(as_dict(body.get("view")).get("id"))})


def post_welcome(cfg, user_id, channel, thread_ts, result, warnings):
    """One welcome message with the buttons. True when sent."""
    result["method"] = "chat.postMessage"
    payload = {"channel": channel, "text": "Welcome to the Crew! Tap to open the guide.", "blocks": welcome_blocks(user_id), "unfurl_links": False}
    if thread_ts:
        payload["thread_ts"] = thread_ts
    if cfg["preview"]:
        result["view_json"] = json.dumps({"blocks": payload["blocks"]}, ensure_ascii=False)
        return True
    body, error = slack(cfg["slack_bot_token"], "chat.postMessage", payload)
    if body is None:
        warnings.append("the welcome was not sent: " + clip(error, 240))
        result["error"] = clip(error, 300)
        return False
    result["welcome_ts"] = text_of(body.get("ts"))
    return True


def do_join(cfg, ev, result, warnings):
    user = ev["user"]
    result["welcome_to"] = user
    if cfg["welcome_where"] == "off":
        result.update({"ok": True, "skipped": "welcome_where is off"})
        return
    if not user or ev["bot"]:
        result.update({"ok": True, "skipped": "no person joined"})
        return
    if cfg["welcome_channels"] and ev["channel"].upper() not in cfg["welcome_channels"]:
        result.update({"ok": True, "skipped": "channel {} is not in welcome_channels".format(ev["channel"])})
        return
    if not cfg["preview"] and not cfg["slack_bot_token"]:
        result["error"] = "slack_bot_token is required"
        return
    who = slack_user(cfg["slack_bot_token"], user) if not cfg["preview"] else {}
    if who.get("is_bot"):
        result.update({"ok": True, "skipped": "a bot joined"})
        return
    if cfg["welcome_skip_active"] and (cfg["workato_api_token"] or cfg["preview"]):
        rows = read_rows(cfg, user, warnings)
        if rows and badge_person(rows)["days"]:
            result.update({"ok": True, "skipped": "already logs here, so not welcomed again"})
            return
    where = cfg["welcome_where"]
    sent = post_welcome(cfg, user, user if where == "dm" else ev["channel"], "", result, warnings)
    result.update({"ok": sent and not result["error"], "delivered": sent, "welcome_where_used": where})


def do_typed(cfg, ev, result, warnings):
    """`iwelcome @name` typed in the channel: the button, in a thread under it, for each person named."""
    sender = ev["user"]
    if cfg["admin_ids"] and sender.upper() not in cfg["admin_ids"]:
        result.update({"ok": True, "skipped": "{} is not in admin_ids".format(sender)})
        return
    if not cfg["preview"] and not cfg["slack_bot_token"]:
        result["error"] = "slack_bot_token is required"
        return
    named = []
    for found in re.findall(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>", ev["text"]):
        if found not in named:
            named.append(found)
    targets = named[:5] or [sender]
    sent_to = []
    for person in targets:
        if post_welcome(cfg, person, ev["channel"], ev["thread_ts"] or ev["ts"], result, warnings):
            sent_to.append(person)
    result.update({"ok": bool(sent_to) and not result["error"], "delivered": bool(sent_to), "welcome_to": ",".join(sent_to),
                   "welcome_where_used": "thread"})
    if len(named) > 5:
        warnings.append("only the first 5 people named were welcomed")


# ============================================================================================= the step

OUTPUT_DEFAULTS = (("ok", False), ("error", ""), ("warnings", ""), ("warning_count", 0), ("version", VERSION), ("kind", ""),
                   ("section", ""), ("action", ""), ("delivered", False), ("method", ""), ("view_id", ""), ("look_used", ""),
                   ("blocks", 0), ("personal", ""), ("streak", 0), ("explored", 0), ("badges", 0), ("journeys_done", 0),
                   ("board", ""), ("board_people", 0), ("welcome_to", ""), ("welcome_ts", ""), ("welcome_where_used", ""), ("fallback", ""), ("skipped", ""),
                   ("view_json", ""), ("elapsed_ms", 0))

INPUT_HELP = (
    ("payload", "Trigger output", "text-area", "The trigger's whole output (.to_json): the /info command, the button press or the message event. Nothing else is mapped from the trigger"),
    ("mode", "Mode", "text", "Blank = worked out from the payload. click, slash, join or typed to force one"),
    ("slack_bot_token", "Slack bot token", "password", "xoxb token of the Workbot app that owns /info and the buttons: views.open, views.update, chat.postMessage, users.info (users:read)"),
    ("workato_api_token", "Workato API token", "password", "Reads the activity table (the personal parts). Blank = the guide has no personal part"),
    ("table_id", "Table id", "text", "The activity table Spotter writes. Blank = Spotter's"),
    ("look", "Look", "text", "new or old. old opens the guide this recipe used to open, unchanged. Blank = new"),
    ("nav", "Navigation", "text", "buttons or scroll. scroll = every section on one long page, no buttons inside the modal. Blank = buttons"),
    ("features", "Newer blocks", "text", "headers tiles charts. Blank = all; -tiles takes one away; none = the plain view. A view Slack refuses is sent again without the block it names"),
    ("personal", "Personal parts", "text", "on or off. off reads no table. Blank = on"),
    ("welcome_where", "Welcome goes to", "text", "dm (the new member's direct message), channel or off. Blank = dm"),
    ("welcome_channels", "Welcome only in", "text", "Channel ids, comma separated. Blank = whichever channel the recipe watches"),
    ("welcome_skip_active", "Skip people who already log", "text", "yes or no. yes = a member who already has logs is not welcomed again. Blank = yes"),
    ("welcome_word", "Typed welcome word", "text", "The word that sends a welcome by hand: iwelcome @name. Blank = iwelcome"),
    ("admin_ids", "Who may send a welcome", "text", "Slack ids, comma separated. Blank = anyone"),
    ("home_stats", "Your numbers on the home page", "text", "yes shows the person's own streak, activities and badges on the first page (reads the table). Blank = no: the first page is the same for everyone"),
    ("section", "First section", "text", "home start log score moments leaderboard journeys week play commands. Where /info opens, and what preview shows. Blank = home"),
    ("board_min_people", "People for a leaderboard", "text", "A board is shown only once this many people are ranked on the activity (5 logged days each). Blank = 3"),
    ("board_min_days", "Days to be ranked", "text", "Logged days a person needs to be on a leaderboard. Blank = 1: everyone who has logged is ranked, as in iprofile. 5 = the posted boards' rule"),
    ("board", "First leaderboard", "text", "An activity word (isteps) to open the leaderboard on, with section = leaderboard. Blank = the menu of boards"),
    ("snapshot_json", "Preview board snapshot", "text-area", "With preview: the saved runs of a board (the text of its <activity>_leaderboard row), to see the weekly top 3"),
    ("preview", "Preview", "text", "yes = no Slack call and no table read; the view comes back in view_json"),
    ("rows_json", "Preview rows", "text-area", "With preview: a person's activity rows as JSON, to see the personal parts"),
    ("return_view", "Return the view", "text", "yes = view_json carries the view that was sent"),
    ("now", "Now (test)", "text", "Epoch seconds, for a test. Blank = now"),
    ("time_budget", "Time budget (s)", "text", "Default 60"),
)

OUTPUT_TYPES = {"ok": "boolean", "delivered": "boolean", "warning_count": "integer", "blocks": "integer", "streak": "integer",
                "explored": "integer", "badges": "integer", "board_people": "integer", "journeys_done": "integer", "elapsed_ms": "integer"}


def _now():
    return time.time()


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    started = _now()
    result = {k: v for k, v in OUTPUT_DEFAULTS}
    warnings = []
    inp = input if isinstance(input, dict) else {}
    try:
        run(inp, result, warnings)
    except Exception as error:                                          # noqa: BLE001 - the recipe must still finish
        result["ok"] = False
        result["error"] = "unexpected {}: {}".format(type(error).__name__, clip(str(error), 300))
    result["warnings"] = " | ".join(clip(w, 300) for w in warnings[:8])
    result["warning_count"] = len(warnings)
    result["elapsed_ms"] = int((_now() - started) * 1000)
    return result


def run(inp, result, warnings):
    cfg = settings(inp)
    kind, ev = classify(cfg)
    result["kind"] = kind
    if kind == "unknown" and not (cfg["preview"] and not text_of(cfg["payload"]).strip()):
        result.update({"ok": True, "skipped": "nothing to do: the payload is not a /info command, a Crew Guide button or a message to welcome"})
        return
    if cfg["preview"] and kind == "unknown":
        kind, ev = "slash", {"user": "UPREVIEW", "channel": "", "trigger_id": "", "name": ""}
        result["kind"] = "preview"
    if kind in ("slash", "click") and not (cfg["slack_bot_token"] or cfg["preview"]):
        result["error"] = "slack_bot_token is required"
        return
    if kind == "slash":
        if not ev["user"]:
            result["error"] = "no user in the payload: map the command trigger's whole output"
            return
        result["section"] = cfg["section"]
        if cfg["look"] == "old":
            open_old(cfg, ev, result, warnings)
        else:
            open_guide(cfg, ev, cfg["section"], result, warnings, cfg["board"])
    elif kind == "click":
        if not ev["user"]:
            result["error"] = "no user in the payload: map the button trigger's whole output"
            return
        do_click(cfg, ev, result, warnings)
    elif kind == "join":
        do_join(cfg, ev, result, warnings)
    elif kind == "typed":
        do_typed(cfg, ev, result, warnings)


def schemas():
    """(input schema, output schema) as Workato field lists."""
    inputs = [{"control_type": control, "label": label, "name": name, "type": "string", "optional": True, "hint": hint}
              for name, label, control, hint in INPUT_HELP]
    outputs = [{"name": name, "label": name.replace("_", " ").capitalize(), "type": OUTPUT_TYPES.get(name, "string"), "optional": True}
               for name, _default in OUTPUT_DEFAULTS]
    return inputs, outputs


if __name__ == "__main__":
    import os
    if "--write-schemas" in sys.argv:
        here = os.path.dirname(os.path.abspath(__file__))
        inputs, outputs = schemas()
        json.dump(inputs, open(os.path.join(here, "info_input_schema.json"), "w"), indent=2, ensure_ascii=False)
        json.dump(outputs, open(os.path.join(here, "info_output_schema.json"), "w"), indent=2, ensure_ascii=False)
        print("schemas written")
        sys.exit(0)
    # A look at a section without the network: python3 info.py [section] [rows.json]  -> blocks for Block Kit Builder.
    section_arg = next((a for a in sys.argv[1:] if a in SECTION_KEYS), "home")
    rows_arg = next((a for a in sys.argv[1:] if a.endswith(".json")), "")
    out = main({"preview": "yes", "section": section_arg, "rows_json": open(rows_arg).read() if rows_arg else ""})
    print(json.dumps({"blocks": json.loads(out["view_json"] or "{}").get("blocks", [])}, indent=2, ensure_ascii=False))
    print(json.dumps({k: v for k, v in out.items() if k != "view_json"}, indent=2), file=sys.stderr)
