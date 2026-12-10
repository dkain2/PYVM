"""Tests for merge_users.py. Standard library only, no network, no real table.

    python3 test_merge_users.py

Run before and after every change to the script. The rows below are cut down from the real
case that started it: a person whose old Slack id has 47 days of steps and whose new id has one.
"""

import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "spotter"))
import spotter  # noqa: E402

# TEST_BUILT=1 runs every test against merge_users_step.py as build_merge_step.py writes it (the
# file that goes into Workato, with Spotter's code inlined) instead of against merge_users.py.
BUILT = bool(os.environ.get("TEST_BUILT"))
if BUILT:
    import types

    import build_merge_step
    mu = types.ModuleType("merge_users_step")
    exec(compile(build_merge_step.build(), "merge_users_step.py", "exec"), mu.__dict__)
else:
    import merge_users as mu

OLD, NEW = "U07UARZJMBR", "U0CDTGLL3M3"


def write_text(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def activity(uid, kind="step_users", **extra):
    row = {"$record_id": "rec-{}-{}".format(kind, uid), "record_key": "{}_{}".format(kind, uid),
           "row_type": kind, "id": uid, "name": "İdil Hanhan", "_total_parts": 1}
    row.update(extra)
    return row


def old_steps(**extra):
    base = dict(total="5000,6000,7000", heatmap_dates="2026-12-01,2026-12-02,2026-12-03",
                direct_grant_count=18000, total_planks=3, week_count=3, plank_duration=7000,
                personal_best_single_set=7000, plank_tier="First Thousand", first_seen="2026-12-01",
                updated_at="2026-12-03", current_streak=3, longest_streak=3, freeze_credits=0,
                daily_post_count=1, current_value="7000", max_of_this_set=7000)
    base.update(extra)
    return activity(OLD, **base)


def new_steps(**extra):
    base = dict(total="8920", heatmap_dates="2026-12-07", direct_grant_count=8920, total_planks=1,
                week_count=1, plank_duration=8920, personal_best_single_set=8920,
                plank_tier="First Thousand", first_seen="2026-12-07", updated_at="2026-12-07",
                current_streak=1, longest_streak=1, freeze_credits=1, daily_post_count=1,
                current_value="8920", max_of_this_set=8920)
    base.update(extra)
    return activity(NEW, **base)


class FakeTable(object):
    """The part of spotter.Table the script uses, over a list of rows."""

    def __init__(self, rows, fail_on=None):
        self.rows, self.errors, self.written, self.read_failed = [dict(r) for r in rows], [], 0, False
        self.log, self.fail_on = [], fail_on
        self.counter = 0

    def query(self, where, select=None, limit=200, every=False):
        if "$and" in where:
            rows = [dict(r) for r in self.rows]
            for clause in where["$and"]:
                (col, cond), = clause.items()
                rows = [r for r in rows if r.get(col) != cond["$ne"]]
            return rows
        (col, cond), = where.items()
        if "$eq" in cond:
            return [dict(r) for r in self.rows if r.get(col) == cond["$eq"]]
        return [dict(r) for r in self.rows if r.get(col) != cond["$ne"]]

    def _fail(self, what, fields):
        if self.fail_on and self.fail_on(what, fields):
            self.errors.append("boom")
            return True
        return False

    def create(self, fields):
        if self._fail("create", fields):
            return False
        self.counter += 1
        row = dict(fields)
        row["$record_id"] = "new-{}".format(self.counter)
        row["_total_parts"] = 1
        self.rows.append(row)
        self.log.append(("create", row["$record_id"]))
        self.written += 1
        return True

    def delete(self, record_id):
        before = len(self.rows)
        self.rows = [r for r in self.rows if r["$record_id"] != record_id]
        self.log.append(("delete", record_id))
        return len(self.rows) < before

    def update(self, record_id, fields, parts_before=1):
        self.parts = getattr(self, "parts", {})
        self.parts[record_id] = parts_before
        if self._fail("update", fields):
            return False
        for row in self.rows:
            if row["$record_id"] == record_id:
                row.update(fields)
                self.log.append(("update", record_id))
                self.written += 1
                return True
        self.errors.append("no such record")
        return False


class Names(unittest.TestCase):
    def test_accents_and_case(self):
        self.assertEqual(mu.normalize_name("  İdil   HANHAN "), "idil hanhan")
        self.assertEqual(mu.normalize_name("José Núñez"), "jose nunez")
        self.assertEqual(mu.normalize_name(None), "")

    def test_members_from_slack_shape_skips_bots_and_marks_deleted(self):
        raw = [{"id": NEW, "profile": {"real_name": "İdil Hanhan", "display_name": "idil"}},
               {"id": "U0OLD00001", "real_name": "Gone Person", "deleted": True},
               {"id": "B0BOT00001", "real_name": "Some Bot", "is_bot": True},
               {"id": "USLACKBOT", "real_name": "Slackbot"}, {"id": "U0NONAME01"}]
        members = [m for m in (mu.member_from(r) for r in raw) if m]
        self.assertEqual([m["id"] for m in members], [NEW, "U0OLD00001"])
        self.assertTrue(members[0]["active"])
        self.assertFalse(members[1]["active"])
        self.assertIn("idil", members[0]["names"])

    def test_members_file_json_and_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "m.json")
            write_text(path, json.dumps({"members": [{"id": NEW, "name": "İdil Hanhan"}]}))
            self.assertEqual(mu.load_members_file(path)[0]["id"], NEW)
            path = os.path.join(folder, "m.csv")
            write_text(path, "id,name,deleted\n{},İdil Hanhan,\nU0OLD00001,Gone,true\n".format(NEW))
            found = mu.load_members_file(path)
            self.assertEqual([m["active"] for m in found], [True, False])


class Pairs(unittest.TestCase):
    def members(self, *extra):
        base = [{"id": NEW, "name": "Idil Hanhan"}, {"id": "U0OTHER001", "name": "Someone Else"}]
        return [mu.member_from(r) for r in base + list(extra)]

    def test_old_id_is_found_by_name_ignoring_accents(self):
        rows = [old_steps(), new_steps()]
        pairs, skipped = mu.find_pairs(rows, self.members())
        self.assertEqual(len(pairs), 1)
        self.assertEqual((pairs[0]["new_id"], pairs[0]["old_ids"]), (NEW, [OLD]))
        self.assertEqual(skipped, [])

    def test_a_name_shared_by_two_current_members_is_never_touched(self):
        members = self.members({"id": "U0TWIN0001", "name": "İdil Hanhan"})
        pairs, skipped = mu.find_pairs([old_steps(), new_steps()], members)
        self.assertEqual(pairs, [])
        self.assertEqual(len(skipped), 1)

    def test_an_old_id_that_is_itself_current_is_not_old(self):
        members = self.members({"id": OLD, "name": "Somebody Different"})
        pairs, _ = mu.find_pairs([old_steps(), new_steps()], members)
        self.assertEqual(pairs, [])

    def test_a_row_already_marked_is_not_used_again(self):
        marked = old_steps()
        marked[mu.MARKER_COLUMN] = mu.MARKER_PREFIX + NEW
        pairs, _ = mu.find_pairs([marked, new_steps()], self.members())
        self.assertEqual(pairs, [])

    def test_ids_of_people_who_have_left_are_ignored(self):
        gone = activity("U0GONE0001", name="Left Channel", total="5")
        pairs, _ = mu.find_pairs([gone, new_steps()], self.members())
        self.assertEqual(pairs, [])

    def test_inactive_member_in_the_list_is_not_current(self):
        members = self.members({"id": OLD, "name": "İdil Hanhan", "deleted": True})
        pairs, _ = mu.find_pairs([old_steps(), new_steps()], members)
        self.assertEqual(pairs[0]["old_in_slack"], [True])


class Merge(unittest.TestCase):
    def merged(self, old=None, new=None):
        fields, warnings = mu.merge_rows(old or old_steps(), new or new_steps(), "ISTEPS")
        self.assertEqual(warnings, [])
        return fields

    def test_totals_and_counts_add_and_bests_take_the_larger(self):
        f = self.merged()
        self.assertEqual(f["total"], "5000,6000,7000,8920")
        self.assertEqual(f["direct_grant_count"], 26920)
        self.assertEqual(f["total_planks"], 4)
        self.assertEqual(f["week_count"], 4)
        self.assertEqual(f["plank_duration"], 8920)
        self.assertEqual(f["personal_best_single_set"], 8920)
        self.assertEqual(f["first_seen"], "2026-12-01")
        self.assertEqual(f["updated_at"], "2026-12-07")
        self.assertEqual(f["heatmap_dates"], "2026-12-01,2026-12-02,2026-12-03,2026-12-07")

    def test_a_missed_weekday_breaks_the_streak_as_spotter_would(self):
        f = self.merged()                          # Thu 3 Dec -> Mon 7 Dec: Friday missed
        self.assertEqual(f["current_streak"], 1)
        self.assertEqual(f["longest_streak"], 3)

    def test_the_next_weekday_continues_the_streak(self):
        f = self.merged(new=new_steps(heatmap_dates="2026-12-04", first_seen="2026-12-04",
                                      updated_at="2026-12-04"))
        self.assertEqual(f["current_streak"], 4)
        self.assertEqual(f["longest_streak"], 4)

    def test_a_weekend_day_neither_breaks_nor_extends(self):
        f = self.merged(new=new_steps(heatmap_dates="2026-12-05", first_seen="2026-12-05",
                                      updated_at="2026-12-05"))
        self.assertEqual(f["current_streak"], 3)

    def test_tier_is_worked_out_from_the_joined_list(self):
        old = old_steps(total="200000,40000", plank_tier="Quarter-Million Strider")
        f = self.merged(old=old, new=new_steps(total="30000"))
        want = spotter.tier_for("ISTEPS", 270000)
        self.assertEqual(f["plank_tier"], want)
        self.assertEqual(f["freeze_credits"], 1 if want != "Quarter-Million Strider" else 0)

    def test_opting_out_on_either_side_carries_over(self):
        self.assertTrue(self.merged(old=old_steps(leaderboard_optout=True))["leaderboard_optout"])
        self.assertFalse(self.merged()["leaderboard_optout"])

    def test_overlapping_dates_are_not_counted_twice_in_the_day_list(self):
        f = self.merged(new=new_steps(heatmap_dates="2026-12-03,2026-12-07"))
        self.assertEqual(f["heatmap_dates"].count("2026-12-03"), 1)

    def test_weekly_goals_merge_and_new_ones_are_rebased(self):
        old_goal = {"post": "2026-11-23-1", "from": "2026-11-23", "to": "2026-11-29", "goal": 30000,
                    "text": "30k", "base": 100, "state": "done"}
        new_goal = {"post": "2026-12-07-1", "from": "2026-12-07", "to": "2026-12-13", "goal": 40000,
                    "text": "40k", "base": 0, "state": "open"}
        old = old_steps(content=json.dumps({"wc": [old_goal], "wc_counts": {"accepted": 2, "cleared": 1}}))
        new = new_steps(content=json.dumps({"wc": [new_goal], "wc_counts": {"accepted": 1, "cleared": 0}}))
        content = json.loads(self.merged(old=old, new=new)["content"])
        self.assertEqual([e["post"] for e in content["wc"]], ["2026-11-23-1", "2026-12-07-1"])
        self.assertEqual(content["wc"][1]["base"], 18000)          # the old sessions now sit under it
        self.assertEqual(content["wc"][0]["base"], 100)
        self.assertEqual(content["wc_counts"], {"accepted": 3, "cleared": 1})

    def test_unreadable_weekly_column_is_kept_and_warned_about(self):
        fields, warnings = mu.merge_rows(old_steps(content="not json"), new_steps(), "ISTEPS")
        self.assertNotIn("content", fields)
        self.assertEqual(len(warnings), 1)

    def test_merging_twice_is_not_a_thing_a_marked_row_is_skipped(self):
        marked = old_steps()
        marked[mu.MARKER_COLUMN] = mu.MARKER_PREFIX + NEW
        steps, _ = mu.plan_person({"new_id": NEW, "name": "İdil Hanhan"}, OLD, [marked], [new_steps()])
        self.assertEqual(steps, [])



def game(uid, kind="math_add_user", **extra):
    row = {"$record_id": "rec-{}-{}".format(kind, uid), "record_key": "{}_{}".format(kind, uid),
           "row_type": kind, "id": uid, "name": "İdil Hanhan", "_total_parts": 1,
           "slack_channel_id": CH, "current_value": "20", "personal_best_single_set": 22,
           "total": "150.5", "total_planks": 10, "first_seen": "2026-10-01", "updated_at": "2026-11-20"}
    row.update(extra)
    return row


def event(kind, uid, column="group_id", **extra):
    row = {"$record_id": "rec-{}-{}-{}".format(kind, uid, extra.get("day", "")), "row_type": kind,
           column: uid, "name": "İdil Hanhan", "slack_channel_id": CH, "_total_parts": 1}
    row.update(extra)
    return row


CH = "C0BLM486NH2"
PAIR = {"new_id": NEW, "name": "İdil Hanhan"}


class Kinds(unittest.TestCase):
    def test_every_row_type_has_a_kind(self):
        want = {"step_users": "activity", "gratitude_users": "activity", "math_add_user": "game",
                "math_sub_very_hard_user": "game", "object_memory_user": "game", "pairs_memory_user": "game",
                "image_memory_user": "game", "plank_you_very_much_user": "profile",
                "math_add_session": "session", "boxbreath_session": "session",
                "math_add_daily": "event", "object_memory_daily": "event", "weekly_accept": "event",
                "tambola_win": "event", "tambola_player": "event", "tambola_game": "event",
                "story_pick": "event", "challenge": "event", "event_entry": "event",
                "health_users": "other", "gratitude_user": "other"}
        for row_type, kind in want.items():
            self.assertEqual(mu.kind_of(row_type), kind, row_type)

    def test_who_a_row_belongs_to(self):
        self.assertTrue(mu.belongs({"row_type": "step_users", "id": OLD}, OLD))
        self.assertTrue(mu.belongs({"row_type": "weekly_accept", "id": "post-1", "group_id": OLD}, OLD))
        self.assertFalse(mu.belongs({"row_type": "tambola_player", "id": OLD, "group_id": "U0OTHER001"}, OLD))
        self.assertTrue(mu.belongs({"row_type": "challenge", "id": "U0OTHER001", "group_id": OLD}, OLD))
        self.assertTrue(mu.belongs({"row_type": "challenge", "id": OLD, "group_id": "U0OTHER001"}, OLD))


class GameRows(unittest.TestCase):
    def merged(self, old, new):
        fields, warnings = mu.merge_game_rows(old, new)
        self.assertEqual(warnings, [])
        return fields

    def test_the_better_score_wins_with_its_own_time(self):
        f = self.merged(game(OLD, personal_best_single_set=22, total="150.5"),
                        game(NEW, personal_best_single_set=18, total="90.0", total_planks=2, updated_at="2026-12-05", current_value="15"))
        self.assertEqual((f["personal_best_single_set"], f["total"]), (22, "150.5"))
        self.assertEqual(f["total_planks"], 12)
        self.assertEqual(f["current_value"], "15")              # the later row's last score
        self.assertEqual(f["updated_at"], "2026-12-05")

    def test_at_an_equal_score_the_faster_run_wins(self):
        f = self.merged(game(OLD, personal_best_single_set=20, total="150.5"),
                        game(NEW, personal_best_single_set=20, total="120.0"))
        self.assertEqual(f["total"], "120.0")

    def test_a_new_row_with_no_correct_answer_never_beats_a_real_best(self):
        f = self.merged(game(OLD, personal_best_single_set=5, total="40.0"),
                        game(NEW, personal_best_single_set=0, total="0.0"))
        self.assertEqual((f["personal_best_single_set"], f["total"]), (5, "40.0"))

    def test_points_add_and_game_goals_are_rebased_by_kind(self):
        goals_new = [{"post": "p-plays", "from": "2026-12-07", "to": "2026-12-13", "goal": 5, "text": "5 games",
                      "base": 0, "state": "open", "kind": "plays"},
                     {"post": "p-score", "from": "2026-12-07", "to": "2026-12-13", "goal": 20, "text": "score 20",
                      "base": 0, "state": "open", "kind": "score"}]
        old = game(OLD, content=json.dumps({"pts": 300}))
        new = game(NEW, content=json.dumps({"pts": 40, "wc": goals_new}), total_planks=1)
        content = json.loads(self.merged(old, new)["content"])
        self.assertEqual(content["pts"], 340)
        bases = {e["post"]: e["base"] for e in content["wc"]}
        self.assertEqual(bases, {"p-plays": 10, "p-score": 0})


class Plans(unittest.TestCase):
    def plan(self, old_rows, new_rows=()):
        return mu.plan_person(PAIR, OLD, list(old_rows), list(new_rows))

    def by(self, steps):
        return {(s["do"], s["type"]) for s in steps}

    def test_state_rows_copy_or_merge_events_move_sessions_only_marked(self):
        accept = event("weekly_accept", OLD, id="2026-11-23-1", record_key="weekly_accept_2026-11-23-1_step_" + OLD,
                       member_name="İdil Hanhan", grant_type="step", week_key="2026-11-23", content='{"x":"%s"}' % OLD)
        steps, _ = self.plan([old_steps(), game(OLD), game(OLD, "pairs_memory_session"), accept,
                              game(OLD, "math_add_daily", record_key="math_add_daily_%s_2026-10-21" % OLD)], [new_steps()])
        self.assertEqual(self.by(steps), {("merge", "step_users"), ("copy", "math_add_user"),
                                          ("mark", "pairs_memory_session"), ("move", "weekly_accept"),
                                          ("move", "math_add_daily")})
        self.assertEqual([s["do"] for s in steps], sorted((s["do"] for s in steps), key=["merge", "copy", "move", "mark", "manual"].index))

    def test_moving_an_event_row_changes_the_person_the_key_and_the_copy_in_content(self):
        accept = event("weekly_accept", OLD, id="2026-11-23-1", record_key="weekly_accept_2026-11-23-1_step_" + OLD,
                       member_name="İdil Hanhan", grant_type="step", content='{"owner":"%s"}' % OLD)
        f = mu.move_fields(accept, OLD, NEW, "İdil Hanhan")
        self.assertEqual(f["group_id"], NEW)
        self.assertEqual(f["record_key"], "weekly_accept_2026-11-23-1_step_" + NEW)
        self.assertEqual(f["content"], '{"owner":"%s"}' % NEW)
        self.assertEqual(f[mu.MARKER_COLUMN], mu.MOVED_PREFIX + OLD)
        self.assertNotIn("id", f)                              # the post key stays

    def test_daily_row_and_tambola_rows_move(self):
        daily = game(OLD, "math_add_daily", record_key="math_add_daily_%s_2026-10-21" % OLD)
        f = mu.move_fields(daily, OLD, NEW, "İdil Hanhan")
        self.assertEqual((f["id"], f["record_key"]), (NEW, "math_add_daily_%s_2026-10-21" % NEW))
        win = event("tambola_win", OLD, id="tb_C_1", record_key="tambola_win_tb_C_1_early5_" + OLD, member_name="İdil Hanhan")
        g = mu.move_fields(win, OLD, NEW, "İdil Hanhan")
        self.assertEqual((g["group_id"], g["member_name"]), (NEW, "İdil Hanhan"))
        self.assertNotIn("id", g)

    def test_a_challenge_moves_whichever_side_the_person_is_on(self):
        challenged = event("challenge", "U0OTHER001", column="group_id", id=OLD, member_name="Someone Else",
                           record_key="challenge_20260901_" + OLD)
        f = mu.move_fields(challenged, OLD, NEW, "İdil Hanhan")
        self.assertEqual((f["id"], f["name"]), (NEW, "İdil Hanhan"))
        self.assertNotIn("group_id", f)
        self.assertNotIn("member_name", f)                      # that is the other person
        challenger = event("challenge", OLD, column="group_id", id="U0OTHER001", member_name="İdil Hanhan", name="Someone Else")
        g = mu.move_fields(challenger, OLD, NEW, "İdil Hanhan")
        self.assertEqual((g["group_id"], g["member_name"]), (NEW, "İdil Hanhan"))
        self.assertNotIn("name", g)

    def test_two_rows_that_would_share_a_key_keep_the_new_one(self):
        key = "weekly_accept_p1_step_"
        old = event("weekly_accept", OLD, id="p1", record_key=key + OLD, grant_type="step")
        new = event("weekly_accept", NEW, id="p1", record_key=key + NEW, grant_type="step")
        steps, _ = self.plan([old], [new])
        self.assertEqual([s["do"] for s in steps], ["mark"])

    def test_unknown_row_type_is_copied_or_left_for_a_person(self):
        health = game(OLD, "health_users", total="Ice cream || cake")
        steps, _ = self.plan([health])
        self.assertEqual([s["do"] for s in steps], ["copy"])
        steps, _ = self.plan([health], [game(NEW, "health_users")])
        self.assertEqual([s["do"] for s in steps], ["manual"])

    def test_the_saved_profile_row_is_marked_never_copied(self):
        profile = game(OLD, mu.PROFILE_ROW, total="old@udemy.com")
        self.assertEqual([s["do"] for s in self.plan([profile])[0]], ["mark"])
        self.assertEqual([s["do"] for s in self.plan([profile], [game(NEW, mu.PROFILE_ROW)])[0]], ["mark"])
        light = mu.plan_light(PAIR, OLD, [profile])
        self.assertEqual([s["do"] for s in light], ["mark"])

    def test_rows_from_another_channel_are_out_of_scope(self):
        mu.ROW_CHANNELS.update({CH})
        try:
            other = event("tambola_player", OLD, id="tb_X_1", slack_channel_id="C0OTHERWS99")
            self.assertEqual(self.plan([other])[0], [])
            pairs, _ = mu.find_pairs([other, new_steps()], [mu.member_from({"id": NEW, "name": "Idil Hanhan"})])
            self.assertEqual(pairs, [])
        finally:
            mu.ROW_CHANNELS.clear()

    def test_other_mentions_lists_rows_that_only_mention_the_id(self):
        board = {"$record_id": "b1", "row_type": "step_leaderboard", "golden_dates": '[{"id":"%s"}]' % OLD}
        self.assertEqual(mu.other_mentions([board, old_steps()], OLD, {old_steps()["$record_id"]}), {"step_leaderboard": 1})


class Copies(unittest.TestCase):
    def test_activity_row_copy_takes_the_new_id_and_key(self):
        f = mu.copy_fields(old_steps(), NEW, "İdil Hanhan", OLD)
        self.assertEqual((f["id"], f["record_key"]), (NEW, "step_users_" + NEW))
        self.assertEqual(f["total"], "5000,6000,7000")
        self.assertEqual(f["current_streak"], 3)
        self.assertNotIn("plank_photo", f)                     # session overflow belongs to total

    def test_profile_row_keeps_email_and_photo_apart(self):
        photo = "https://avatars.slack-edge.com/x_72.jpg"
        row = activity(OLD, mu.PROFILE_ROW, total="a@b.com," + photo, plank_photo=photo)
        f = mu.copy_fields(row, NEW, "İdil Hanhan", OLD)
        self.assertEqual((f["total"], f["plank_photo"]), ("a@b.com", photo))

    def test_health_row_keeps_its_weight_lists(self):
        row = activity(OLD, "health_users", total="Bread || Egg", current_weight="76,75", current_fat="21,20")
        row["total"] = "Bread || Egg,76,75,21,20"               # what the table reader makes of it
        f = mu.copy_fields(row, NEW, "İdil Hanhan", OLD)
        self.assertEqual(f["total"], "Bread || Egg")
        self.assertEqual((f["current_weight"], f["current_fat"]), ("76,75", "21,20"))

    def test_a_long_session_list_is_kept_whole(self):
        long_list = ",".join(["12345"] * 3000)
        f = mu.copy_fields(old_steps(total=long_list), NEW, "İdil Hanhan", OLD)
        self.assertEqual(f["total"], long_list)


class Applying(unittest.TestCase):
    pair = {"name": "İdil Hanhan", "new_id": NEW, "old_ids": [OLD], "old_in_slack": [False]}

    def run_apply(self, table, deadline=None):
        old_rows = mu.read_person_rows(table, OLD)
        new_rows = mu.read_person_rows(table, NEW)
        steps, _ = mu.plan_person(self.pair, OLD, old_rows, new_rows)
        self.undo = []
        errors, paused, done = mu.apply_person(table, self.pair, OLD, steps, self.undo, deadline)
        return steps, errors, done

    def everything(self):
        accept = event("weekly_accept", OLD, id="2026-11-23-1", record_key="weekly_accept_2026-11-23-1_step_" + OLD,
                       member_name="İdil Hanhan", grant_type="step")
        return [old_steps(), new_steps(), activity(OLD, "read_users", total="20,27", heatmap_dates="2026-11-13"),
                game(OLD, "math_add_user"), game(OLD, "math_add_session"), accept]

    def test_state_rows_first_then_moves_then_marks_and_nothing_is_deleted(self):
        table = FakeTable(self.everything())
        steps, errors, done = self.run_apply(table)
        self.assertEqual(errors, [])
        self.assertEqual(len(done), len(steps))
        self.assertEqual(len(table.rows), 6 + 2)                          # two copies (read, math) added, none deleted
        old = next(r for r in table.rows if r["row_type"] == "step_users" and r["id"] == OLD)
        self.assertEqual(old[mu.MARKER_COLUMN], mu.MARKER_PREFIX + NEW)
        self.assertTrue(old["leaderboard_optout"])
        new = next(r for r in table.rows if r["row_type"] == "step_users" and r["id"] == NEW)
        self.assertEqual(new["total"], "5000,6000,7000,8920")
        accept = next(r for r in table.rows if r["row_type"] == "weekly_accept")
        self.assertEqual((accept["group_id"], accept["record_key"]), (NEW, "weekly_accept_2026-11-23-1_step_" + NEW))
        self.assertEqual(accept[mu.MARKER_COLUMN], mu.MOVED_PREFIX + OLD)
        self.assertNotIn("leaderboard_optout", accept)
        session = next(r for r in table.rows if r["row_type"] == "math_add_session")
        self.assertEqual(session[mu.MARKER_COLUMN], mu.MARKER_PREFIX + NEW)
        self.assertNotIn("leaderboard_optout", session)                  # throw-away state: marker only
        copy = next(r for r in table.rows if r["row_type"] == "read_users" and r["id"] == NEW)
        self.assertEqual(copy["total"], "20,27")

    def test_a_second_run_finds_nothing_left_to_do(self):
        table = FakeTable(self.everything())
        self.run_apply(table)
        before = list(table.log)
        steps, errors, _ = self.run_apply(table)
        self.assertEqual((steps, errors), ([], []))
        self.assertEqual(table.log, before)

    def test_a_failed_write_stops_and_leaves_the_old_row_unmarked(self):
        table = FakeTable([old_steps(), new_steps()], fail_on=lambda what, f: what == "update" and "total" in f)
        _, errors, _ = self.run_apply(table)
        self.assertEqual(len(errors), 1)
        old = next(r for r in table.rows if r["row_type"] == "step_users" and r["id"] == OLD)
        self.assertNotIn(mu.MARKER_COLUMN, old)

    def test_a_failed_mark_says_so_loudly(self):
        table = FakeTable([old_steps(), new_steps()], fail_on=lambda what, f: mu.MARKER_COLUMN in f)
        _, errors, _ = self.run_apply(table)
        self.assertIn("could NOT be marked", errors[0])

    def test_manual_rows_are_never_written(self):
        rows = [game(OLD, "health_users"), game(NEW, "health_users")]
        table = FakeTable(rows)
        steps, errors, done = self.run_apply(table)
        self.assertEqual(([s["do"] for s in steps], errors, done, table.written), (["manual"], [], [], 0))


class Patched(unittest.TestCase):
    """Swaps in a FakeTable, a fixed member list and no network, and puts everything back."""

    def patch(self, rows, members=None, fail_on=None):
        self.table = FakeTable(rows, fail_on=fail_on)
        saved = (mu.MergeTable, mu.load_schema, mu.load_members_slack)
        mu.MergeTable = lambda token: self.table
        mu.load_schema = lambda token, table_id, notes: 0
        mu.load_members_slack = lambda token, channel: members if members is not None else [
            mu.member_from({"id": NEW, "name": "Idil Hanhan"})]
        self.addCleanup(lambda: (setattr(mu, "MergeTable", saved[0]), setattr(mu, "load_schema", saved[1]),
                                 setattr(mu, "load_members_slack", saved[2])))
        return self.table


class Run(Patched):
    def members(self):
        return [mu.member_from({"id": NEW, "name": "Idil Hanhan"})]

    def test_a_dry_run_plans_from_the_slim_read_and_writes_nothing(self):
        table = self.patch([old_steps(), new_steps(), game(OLD, "math_add_session")])
        result = mu.run_merge(table, self.members(), apply=False)
        self.assertEqual((result["people"], table.written), (1, 0))
        self.assertEqual(result["counts"], {"merge": 1, "copy": 0, "move": 0, "mark": 1, "manual": 0})
        self.assertIn("merge  step_users", "\n".join(result["lines"]))

    def test_apply_does_the_work_and_hands_back_undo_steps(self):
        table = self.patch([old_steps(), new_steps()])
        result = mu.run_merge(table, self.members(), apply=True)
        self.assertEqual((result["finished"], result["failures"], result["remaining"]), (1, [], []))
        self.assertEqual(table.written, 2)
        self.assertEqual([op["op"] for op in result["undo"]], ["update", "update"])

    def test_out_of_time_stops_between_people_and_a_second_run_carries_on(self):
        other_old, other_new = "U0OLDTWO001", "U0NEWTWO001"
        rows = [old_steps(), new_steps(),
                activity(other_old, name="Second Person", total="5", heatmap_dates="2026-12-01", updated_at="2026-12-01"),
                activity(other_new, name="Second Person", total="6", heatmap_dates="2026-12-07", updated_at="2026-12-07")]
        members = [mu.member_from({"id": NEW, "name": "Idil Hanhan"}), mu.member_from({"id": other_new, "name": "Second Person"})]
        table = self.patch(rows)
        result = mu.run_merge(table, members, apply=True, deadline=time.time() - 1)
        self.assertEqual((table.written, len(result["remaining"])), (0, 2))
        result = mu.run_merge(table, members, apply=True)
        self.assertEqual((result["finished"], result["remaining"]), (2, []))
        again = mu.run_merge(table, members, apply=True)
        self.assertEqual((again["people"], table.written), (0, 4))

    def test_a_deadline_is_only_looked_at_between_steps_never_inside_one(self):
        table = self.patch([old_steps(), new_steps(), activity(OLD, "read_users", total="20")])
        old_rows, new_rows = mu.read_person_rows(table, OLD), mu.read_person_rows(table, NEW)
        steps, _ = mu.plan_person(PAIR, OLD, old_rows, new_rows)
        clock = iter([0, 99, 99, 99])
        real = mu.time.time
        mu.time.time = lambda: next(clock)
        try:
            errors, paused, done = mu.apply_person(table, PAIR, OLD, steps, [], deadline=50)
        finally:
            mu.time.time = real
        self.assertEqual((errors, paused, len(done)), ([], True, 1))
        marked = [r for r in table.rows if r.get(mu.MARKER_COLUMN)]
        self.assertEqual(len(marked), 1)                         # the finished step was marked, the other untouched

    def test_a_failure_stops_the_run_and_reports_who_is_left(self):
        table = self.patch([old_steps(), new_steps()], fail_on=lambda what, f: what == "update" and "total" in f)
        result = mu.run_merge(table, self.members(), apply=True)
        self.assertEqual(len(result["failures"]), 1)
        self.assertEqual(result["remaining"], ["Idil Hanhan"])


PHOTO = "https://avatars.slack-edge.com/2024/x_72.jpg"


def profile_row(uid, email, photo=PHOTO, **extra):
    """A saved profile as the table reader returns it: the email and the photo joined in `total`."""
    row = {"$record_id": "prof-" + uid, "record_key": "plank_you_very_much_user_" + uid,
           "row_type": mu.PROFILE_ROW, "id": uid, "name": "Someone", "total": email + ("," + photo if photo else ""),
           "plank_photo": photo, "updated_at": "2026-10-31", "_total_parts": 2 if photo else 1}
    row.update(extra)
    return row


def member(uid, name, email="", **extra):
    raw = {"id": uid, "name": name, "email": email}
    raw.update(extra)
    return mu.member_from(raw)


class Emails(Patched):
    TODAY = "2026-12-10"

    def plan(self, rows, members, only=""):
        table = self.patch(rows)
        return table, mu.plan_emails(table, members, only, self.TODAY)

    def test_member_carries_a_lowercase_email_and_a_real_photo_only(self):
        m = mu.member_from({"id": NEW, "profile": {"real_name": "A B", "email": "A.B@Coursera.org", "image_72": PHOTO,
                                                   "is_custom_image": True}})
        self.assertEqual((m["email"], m["photo"]), ("a.b@coursera.org", PHOTO))
        stand_in = mu.member_from({"id": NEW, "profile": {"real_name": "A B", "image_72": "https://x/y.png", "is_custom_image": False}})
        self.assertEqual((stand_in["email"], stand_in["photo"]), ("", ""))

    def test_a_missing_row_is_created_and_a_changed_address_updated(self):
        members = [member("U0NEWONE001", "New One", "one@coursera.org", photo=PHOTO),
                   member("U0NEWTWO001", "New Two", "two@coursera.org"), member("U0NEWTHR001", "New Three", "three@coursera.org"),
                   member("U0NEWFOU001", "No Address", "")]
        rows = [profile_row("U0NEWTWO001", "two@udemy.com"), profile_row("U0NEWTHR001", "three@coursera.org")]
        _, (changes, counts) = self.plan(rows, members)
        self.assertEqual([(c["do"], c["name"]) for c in changes], [("create", "New One"), ("update", "New Two")])
        self.assertEqual(counts, {"unchanged": 1, "missing": 1})
        create, update = changes
        self.assertEqual((create["fields"]["total"], create["fields"]["plank_photo"], create["fields"]["record_key"]),
                         ("one@coursera.org", PHOTO, "plank_you_very_much_user_U0NEWONE001"))
        self.assertEqual(update["was"], "two@udemy.com")                       # the join with the photo is undone
        self.assertEqual(update["fields"], {"total": "two@coursera.org", "updated_at": self.TODAY})

    def test_updating_an_address_never_clears_the_photo(self):
        members = [member("U0NEWTWO001", "New Two", "two@coursera.org")]
        table, (changes, _) = self.plan([profile_row("U0NEWTWO001", "two@udemy.com")], members)
        errors = mu.apply_emails(table, changes, [])
        self.assertEqual(errors, (1, []))
        self.assertEqual(table.parts["prof-U0NEWTWO001"], 1)                   # 1 = leave the photo column alone
        self.assertEqual(table.rows[0]["total"], "two@coursera.org")

    def test_a_missing_photo_is_filled_in_but_an_existing_one_is_kept(self):
        members = [member("U0NEWTWO001", "New Two", "two@coursera.org", photo=PHOTO)]
        _, (changes, _) = self.plan([profile_row("U0NEWTWO001", "two@udemy.com", photo="")], members)
        self.assertEqual(changes[0]["fields"]["plank_photo"], PHOTO)
        _, (changes, _) = self.plan([profile_row("U0NEWTWO001", "two@udemy.com", photo="https://old/photo.png")], members)
        self.assertNotIn("plank_photo", changes[0]["fields"])

    def test_inactive_and_marked_rows_are_ignored_and_only_limits_to_one_person(self):
        gone = mu.member_from({"id": "U0GONE00001", "name": "Gone", "email": "g@x.com", "deleted": True})
        marked = profile_row("U0NEWTWO001", "old@udemy.com", **{mu.MARKER_COLUMN: mu.MARKER_PREFIX + "U0X"})
        members = [gone, member("U0NEWTWO001", "New Two", "two@coursera.org"), member("U0NEWONE001", "New One", "one@coursera.org")]
        _, (changes, _) = self.plan([marked], members, only="New One")
        self.assertEqual([(c["do"], c["name"]) for c in changes], [("create", "New One")])

    def test_the_step_reports_and_writes_emails_and_undo_puts_them_back(self):
        members = [member("U0NEWONE001", "New One", "one@coursera.org"), member("U0NEWTWO001", "New Two", "two@coursera.org")]
        table = self.patch([profile_row("U0NEWTWO001", "two@udemy.com")], members)
        out = mu.main({"workato_key": "k", "slack_token": "s", "channel": CH, "sync_emails": "yes"})
        self.assertEqual((out["emails_created"], out["emails_updated"], table.written), (1, 1, 0))      # dry run
        self.assertIn("two@udemy.com -> two@coursera.org", out["report"])
        out = mu.main({"workato_key": "k", "slack_token": "s", "channel": CH, "apply": "yes", "sync_emails": "yes"})
        self.assertEqual((out["emails_created"], out["emails_updated"], table.written, out["finished"]), (1, 1, 2, True))
        self.assertIn("1 saved for the first time, 1 changed", out["summary"])
        again = mu.main({"workato_key": "k", "slack_token": "s", "channel": CH, "apply": "yes", "sync_emails": "yes"})
        self.assertEqual((again["emails_unchanged"], again["emails_created"], again["emails_updated"]), (2, 0, 0))
        mu.main({"workato_key": "k", "undo_json": out["undo_json"]})
        self.assertEqual([r["id"] for r in table.rows], ["U0NEWTWO001"])
        self.assertEqual(table.rows[0]["total"], "two@udemy.com")

    def test_the_switch_turns_it_off_and_a_token_without_the_scope_is_explained(self):
        members = [member("U0NEWONE001", "New One", "")]
        table = self.patch([], members)
        out = mu.main({"workato_key": "k", "slack_token": "s", "channel": CH, "sync_emails": "yes"})
        self.assertTrue(any("users:read.email" in n for n in out["notes"]))
        out = mu.main({"workato_key": "k", "slack_token": "s", "channel": CH})            # off unless asked for
        self.assertEqual(out["emails_missing"], 0)

    def test_out_of_time_leaves_the_rest_for_the_next_run(self):
        members = [member("U0NEWONE001", "New One", "one@coursera.org"), member("U0NEWTWO001", "New Two", "two@coursera.org")]
        table = self.patch([], members)
        result = mu.run_merge(table, members, apply=True, deadline=time.time() - 1, today=self.TODAY, sync_emails=True)
        self.assertEqual((result["emails"]["create"], result["emails"]["left"], table.written), (0, 2, 0))
        result = mu.run_merge(table, members, apply=True, today=self.TODAY, sync_emails=True)
        self.assertEqual((result["emails"]["create"], result["emails"]["left"]), (2, 0))

    def test_a_merged_persons_profile_is_not_copied_and_the_sync_saves_the_current_address(self):
        old_profile = profile_row(OLD, "idil.hanhan@udemy.com")
        old_profile["name"] = "İdil Hanhan"
        table = self.patch([old_steps(), new_steps(), old_profile])
        members = [member(NEW, "Idil Hanhan", "idil.hanhan@coursera.org")]
        mu.run_merge(table, members, apply=True, today=self.TODAY)                       # sync off: nothing there yet
        self.assertEqual([r for r in table.rows if r["row_type"] == mu.PROFILE_ROW and r["id"] == NEW], [])
        self.assertEqual(old_profile["$record_id"], next(r for r in table.rows if r.get(mu.MARKER_COLUMN) and r["row_type"] == mu.PROFILE_ROW)["$record_id"])
        result = mu.run_merge(table, members, apply=True, today=self.TODAY, sync_emails=True)
        made = next(r for r in table.rows if r["row_type"] == mu.PROFILE_ROW and r["id"] == NEW)
        self.assertEqual(made["total"], "idil.hanhan@coursera.org")
        self.assertEqual(result["emails"]["create"], 1)


class Undo(Patched):
    def test_undo_puts_back_the_merge_the_mark_and_removes_the_copy(self):
        table = self.patch([old_steps(), new_steps(), activity(OLD, "read_users", total="20,27", heatmap_dates="2026-11-13")])
        before = [dict(r) for r in table.rows]
        result = mu.run_merge(table, [mu.member_from({"id": NEW, "name": "Idil Hanhan"})], apply=True)
        self.assertEqual(len(table.rows), 4)
        done, left = mu.run_undo(table, result["undo"])
        self.assertEqual((done, left), (len(result["undo"]), []))
        self.assertEqual(len(table.rows), 3)                                     # the copy is gone
        new = next(r for r in table.rows if r["row_type"] == "step_users" and r["id"] == NEW)
        self.assertEqual((new["total"], new["total_planks"]), ("8920", 1))
        old = next(r for r in table.rows if r["row_type"] == "step_users" and r["id"] == OLD)
        self.assertFalse(old.get(mu.MARKER_COLUMN))
        self.assertFalse(old.get("leaderboard_optout"))

    def test_undo_stops_at_the_deadline_and_hands_back_what_is_left(self):
        table = self.patch([old_steps(), new_steps()])
        result = mu.run_merge(table, [mu.member_from({"id": NEW, "name": "Idil Hanhan"})], apply=True)
        done, left = mu.run_undo(table, result["undo"], deadline=time.time() - 1)
        self.assertEqual((done, len(left)), (0, len(result["undo"])))


class Step(Patched):
    base = {"workato_key": "k", "slack_token": "s", "channel": CH}

    def run_step(self, rows, **extra):
        table = self.patch(rows)
        out = mu.main(dict(self.base, **extra))
        return out, table

    def test_dry_run_by_default_with_a_readable_summary(self):
        out, table = self.run_step([old_steps(), new_steps()])
        self.assertTrue(out["ok"])
        self.assertEqual((out["mode"], out["people"], out["rows_merged"], table.written), ("dry_run", 1, 1, 0))
        self.assertIn("DRY RUN", out["summary"])
        self.assertIn("apply = yes", out["summary"])
        self.assertTrue(out["finished"])

    def test_apply_yes_writes_and_returns_undo_json_that_undoes_it(self):
        out, table = self.run_step([old_steps(), new_steps()], apply="yes")
        self.assertEqual((out["mode"], out["people_finished"], table.written), ("apply", 1, 2))
        ops = json.loads(out["undo_json"])
        self.assertEqual(len(ops), 2)
        undone = mu.main({"workato_key": "k", "undo_json": out["undo_json"]})
        self.assertTrue(undone["finished"])
        self.assertIn("UNDO: 2 step(s) put back", undone["summary"])

    def test_tokens_never_appear_in_the_output(self):
        out, _ = self.run_step([old_steps(), new_steps()], apply="yes", workato_key="SECRETKEY123", slack_token="xoxb-SECRET")
        self.assertNotIn("SECRET", json.dumps(out))

    def test_missing_pieces_are_reported_not_raised(self):
        self.patch([])
        out = mu.main({"slack_token": "s"})
        self.assertFalse(out["ok"])
        self.assertIn("workato_key", out["error"])
        out = mu.main({"workato_key": "k"})
        self.assertIn("slack_token", out["error"])

    def test_members_can_be_pasted_instead_of_a_slack_token(self):
        self.patch([old_steps(), new_steps()])
        out = mu.main({"workato_key": "k", "channel": CH, "members_json": json.dumps([{"id": NEW, "name": "Idil Hanhan"}])})
        self.assertEqual(out["people"], 1)

    def test_no_channel_is_warned_about(self):
        out, _ = self.run_step([old_steps(), new_steps()], channel="")
        self.assertTrue(any("row_channels" in n for n in out["notes"]))

    def test_governance_rows_are_left_out_of_the_read_unless_told_otherwise(self):
        noise = {"$record_id": "n1", "row_type": "workato_recipe", "id": "12345", "name": "Idil Hanhan"}
        asked = []
        table = self.patch([old_steps(), new_steps(), noise])
        real = table.query
        table.query = lambda where, **kw: (asked.append(where), real(where, **kw))[1]
        mu.main(dict(self.base))
        self.assertTrue(any("$and" in w and {"row_type": {"$ne": "workato_recipe"}} in w["$and"] for w in asked))
        asked.clear()
        mu.main(dict(self.base, skip_row_types="none"))
        self.assertFalse(any("$and" in w for w in asked))

    def test_an_unreadable_time_budget_falls_back(self):
        out, _ = self.run_step([old_steps(), new_steps()], time_budget="soon")
        self.assertTrue(out["ok"])


class Schemas(Patched):
    def load(self, name):
        here = os.path.dirname(os.path.abspath(__file__))
        return json.load(open(os.path.join(here, name), encoding="utf-8"))

    def test_every_key_the_step_returns_is_in_the_output_schema(self):
        self.patch([old_steps(), new_steps()])
        out = mu.main({"workato_key": "k", "slack_token": "s", "channel": CH})
        names = {f["name"] for f in self.load("merge_users_output_schema.json")}
        self.assertEqual(set(out) - names, set())
        self.assertEqual(names - set(out), set())

    def test_every_input_the_step_reads_is_in_the_input_schema(self):
        import re
        source = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "merge_users.py"), encoding="utf-8").read()
        main_text = source[source.index("\ndef main(input):"):source.index("\ndef finish(")]
        read = set(re.findall(r'inp(?:ut)?\.get\("([a-z_]+)"\)', main_text)) | set(re.findall(r'inp\["([a-z_]+)"\]', main_text))
        schema = {f["name"] for f in self.load("merge_users_input_schema.json")}
        self.assertEqual(read - schema, set())
        self.assertEqual(schema - read, set())
        masked = {f["name"] for f in self.load("merge_users_input_schema.json") if f["control_type"] == "password"}
        self.assertEqual(masked, {"workato_key", "slack_token"})


@unittest.skipIf(BUILT, "the command line is not part of the Workato step")
class Command(Patched):
    def test_a_dry_run_writes_nothing_and_apply_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            members = os.path.join(folder, "m.json")
            write_text(members, json.dumps([{"id": NEW, "name": "Idil Hanhan"}]))
            os.environ["TEST_TABLE_TOKEN"] = "x"
            for flag, expect_written in (([], 0), (["--apply"], 2)):
                table = self.patch([old_steps(), new_steps()])
                code = mu.cli_main(["--members-file", members, "--table-token-env", "TEST_TABLE_TOKEN",
                                    "--backup-dir", os.path.join(folder, "b")] + flag)
                self.assertEqual(code, 0)
                self.assertEqual(table.written, expect_written)
            self.assertEqual(len(os.listdir(os.path.join(folder, "b"))), 1)        # the backup file

    def test_exactly_one_member_source_is_required(self):
        with self.assertRaises(SystemExit):
            mu.cli_main([])


class Built(unittest.TestCase):
    @unittest.skipIf(BUILT, "checks the file on disk")
    def test_the_step_file_on_disk_is_what_a_build_writes(self):
        import build_merge_step
        self.assertEqual(open(build_merge_step.OUT, encoding="utf-8").read(), build_merge_step.build(),
                         "run python3 build_merge_step.py and paste the new merge_users_step.py into Workato")

    def test_the_step_needs_nothing_but_the_standard_library(self):
        import build_merge_step
        text = build_merge_step.build()
        self.assertNotIn("import spotter", text)
        self.assertNotIn("sys.path.insert", text)
        self.assertIn("\ndef main(input):", text)
        self.assertNotIn("def cli_main", text)


if __name__ == "__main__":
    unittest.main()
