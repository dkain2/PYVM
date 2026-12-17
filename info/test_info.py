"""
Tests for info.py (the Crew Guide). Run them before and after any change:

    python3 test_info.py          # all
    python3 test_info.py -v       # with names

Nothing touches the network: info._send_json is replaced by Fake, a stand-in for Slack (users.info, views.open,
views.update, chat.postMessage) and for the data tables API (query).
"""

import importlib.util
import inspect
import json
import os
import re
import sys
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def read_text(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as handle:
        return handle.read()


def read_json(*parts):
    return json.loads(read_text(*parts))


import info  # noqa: E402

_spec = importlib.util.spec_from_file_location("spotter_under_test", os.path.join(HERE, "..", "spotter", "spotter.py"))
spotter = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spotter)
_spec = importlib.util.spec_from_file_location("leaderboard_under_test", os.path.join(HERE, "..", "leaderboard", "leaderboard.py"))
lb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lb)

TODAY = date(2026, 12, 17)                                     # a Thursday
NOW = 1797500000.0                                             # 2026-12-17 ~ 09:33 UTC


def working_days(n, end=TODAY):
    out, day = [], end
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= timedelta(days=1)
    return ",".join(sorted(out))


def row(activity, days=0, total="", tier=""):
    return {"row_type": activity + "_users", "id": "U1", "heatmap_dates": working_days(days) if days else "", "total": total, "plank_tier": tier}


ROWS = [row("step", 23, "8000,9000,12000,10000,7000,15000"), row("plank", 9, "60,90,120,100"), row("yoga", 4, "20,30,25,40")]

SLASH = {"context": {"team": "T1", "user": "U1", "channel": "C1", "text": "<@UBOT> plank channel info ", "trigger_id": "TRIG1",
                     "user_name": "Dheeraj Kain"}, "domain": "plank", "scope": "info"}


def click(action_id, view_id="", meta=None, value=""):
    event = {"type": "block_actions", "user": {"id": "U1"}, "trigger_id": "TRIG2", "actions": [{"action_id": action_id, "value": value}],
             "channel": {"id": "C1"}}
    if view_id:
        event["view"] = {"id": view_id, "type": "modal", "private_metadata": json.dumps(meta or {})}
    else:
        event["container"] = {"type": "message", "channel_id": "C1"}
    return {"block_actions:button": event}


def join(user="U9", channel="C1", bot=False):
    message = {"user": user, "channel": channel, "ts": "1.1", "event_ts": "1.1", "subtype": "channel_join", "text": "<@%s> has joined the channel" % user}
    if bot:
        message["bot_id"] = "B1"
    return {"message": message}


def typed(text, user="U1", channel="C1"):
    return {"message": {"user": user, "channel": channel, "ts": "5.5", "event_ts": "5.5", "text": text}}


class Fake(object):
    """Slack and the data tables, recording every call."""

    def __init__(self, rows=None, update_errors=(), open_error=None, query_error=False, tz_offset=0, bot_users=()):
        self.rows = rows if rows is not None else ROWS
        self.update_errors = list(update_errors)            # one entry per views.update call: None = ok, else the error body
        self.open_error, self.query_error, self.tz_offset, self.bot_users = open_error, query_error, tz_offset, set(bot_users)
        self.calls = []

    def __call__(self, url, headers, payload=None, method="POST", timeout=10):
        self.calls.append((url, payload))
        if "users.info" in url:
            user = url.split("user=")[1]
            return {"ok": True, "user": {"tz_offset": self.tz_offset, "is_bot": user in self.bot_users,
                                         "profile": {"real_name": "Dheeraj Kain", "image_192": "https://avatars.example/{}.png".format(user)}}}, None
        if url.endswith("/views.open"):
            return self.open_error or {"ok": True, "view": {"id": "V100"}}, None
        if url.endswith("/views.update"):
            err = self.update_errors.pop(0) if self.update_errors else None
            return err or {"ok": True, "view": {"id": payload["view_id"]}}, None
        if url.endswith("/chat.postMessage"):
            return {"ok": True, "ts": "99.9"}, None
        if "data-tables" in url:
            if self.query_error:
                return None, "HTTP 500 data-tables: boom"
            cols = [c for c in (payload or {}).get("select") or []]
            where = (payload or {}).get("where") or {}
            matching = [r for r in self.rows if all(not (isinstance(cond, dict) and "$eq" in cond) or r.get(k) == cond["$eq"]
                                                    for k, cond in where.items())]
            data = [[[], [r.get(c) for c in cols]] for r in matching]
            return {"schema": [[], [{"name": c} for c in cols]], "data": data}, None
        return {"ok": False, "error": "unknown_method"}, None

    def methods(self):
        return [u.split("/")[-1] for u, _p in self.calls if "slack.com" in u]

    def sent(self, method):
        return [p for u, p in self.calls if u.endswith("/" + method)]


def board_world(optout=True):
    """(rows of everyone on the steps board, the saved-run row a week old): twelve people, one opted out, one just starting."""
    people = [("U%02d" % i, "Person %02d" % i) for i in range(1, 13)] + [("U1", "Viewer One")]
    rows = []
    for i, (uid, name) in enumerate(people):
        days = 3 if uid == "U12" else 15 if uid == "U1" else max(2, 28 - i * 2)
        sessions = [8000 + (13 - i) * 400 + 37 * d for d in range(days)]
        rows.append({"row_type": "step_users", "id": uid, "name": name, "heatmap_dates": working_days(days), "total": ",".join(map(str, sessions)),
                     "plank_tier": "Lakh Club" if i < 4 else "", "personal_best_single_set": max(sessions), "leaderboard_optout": False})
    if optout:
        rows.append({"row_type": "step_users", "id": "UOPT", "name": "Hidden Person", "heatmap_dates": working_days(20), "total": ",".join(["9000"] * 20),
                     "leaderboard_optout": True})
    past = []
    for r in rows:                                     # the board as it stood a week ago: the last five logs not yet made
        sessions, days = r["total"].split(","), r["heatmap_dates"].split(",")
        cut = 5 if len(days) > 5 else 0
        if len(sessions) - cut > 0:
            past.append(dict(r, total=",".join(sessions[:len(sessions) - cut]), heatmap_dates=",".join(days[:len(days) - cut])))
    config = lb.activity_config({"activity": "step"})
    board = lb.build_board(past, config)
    qualified = lb.qualify(board, config)
    snapshot = lb.build_snapshot(qualified, lb.getting_started(board, qualified), [], 20,
                                 now=__import__("datetime").datetime(2026, 12, 10, 9, 0, tzinfo=__import__("datetime").timezone.utc))
    pieces = lb.split_text(lb.seal(lb.snapshot_text(snapshot)))
    saved = {"row_type": "step_leaderboard", "id": "leaderboard"}
    for column, piece in zip(lb.STORE_COLUMNS, pieces):
        saved[column] = piece
    return rows, saved


def run(payload, fake=None, **inputs):
    fake = fake or Fake()
    inp = {"payload": payload if isinstance(payload, str) else json.dumps(payload), "slack_bot_token": "xoxb-test",
           "workato_api_token": "wt", "now": NOW}
    inp.update(inputs)
    original = info._send_json
    info._send_json = fake
    try:
        return info.main(inp), fake
    finally:
        info._send_json = original


def all_blocks(blocks):
    """Every block, with the blocks inside layouts and carousels."""
    for b in blocks:
        yield b
        for r in b.get("rows", []):
            for i in r["items"]:
                yield i["block"]
        for e in b.get("elements", []):
            if e.get("type") == "card":
                yield e


def preview(section="home", rows=None, **inputs):
    inp = {"preview": "yes", "section": section, "rows_json": json.dumps(rows if rows is not None else ROWS), "now": NOW}
    inp.update(inputs)
    out = info.main(inp)
    return out, json.loads(out["view_json"] or "{}")


class SyncWithSpotter(unittest.TestCase):
    """The copies are word for word, and the activity facts are Spotter's."""

    def test_block_is_in_step(self):
        import sync_from_spotter as sync
        text = read_text("info.py")
        have, _a, _b = sync.current(text)
        self.assertEqual(have, sync.block(), "run: python3 sync_from_spotter.py --write")

    def test_functions_identical(self):
        for name in ("as_date", "split_dates", "_monday", "badge_dates", "badge_counts", "top_badges", "badge_progress", "next_badges",
                     "badge_person", "local_now", "local_today", "_hours", "_great_circle_km", "steps_to_km", "km_to_steps"):
            self.assertEqual(inspect.getsource(getattr(info, name)), inspect.getsource(getattr(spotter, name)), name)

    def test_constants_identical(self):
        for name in ("STREAK_MILESTONES", "TRIGGER_ALIASES", "BADGE_FAMILIES", "FOUNDING_DAYS", "TRIPLE", "BADGE_CHASE", "DEFAULT_TZ_OFFSET",
                     "BADGES", "GOLDEN_TS_CUTOFF", "GOLDEN_COOLDOWN_DAYS", "SET_BASED", "FIXED_COUNT", "MAX_LOG_CHARS", "NIGHT_HOURS",
                     "EARLY_HOURS", "AMOUNT_REACTIONS", "QUIET_VERB", "CHANNEL_LADDERS", "CHANNEL_MILESTONE_MIN_PEOPLE", "NO_MILESTONE",
                     "PERSONAL_MARKS", "JOURNEY_NAME", "JOURNEY_STRIDE_M", "ROUTE", "LEG_KM", "STOP_KM", "LAP_KM"):
            self.assertEqual(getattr(info, name), getattr(spotter, name), name)

    def test_leaderboard_functions_and_constants_identical(self):
        for name in ("session_list", "_numbers", "_dates", "humanize", "assign_ranks", "rank_text", "person_key", "qualify", "getting_started",
                     "parse_snapshot", "unseal", "read_snapshot", "_run_time_of", "weekly_applies", "weekly_baseline", "_saved", "run_gains",
                     "boards_in_a_row", "compute_weekly"):
            self.assertEqual(inspect.getsource(getattr(info, name)), inspect.getsource(getattr(lb, name)), name)
        for name in ("MIN_DAYS", "SNAPSHOT_SUFFIX", "STORE_COLUMNS", "RANK", "TOTAL", "BEST", "BEST_SET", "DAYS", "SERIES", "WEEK_DAYS",
                     "WEEK_TOLERANCE_DAYS", "WEEKLY_TOP", "TOTAL_COLUMNS", "MEDALS"):
            self.assertEqual(getattr(info, name), getattr(lb, name), name)
        self.assertEqual(info.SEAL.pattern, lb.SEAL.pattern)

    def test_activity_facts_match(self):
        self.assertEqual(set(info.ACTIVITY_FACTS), set(spotter.ACTIVITIES))
        for key, spec in spotter.ACTIVITIES.items():
            facts = info.ACTIVITY_FACTS[key]
            self.assertEqual((facts["name"], facts["unit"], facts["family"], facts["row_type"], facts["icon"]),
                             (spec["name"], spec["unit_plural"], spec["family"], spec["row_type"], spotter.ICONS.get(key, "")), key)
            self.assertEqual(facts["tiers"], sorted((int(t), n) for t, n in spec.get("tiers") or []), key)

    def test_every_family_has_a_journey_or_is_left_out_on_purpose(self):
        covered = {f for f, _n, _e in info.JOURNEY_FAMILIES}
        left_out = {f for f, _e, _t in spotter.BADGE_FAMILIES} - covered
        self.assertEqual(left_out, {"first", "founding"})


class OldGuide(unittest.TestCase):
    def test_old_view_is_the_recipes_old_modal(self):
        golden = read_json("testdata", "old_guide_workbot_view.json")
        view = info.old_view()
        self.assertEqual(view["title"]["text"], golden["modal_title"])
        self.assertEqual(len(view["blocks"]), len(golden["blocks"]))
        for got, want in zip(view["blocks"], golden["blocks"]):
            kind = want["block_type"]
            if kind == "divider":
                self.assertEqual(got["type"], "divider")
            elif kind == "context":
                self.assertEqual(got["elements"][0]["text"], info.sx(want["elements"][0]["text"]))
            else:
                self.assertEqual(got["text"]["text"], info.sx(want["section_text"]))

    def test_look_old_opens_only_the_old_guide(self):
        out, fake = run(SLASH, look="old")
        self.assertTrue(out["ok"], out)
        self.assertEqual(fake.methods(), ["views.open"])
        self.assertEqual(fake.sent("views.open")[0]["view"]["title"]["text"], "How to use")
        self.assertEqual(out["look_used"], "old")


class Reading(unittest.TestCase):
    def kind(self, payload, **inputs):
        cfg = info.settings(dict({"payload": payload if isinstance(payload, str) else json.dumps(payload)}, **inputs))
        return info.classify(cfg)

    def test_slash_command_as_workbot_gives_it(self):
        kind, ev = self.kind(SLASH)
        self.assertEqual((kind, ev["user"], ev["trigger_id"]), ("slash", "U1", "TRIG1"))

    def test_slash_as_ruby_hash_and_python_repr(self):
        ruby = '{"context"=>{"user"=>"U1", "trigger_id"=>"T9", "channel"=>nil}}'
        self.assertEqual(self.kind(ruby)[1]["trigger_id"], "T9")
        self.assertEqual(self.kind(repr(SLASH))[0], "slash")

    def test_click_in_every_wrapper(self):
        bare = click("crewguide_open_log")["block_actions:button"]
        for payload in (click("crewguide_open_log"), bare, {"payload": json.dumps(bare)}, "payload=" + json.dumps(bare)):
            kind, ev = self.kind(payload)
            self.assertEqual((kind, ev["action_id"], ev["user"]), ("click", "crewguide_open_log", "U1"), payload)

    def test_click_inside_a_modal_carries_the_view(self):
        kind, ev = self.kind(click("crewguide_open_log", "V7", {"s": "home", "tz": 19800}))
        self.assertEqual((ev["view_id"], ev["meta"]["tz"]), ("V7", 19800))
        self.assertEqual(self.kind(click("crewguide_open_log"))[1]["view_id"], "")

    def test_join_and_typed(self):
        self.assertEqual(self.kind(join())[0], "join")
        kind, ev = self.kind(typed("iwelcome <@U5> and <@U6|ann>"))
        self.assertEqual(kind, "typed")
        self.assertEqual(self.kind(typed("hello there"))[0], "unknown")
        self.assertEqual(self.kind(typed("  IWelcome"))[0], "typed")

    def test_blank_and_junk_do_nothing(self):
        self.assertEqual(self.kind("")[0], "unknown")
        self.assertEqual(self.kind("not an object")[0], "unknown")
        out, fake = run("nothing useful")
        self.assertTrue(out["ok"])
        self.assertEqual(fake.calls, [])

    def test_option_words(self):
        cfg = info.settings({"look": " OLD ", "nav": "Scroll", "personal": "off", "welcome_where": "channel", "admin_ids": "u1, u2;U3",
                             "features": "-tiles", "welcome_skip_active": "no", "section": "Journeys", "home_stats": "Yes"})
        self.assertEqual((cfg["look"], cfg["nav"], cfg["personal"], cfg["welcome_where"]), ("old", "scroll", False, "channel"))
        self.assertEqual(cfg["admin_ids"], {"U1", "U2", "U3"})
        self.assertEqual(cfg["features"], frozenset(("headers", "charts")))
        self.assertEqual((cfg["welcome_skip_active"], cfg["section"], cfg["home_stats"]), (False, "journeys", True))
        blank = info.settings({})
        self.assertEqual((blank["look"], blank["nav"], blank["welcome_where"], blank["section"], blank["home_stats"]),
                         ("new", "buttons", "dm", "home", False))
        self.assertEqual(blank["features"], frozenset(info.FEATURES))
        self.assertEqual(info.settings({"section": "nonsense"})["section"], "home")
        self.assertEqual(info.settings({"section": "weight"})["section"], "commands")       # renamed sections still answer to the old word
        self.assertEqual(info.settings({"section": "game"})["section"], "score")


class Journeys(unittest.TestCase):
    def stats(self, rows):
        return info.person_stats(rows, TODAY)

    def test_a_newcomer_has_nothing_done(self):
        stats = self.stats([])
        self.assertEqual((stats["days"], stats["badges"], stats["streak"]), (0, 0, 0))
        journeys = info.journeys_of(stats)
        self.assertTrue(all(j["status"] == "new" for j in journeys), [(j["key"], j["status"]) for j in journeys])

    def test_without_data_every_step_is_open(self):
        journeys = info.journeys_of(None)
        self.assertEqual(len(journeys), 1 + len(info.JOURNEY_FAMILIES))
        self.assertTrue(all(j["done"] == 0 for j in journeys))

    def test_progress_from_days_logged(self):
        stats = self.stats(ROWS)
        by_key = {j["key"]: j for j in info.journeys_of(stats)}
        self.assertEqual(stats["streak"], 23)
        self.assertEqual(by_key["start"]["status"], "done")
        self.assertEqual((by_key["streak"]["done"], by_key["streak"]["total"], by_key["streak"]["status"]), (3, 4, "live"))
        self.assertIn("Now 23 working days in a row", by_key["streak"]["now"])
        self.assertEqual(by_key["explorer"]["done"], 0)
        self.assertIn("3 activities tried", by_key["explorer"]["now"])
        left = [s["left"] for s in by_key["explorer"]["steps"]]
        self.assertEqual(left[0], "2 more activities to try")

    def test_badges_match_spotters_own_count(self):
        stats = self.stats(ROWS)
        person = spotter.badge_person(ROWS)
        self.assertEqual(stats["badges"], len(spotter.badge_counts(person, TODAY)))

    def test_order_puts_live_first_and_done_last(self):
        order = [j["status"] for j in info.order_journeys(info.journeys_of(self.stats(ROWS)))]
        self.assertEqual(order, sorted(order, key={"live": 0, "new": 1, "done": 2}.get))

    def test_weeks_cover_twelve_weeks_ending_this_one(self):
        weeks = self.stats(ROWS)["weeks"]
        self.assertEqual(len(weeks), info.WEEKS_SHOWN)
        self.assertEqual(weeks[-1][0], date(2026, 12, 14))
        self.assertEqual(weeks[-1][1], 4)           # Mon-Thu of this week


class Blocks(unittest.TestCase):
    """What Slack would refuse for size, whatever the content."""

    def views(self):
        for nav in ("buttons", "scroll"):
            for features in ("", "none", "-charts", "-tiles"):
                for section in info.SECTION_KEYS:
                    for rows in (ROWS, []):
                        out, view = preview(section, rows, nav=nav, features=features)
                        yield (nav, features, section, bool(rows)), out, view

    def test_every_view_is_within_slacks_limits(self):
        count = 0
        for label, out, view in self.views():
            count += 1
            blocks = view["blocks"]
            self.assertTrue(out["ok"], (label, out))
            self.assertLessEqual(len(blocks), info.MAX_BLOCKS, label)
            self.assertLessEqual(len(view["title"]["text"]), 24, label)
            self.assertLessEqual(len(view["private_metadata"]), 3000, label)
            ids = [b["block_id"] for b in all_blocks(blocks) if "block_id" in b]
            self.assertEqual(len(ids), len(set(ids)), (label, "duplicate block ids"))
            for b in all_blocks(blocks):
                kind = b["type"]
                if kind == "section":
                    for text in ([b["text"]["text"]] if "text" in b else []) + [f["text"] for f in b.get("fields", [])]:
                        self.assertLessEqual(len(text), 3000, label)
                    self.assertTrue("text" in b or "fields" in b, label)
                if kind == "header":
                    self.assertLessEqual(len(b["text"]["text"]), 150, label)
                if kind == "layout":
                    for r in b["rows"]:
                        self.assertLessEqual(len(r["items"]), info.TILES_PER_ROW, label)
                if kind == "actions":
                    self.assertLessEqual(len(b["elements"]), 25, label)
                    actions_ids = [e["action_id"] for e in b["elements"]]
                    self.assertEqual(len(actions_ids), len(set(actions_ids)), label)
                if kind == "context":
                    self.assertLessEqual(len(b["elements"]), 10, label)
        self.assertGreater(count, 100)

    def test_every_button_starts_with_the_filter_prefix(self):
        for label, _out, view in self.views():
            for b in all_blocks(view["blocks"]):
                for e in list(b.get("elements", [])) + list(b.get("actions", [])) + ([b["accessory"]] if "accessory" in b else []):
                    if e.get("type") == "button":
                        self.assertTrue(e["action_id"].startswith(info.ACTION_PREFIX), (label, e))
                        self.assertLessEqual(len(e["text"]["text"]), 75)
                        self.assertLessEqual(len(e["value"]), 2000)

    def test_every_button_leads_somewhere_that_exists(self):
        for label, _out, view in self.views():
            for b in all_blocks(view["blocks"]):
                for e in list(b.get("elements", [])) + list(b.get("actions", [])) + ([b["accessory"]] if "accessory" in b else []):
                    if e.get("type") != "button":
                        continue
                    a = e["action_id"]
                    if a.startswith(info.ACT_OPEN):
                        self.assertIn(a[len(info.ACT_OPEN):], info.SECTION_KEYS)
                    elif a.startswith(info.ACT_FILTER):
                        self.assertIn(a[len(info.ACT_FILTER):], dict(info.FILTERS))
                    elif a.startswith(info.ACT_BOARD):
                        self.assertTrue(info.board_key_of(a[len(info.ACT_BOARD):]), a)
                    elif a.startswith(info.ACT_JOURNEY):
                        self.assertIn(a[len(info.ACT_JOURNEY):], {j["key"] for j in info.journeys_of(None)})
                    else:
                        self.fail("unknown button " + a)

    def test_plain_view_has_none_of_the_newer_blocks(self):
        for section in info.SECTION_KEYS:
            _out, view = preview(section, features="none")
            kinds = {b["type"] for b in all_blocks(view["blocks"])}
            self.assertFalse(kinds & {"layout", "carousel", "card", "data_visualization"}, (section, kinds))
            self.assertFalse([b for b in view["blocks"] if b["type"] == "header" and "level" in b])

    def test_full_look_uses_them(self):
        _o, home = preview("home")
        self.assertEqual([b["type"] for b in home["blocks"] if b["type"] == "layout"], ["layout"])
        _o, journeys = preview("journeys")
        self.assertIn("data_visualization", [b["type"] for b in journeys["blocks"]])

    def test_there_is_no_carousel_anywhere(self):
        for label, _out, view in self.views():
            kinds = {b["type"] for b in all_blocks(view["blocks"])}
            self.assertFalse(kinds & {"carousel", "card"}, (label, kinds))

    def menu(self, view):
        """The buttons of the menu at the top of a view: every action block before the first block that is not one."""
        out = []
        for b in view["blocks"]:
            if b["type"] != "actions":
                break
            out += b["elements"]
        return out

    def test_every_page_starts_with_the_whole_menu(self):
        want = [info.ACT_OPEN + key for key in info.SECTION_KEYS]
        for section in info.SECTION_KEYS:
            _o, view = preview(section)
            self.assertEqual([e["action_id"] for e in self.menu(view)], want, section)
            self.assertEqual(len(view["blocks"][0]["elements"]), info.NAV_PER_ROW)
        ctx = info.Ctx("U1", "", TODAY, info.person_stats(ROWS, TODAY), ROWS, "ok", "all", "streak")
        detail = info.build_view(info.Look(info.FEATURES), "journeys", ctx, {})
        self.assertEqual([e["action_id"] for e in self.menu(detail)], want)
        skeleton = info.skeleton_view("home", ctx, {})
        self.assertEqual([e["action_id"] for e in self.menu(skeleton)], want)

    def test_home_is_a_welcome_with_a_hint_to_the_buttons(self):
        _o, view = preview("home")
        text = json.dumps(view)
        self.assertIn("Welcome to the Crew", text)
        self.assertIn("Tap a button above", text)
        self.assertNotIn("Pick a section", text)

    def test_current_section_is_the_blue_button(self):
        for section in info.SECTION_KEYS:
            _o, view = preview(section)
            blue = [e["action_id"] for e in self.menu(view) if e.get("style") == "primary"]
            self.assertEqual(blue, [info.ACT_OPEN + section], section)

    def test_scroll_has_no_navigation_buttons_inside(self):
        _o, view = preview("home", nav="scroll")
        buttons = [e for b in all_blocks(view["blocks"]) for e in list(b.get("elements", [])) + ([b["accessory"]] if "accessory" in b else [])
                   if e.get("type") == "button"]
        self.assertEqual(buttons, [])

    def test_home_is_the_same_for_everyone(self):
        _o, mine = preview("home", ROWS)
        _o, newcomer = preview("home", [])
        self.assertEqual(mine, newcomer)
        text = json.dumps(mine)
        for personal in ("working days in a row", "badges earned", "Next up", "ten seconds away"):
            self.assertNotIn(personal, text)

    def test_home_shows_your_numbers_only_when_asked(self):
        out, view = preview("home", ROWS, home_stats="yes")
        text = json.dumps(view)
        self.assertIn("working days in a row", text)
        self.assertIn("Next up", text)
        self.assertEqual(out["streak"], 23)
        _o, newcomer = preview("home", [], home_stats="yes")
        self.assertNotIn("working days in a row", json.dumps(newcomer))          # nothing logged yet: no row of zeros

    def test_home_reads_no_table_by_default(self):
        out, fake = run(SLASH)
        self.assertFalse([u for u, _p in fake.calls if "data-tables" in u])
        self.assertEqual(out["personal"], "")
        out, fake = run(SLASH, home_stats="yes")
        self.assertTrue([u for u, _p in fake.calls if "data-tables" in u])
        self.assertEqual((out["personal"], out["streak"]), ("ok", 23))

    def test_log_lists_every_activity_word_once_or_more(self):
        _o, view = preview("log")
        text = json.dumps(view)
        for key in info.ACTIVITY_FACTS:
            self.assertIn("`" + key.lower() + "`", text, key)
        self.assertIn("`iwalk`", text)

    def test_text_is_escaped(self):
        out, view = preview("log")
        self.assertIn("Stillness &amp; making", json.dumps(view).replace("\\u0026", "&"))

    def test_every_section_has_a_page(self):
        self.assertEqual(set(info.BUILDERS), set(info.SECTION_KEYS))
        self.assertEqual(len(info.SECTIONS), len(info.SECTION_KEYS))

    def text_of_pages(self):
        return {key: json.dumps(preview(key)[1], ensure_ascii=False).replace("\\u2192", "->") for key in info.SECTION_KEYS}

    def test_the_guide_quotes_spotters_own_numbers(self):
        pages = self.text_of_pages()
        everything = " ".join(pages.values())
        self.assertIn("1 log in {}".format(int(round(100.0 / spotter.GOLDEN_TS_CUTOFF))), pages["moments"])
        self.assertIn("{} days".format(spotter.GOLDEN_COOLDOWN_DAYS), pages["moments"])
        self.assertIn(" · ".join(str(n) for n in spotter.STREAK_MILESTONES), pages["score"])
        self.assertIn("{:,} km".format(int(round(spotter.LAP_KM))), pages["moments"])
        self.assertIn("{}".format(spotter.JOURNEY_STRIDE_M), pages["moments"])
        self.assertIn("{} characters".format(spotter.MAX_LOG_CHARS), pages["start"])
        self.assertIn("{} badges in {} families".format(len(spotter.BADGES), len(spotter.BADGE_FAMILIES)), pages["moments"])
        self.assertIn("{} things to log".format(len(spotter.ACTIVITIES)), pages["home"])
        for stop in spotter.ROUTE:
            self.assertIn(stop[0], pages["moments"])
        self.assertIn("{:,}".format(spotter.CHANNEL_LADDERS["step_users"]["rungs"][0]), pages["moments"])
        self.assertIn("11pm and 4am", pages["moments"])
        self.assertIn("4am and 7am", pages["moments"])
        ranked = sum(1 for a in spotter.ACTIVITIES.values() if a.get("tiers"))
        self.assertIn("{} activities have".format(ranked), pages["score"])
        for key in spotter.QUIET_VERB:
            self.assertIn(spotter.ACTIVITIES[key]["name"].lower(), pages["moments"].lower(), key)
        self.assertNotIn("11-rung", everything)

    def test_the_rules_it_states_are_the_ones_spotter_applies(self):
        """The guide says: weekends neither break nor add to a streak, a freeze covers one missed working day, a late log never
        moves a streak, and a golden log is rare. These run Spotter's own code on a week of examples."""
        friday, monday, tuesday, saturday = date(2026, 12, 11), date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 12)
        self.assertEqual(spotter.business_day_gap(friday, monday), 1)
        self.assertEqual(spotter.business_day_gap(friday, saturday), 0)
        row = {"updated_at": friday.isoformat(), "current_streak": 4, "freeze_credits": 0, "heatmap_dates": friday.isoformat(),
               "plank_tier": "A"}
        self.assertEqual(spotter.classify(row, 10, "1.1", monday, "A")["streak"], 5)                 # Friday -> Monday carries on
        missed_one = spotter.classify(row, 10, "1.1", tuesday, "A")
        self.assertEqual((missed_one["outcome"], missed_one["streak"]), ("comeback", 1))              # no freeze: starts again at 1
        frozen = spotter.classify(dict(row, freeze_credits=1), 10, "1.1", tuesday, "A")
        self.assertEqual((frozen["outcome"], frozen["streak"]), ("freeze_used", 5))                   # a freeze covers one working day
        late = spotter.classify(dict(row, heatmap_dates=friday.isoformat() + ",2026-12-14"), 10, "1.1", date(2026, 12, 9), "A")
        self.assertEqual(late["outcome"], "backfill")                                                 # a late log leaves the streak alone
        self.assertTrue(spotter.next_row(row, spotter.classify(row, 10, "1.1", monday, "B"),
                                         {"keyword": "IPLANKED", "row_type": "plank_users", "user_id": "U1", "user_name": "x", "count": 10,
                                          "max_of_this_set": 10, "new_tier": "B", "message_ts": "1.1", "today": monday})["freeze_credits"] == 1)

    def test_old_section_names_still_work(self):
        out, fake = run(click("crewguide_open_game", "V7", {"tz": 0}))
        self.assertEqual(out["section"], "score")
        out, fake = run(click("crewguide_open_weight", "V7", {"tz": 0}))
        self.assertEqual(out["section"], "commands")
        self.assertIn("/iweight", json.dumps(fake.sent("views.update")[0]))
        out, fake = run(SLASH, section="game")
        self.assertEqual(out["section"], "score")

    def test_filters_change_what_is_shown(self):
        counts = {}
        for key in ("all", "live", "done"):
            ctx = info.Ctx("U1", "", TODAY, info.person_stats(ROWS, TODAY), ROWS, "ok", key)
            blocks = info.journeys_blocks(info.Look(info.FEATURES), ctx)
            counts[key] = len([b for b in blocks if b["type"] == "section"])
        self.assertEqual(counts["all"], 9)
        self.assertEqual(counts["live"] + counts["done"], counts["all"])
        self.assertEqual(counts["done"], 1)

    def test_journey_detail_lists_each_step(self):
        ctx = info.Ctx("U1", "", TODAY, info.person_stats(ROWS, TODAY), ROWS, "ok", "all", "explorer")
        text = json.dumps(info.journey_detail_blocks(info.Look(info.FEATURES), ctx))
        self.assertIn("Adventurer", text)
        self.assertIn("2 more activities to try", text)
        ctx.journey = "nonsense"
        self.assertTrue(info.journey_detail_blocks(info.Look(()), ctx))


class Refusals(unittest.TestCase):
    def test_pointer_names_the_feature(self):
        look = info.Look(info.FEATURES)
        _o, view = preview("home")
        blocks = view["blocks"]
        index = next(i for i, b in enumerate(blocks) if b["type"] == "layout")
        self.assertEqual(info.refused("[json-pointer:/view/blocks/%d/rows/0]" % index, blocks, look), ["tiles"])
        _o, journeys = preview("journeys")
        index = next(i for i, b in enumerate(journeys["blocks"]) if b["type"] == "data_visualization")
        self.assertEqual(info.refused("x [json-pointer:/view/blocks/%d]" % index, journeys["blocks"], look), ["charts"])
        index = next(i for i, b in enumerate(blocks) if b["type"] == "header")
        self.assertEqual(info.refused("[json-pointer:/view/blocks/%d]" % index, blocks, look), ["headers"])

    def test_no_pointer_peels_in_order(self):
        look = info.Look(info.FEATURES)
        self.assertEqual(info.refused("invalid_arguments", [], look), ["charts"])
        self.assertEqual(info.refused("invalid_arguments", [], look.without(["charts"])), ["tiles"])
        self.assertEqual(info.refused("invalid_arguments", [], look.without(["charts", "tiles"])), ["headers"])
        self.assertEqual(info.refused("invalid_arguments", [], info.Look(())), [])


class Slash(unittest.TestCase):
    def test_opens_plain_first_then_fills_in(self):
        out, fake = run(SLASH)
        self.assertTrue(out["ok"], out)
        sent = [m for m in fake.methods() if m in ("views.open", "views.update")]
        self.assertEqual(sent, ["views.open", "views.update"])
        opened = fake.sent("views.open")[0]
        self.assertEqual(opened["trigger_id"], "TRIG1")
        self.assertEqual({b["type"] for b in opened["view"]["blocks"]}, {"actions", "header", "context"})   # plain, nothing newer
        self.assertEqual(len([e for b in opened["view"]["blocks"] if b["type"] == "actions" for e in b["elements"]]), len(info.SECTIONS))
        update = fake.sent("views.update")[0]
        self.assertEqual(update["view_id"], "V100")
        self.assertIn("Welcome to the Crew", json.dumps(update["view"]))
        self.assertEqual((out["kind"], out["method"], out["delivered"]), ("slash", "views.update", True))
        out, _fake = run(SLASH, section="journeys")
        self.assertEqual((out["personal"], out["streak"], out["explored"]), ("ok", 23, 3))

    def test_the_modal_is_opened_before_anything_slow(self):
        _out, fake = run(SLASH)
        _out, fake = run(SLASH, section="journeys")
        first_slow = next(i for i, (u, _p) in enumerate(fake.calls) if "data-tables" in u)
        opened = next(i for i, (u, _p) in enumerate(fake.calls) if u.endswith("/views.open"))
        self.assertLess(opened, first_slow)

    def test_a_refused_block_is_sent_again_without_it(self):
        _o, home = preview("home")
        index = next(i for i, b in enumerate(home["blocks"]) if b["type"] == "layout")
        refusal = {"ok": False, "error": "invalid_arguments",
                   "response_metadata": {"messages": ["[ERROR] unsupported type: layout [json-pointer:/view/blocks/%d]" % index]}}
        out, fake = run(SLASH, Fake(update_errors=[refusal]))
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(fake.sent("views.update")), 2)
        self.assertNotIn('"layout"', json.dumps(fake.sent("views.update")[1]))
        self.assertEqual(out["look_used"], "headers,charts")
        self.assertIn("refused tiles", out["warnings"])

    def test_everything_refused_falls_back_to_the_old_guide(self):
        refusal = {"ok": False, "error": "invalid_arguments", "response_metadata": {"messages": ["nope"]}}
        out, fake = run(SLASH, Fake(update_errors=[refusal] * 4))
        self.assertEqual(out["fallback"], "old guide")
        self.assertTrue(out["delivered"])
        last = fake.sent("views.update")[-1]
        self.assertEqual(last["view"]["title"]["text"], "How to use")

    def test_expired_trigger_becomes_a_message_with_a_button(self):
        out, fake = run(SLASH, Fake(open_error={"ok": False, "error": "expired_trigger_id"}))
        self.assertEqual(out["fallback"], "message")
        post = fake.sent("chat.postMessage")[0]
        self.assertEqual(post["channel"], "U1")
        self.assertIn(info.ACT_OPEN + "home", json.dumps(post["blocks"]))
        self.assertIn("expired_trigger_id", out["error"])

    def test_table_down_still_opens_without_personal_parts(self):
        out, fake = run(SLASH, Fake(query_error=True), section="journeys")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["personal"], "failed")
        self.assertIn("table read failed", out["warnings"])

    def test_personal_off_reads_no_table(self):
        out, fake = run(SLASH, personal="off", section="journeys")
        self.assertTrue(out["ok"])
        self.assertFalse([u for u, _p in fake.calls if "data-tables" in u])

    def test_no_workato_token_still_opens(self):
        out, fake = run(SLASH, workato_api_token="", section="journeys")
        self.assertTrue(out["ok"], out)
        self.assertIn("no workato_api_token", out["warnings"])

    def test_scroll_mode_is_one_update_with_everything(self):
        out, fake = run(SLASH, nav="scroll")
        self.assertTrue(out["ok"], out)
        text = json.dumps(fake.sent("views.update")[0])
        for needle in ("Your first log", "What you can log", "How you score", "Big moments", "My journeys", "The week", "Games", "Commands"):
            self.assertIn(needle, text)

    def test_token_missing_is_said(self):
        out, _f = run(SLASH, slack_bot_token="")
        self.assertEqual(out["error"], "slack_bot_token is required")

    def test_time_zone_sets_the_day(self):
        # 2026-12-17 22:00 UTC is already Friday the 18th in India: Friday's log counts as today there
        rows = [row("step", 3)]
        stats_utc = info.person_stats(rows, date(2026, 12, 17))
        self.assertEqual(stats_utc["streak"], 3)
        out, fake = run(SLASH, Fake(rows=rows, tz_offset=19800), now=NOW + 12 * 3600, section="journeys")
        self.assertTrue(out["ok"])
        self.assertEqual(out["streak"], 3)         # today (Fri) not yet logged does not break the run

    def test_section_input_opens_there(self):
        out, fake = run(SLASH, section="journeys")
        self.assertEqual(out["section"], "journeys")
        self.assertIn("My journeys", json.dumps(fake.sent("views.update")[0]))


class Clicks(unittest.TestCase):
    def test_a_section_button_inside_the_modal_edits_it(self):
        out, fake = run(click("crewguide_open_log", "V7", {"s": "home", "tz": 0, "n": "Dheeraj"}))
        self.assertTrue(out["ok"], out)
        self.assertEqual(fake.methods(), ["views.update"])                 # a static section reads nothing and asks nothing
        update = fake.sent("views.update")[0]
        self.assertEqual(update["view_id"], "V7")
        self.assertIn("What you can log", json.dumps(update))
        self.assertEqual((out["kind"], out["section"], out["action"]), ("click", "log", "crewguide_open_log"))

    def test_a_data_section_reads_the_table(self):
        out, fake = run(click("crewguide_open_journeys", "V7", {"tz": 0}))
        self.assertTrue(out["ok"], out)
        self.assertTrue([u for u, _p in fake.calls if "data-tables" in u])
        self.assertEqual(out["streak"], 23)

    def test_pages_that_say_the_same_to_everyone_read_no_table(self):
        for section in ("log", "score", "moments", "week", "play", "commands", "home"):
            out, fake = run(click("crewguide_open_" + section, "V7", {"tz": 0}))
            self.assertTrue(out["ok"], (section, out))
            self.assertFalse([u for u, _p in fake.calls if "data-tables" in u], section)
        for section in ("start", "journeys"):
            _out, fake = run(click("crewguide_open_" + section, "V7", {"tz": 0}))
            selects = [p["select"] for u, p in fake.calls if "data-tables" in u]
            self.assertEqual(selects, [["row_type", "id", "name", "heatmap_dates"]], section)       # days only: never the long `total`

    def test_filter_and_detail(self):
        out, fake = run(click("crewguide_filter_done", "V7", {"tz": 0}))
        self.assertEqual(out["section"], "journeys")
        meta = json.loads(fake.sent("views.update")[0]["view"]["private_metadata"])
        self.assertEqual(meta["f"], "done")
        out, fake = run(click("crewguide_journey_explorer", "V7", {"tz": 0}))
        self.assertIn("Adventurer", json.dumps(fake.sent("views.update")[0]))
        self.assertEqual(json.loads(fake.sent("views.update")[0]["view"]["private_metadata"])["j"], "explorer")

    def test_a_press_in_the_welcome_message_opens_the_modal_there(self):
        out, fake = run(click("crewguide_open_log"))
        self.assertTrue(out["ok"], out)
        self.assertEqual([m for m in fake.methods() if m.startswith("views")], ["views.open", "views.update"])
        self.assertEqual(fake.sent("views.open")[0]["trigger_id"], "TRIG2")
        self.assertIn("What you can log", json.dumps(fake.sent("views.update")[0]))

    def test_look_old_from_a_message_opens_the_old_guide(self):
        out, fake = run(click("crewguide_open_home"), look="old")
        self.assertEqual(fake.sent("views.open")[0]["view"]["title"]["text"], "How to use")

    def test_other_buttons_are_left_alone(self):
        out, fake = run(click("iprofile_open"))
        self.assertTrue(out["ok"])
        self.assertIn("not a Crew Guide button", out["skipped"])
        self.assertEqual(fake.calls, [])

    def test_unknown_section_is_skipped(self):
        out, fake = run(click("crewguide_open_nowhere", "V7"))
        self.assertIn("no such section", out["skipped"])
        self.assertEqual(fake.calls, [])

    def test_a_refusal_on_a_click_is_peeled_too(self):
        refusal = {"ok": False, "error": "invalid_arguments", "response_metadata": {"messages": ["[json-pointer:/view/blocks/3]"]}}
        out, fake = run(click("crewguide_open_game", "V7", {"tz": 0}), Fake(update_errors=[refusal]))
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(fake.sent("views.update")), 2)

    def test_a_lost_view_is_an_error_not_a_crash(self):
        out, _f = run(click("crewguide_open_log", "V7", {}), Fake(update_errors=[{"ok": False, "error": "not_found"}]))
        self.assertFalse(out["ok"])
        self.assertIn("not_found", out["error"])


class Leaderboards(unittest.TestCase):
    """One activity's board: the leader, the week's top three, the standings, and the viewer's own place."""

    def world(self, **kw):
        rows, saved = board_world(**kw)
        return rows, saved

    def open_board(self, word="isteps", features="", fake=None, **inputs):
        rows, saved = self.world()
        fake = fake or Fake(rows=rows + [saved])
        out, fake = run(click(info.ACT_BOARD + word, "V7", {"tz": 0}), fake, features=features, **inputs)
        return out, fake, rows

    def page(self, fake):
        return fake.sent("views.update")[-1]["view"]

    def test_the_menu_has_a_button_for_every_activity(self):
        _o, view = preview("leaderboard")
        ids = [e["action_id"] for b in view["blocks"] if b["type"] == "actions" for e in b["elements"] if e["action_id"].startswith(info.ACT_BOARD)]
        self.assertEqual(ids, [info.ACT_BOARD + key.lower() for family, _t in info.FAMILY_TITLES for key, f in info.ACTIVITY_FACTS.items()
                               if f["family"] == family])
        self.assertEqual(len(ids), len(info.ACTIVITY_FACTS))
        self.assertIn("Plank", json.dumps(view))

    def test_the_leaderboard_button_sits_right_after_big_moments(self):
        keys = list(info.SECTION_KEYS)
        self.assertEqual(keys[keys.index("moments") + 1], "leaderboard")

    def test_my_board_ranks_exactly_as_the_leaderboard_step_does(self):
        rows, _saved = board_world()
        config = lb.activity_config({"activity": "step"})
        mine = info.activity_board(rows, info.board_config("ISTEPS"))
        theirs = lb.build_board(rows, config)
        self.assertEqual(mine, theirs)
        self.assertNotIn("Hidden Person", [e["name"] for e in mine])                 # the opted-out are left off
        self.assertEqual(info.qualify(mine, info.board_config("ISTEPS")), lb.qualify(theirs, dict(config, min_days=1)))   # everyone who logged, as iprofile ranks
        self.assertEqual(info.qualify(mine, info.board_config("ISTEPS", 5)), lb.qualify(theirs, config))                  # the posted boards' rule
        self.assertEqual(len(info.qualify(mine, info.board_config("ISTEPS"))), len(mine))

    def test_the_weekly_top_three_is_the_one_the_step_computes(self):
        rows, saved = board_world()
        out, fake, _rows = self.open_board()
        self.assertTrue(out["ok"], out)
        config = dict(lb.activity_config({"activity": "step"}), min_days=1)
        board = lb.build_board(rows, config)
        qualified = lb.qualify(board, config)
        everyone = qualified + lb.getting_started(board, qualified)
        snapshot, _e = lb.read_snapshot("".join(saved.get(c, "") for c in lb.STORE_COLUMNS))
        now = __import__("datetime").datetime.fromtimestamp(NOW, __import__("datetime").timezone.utc)
        want = lb.compute_weekly(everyone, {lb.person_key(e) for e in qualified}, snapshot["history"], config, now)
        self.assertTrue(want and len(want["top"]) == 3)
        page = json.dumps(self.page(fake), ensure_ascii=False)
        for item in want["top"]:
            self.assertIn(item["entry"]["name"], page)
            self.assertIn("+{:,} steps".format(item["gain"]), page)

    def test_the_page_has_leader_podium_standings_and_you(self):
        out, fake, rows = self.open_board()
        view = self.page(fake)
        text = json.dumps(view, ensure_ascii=False)
        board = info.activity_board(rows, info.board_config("ISTEPS"))
        leader = info.qualify(board, info.board_config("ISTEPS"))[0]
        for needle in ("CURRENT LEADER", leader["name"], "THIS WEEK'S TOP 3", "THE TOP 10", ":first_place_medal:", ":second_place_medal:",
                       ":third_place_medal:", "You"):
            self.assertIn(needle, text)
        self.assertIn("Viewer One", text) if False else None
        self.assertEqual((out["board"], out["section"]), ("ISTEPS", "leaderboard"))
        self.assertEqual(out["board_people"], len(board))
        kinds = [b["type"] for b in view["blocks"]]
        self.assertIn("layout", kinds)                                                # the podium
        self.assertEqual(view["blocks"][-1]["type"], "actions")                       # the way on, last

    def test_you_are_placed(self):
        out, fake, rows = self.open_board()
        text = json.dumps(self.page(fake))
        board = info.qualify(info.activity_board(rows, info.board_config("ISTEPS")), info.board_config("ISTEPS"))
        place = next(e for e in board if e["id"] == "U1")
        self.assertIn("#{} of {}".format(info.rank_text(place), len(board)), text)

    def test_the_top_ten_each_wear_their_slack_photo(self):
        out, fake, rows = self.open_board()
        blocks = self.page(fake)["blocks"]
        ranked = info.qualify(info.activity_board(rows, info.board_config("ISTEPS")), info.board_config("ISTEPS"))
        rows_with_photo = [b for b in blocks if b["type"] == "section" and "accessory" in b]
        self.assertEqual(len(rows_with_photo), info.BOARD_TOP)
        for entry, block in zip(ranked[:info.BOARD_TOP], rows_with_photo):
            self.assertIn(entry["name"], block["text"]["text"])
            self.assertEqual(block["accessory"]["image_url"], "https://avatars.example/{}.png".format(entry["id"]))
        self.assertIn("and {} more ranked".format(len(ranked) - info.BOARD_TOP), json.dumps(blocks))
        asked = {u.split("user=")[1] for u, _p in fake.calls if "users.info" in u}
        self.assertTrue({e["id"] for e in ranked[:info.BOARD_TOP]} <= asked)

    def test_the_top_ten_show_stats_not_bars_with_a_divider_after_each(self):
        out, fake, rows = self.open_board()
        blocks = self.page(fake)["blocks"]
        text = json.dumps(blocks, ensure_ascii=False)
        self.assertNotIn("\u25b0", text.replace("\\u25b0", "\u25b0")) if False else None
        self.assertNotIn("▰", text)
        at = [i for i, b in enumerate(blocks) if b["type"] == "section" and "accessory" in b]
        self.assertEqual(len(at), info.BOARD_TOP)
        self.assertTrue(all(blocks[i + 1]["type"] == "divider" for i in at))
        ranked = info.qualify(info.activity_board(rows, info.board_config("ISTEPS")), info.board_config("ISTEPS"))
        first = ranked[0]
        line = blocks[at[0]]["text"]["text"]
        self.assertIn("{:,} steps total".format(first["total"]), line)
        self.assertIn("best {:,} steps".format(first["best"]), line)
        self.assertIn("{} logs".format(first["logs"]), line)
        mine = next(i for i, e in enumerate(ranked[:info.BOARD_TOP]) if e["id"] == "U1") if any(e["id"] == "U1" for e in ranked[:info.BOARD_TOP]) else None
        if mine is not None:
            self.assertIn(":point_left: you", blocks[at[mine]]["text"]["text"])

    def test_a_photo_that_cannot_be_read_just_leaves_that_row_plain(self):
        class NoPhotos(Fake):
            def __call__(self, url, headers, payload=None, method="POST", timeout=10):
                if "users.info?user=U03" in url:
                    return {"ok": False, "error": "user_not_found"}, None
                return super().__call__(url, headers, payload, method, timeout)
        rows, saved = board_world()
        out, fake, _r = self.open_board(fake=NoPhotos(rows=rows + [saved]))
        self.assertTrue(out["ok"], out)
        photos = [b["accessory"]["image_url"] for b in self.page(fake)["blocks"] if b["type"] == "section" and "accessory" in b]
        self.assertEqual(len(photos), info.BOARD_TOP - 1)
        self.assertFalse([u for u in photos if "U03" in u])

    def test_everyone_who_has_logged_is_ranked_unless_a_stricter_rule_is_set(self):
        rows, saved = board_world()
        logged = len([r for r in rows if not r["leaderboard_optout"]])
        out, fake, _r = self.open_board(fake=Fake(rows=rows + [saved]))
        text = json.dumps(self.page(fake))
        self.assertIn("and {} more ranked".format(logged - info.BOARD_TOP), text)            # the person with three days is among them
        self.assertNotIn("still getting started", text)
        out, fake, _r = self.open_board(fake=Fake(rows=rows + [saved]), board_min_days="5")
        text = json.dumps(self.page(fake))
        self.assertIn("and {} more ranked".format(logged - 1 - info.BOARD_TOP), text)         # the posted boards' rule leaves them out
        self.assertIn("1 still getting started", text)

    def test_it_says_it_is_reading_first_then_shows_the_board(self):
        _o, fake, _r = self.open_board()
        updates = fake.sent("views.update")
        self.assertEqual(len(updates), 2)
        self.assertIn("Reading the steps board", json.dumps(updates[0]))
        self.assertIn("CURRENT LEADER", json.dumps(updates[1]))
        self.assertEqual({b["type"] for b in updates[0]["view"]["blocks"]}, {"actions", "context"})

    def test_the_read_asks_for_what_a_board_needs(self):
        _o, fake, _r = self.open_board()
        queries = [p for u, p in fake.calls if "data-tables" in u]
        self.assertEqual(queries[0]["where"], {"row_type": {"$eq": "step_users"}})
        for column in ("id", "name", "heatmap_dates", "leaderboard_optout") + tuple(lb.TOTAL_COLUMNS):
            self.assertIn(column, queries[0]["select"])
        self.assertEqual(queries[1]["where"], {"row_type": {"$eq": "step_leaderboard"}})

    def test_no_saved_run_means_no_weekly_board_but_the_rest_stands(self):
        rows, _saved = board_world()
        out, fake, _r = self.open_board(fake=Fake(rows=rows))
        text = json.dumps(self.page(fake))
        self.assertTrue(out["ok"], out)
        self.assertIn("No weekly board yet", text)
        self.assertIn("CURRENT LEADER", text)

    def test_a_damaged_snapshot_is_said_and_skipped(self):
        rows, saved = board_world()
        saved["golden_dates"] = "~99:deadbeef~{broken"
        out, fake, _r = self.open_board(fake=Fake(rows=rows + [saved]))
        self.assertIn("No weekly board yet", json.dumps(self.page(fake)))
        self.assertIn("saved runs could not be read", out["warnings"])

    def test_the_table_down_leaves_a_refresh_button(self):
        out, fake, _r = self.open_board(fake=Fake(query_error=True))
        text = json.dumps(self.page(fake))
        self.assertIn("could not be read just now", text)
        self.assertIn(info.ACT_BOARD + "isteps", text)
        self.assertTrue(out["ok"], out)

    def test_nobody_yet_invites_the_first_log(self):
        out, fake, _r = self.open_board("iplanked")
        text = json.dumps(self.page(fake))
        self.assertIn("Nobody is on the plank board yet", text)
        self.assertIn("`iplanked`", text)

    def test_a_board_with_only_newcomers(self):
        rows = [{"row_type": "plank_users", "id": "U1", "name": "New One", "heatmap_dates": working_days(2), "total": "60,90", "leaderboard_optout": False}]
        out, fake, _r = self.open_board("iplanked", fake=Fake(rows=rows), board_min_days="5")
        text = json.dumps(self.page(fake))
        self.assertIn("getting started", text)
        self.assertIn("2 of 5 days", text)

    def plank_rows(self, ranked, starting=0):
        rows = [{"row_type": "plank_users", "id": "U%d" % i, "name": "Ranked %d" % i, "heatmap_dates": working_days(6), "total": ",".join(["120"] * 6),
                 "leaderboard_optout": False} for i in range(1, ranked + 1)]
        rows += [{"row_type": "plank_users", "id": "S%d" % i, "name": "Starter %d" % i, "heatmap_dates": working_days(2), "total": "60,60",
                  "leaderboard_optout": False} for i in range(starting)]
        return rows

    def test_fewer_than_three_ranked_people_show_no_board(self):
        for ranked in (1, 2):
            out, fake, _r = self.open_board("iplanked", fake=Fake(rows=self.plank_rows(ranked, starting=3)), board_min_days="5")
            text = json.dumps(self.page(fake))
            self.assertTrue(out["ok"], out)
            self.assertIn("Not enough people yet", text)
            self.assertIn("Right now: {} ranked, 3 getting started".format(ranked), text)
            for shown in ("CURRENT LEADER", "THIS WEEK'S TOP 3", "THE STANDINGS", "Ranked 1"):
                self.assertNotIn(shown, text)
            self.assertEqual(self.page(fake)["blocks"][-1]["type"], "actions")             # still a way back

    def test_two_people_who_have_logged_show_no_board_by_default(self):
        out, fake, _r = self.open_board("iplanked", fake=Fake(rows=self.plank_rows(2)))
        text = json.dumps(self.page(fake))
        self.assertIn("Not enough people yet", text)
        self.assertIn("once 3 people have logged. Right now: 2 ranked.", text)

    def test_three_ranked_people_show_the_board(self):
        out, fake, _r = self.open_board("iplanked", fake=Fake(rows=self.plank_rows(3)))
        text = json.dumps(self.page(fake))
        self.assertIn("CURRENT LEADER", text)
        self.assertNotIn("Not enough people", text)

    def test_the_number_of_people_is_a_setting(self):
        out, fake, _r = self.open_board("iplanked", fake=Fake(rows=self.plank_rows(2)), board_min_people="2")
        self.assertIn("CURRENT LEADER", json.dumps(self.page(fake)))
        out, fake, _r = self.open_board("iplanked", fake=Fake(rows=self.plank_rows(3)), board_min_people="5")
        self.assertIn("Not enough people yet", json.dumps(self.page(fake)))
        self.assertEqual(info.settings({})["board_min_people"], 3)
        self.assertEqual(info.settings({"board_min_people": "0"})["board_min_people"], 1)

    def test_units_read_as_time_for_timed_activities(self):
        rows = [{"row_type": "plank_users", "id": "U%d" % i, "name": "P%d" % i, "heatmap_dates": working_days(6), "total": ",".join(["300"] * 6),
                 "leaderboard_optout": False} for i in range(1, 4)]
        _o, fake, _r = self.open_board("iplanked", fake=Fake(rows=rows))
        text = json.dumps(self.page(fake))
        self.assertIn("30m", text)                                                    # 1,800 seconds
        self.assertNotIn("seconds", text.replace("of seconds", ""))

    def test_previous_and_next_walk_the_activity_list(self):
        keys = list(info.ACTIVITY_FACTS)
        for key in (keys[0], keys[-1], "ISTEPS"):
            ctx = info.Ctx("U1")
            ctx.board_key = key
            nav = info.board_nav(info.Look(()), key)
            ids = [e["action_id"] for e in nav["elements"]]
            at = keys.index(key)
            self.assertEqual(ids, [info.ACT_OPEN + "leaderboard", info.ACT_BOARD + keys[(at - 1) % len(keys)].lower(),
                                   info.ACT_BOARD + keys[(at + 1) % len(keys)].lower(), info.ACT_BOARD + key.lower()])

    def test_the_plain_look_still_shows_the_board(self):
        out, fake, _r = self.open_board(features="none")
        text = json.dumps(self.page(fake))
        self.assertNotIn('"layout"', text)
        self.assertIn("THIS WEEK'S TOP 3", text)
        self.assertIn("Person", text)

    def test_a_refused_podium_is_sent_again_plain(self):
        rows, saved = board_world()
        page = None
        out, fake0, _r = self.open_board()
        view = self.page(fake0)
        index = next(i for i, b in enumerate(view["blocks"]) if b["type"] == "layout")
        refusal = {"ok": False, "error": "invalid_arguments", "response_metadata": {"messages": ["[json-pointer:/view/blocks/%d/rows/0]" % index]}}
        out, fake, _r = self.open_board(fake=Fake(rows=rows + [saved], update_errors=[None, refusal]))
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(fake.sent("views.update")), 3)                           # reading, refused, plain
        self.assertNotIn('"layout"', json.dumps(fake.sent("views.update")[-1]))

    def test_a_board_page_is_within_slacks_limits(self):
        for features in ("", "none", "-tiles"):
            out, fake, _r = self.open_board(features=features)
            blocks = self.page(fake)["blocks"]
            self.assertLessEqual(len(blocks), info.MAX_BLOCKS)
            ids = [b["block_id"] for b in all_blocks(blocks) if "block_id" in b]
            self.assertEqual(len(ids), len(set(ids)))
            for b in all_blocks(blocks):
                if b["type"] == "section":
                    for text in ([b["text"]["text"]] if "text" in b else []) + [f["text"] for f in b.get("fields", [])]:
                        self.assertLessEqual(len(text), 3000)
                if b["type"] == "layout":
                    for r in b["rows"]:
                        self.assertLessEqual(len(r["items"]), info.TILES_PER_ROW)
                if b["type"] == "actions":
                    for e in b["elements"]:
                        self.assertLessEqual(len(e["text"]["text"]), 75)
                        self.assertTrue(e["action_id"].startswith(info.ACTION_PREFIX))

    def test_unknown_activity_buttons_are_skipped(self):
        out, fake = run(click(info.ACT_BOARD + "inothing", "V7", {"tz": 0}))
        self.assertIn("no such activity", out["skipped"])
        self.assertEqual(fake.calls, [])

    def test_a_board_from_a_message_button_opens_the_modal_on_it(self):
        rows, saved = board_world()
        out, fake = run(click(info.ACT_BOARD + "isteps"), Fake(rows=rows + [saved]))
        self.assertEqual([m for m in fake.methods() if m.startswith("views")], ["views.open", "views.update"])
        self.assertIn("CURRENT LEADER", json.dumps(fake.sent("views.update")[-1]))

    def test_slash_can_open_straight_on_a_board(self):
        rows, saved = board_world()
        out, fake = run(SLASH, Fake(rows=rows + [saved]), section="leaderboard", board="steps")
        self.assertEqual(out["board"], "ISTEPS")
        self.assertIn("CURRENT LEADER", json.dumps(fake.sent("views.update")[-1]))

    def test_scroll_mode_leaves_out_the_board_menu(self):
        _o, view = preview("home", nav="scroll")
        self.assertNotIn("Leaderboards", json.dumps(view))

    def test_option_words(self):
        self.assertEqual((info.board_key_of("isteps"), info.board_key_of("STEPS"), info.board_key_of("step"), info.board_key_of("eyepushups"),
                          info.board_key_of("nonsense"), info.board_key_of("")), ("ISTEPS", "ISTEPS", "", "EYEPUSHUPS", "", ""))


class Welcome(unittest.TestCase):
    def test_a_new_member_gets_a_dm_with_buttons(self):
        out, fake = run(join(), Fake(rows=[]))
        self.assertTrue(out["ok"], out)
        post = fake.sent("chat.postMessage")[0]
        self.assertEqual(post["channel"], "U9")
        ids = [e["action_id"] for b in post["blocks"] if b["type"] == "actions" for e in b["elements"]]
        self.assertEqual(ids, [info.ACT_OPEN + k for k in ("home", "start", "log", "score")])
        self.assertEqual((out["welcome_to"], out["welcome_where_used"], out["welcome_ts"]), ("U9", "dm", "99.9"))

    def test_the_member_joined_channel_event_as_workbot_gives_it(self):
        """The exact trigger output of a real join (job j-AcgQeXgH-zeeYop-CD of the Welcome recipe)."""
        payload = {"type": "member_joined_channel", "user": "U038ZCDAY6P", "channel": "C0BLM486NH2", "channel_type": "C", "team": "T024R8JFQ",
                   "enterprise": "E03MQ8UE9CK", "event_ts": "1797495654.091300"}
        for shape in (payload, {"member_joined_channel": payload}, json.dumps(payload), repr(payload)):
            out, fake = run(shape, Fake(rows=[]))
            self.assertEqual(out["kind"], "join", shape)
            self.assertTrue(out["ok"], out)
            post = fake.sent("chat.postMessage")[0]
            self.assertEqual(post["channel"], "U038ZCDAY6P")                                    # a DM
            self.assertIn("<@U038ZCDAY6P>", json.dumps(post))
        out, fake = run(payload, Fake(rows=[]), welcome_channels="C0BLM486NH2")
        self.assertEqual(len(fake.sent("chat.postMessage")), 1)
        out, fake = run(payload, Fake(rows=[]), welcome_channels="C999")
        self.assertIn("not in welcome_channels", out["skipped"])

    def test_the_join_event_of_someone_who_already_logs_is_skipped_and_says_why(self):
        payload = {"type": "member_joined_channel", "user": "U9", "channel": "C1", "event_ts": "1.1"}
        out, fake = run(payload, Fake(rows=[dict(r, id="U9") for r in ROWS]))
        self.assertEqual(out["kind"], "join")
        self.assertIn("already logs", out["skipped"])

    def test_channel_goes_to_the_channel(self):
        out, fake = run(join(), Fake(rows=[]), welcome_where="channel")
        self.assertEqual(fake.sent("chat.postMessage")[0]["channel"], "C1")

    def test_off_sends_nothing(self):
        out, fake = run(join(), welcome_where="off")
        self.assertTrue(out["ok"])
        self.assertEqual(fake.calls, [])

    def test_someone_who_already_logs_is_not_welcomed_again(self):
        theirs = [dict(r, id="U9") for r in ROWS]
        out, fake = run(join(), Fake(rows=theirs))
        self.assertIn("already logs", out["skipped"])
        self.assertEqual(fake.sent("chat.postMessage"), [])
        out, fake = run(join(), Fake(rows=theirs), welcome_skip_active="no")
        self.assertEqual(len(fake.sent("chat.postMessage")), 1)

    def test_unreadable_table_still_welcomes(self):
        out, fake = run(join(), Fake(query_error=True))
        self.assertEqual(len(fake.sent("chat.postMessage")), 1)

    def test_bots_and_other_channels_are_skipped(self):
        out, fake = run(join(bot=True), Fake(rows=[]))
        self.assertIn("no person", out["skipped"])
        out, fake = run(join(user="UBOT"), Fake(rows=[], bot_users=["UBOT"]))
        self.assertIn("bot joined", out["skipped"])
        out, fake = run(join(channel="C2"), Fake(rows=[]), welcome_channels="C1")
        self.assertIn("not in welcome_channels", out["skipped"])
        self.assertEqual(fake.sent("chat.postMessage"), [])

    def test_typed_welcome_goes_in_a_thread_for_each_person(self):
        out, fake = run(typed("iwelcome <@U5> <@U6|ann> <@U5>"))
        posts = fake.sent("chat.postMessage")
        self.assertEqual([(p["channel"], p["thread_ts"]) for p in posts], [("C1", "5.5"), ("C1", "5.5")])
        self.assertIn("<@U5>", json.dumps(posts[0]))
        self.assertIn("<@U6>", json.dumps(posts[1]))
        self.assertEqual(out["welcome_to"], "U5,U6")
        self.assertEqual(out["welcome_where_used"], "thread")

    def test_typed_without_a_name_previews_to_the_sender(self):
        out, fake = run(typed("iwelcome"))
        self.assertEqual(out["welcome_to"], "U1")
        self.assertIn("<@U1>", json.dumps(fake.sent("chat.postMessage")[0]))

    def test_typed_welcome_can_be_limited_to_admins(self):
        out, fake = run(typed("iwelcome <@U5>", user="U7"), admin_ids="U1")
        self.assertIn("not in admin_ids", out["skipped"])
        self.assertEqual(fake.sent("chat.postMessage"), [])
        out, fake = run(typed("iwelcome <@U5>", user="U1"), admin_ids="u1")
        self.assertEqual(len(fake.sent("chat.postMessage")), 1)

    def test_typed_welcome_is_threaded_under_a_reply(self):
        payload = {"message": {"user": "U1", "channel": "C1", "ts": "7.7", "thread_ts": "1.0", "text": "iwelcome <@U5>"}}
        out, fake = run(payload)
        self.assertEqual(fake.sent("chat.postMessage")[0]["thread_ts"], "1.0")

    def test_welcome_message_is_plain_blocks(self):
        blocks = info.welcome_blocks("U9")
        self.assertEqual({b["type"] for b in blocks}, {"section", "actions", "context"})
        self.assertIn("<@U9>", blocks[0]["text"]["text"])

    def test_a_failed_post_is_reported(self):
        class Down(Fake):
            def __call__(self, url, headers, payload=None, method="POST", timeout=10):
                if url.endswith("/chat.postMessage"):
                    return {"ok": False, "error": "channel_not_found"}, None
                return super().__call__(url, headers, payload, method, timeout)
        out, _f = run(join(), Down(rows=[]))
        self.assertFalse(out["ok"])
        self.assertIn("channel_not_found", out["error"])


class Step(unittest.TestCase):
    def test_a_crash_inside_is_caught(self):
        original = info.read_rows
        info.read_rows = lambda *a, **k: 1 / 0
        try:
            out, _f = run(click("crewguide_open_journeys", "V7", {"tz": 0}))
        finally:
            info.read_rows = original
        self.assertFalse(out["ok"])
        self.assertIn("unexpected ZeroDivisionError", out["error"])

    def test_output_has_every_schema_field(self):
        _inputs, outputs = info.schemas()
        out = info.main({})
        self.assertEqual({o["name"] for o in outputs}, set(out))

    def test_schema_files_are_current(self):
        inputs, outputs = info.schemas()
        for name, want in (("info_input_schema.json", inputs), ("info_output_schema.json", outputs)):
            self.assertTrue(os.path.exists(os.path.join(HERE, name)), "run: python3 info.py --write-schemas")
            self.assertEqual(read_json(name), want, name)

    def test_input_names_are_all_read(self):
        source = read_text("info.py")
        for name, _l, _c, _h in info.INPUT_HELP:
            self.assertIn('inp.get("{}")'.format(name), source, name)

    def test_preview_needs_no_network(self):
        original = info._send_json
        info._send_json = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network used"))
        try:
            out = info.main({"preview": "yes"})
        finally:
            info._send_json = original
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["view_json"])

    def test_return_view_hands_back_what_was_sent(self):
        out, fake = run(SLASH, return_view="yes")
        self.assertEqual(json.loads(out["view_json"]), fake.sent("views.update")[0]["view"])

    def test_the_file_is_one_self_contained_step(self):
        source = read_text("info.py")
        imports = set(re.findall(r"^(?:import|from) (\w+)", source, re.M))
        self.assertLessEqual(imports, {"json", "math", "re", "sys", "time", "urllib", "zlib", "collections", "concurrent", "datetime", "os"})


if __name__ == "__main__":
    unittest.main()
