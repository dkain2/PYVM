"""
test_iprofile.py -- tests for iprofile.py (no network: a fake Slack and a fake data table).

    cd iprofile && python3 -B -m unittest test_iprofile          # run before and after any change

What is pinned:
  * the OLD look and the monthly DM are exactly what the live code produced (live_2026-12-17/),
  * the blocks copied from spotter.py (activity table, milestone ladders, badge engine, the working-day
    rule) still match spotter.py,
  * streaks, tiers and milestones are worked out the way spotter works them out,
  * every event shape the recipes can pass is read, every button in every page reads back to its page,
  * every page is a valid modal (Slack's limits), and the open / update flow does what it says:
    loading card first, one call per click, fallback when Slack refuses the rich page.
"""

import ast
import importlib.util
import json
import os
import re
import sys
import types
import unittest
from datetime import date, timedelta
from urllib.parse import urlencode

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

try:                                                   # Workato has `requests`; a bare machine may not
    import requests  # noqa: F401
except ImportError:
    sys.modules["requests"] = types.ModuleType("requests")

import iprofile as ip                                  # noqa: E402


def read(path):
    with open(path) as handle:
        return handle.read()


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LIVE = load(os.path.join(HERE, "live_2026-12-17", "iprofile_live_code.py"), "iprofile_live")
SPOTTER_PATH = os.path.join(ROOT, "spotter", "spotter.py")

TODAY = date(2026, 12, 15)                             # a Tuesday
ME = "UME0000001"
TOKEN, SLACK = "data-token", "xoxb-test"


def day(n):
    """The date n days before TODAY, as the table writes it."""
    return (TODAY - timedelta(days=n)).isoformat()


def row(uid, name, activity, sessions, dates, streak=1, updated=None, freeze=0, golden="", optout=False,
        longest=None):
    return {"record_key": "{}_users_{}".format(activity, uid), "row_type": activity + "_users", "id": uid,
            "name": name, "current_value": sessions[-1], "plank_duration": max(sessions),
            "total": ",".join(str(s) for s in sessions), "direct_grant_count": sum(sessions),
            "max_of_this_set": 0, "personal_best_single_set": 0, "total_planks": len(sessions),
            "heatmap_dates": ",".join(dates), "plank_tier": "", "first_seen": dates[0],
            "updated_at": updated or dates[-1], "current_streak": streak, "longest_streak": longest or streak,
            "leaderboard_optout": optout, "freeze_credits": freeze, "golden_dates": golden,
            "plank_photo": None, "current_weight": None, "current_fat": None, "current_muscle": None}


def town():
    """The table: me with a mix of live, lapsed and quiet activities, and four other people."""
    rows = [
        # logged yesterday (Monday): streak alive, today's log still to come
        row(ME, "Dana Test", "plank", [60, 90, 120, 150, 200], [day(8), day(5), day(3), day(2), day(1)], streak=5,
            golden="{},{}".format(day(5), day(3))),
        # last logged Friday: on a Tuesday that is two working days -> lapsed, or covered by a freeze
        row(ME, "Dana Test", "step", [9000, 11000, 8000, 12000], [day(14), day(10), day(7), day(4)], streak=3),
        # logged today
        row(ME, "Dana Test", "pushup", [20, 25, 30], [day(2), day(1), day(0)], streak=3),
        # a timed activity stored in minutes that the old UNITS table did not know
        row(ME, "Dana Test", "run", [30, 45, 40], [day(30), day(20), day(9)], streak=1),
        # quiet for months
        row(ME, "Dana Test", "yoga", [20, 25], [day(70), day(65)], streak=2),
        row(ME, "Dana Test", "meditate", [10, 12, 15], [day(40), day(39), day(38)], streak=3),
        row(ME, "Dana Test", "sleep", [7], [day(100)], streak=1),
    ]
    people = [("UAAA", "Alex Rowe"), ("UBBB", "Sam Kim"), ("UCCC", "Pat Lee"), ("UDDD", "Jo Day")]
    for i, (uid, name) in enumerate(people):
        rows.append(row(uid, name, "plank", [100 + 30 * i, 140 + 30 * i, 180 + 30 * i], [day(3), day(2), day(1)]))
        rows.append(row(uid, name, "step", [10000 + 1500 * i, 9000], [day(9), day(3)]))
        rows.append(row(uid, name, "pushup", [10 + 10 * i, 20], [day(2), day(1)]))
    rows.append({"record_key": "challenge_1", "row_type": "challenge", "id": ME, "name": "Dana Test",
                 "group_id": "g", "member_name": "Alex Rowe", "description": "plank_users", "grant_type": "x",
                 "min_planks": 240, "status": "open", "day": day(-3)})
    rows.append({"record_key": "weekly_1", "row_type": "weekly_accept", "id": ME, "plank_duration": None})
    return rows


class FakeResponse(object):
    def __init__(self, body, status=200):
        self._body, self.status_code, self.headers, self.text = body, status, {}, json.dumps(body)

    def json(self):
        return self._body


def matches(record, where):
    for key, cond in (where or {}).items():
        if key == "$and":
            if not all(matches(record, c) for c in cond):
                return False
            continue
        op, value = next(iter(cond.items()))
        have = record.get(key)
        if (op == "$eq" and have != value) or (op == "$in" and have not in value):
            return False
    return True


class World(object):
    """Stands in for `requests`: the data table and Slack, with a log of every call."""

    def __init__(self, rows=None, user=None):
        self.rows = town() if rows is None else rows
        self.calls = []
        self.fail = {}                                   # slack method -> [bodies to answer with, in order]
        self.table_error = False
        self.user = user if user is not None else {
            "ok": True, "user": {"name": "dana", "tz_offset": -28800, "profile": {
                "real_name": "Dana Test", "image_512": "https://example.com/dana.png"}}}
        self.next_view = 0

    def slack(self, method=None):
        return [c for c in self.calls if "slack.com" in c[1] and (method is None or c[1].endswith("/" + method))]

    def post(self, url, headers=None, json=None, timeout=None, params=None):
        self.calls.append(("POST", url, json))
        if "data-tables" in url:
            if self.table_error:
                return FakeResponse({"error": "boom"}, 500)
            picked = [r for r in self.rows if matches(r, json.get("where"))]
            columns = json.get("select")
            return FakeResponse({"schema": [[{"name": "$record_id"}], [{"name": c} for c in columns]],
                                 "data": [[["rid"], [r.get(c) for c in columns]] for r in picked]})
        method = url.rsplit("/", 1)[-1]
        queue = self.fail.get(method) or []
        if queue:
            return FakeResponse(queue.pop(0))
        self.next_view += 1
        return FakeResponse({"ok": True, "view": {"id": "V{}".format(self.next_view)}})

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append(("GET", url, params))
        return FakeResponse(self.user)


def fresh(world=None):
    world = world or World()
    ip.requests = world
    LIVE.requests = world
    return world


def run(world, **inputs):
    base = {"workato_dev_api": TOKEN, "slack_bot_token": SLACK}
    base.update(inputs)
    return ip.main(base)


def click(action_id="iprofile_go_plank", value="go|plank", view_id="V9", user=ME, trigger="trig.1"):
    return {"type": "block_actions", "user": {"id": user, "username": "dana"}, "trigger_id": trigger,
            "container": {"type": "view" if view_id else "message", "view_id": view_id},
            "actions": [{"type": "button", "action_id": action_id, "value": value, "block_id": "b"}]}


def slash(text="", user=ME, trigger="trig.2"):
    return {"context": {"team": "T1", "user": user, "channel": "C1", "text": text, "trigger_id": trigger,
                        "response_url": "https://x", "user_name": "dana"}}


class Base(unittest.TestCase):
    def setUp(self):
        self.world = fresh()
        self._today = ip.local_today
        ip.local_today = lambda tz_offset=None: TODAY.isoformat()
        LIVE.local_today = ip.local_today
        self.addCleanup(self.restore)

    def restore(self):
        ip.local_today = self._today
        LIVE.local_today = self._today

    def result(self, target="home", rows=None):
        rows = [r for r in (rows or self.world.rows) if str(r.get("row_type")).endswith("_users")
                and r.get("plank_duration") is not None]
        wanted = sorted(set(ip.ACTIVITIES) | {ip.activity_name(r["row_type"]) for r in rows if r["id"] == ME})
        return ip.compute_profile(rows, [r for r in self.world.rows if r.get("row_type") == "challenge"],
                                  wanted, ME, TODAY.isoformat(), "https://example.com/dana.png")

    def data(self, target, today=None):
        return ip.collect(TOKEN, ME, target, today or TODAY.isoformat(), {"name": "Dana Test"},
                          {"photo": ""}, None)


# ---------------------------------------------------------------- the old behaviour is untouched

class TestOldBehaviour(Base):
    def test_old_modal_is_the_live_modal(self):
        rows = [r for r in self.world.rows if str(r.get("row_type")).endswith("_users")]
        wanted = sorted(set(ip.ACTIVITIES) | {ip.activity_name(r["row_type"]) for r in rows if r["id"] == ME})
        challenges = [r for r in self.world.rows if r.get("row_type") == "challenge"]
        new = ip.compute_profile(rows, challenges, wanted, ME, TODAY.isoformat(), "https://x/y.png", "T")
        old = LIVE.compute_profile(rows, challenges, wanted, ME, TODAY.isoformat(), "https://x/y.png", "T")
        self.assertEqual(new["modal_json"], old["modal_json"])
        self.assertEqual(new["views_open_body"], old["views_open_body"])

    def test_old_look_through_the_step_is_the_live_modal(self):
        out = run(self.world, user_id=ME, look="old", dry_run="on", tz_offset="0")
        rows = [r for r in self.world.rows if str(r.get("row_type")).endswith("_users")]
        wanted = sorted(set(ip.ACTIVITIES) | {ip.activity_name(r["row_type"]) for r in rows if r["id"] == ME})
        live = LIVE.compute_profile(rows, [r for r in self.world.rows if r.get("row_type") == "challenge"],
                                    wanted, ME, TODAY.isoformat(), "https://example.com/dana.png")
        view = json.loads(out["view_json"])
        self.assertEqual(out["look"], "old")
        self.assertEqual(view["blocks"], json.loads(live["modal_json"])["blocks"])

    def test_monthly_dm_runs_where_the_live_code_crashed(self):
        # The live review_header_blocks had a parameter called `label` that hid the label() function,
        # so every monthly DM raised "'str' object is not callable". Renamed in iprofile.py.
        args = {"mode": "monthly", "workato_dev_api": TOKEN, "slack_token": "", "dry_run": "true",
                "month": "2026-12", "user_id": ME}
        with self.assertRaises(TypeError):
            LIVE.main(dict(args))
        out = ip.main(dict(args))
        self.assertEqual((out["mode"], out["errors"], out["failed"]), ("monthly", [], 0))
        entry = out["results"][0]
        self.assertEqual((entry["user_id"], entry["ok"], entry["skipped_reason"]), (ME, True, "dry run"))
        self.assertGreater(entry["blocks"], 10)


# ----------------------------------------------------------------- copied from spotter: no drift

class TestSpotterDrift(unittest.TestCase):
    def test_activity_table_and_milestone_blocks_match_spotter(self):
        spot_text, marks_text = ip.spotter_blocks(SPOTTER_PATH)
        source = read(os.path.join(HERE, "iprofile.py"))

        def between(name):
            return re.search(r"# --- spotter:{}:begin\n(.*?)\n# --- spotter:{}:end".format(name, name),
                             source, re.S).group(1)

        self.assertEqual(between("activities"), spot_text)
        self.assertEqual(between("marks"), marks_text)

    def test_personal_marks_equal_spotters_for_every_activity(self):
        spotter = load(SPOTTER_PATH, "spotter_drift")
        for keyword, entry in spotter.ACTIVITIES.items():
            activity = entry["row_type"][:-len("_users")]
            self.assertEqual(tuple(ip.personal_marks(activity)), tuple(spotter.personal_marks(keyword)), activity)

    def test_units_and_tiers_equal_spotters(self):
        spotter = load(SPOTTER_PATH, "spotter_drift2")
        for keyword, entry in spotter.ACTIVITIES.items():
            activity = entry["row_type"][:-len("_users")]
            self.assertEqual(ip.unit_of(activity), entry["unit_plural"], activity)
            for value in (0, 1, 7, 99, 100, 1500, 25000, 10 ** 8):
                self.assertEqual(spotter.tier_for(keyword, value),
                                 (ip.tier_state(activity, value) or {"tier": "none"})["tier"]
                                 if entry.get("tiers") else "none", (activity, value))

    def test_badge_engine_is_identical_to_spotters(self):
        def nodes(path):
            tree = ast.parse(read(path))
            body = tree.body
            start = next(i for i, n in enumerate(body) if isinstance(n, ast.Assign)
                         and getattr(n.targets[0], "id", "") == "BADGE_FAMILIES")
            end = next(i for i, n in enumerate(body) if isinstance(n, ast.FunctionDef) and n.name == "next_badges")
            return [ast.dump(n) for n in body[start:end + 1]]

        self.assertEqual(nodes(os.path.join(HERE, "iprofile.py")), nodes(SPOTTER_PATH))

    def test_business_day_gap_equals_spotters(self):
        spotter = load(SPOTTER_PATH, "spotter_drift3")
        for back in range(0, 40):
            for ahead in range(0, 14):
                today = date(2026, 11, 2) + timedelta(days=ahead)
                last = today - timedelta(days=back)
                self.assertEqual(ip.business_day_gap(last, today), spotter.business_day_gap(last.isoformat(), today),
                                 (last, today))


# ------------------------------------------------------------------------------ streaks, tiers

def stats_for(**kw):
    base = {"current_streak": 5, "last_logged": day(1), "updated_at": day(1), "freeze_credits": 0,
            "days_since_last": 1}
    base.update(kw)
    return base


class TestStreaks(unittest.TestCase):
    def test_friday_log_is_alive_on_monday_but_not_on_tuesday(self):
        friday, monday, tuesday = "2026-12-11", "2026-12-14", "2026-12-15"
        s = stats_for(last_logged=friday, updated_at=friday, days_since_last=3)
        self.assertEqual(ip.streak_info(s, monday)["state"], "open")
        self.assertTrue(ip.streak_info(s, monday)["live"])
        self.assertEqual(ip.streak_info(s, tuesday)["state"], "lapsed")

    def test_a_freeze_covers_one_missed_working_day(self):
        s = stats_for(last_logged="2026-12-11", updated_at="2026-12-11", freeze_credits=1, days_since_last=4)
        self.assertEqual(ip.streak_info(s, "2026-12-15")["state"], "frozen")
        self.assertIn(":snowflake:", ip.momentum(dict(s, days_since_last=4), "2026-12-15"))

    def test_weekend_never_breaks_it(self):
        s = stats_for(last_logged="2026-12-11", updated_at="2026-12-11", days_since_last=1)
        info = ip.streak_info(s, "2026-12-12")                       # a Saturday
        self.assertEqual((info["state"], info["live"]), ("safe", True))
        self.assertIn("weekends never break", ip.momentum(s, "2026-12-12"))

    def test_logged_today(self):
        s = stats_for(last_logged="2026-12-15", updated_at="2026-12-15", days_since_last=0)
        self.assertEqual(ip.streak_info(s, "2026-12-15")["state"], "today")
        self.assertIn("Logged today", ip.momentum(s, "2026-12-15"))

    def test_no_streak(self):
        self.assertEqual(ip.streak_info(stats_for(current_streak=0), "2026-12-15")["state"], "none")

    def test_lapsed_wording(self):
        s = stats_for(last_logged=day(9), updated_at=day(9), days_since_last=9)
        self.assertIn("9 days since", ip.momentum(s, TODAY.isoformat()))
        self.assertIn("streak has ended", ip.momentum(s, TODAY.isoformat()))


class TestTiersAndMarks(unittest.TestCase):
    def test_tier_mid_ladder(self):
        t = ip.tier_state("pushup", 3728)
        self.assertEqual((t["tier"], t["next"], t["next_at"]), ("Obsidian Force", "The Floor Fears You", 5000))
        self.assertAlmostEqual(t["fraction"], (3728 - 3000) / 2000.0)
        self.assertEqual(t["to_go"], 5000 - 3728)

    def test_tier_not_started_and_top(self):
        self.assertEqual(ip.tier_state("pushup", 0)["tier"], "Not Started")
        top = ip.tier_state("pushup", 99999)
        self.assertTrue(top["top"])
        self.assertEqual(top["fraction"], 1.0)

    def test_renamed_tier_is_current_name(self):
        self.assertNotIn(ip.tier_state("breathe", 1000)["tier"], ip.RENAMED_TIERS)

    def test_no_ladder_no_tier(self):
        self.assertIsNone(ip.tier_state("sleep", 100))

    def test_next_mark_inside_and_past_the_ladder(self):
        self.assertEqual(ip.next_mark("pushup", 120), (100, 250))
        before, after = ip.next_mark("pushup", 27000)               # past 20,000: every 5,000 for ever
        self.assertEqual((before, after), (25000, 30000))
        self.assertIsNone(ip.next_mark("sleep", 10))

    def test_timed_marks_are_in_the_stored_unit(self):
        self.assertEqual(ip.next_mark("plank", 100)[1], 600)         # plank is stored in seconds: 10 minutes
        self.assertEqual(ip.next_mark("run", 100)[1], 180)           # run in minutes: 3 hours

    def test_units_read_as_durations_for_every_timed_activity(self):
        self.assertEqual(ip.fmt(45, "run"), "45m")
        self.assertEqual(ip.fmt(135, "cycle"), "2h 15m")
        self.assertEqual(ip.fmt(150, "plank"), "2m 30s")
        self.assertEqual(ip.fmt(14046, "step"), "14,046")
        self.assertEqual(ip.amount(590, "pushup"), "590 reps")
        self.assertEqual(ip.amount(1, "hydrate"), "1 glass")

    def test_chase_text_is_singular_for_one(self):
        self.assertEqual(ip.chase_text(1, "more activities to try"), "1 more activity to try")
        self.assertEqual(ip.chase_text(6, "more weeks in a row"), "6 more weeks in a row")
        self.assertEqual(ip.chase_text(1, "more working days in a row"), "1 more working day in a row")

    def test_bar(self):
        self.assertEqual(ip.bar(0).count(ip.BAR_ON), 0)
        self.assertEqual(ip.bar(0.01).count(ip.BAR_ON), 1)
        self.assertEqual(ip.bar(0.99).count(ip.BAR_ON), 9)
        self.assertEqual(ip.bar(1).count(ip.BAR_ON), 10)
        self.assertEqual(ip.bar(0.5).count(ip.BAR_OFF), 5)


# --------------------------------------------------------------------------------- the event

class TestEvent(unittest.TestCase):
    def test_click_in_a_message_has_no_view(self):
        ev = ip.read_event(click("iprofile_open", "U123", view_id=None))
        self.assertEqual((ev["kind"], ev["user_id"], ev["view_id"], ev["target"], ev["ours"]),
                         ("click", ME, "", "home", True))
        self.assertEqual(ev["trigger_id"], "trig.1")

    def test_click_in_the_profile_carries_its_window(self):
        ev = ip.read_event(click())
        self.assertEqual((ev["view_id"], ev["target"], ev["action_id"]), ("V9", "plank", "iprofile_go_plank"))

    def test_every_shape_the_recipe_may_pass(self):
        event = click()
        shapes = [event, {"block_actions:button": event}, json.dumps(event),
                  json.dumps({"block_actions:button": event}), urlencode({"payload": json.dumps(event)}),
                  repr(event),
                  json.dumps(event).replace(": null", "=> nil").replace('": ', '"=>')]
        for shape in shapes:
            ev = ip.read_event(shape)
            self.assertEqual((ev["user_id"], ev["view_id"], ev["target"]), (ME, "V9", "plank"), str(shape)[:60])

    def test_a_dropdown_pick(self):
        event = {"user": {"id": ME}, "trigger_id": "t", "container": {"type": "view", "view_id": "V3"},
                 "actions": [{"type": "static_select", "action_id": "iprofile_pick",
                              "selected_option": {"value": "go|badges"}}]}
        ev = ip.read_event({"block_actions:static_select": event})
        self.assertEqual((ev["target"], ev["view_id"], ev["ours"]), ("badges", "V3", True))

    def test_slash_command_and_its_text(self):
        ev = ip.read_event(json.dumps(slash("")))
        self.assertEqual((ev["kind"], ev["user_id"], ev["trigger_id"], ev["target"]), ("slash", ME, "trig.2", "home"))
        self.assertEqual(ip.read_event(slash("badges"))["target"], "badges")
        self.assertEqual(ip.read_event(slash("planks"))["target"], "plank")
        self.assertEqual(ip.read_event(slash("pranayama"))["target"], "breathe")

    def test_workbots_whole_command_string_opens_the_overview(self):
        for text in ("<@U064Ps7Kt1V>Plankchannelprofile", "<@U064Ps7Kt1V> plank channel profile", "/iprofile",
                     "iprofile nonsense"):
            self.assertEqual(ip.read_event(slash(text))["target"], "home", text)
        self.assertEqual(ip.read_event(slash("<@U064Ps7Kt1V>Plankchannelprofile badges"))["target"], "badges")
        self.assertEqual(ip.read_event(slash("/iprofile pushup"))["target"], "pushup")
        self.assertEqual(ip.read_event(slash("<@U064Ps7Kt1V>Plankchannelprofile plank"))["target"], "plank")

    def test_a_button_that_is_not_ours(self):
        self.assertFalse(ip.read_event(click("something_else", "x"))["ours"])

    def test_exact_names_from_buttons_are_not_depluralised(self):
        self.assertEqual(ip.read_event(click("iprofile_go_stairs", "go|stairs"))["target"], "stairs")
        self.assertEqual(ip.read_event(click("iprofile_go_eyepushups", "go|eyepushups"))["target"], "eyepushups")

    def test_empty_and_garbage(self):
        for raw in (None, "", "not json", [], 5):
            self.assertEqual(ip.read_event(raw)["kind"], "")


# ----------------------------------------------------------------------------------- the pages

class TestPages(Base):
    def home(self, **ctx):
        d = self.data("home")
        base = {"photo": "https://example.com/dana.png", "picker": False, "chart": False, "images": {}}
        base.update(ctx)
        return ip.view_for("home", d, base, TODAY.isoformat())

    def test_every_page_is_a_valid_modal(self):
        for target in ["home", "badges"] + sorted({ip.activity_name(r["row_type"]) for r in self.world.rows
                                                    if r["id"] == ME and str(r["row_type"]).endswith("_users")}):
            d = self.data(target)
            view = ip.view_for(target, d, {"photo": "", "picker": True, "chart": True,
                                          "images": ip.resolve_activity_images(None)}, TODAY.isoformat())
            self.assertEqual(ip.validate_view(view), [], target)
            self.assertLessEqual(len(view["title"]["text"]), 24, target)

    def test_overview_leads_with_highlights_then_cards(self):
        view = self.home()
        kinds = [b["type"] for b in view["blocks"]]
        self.assertEqual(view["blocks"][0]["block_id"], "ip_head")
        self.assertIn("accessory", view["blocks"][0])                     # the photo
        tiles = next(b for b in view["blocks"] if b.get("block_id") == "ip_tiles")
        text = " ".join(f["text"] for f in tiles["fields"])
        self.assertIn("Live streak", text)
        self.assertIn("Going since", text)
        self.assertNotIn("Golden days", text)
        self.assertLess(kinds.index("divider"), len(kinds))
        self.assertLessEqual(len(view["blocks"]), 30)

    def test_overview_streak_uses_the_working_day_rule(self):
        tiles = next(b for b in self.home()["blocks"] if b.get("block_id") == "ip_tiles")
        text = " ".join(f["text"] for f in tiles["fields"])
        # plank (5-day streak, last logged yesterday) is alive; step (Friday, now Tuesday) is not
        self.assertIn("*5 days* · Plank", text)

    def test_cards_for_recent_activities_and_chips_for_quiet_ones(self):
        view = self.home()
        card_ids = [b["block_id"] for b in view["blocks"] if str(b.get("block_id", "")).startswith("ip_card_")]
        self.assertEqual(card_ids, ["ip_card_plank", "ip_card_step", "ip_card_pushup", "ip_card_run"])
        chips = [e["value"] for b in view["blocks"] if str(b.get("block_id", "")).startswith("ip_chips_")
                 for e in b["elements"]]
        self.assertEqual(sorted(chips), sorted(["go|meditate", "go|yoga", "go|sleep"]))
        for b in view["blocks"]:
            if str(b.get("block_id", "")).startswith("ip_card_"):
                self.assertEqual(b["accessory"]["text"]["text"], "Details")

    def test_a_card_says_what_the_streak_needs(self):
        view = self.home()
        plank = next(b for b in view["blocks"] if b.get("block_id") == "ip_card_plank")
        self.assertIn(":fire: 5-day streak", plank["text"]["text"])
        sub = next(b for b in view["blocks"] if b.get("block_id") == "ip_sub_plank")
        self.assertIn("best *3m 20s*", sub["elements"][0]["text"])

    def test_next_up_has_a_bar(self):
        nxt = next((b for b in self.home()["blocks"] if b.get("block_id") == "ip_next"), None)
        self.assertIsNotNone(nxt)
        self.assertIn(ip.BAR_ON, nxt["text"]["text"])

    def test_open_challenge_is_kept(self):
        text = json.dumps(self.home()["blocks"])
        self.assertIn("Challenges", text)

    def test_every_button_reads_back_to_its_page(self):
        pages = {"home": self.home()}
        for target in ["badges", "plank", "step"]:
            pages[target] = ip.view_for(target, self.data(target), {"photo": "", "picker": True, "chart": False,
                                                                    "images": {}}, TODAY.isoformat())
        seen = 0
        for name, view in pages.items():
            for block in view["blocks"]:
                elements = list(block.get("elements") or []) if block["type"] == "actions" else []
                if block.get("accessory", {}).get("type") == "button":
                    elements.append(block["accessory"])
                for element in elements:
                    if element["type"] != "button":
                        continue
                    seen += 1
                    self.assertTrue(element["action_id"].startswith(ip.ACTION_PREFIX), element["action_id"])
                    ev = ip.read_event(click(element["action_id"], element["value"]))
                    self.assertTrue(ev["ours"])
                    self.assertTrue(element["value"].startswith(ip.GO), element["value"])
                    page = ev["target"][len(ip.LEADERS):] if ev["target"].startswith(ip.LEADERS) else ev["target"]
                    page_ok = page in ("home", "badges") or any(
                        r["row_type"] == page + "_users" and r["id"] == ME for r in self.world.rows)
                    self.assertTrue(page_ok, (name, element["value"], ev["target"]))
        self.assertGreater(seen, 12)

    def test_detail_page_navigation(self):
        view = ip.view_for("plank", self.data("plank"), {"photo": "", "picker": False, "chart": False, "images": {}},
                           TODAY.isoformat())
        nav = next(b for b in view["blocks"] if b.get("block_id") == "ip_nav")
        labels = [e["text"]["text"] for e in nav["elements"]]
        self.assertIn(":arrow_left: Overview", labels)
        self.assertEqual(len(labels), 4)                                  # overview, prev, next, leaders
        self.assertIn(":trophy: Leaders", labels)
        self.assertNotIn(":arrows_counterclockwise: Refresh", labels)
        self.assertTrue(any("‹" in label for label in labels))
        self.assertTrue(any("›" in label for label in labels))
        self.assertEqual(nav["elements"][-1]["value"], "go|leaders:plank")

    def test_detail_uses_spotter_units_tier_and_milestone(self):
        run_text = json.dumps(ip.view_for("run", self.data("run"), {"photo": "", "images": {}}, TODAY.isoformat()))
        self.assertIn("*Best session*\\n45m", run_text)                   # minutes, not "45"
        plank = ip.view_for("plank", self.data("plank"), {"photo": "", "images": {}}, TODAY.isoformat())
        journey = next(b for b in plank["blocks"] if b.get("block_id") == "ip_journey")
        self.assertIn("Tier", journey["text"]["text"])
        self.assertIn("Next milestone", journey["text"]["text"])

    def test_milestone_that_repeats_the_tier_target_is_said_once(self):
        stats = {"activity": "pushup", "total": 3728}
        text = ip.journey_block(stats)["text"]["text"]
        self.assertNotIn("Next milestone", text)                          # 5,000 is both: the tier line has it
        self.assertIn("Tier", text)

    def test_detail_for_an_activity_never_logged(self):
        view = ip.view_for("swim", self.data("swim"), {"photo": "", "images": {}}, TODAY.isoformat())
        self.assertEqual(ip.validate_view(view), [])
        self.assertIn("haven't logged Swim", json.dumps(view))
        self.assertEqual(view["blocks"][0]["block_id"], "ip_nav")

    def test_next_up_is_at_the_bottom_of_the_overview(self):
        ids = [b.get("block_id") for b in self.home()["blocks"]]
        self.assertGreater(ids.index("ip_next"), ids.index("ip_nav") - 2)
        self.assertGreater(ids.index("ip_next"), max(i for i, x in enumerate(ids) if str(x).startswith("ip_card_")))
        self.assertLess(ids.index("ip_next"), ids.index("ip_nav"))

    def test_leaders_page_lists_the_top_ten_with_photos(self):
        rows = town()
        for i in range(14):
            rows.append(row("UX%d" % i, "Person %d" % i, "plank", [10 + i], [day(1)]))
        self.world = fresh(World(rows=rows))
        d = ip.collect(TOKEN, ME, "leaders:plank", TODAY.isoformat(), {"name": "Dana"},
                       {"photo": "", "slack_token": SLACK}, None)
        view = ip.view_for("leaders:plank", d, {"photo": ""}, TODAY.isoformat())
        self.assertEqual(ip.validate_view(view), [])
        self.assertEqual(view["title"]["text"], "Plank leaders")
        cards = [b for b in view["blocks"] if str(b.get("block_id", "")).startswith("ip_leader_")]
        self.assertEqual(len(cards), 10)
        self.assertTrue(all("accessory" in b for b in cards))
        self.assertEqual(len(self.world.slack("users.info")), 10)
        at = [i for i, b in enumerate(view["blocks"]) if str(b.get("block_id", "")).startswith("ip_leader_")]
        self.assertTrue(all(view["blocks"][i + 1]["type"] == "divider" for i in at))      # a divider after every profile
        self.assertIn("Dana Test", json.dumps(view))                   # the viewer is in the top ten (200 s)
        plain = ip.view_for("leaders:plank", d, ip.safe_context({"photo": ""}), TODAY.isoformat())
        self.assertFalse(any("accessory" in b for b in plain["blocks"]))

    def test_viewer_below_the_top_ten_is_added_at_the_end(self):
        rows = [row("UX%d" % i, "P%d" % i, "plank", [1000 + i], [day(1)]) for i in range(12)]
        rows.append(row(ME, "Dana Test", "plank", [5], [day(1)]))
        top = ip.leader_list(rows, ME)
        self.assertEqual(len(top), 11)
        self.assertEqual((top[-1]["id"], top[-1]["place"]), (ME, 13))

    def test_leaders_click_updates_the_window(self):
        out = run(self.world, payload=json.dumps(click("iprofile_leaders", "go|leaders:plank", view_id="V7")))
        self.assertEqual((out["action"], out["target"]), ("updated", "leaders:plank"))
        self.assertEqual(self.world.slack("views.update")[0][2]["view"]["title"]["text"], "Plank leaders")

    def test_badges_page(self):
        view = ip.view_for("badges", self.data("badges"), {"photo": "", "images": {}}, TODAY.isoformat())
        self.assertEqual(view["title"]["text"], "Your badges")
        self.assertEqual(ip.validate_view(view), [])
        self.assertIn("earned", json.dumps(view))

    def test_person_with_nothing_logged(self):
        world = fresh(World(rows=[r for r in town() if r["id"] != ME]))
        self.world = world
        d = ip.collect(TOKEN, ME, "home", TODAY.isoformat(), {"name": ""}, {"photo": ""}, None)
        view = ip.view_for("home", d, {"photo": "", "images": {}}, TODAY.isoformat())
        self.assertFalse(d["found"])
        self.assertIn("Nothing logged yet", json.dumps(view))
        self.assertEqual(ip.validate_view(view), [])

    def test_picker_lists_every_page_and_marks_the_current_one(self):
        view = ip.view_for("plank", self.data("plank"), {"photo": "", "picker": True, "images": {}},
                           TODAY.isoformat())
        head = next(b for b in view["blocks"] if b.get("block_id") == "ip_head")
        select = head["accessory"]
        self.assertEqual(select["type"], "static_select")
        values = [o["value"] for o in select["options"]]
        self.assertEqual(values[0], "go|home")
        self.assertEqual(values[-1], "go|badges")
        self.assertEqual(select["initial_option"]["value"], "go|plank")
        home = self.home(picker=True)
        self.assertTrue(any(b["type"] == "actions" and b["elements"][0]["type"] == "static_select"
                            for b in home["blocks"]))

    def test_chart_only_when_asked_for(self):
        plain = json.dumps(ip.view_for("plank", self.data("plank"), {"photo": "", "images": {}}, TODAY.isoformat()))
        rich = json.dumps(ip.view_for("plank", self.data("plank"), {"photo": "", "chart": True, "images": {}},
                                      TODAY.isoformat()))
        self.assertNotIn("data_visualization", plain)
        self.assertIn("data_visualization", rich)

    def test_loading_and_error_views(self):
        for view in (ip.loading_view("home"), ip.loading_view("plank"), ip.error_view("badges", "x")):
            self.assertEqual(ip.validate_view(view), [])
        self.assertEqual(ip.loading_view("plank")["title"]["text"], "Plank")
        self.assertEqual(ip.error_view("plank")["blocks"][1]["elements"][0]["value"], "go|plank")

    def test_many_activities_stay_under_slacks_block_limit(self):
        rows = town()
        for i in range(60):
            rows.append(row(ME, "Dana Test", "act{}".format(i), [5, 6], [day(40 + i), day(30 + i)]))
        self.world = fresh(World(rows=rows))
        view = ip.view_for("home", self.data("home"), {"photo": "", "images": {}}, TODAY.isoformat())
        self.assertLessEqual(len(view["blocks"]), 100)
        self.assertEqual(ip.validate_view(view), [])


# ------------------------------------------------------------------------------------ the flow

def methods(world):
    return [c[1].rsplit("/", 1)[-1] for c in world.slack()]


class TestFlow(Base):
    def test_slash_command_opens_a_loading_card_then_the_profile(self):
        out = run(self.world, payload=json.dumps(slash()))
        self.assertEqual(methods(self.world), ["views.open", "users.info", "views.update"])
        opened, updated = self.world.slack("views.open")[0][2], self.world.slack("views.update")[0][2]
        self.assertEqual(opened["trigger_id"], "trig.2")
        self.assertIn("Getting your numbers", json.dumps(opened["view"]))
        self.assertEqual(updated["view_id"], "V1")                       # the id views.open answered with
        self.assertEqual(updated["view"]["title"]["text"], "Your profile")
        self.assertEqual((out["ok"], out["action"], out["loading_shown"], out["view_id"]), (True, "opened", True, "V1"))
        self.assertEqual((out["name"], out["found"], out["activity_count"]), ("Dana Test", True, 7))
        self.assertTrue(out["photo"])
        self.assertTrue(out["tz_offset_used"])

    def test_the_profile_asks_for_the_viewers_own_day(self):
        seen = []
        ip.local_today = lambda tz_offset=None: (seen.append(tz_offset), TODAY.isoformat())[1]
        run(self.world, payload=json.dumps(slash()))
        self.assertEqual(seen, [-28800])

    def test_badge_post_button_opens_the_clickers_profile(self):
        out = run(self.world, payload=json.dumps({"block_actions:button": click("iprofile_open", "UEARNER",
                                                                               view_id=None, trigger="t.9")}))
        self.assertEqual(methods(self.world), ["views.open", "users.info", "views.update"])
        self.assertEqual(out["action"], "opened")
        self.assertEqual(out["user_id"], ME)                             # the clicker, not the earner

    def test_click_inside_the_profile_updates_it_in_place(self):
        out = run(self.world, payload=json.dumps(click(view_id="V7")))
        self.assertEqual(methods(self.world), ["users.info", "views.update"])
        update = self.world.slack("views.update")[0][2]
        self.assertEqual(update["view_id"], "V7")
        self.assertEqual(update["view"]["title"]["text"], "Plank")
        self.assertEqual((out["action"], out["target"], out["loading_shown"]), ("updated", "plank", False))

    def test_loading_all_shows_the_card_on_clicks_too(self):
        run(self.world, payload=json.dumps(click(view_id="V7")), loading="all")
        calls = self.world.slack("views.update")
        self.assertEqual(len(calls), 2)
        self.assertIn("Getting your numbers", json.dumps(calls[0][2]["view"]))

    def test_loading_off_opens_once_with_the_finished_profile(self):
        out = run(self.world, payload=json.dumps(slash()), loading="off")
        self.assertEqual(methods(self.world), ["users.info", "views.open"])
        self.assertEqual((out["action"], out["loading_shown"]), ("opened", False))
        self.assertEqual(self.world.slack("views.open")[0][2]["view"]["title"]["text"], "Your profile")

    def test_dry_run_shows_nothing_in_slack(self):
        out = run(self.world, payload=json.dumps(slash("plank")), dry_run="on")
        self.assertEqual(self.world.slack("views.open") + self.world.slack("views.update"), [])
        self.assertEqual((out["action"], out["target"]), ("rendered", "plank"))
        self.assertEqual(ip.validate_view(json.loads(out["view_json"])), [])

    def test_no_slack_token_is_a_dry_run(self):
        out = run(self.world, slack_bot_token="", user_id=ME, activity="badges")
        self.assertEqual((out["action"], out["target"]), ("rendered", "badges"))
        self.assertEqual(self.world.slack(), [])

    def test_command_text_picks_the_first_page(self):
        run(self.world, payload=json.dumps(slash("badges")), loading="off")
        self.assertEqual(self.world.slack("views.open")[0][2]["view"]["title"]["text"], "Your badges")

    def test_rich_page_refused_then_plain_page_shown(self):
        self.world.fail["views.update"] = [{"ok": False, "error": "invalid_arguments",
                                            "response_metadata": {"messages": ["bad block"]}}]
        out = run(self.world, payload=json.dumps(slash()))
        updates = self.world.slack("views.update")
        self.assertEqual(len(updates), 2)
        self.assertIn("accessory", updates[0][2]["view"]["blocks"][0])      # the photo went with the first try
        self.assertNotIn("accessory", updates[1][2]["view"]["blocks"][0])
        self.assertEqual((out["ok"], out["fallback"]), (True, "plain"))
        self.assertIn("bad block", " ".join(out["warnings"]))

    def test_slack_refuses_everything_error_page_and_raise(self):
        refusal = {"ok": False, "error": "invalid_arguments", "response_metadata": {"messages": ["nope"]}}
        self.world.fail["views.update"] = [refusal, refusal]
        with self.assertRaises(RuntimeError) as caught:
            run(self.world, payload=json.dumps(slash()))
        self.assertIn("nope", str(caught.exception))
        last = self.world.slack("views.update")[-1][2]["view"]
        self.assertIn("Couldn't load", json.dumps(last))

    def test_views_open_failure_raises_before_any_table_read(self):
        self.world.fail["views.open"] = [{"ok": False, "error": "expired_trigger_id"}]
        with self.assertRaises(RuntimeError) as caught:
            run(self.world, payload=json.dumps(slash()))
        self.assertIn("expired_trigger_id", str(caught.exception))
        self.assertEqual([c for c in self.world.calls if "data-tables" in c[1]], [])

    def test_window_closed_before_it_was_ready_is_quiet(self):
        self.world.fail["views.update"] = [{"ok": False, "error": "not_found"}]
        out = run(self.world, payload=json.dumps(click(view_id="V7")))
        self.assertEqual((out["ok"], out["action"]), (True, "gone"))

    def test_users_info_failure_still_draws_the_profile(self):
        self.world.user = {"ok": False, "error": "missing_scope"}
        out = run(self.world, payload=json.dumps(slash()))
        self.assertEqual((out["ok"], out["action"], out["photo"], out["tz_offset_used"]), (True, "opened", False, False))
        final = self.world.slack("views.update")[0][2]["view"]
        self.assertNotIn("accessory", final["blocks"][0])

    def test_table_failure_shows_the_error_page_and_raises(self):
        self.world.table_error = True
        with self.assertRaises(ConnectionError):
            run(self.world, payload=json.dumps(click(view_id="V7")))
        last = self.world.slack("views.update")[-1][2]["view"]
        self.assertIn("Couldn't load", json.dumps(last))

    def test_a_button_that_is_not_ours_does_nothing(self):
        out = run(self.world, payload=json.dumps(click("somebody_else_9", "x")))
        self.assertEqual((out["action"], self.world.calls), ("ignored", []))

    def test_old_look_opens_the_long_modal_the_same_way(self):
        out = run(self.world, payload=json.dumps(slash()), look="old")
        self.assertEqual(methods(self.world), ["views.open", "users.info", "views.update"])
        self.assertEqual(out["look"], "old")
        final = self.world.slack("views.update")[0][2]["view"]
        self.assertEqual(final["title"]["text"], "Your profile")
        self.assertGreater(len(final["blocks"]), 30)                       # the long single page

    def test_dropdown_pick_updates_the_window(self):
        event = {"user": {"id": ME}, "trigger_id": "t", "container": {"type": "view", "view_id": "V3"},
                 "actions": [{"type": "static_select", "action_id": "iprofile_pick",
                              "selected_option": {"value": "go|step"}}]}
        out = run(self.world, payload=json.dumps({"block_actions:static_select": event}))
        self.assertEqual((out["action"], out["target"]), ("updated", "step"))

    def test_threads_unavailable_reads_one_after_another(self):
        import concurrent.futures as futures
        real = futures.ThreadPoolExecutor

        def broken(*args, **kwargs):
            raise RuntimeError("can't start new thread")

        futures.ThreadPoolExecutor = broken
        try:
            out = run(self.world, payload=json.dumps(click(view_id="V7")))
        finally:
            futures.ThreadPoolExecutor = real
        self.assertEqual((out["ok"], out["action"]), (True, "updated"))

    def test_a_click_reads_only_what_its_page_needs(self):
        run(self.world, payload=json.dumps(click(view_id="V7")), dry_run="on")
        table = [c[2] for c in self.world.calls if "data-tables" in c[1]]
        self.assertEqual(len(table), 2)                                     # the person's rows + this activity's
        run(self.world, payload=json.dumps(click(view_id="V7")), dry_run="on")
        run(fresh(), payload=json.dumps(click("iprofile_go_home", "go|home", view_id="V7")), dry_run="on")

    def test_output_never_carries_tokens(self):
        out = run(self.world, payload=json.dumps(slash()))
        text = json.dumps(out)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(SLACK, text)


# -------------------------------------------------------------------------------- the schemas

class TestSchemas(unittest.TestCase):
    def setUp(self):
        self.inputs = json.loads(read(os.path.join(HERE, "iprofile_input_schema.json")))
        self.outputs = json.loads(read(os.path.join(HERE, "iprofile_output_schema.json")))

    def test_every_input_the_code_reads_is_in_the_schema_and_back(self):
        source = read(os.path.join(HERE, "iprofile.py"))
        used = set(re.findall(r'\b(?:inp|input)(?:\.get\(|\[)"([a-z_]+)"', source))
        names = {f["name"] for f in self.inputs}
        self.assertEqual(used - names, set(), "read by the code but not in the schema")
        self.assertEqual(names - used, set(), "in the schema but never read")

    def test_inputs_are_text_fields(self):
        for field in self.inputs:
            self.assertIn(field["control_type"], ("text", "text-area"))
            self.assertEqual(field["type"], "string")

    def test_every_output_key_is_in_the_schema(self):
        names = {f["name"] for f in self.outputs}
        for key in ip.MODAL_OUTPUT:
            self.assertIn(key, names)
        out = run(fresh(), payload=json.dumps(slash()), dry_run="on")
        self.assertEqual(set(out) - names, set())

    def test_schema_files_are_what_make_schemas_writes(self):
        import make_schemas
        self.assertEqual(self.inputs, make_schemas.input_fields())
        self.assertEqual(self.outputs, make_schemas.output_fields())


if __name__ == "__main__":
    unittest.main()
