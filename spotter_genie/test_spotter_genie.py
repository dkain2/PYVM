"""Tests for spotter_genie.py (the whole old suite of spotter.py, then the genie rounds at the end). Standard library only, no network.

    python3 test_spotter.py

Run before and after every change to the step.

testdata/golden_compose.json holds what compose() sent the model, and the plain fallback line,
as made by spotter.py BEFORE the catch-up change: a one-day log and the nine-day catch-up from
job j-AcTYzcDJ-4ocGn4-CD ("160k steps in one day"). With no catch-up in the context (the
`catchup_note` = off path, and every one-day log) both must stay exactly as they were.
"""

import json
import os
import random
import unittest

import spotter_genie as spotter

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = json.load(open(os.path.join(HERE, "testdata", "golden_compose.json"), encoding="utf-8"))

# The `logged` entry from job j-AcTYzcDJ-4ocGn4-CD, trimmed to what the reply reads.
NINE_DAYS = {
    "keyword": "ISTEPS", "activity": "Steps", "count": 160058, "days": 9,
    "per_day": [{"day": "2026-11-19", "count": 8474}, {"day": "2026-11-20", "count": 10262},
                {"day": "2026-11-21", "count": 17411}, {"day": "2026-11-22", "count": 23741},
                {"day": "2026-11-23", "count": 25507}, {"day": "2026-11-24", "count": 14042},
                {"day": "2026-11-25", "count": 20896}, {"day": "2026-11-26", "count": 17273},
                {"day": "2026-11-27", "count": 22452}],
    "standing": "their best ever -- this one genuinely earns big language",
}
ONE_DAY = {"keyword": "ISTEPS", "activity": "Steps", "count": 12880, "days": 1,
           "per_day": [{"day": "2026-11-27", "count": 12880}]}
BAD_REPLY = ("160k steps in one day. Quietly record-breaking, just like the streak you're "
             "protecting — day 27 in a row now. Well earned, evening walks and all.")


class FakeLLM(object):
    """Hands back the replies given, in order (None once they run out), and keeps the prompts."""

    def __init__(self, replies):
        self.replies, self.prompts, self.calls, self.errors = list(replies), [], 0, []

    def chat(self, system, user, **_kw):
        self.prompts.append((system, user))
        self.calls += 1
        return self.replies.pop(0) if self.replies else None


def bare(text):
    """The reply without the emoji with_response_emoji adds at random."""
    return spotter._EMOJI_RUN.sub("", text).strip()


def nine_day_ctx():
    ctx = json.loads(json.dumps(GOLDEN["nine_days"]["ctx"]))
    catchup = spotter.catchup_of(NINE_DAYS)
    ctx["facts"]["logged_summary"] = spotter.logged_summary_days([NINE_DAYS], [catchup])
    ctx["facts"].update(spotter.catchup_facts(catchup, NINE_DAYS["standing"]))
    ctx["catchup"] = [catchup]
    return ctx


class OldPathUnchanged(unittest.TestCase):
    """No catch-up in the context: the prompt and the fallback are what they always were."""

    def test_prompts_match_golden(self):
        for name, case in GOLDEN.items():
            llm = FakeLLM(["A reply."])
            spotter.compose(llm, case["ctx"])
            self.assertEqual(llm.prompts[0][0], case["system"], name)
            self.assertEqual(llm.prompts[0][1], case["user"], name)

    def test_empty_catchup_is_the_old_prompt(self):
        ctx = dict(GOLDEN["nine_days"]["ctx"], catchup=[])
        llm = FakeLLM(["A reply."])
        spotter.compose(llm, ctx)
        self.assertEqual(llm.prompts[0][1], GOLDEN["nine_days"]["user"])

    def test_fallback_matches_golden(self):
        for name, case in GOLDEN.items():
            self.assertEqual(spotter.fallback_line(case["ctx"]), case["fallback"], name)

    def test_no_second_call_without_catchup(self):
        # The old path never rewrites, even a reply that says "in one day".
        llm = FakeLLM([BAD_REPLY])
        prose, from_llm = spotter.compose(llm, GOLDEN["nine_days"]["ctx"])
        self.assertEqual(llm.calls, 1)
        self.assertTrue(from_llm)
        self.assertEqual(bare(prose), BAD_REPLY)

    def test_logged_summary_unchanged(self):
        self.assertEqual(spotter.logged_summary([NINE_DAYS]), "160,058 steps")
        self.assertEqual(spotter.logged_summary_days([ONE_DAY], []), "12,880 steps")


class Switch(unittest.TestCase):
    def test_modes(self):
        for value, mode in ((None, "on"), ("", "on"), ("on", "on"), (" OFF ", "off"),
                            ("off", "off"), ("maybe", "on")):
            self.assertEqual(spotter.catchup_note_mode(value), mode, value)


class CatchupOf(unittest.TestCase):
    def test_nine_days(self):
        c = spotter.catchup_of(NINE_DAYS)
        self.assertEqual(c["days"], 9)
        self.assertEqual(c["total"], 160058)
        self.assertEqual(c["total_text"], "160,058 steps")
        self.assertEqual(c["span"], "19 Nov to 27 Nov")
        self.assertEqual((c["best"], c["best_on"]), ("25,507 steps", "23 Nov"))
        self.assertEqual(c["average"], "17,784 steps")

    def test_one_day_is_not_a_catchup(self):
        self.assertIsNone(spotter.catchup_of(ONE_DAY))
        twice = dict(ONE_DAY, per_day=[{"day": "2026-11-27", "count": 10},
                                       {"day": "2026-11-27", "count": 20}])
        self.assertIsNone(spotter.catchup_of(twice))
        self.assertIsNone(spotter.catchup_of(dict(ONE_DAY, per_day=[])))

    def test_same_day_twice_counts_as_one_day(self):
        item = dict(NINE_DAYS, per_day=[{"day": "2026-11-26", "count": 100},
                                        {"day": "2026-11-26", "count": 50},
                                        {"day": "2026-11-27", "count": 120}])
        c = spotter.catchup_of(item)
        self.assertEqual((c["days"], c["total"]), (2, 270))
        self.assertEqual((c["best"], c["best_on"]), ("150 steps", "26 Nov"))

    def test_minutes_read_as_durations(self):
        item = {"keyword": "IYOGA", "activity": "Yoga",
                "per_day": [{"day": "2026-11-26", "count": 75}, {"day": "2026-11-27", "count": 19}]}
        c = spotter.catchup_of(item)
        self.assertEqual(c["total_text"], spotter.session_text("IYOGA", 94))

    def test_summary_and_facts(self):
        c = spotter.catchup_of(NINE_DAYS)
        yoga = {"keyword": "IYOGA", "activity": "Yoga", "count": 19, "days": 1}
        self.assertEqual(spotter.logged_summary_days([NINE_DAYS, yoga], [c]),
                         "160,058 steps over 9 days + " + spotter.logged_phrase(yoga))
        facts = spotter.catchup_facts(c, NINE_DAYS["standing"])
        self.assertEqual(facts["logged"], "160,058 steps over 9 days (19 Nov to 27 Nov)")
        self.assertEqual(facts["best_single_day"], "25,507 steps on 23 Nov")
        self.assertTrue(facts["this_session_vs_their_own_history"].startswith(
            "the best of these days, 25,507 steps on 23 Nov: their best ever"))


class ClaimsOneDay(unittest.TestCase):
    def setUp(self):
        self.c = [spotter.catchup_of(NINE_DAYS)]

    def test_the_reply_that_went_out(self):
        self.assertTrue(spotter.claims_one_day(BAD_REPLY, self.c))

    def test_other_ways_of_saying_it(self):
        for text in ("160,058 steps in a single day!", "That's 160058 in one go.",
                     "Wow, 160.1k steps today.", "160 thousand steps in a day, really?",
                     "Nine days?\n160K steps in one day.", "In a single day: 160k steps.",
                     "160,058 steps — all in one day."):
            self.assertTrue(spotter.claims_one_day(text, self.c), text)

    def test_right_replies_pass(self):
        for text in ("Nine days, 160k steps in all. 25,507 on the 23rd was your best single day.",
                     "25,507 in a single day on the 23rd, and 160k across the nine.",
                     "Nine days filled in, 160,058 steps. Steady, every one of them.",
                     "Caught up on a whole week and a bit. Today makes day 27 in a row.",
                     "160k steps in all — today makes day 27.",
                     "160k over nine days, with 25,507 in a single day on the 23rd.",
                     ""):
            self.assertFalse(spotter.claims_one_day(text, self.c), text)


class ComposeCatchup(unittest.TestCase):
    def test_prompt_says_several_days(self):
        llm = FakeLLM(["Nine days, 160k in all."])
        spotter.compose(llm, nine_day_ctx())
        system, user = llm.prompts[0]
        self.assertEqual(system, GOLDEN["nine_days"]["system"])     # system prompt untouched
        self.assertIn("They just logged: 160,058 steps over 9 days.", user)
        self.assertIn("ADDED TOGETHER", user)
        self.assertIn("Steps: 160,058 steps over 9 separate days (19 Nov to 27 Nov); best single "
                      "day 25,507 steps on 23 Nov; about 17,784 steps a day", user)
        self.assertIn("logged = 160,058 steps over 9 days (19 Nov to 27 Nov)", user)
        self.assertIn("best_single_day = 25,507 steps on 23 Nov", user)
        self.assertNotIn("logged = 160,058 steps\n", user)

    def test_good_reply_is_kept(self):
        llm = FakeLLM(["Nine days, 160k in all, and 25,507 on the 23rd."])
        notes = []
        prose, from_llm = spotter.compose(llm, nine_day_ctx(), notes)
        self.assertEqual((llm.calls, from_llm, notes), (1, True, []))
        self.assertEqual(bare(prose), "Nine days, 160k in all, and 25,507 on the 23rd.")

    def test_one_day_reply_is_written_again(self):
        llm = FakeLLM([BAD_REPLY, "Nine days caught up, 160k in all. Day 27."])
        notes = []
        prose, from_llm = spotter.compose(llm, nine_day_ctx(), notes)
        self.assertEqual(llm.calls, 2)
        self.assertTrue(from_llm)
        self.assertEqual(bare(prose), "Nine days caught up, 160k in all. Day 27.")
        self.assertIn("It put a total of several days into one day", llm.prompts[1][1])
        self.assertEqual(len(notes), 1)
        self.assertIn("written again", notes[0])

    def test_wrong_twice_sends_the_plain_line(self):
        llm = FakeLLM([BAD_REPLY, "Still 160k steps in one day."])
        notes = []
        prose, from_llm = spotter.compose(llm, nine_day_ctx(), notes)
        self.assertEqual((llm.calls, from_llm), (2, False))
        self.assertIn("plain line sent instead", notes[0])
        # milestone keeps its own template, which never names the amount
        self.assertEqual(bare(prose), bare(GOLDEN["nine_days"]["fallback"]))

    def test_fallback_for_a_plain_catchup(self):
        ctx = dict(nine_day_ctx(), outcome="continuing")
        self.assertEqual(bare(spotter.fallback_line(ctx)),
                         "<@U0B1DHRJQTU> caught up on 9 days of steps: 160,058 steps in all. Day 27.")

    def test_no_reply_at_all_sends_the_plain_line(self):
        llm = FakeLLM([])
        prose, from_llm = spotter.compose(llm, nine_day_ctx(), [])
        self.assertFalse(from_llm)
        self.assertEqual(llm.calls, 1)


class AmountReactions(unittest.TestCase):
    """The extra reaction for a day past a line (AMOUNT_REACTIONS), on top of the others."""

    def steps(self, *days):
        return spotter.amount_reaction("ISTEPS", list(days))

    def test_steps_lines(self):
        for after, name in ((9999, ""), (10000, "blob_salute"), (14999, "blob_salute"),
                            (15000, "mountie-salute"), (19999, "mountie-salute"),
                            (20000, "salute"), (24999, "salute"), (25000, "faint"),
                            (60000, "faint")):
            self.assertEqual(self.steps((0, after)), name, after)

    def test_only_a_crossing_counts(self):
        self.assertEqual(self.steps((6000, 12000)), "blob_salute")    # second post took it over
        self.assertEqual(self.steps((12000, 13000)), "")            # already over 10k: nothing new
        self.assertEqual(self.steps((12000, 16000)), "mountie-salute")
        self.assertEqual(self.steps((10000, 10500)), "")            # exactly 10k was crossed before

    def test_several_days_take_the_biggest(self):
        moves = [(0, c["count"]) for c in NINE_DAYS["per_day"]]       # best day 25,507
        self.assertEqual(self.steps(*moves), "faint")
        self.assertEqual(self.steps((0, 8474), (0, 10262)), "blob_salute")
        self.assertEqual(self.steps(), "")

    def test_only_listed_activities(self):
        self.assertEqual(spotter.amount_reaction("IPUSHUP", [(0, 50000)]), "")
        self.assertEqual(spotter.amount_reaction("IPLANKED", [(0, 50000)]), "")

    def test_reusable_with_other_rules(self):
        rules = ((50, "muscle"), (100, "100"))
        self.assertEqual(spotter.amount_reaction("IPUSHUP", [(0, 60)], rules), "muscle")
        self.assertEqual(spotter.amount_reaction("IPUSHUP", [(60, 120)], rules), "100")
        self.assertEqual(spotter.amount_reaction("IPUSHUP", [(0, 40)], rules), "")

    def test_rules_are_well_formed(self):
        path = os.path.join(HERE, "..", "slack_emojis", "emojis.json")
        if not os.path.exists(path):
            self.skipTest("slack_emojis/emojis.json not found")
        with open(path, encoding="utf-8") as handle:
            emojis = json.load(handle)["emoji"]          # Slack's emoji.list: {"emoji": {name: url}}
        # A standard Slack emoji is not in the workspace file: list it here when one is used.
        standard = set()
        for keyword, rules in spotter.AMOUNT_REACTIONS.items():
            self.assertIn(keyword, spotter.ACTIVITIES)
            lines = [line for line, _name in rules]
            self.assertEqual(lines, sorted(set(lines)), keyword)
            for _line, name in rules:
                self.assertNotIn(":", name)
                self.assertTrue(name in emojis or name in standard, name)

    def test_day_moves_from_fold_entries(self):
        ctx = {"keyword": "ISTEPS", "row_type": spotter.ACTIVITIES["ISTEPS"]["row_type"],
               "user_id": "U1", "user_name": "U1", "message_ts": "1.1", "source": "channel"}
        day = spotter.as_date("2026-11-27")
        _fields, events, row = spotter.fold_entries(
            None, [{"day": day, "total": 6000, "max_per_set": 6000}], ctx)
        self.assertEqual(spotter.day_moves(events), [(0, 6000)])
        row = dict(row, last_processed_ts="1.1")
        ctx["message_ts"] = "2.2"
        _fields, events, _row = spotter.fold_entries(
            row, [{"day": day, "total": 6000, "max_per_set": 6000}], ctx)
        self.assertEqual(spotter.day_moves(events), [(6000, 12000)])
        self.assertEqual(spotter.amount_reaction("ISTEPS", spotter.day_moves(events)), "blob_salute")

    def test_switch(self):
        for value, mode in ((None, "on"), ("", "on"), ("off", "off"), (" Off ", "off"),
                            ("x", "on")):
            self.assertEqual(spotter.amount_reactions_mode(value), mode, value)


EXTRACT_GOLDEN = json.load(open(os.path.join(HERE, "testdata", "golden_extract.json"),
                                encoding="utf-8"))
PUSHUP_SETS = [20, 20, 20, 25, 10, 10, 10, 10, 10]          # 135, from job j-AcW6gxHM


def extraction(entries, sum_sets=True, keywords=("IPUSHUP",), text=None):
    """extract_counts against a model that replies with `entries` ({keyword: [entry]})."""
    reply = json.dumps({k: {"entries": v} for k, v in entries.items()})
    llm = FakeLLM([reply])
    counts, _ok = spotter.extract_counts(llm, text or EXTRACT_GOLDEN["text"], list(keywords),
                                         sum_sets=sum_sets)
    return counts, llm


class SumSets(unittest.TestCase):
    """The model copies each set, Python adds them up (SUM_SETS_MODES)."""

    def test_old_path_unchanged(self):
        llm = FakeLLM([EXTRACT_GOLDEN["model_reply"]])
        counts, _ok = spotter.extract_counts(llm, EXTRACT_GOLDEN["text"], ["IPUSHUP", "IMEDITATE"])
        self.assertEqual(counts, EXTRACT_GOLDEN["extract_result"])            # the 155 as before
        old = EXTRACT_GOLDEN["extract_prompts"][0]
        self.assertEqual((llm.prompts[0][0], llm.prompts[0][1]), (old["system"], old["user"]))
        llm = FakeLLM(['{"total": 155}'])
        self.assertEqual(spotter.confirm_amount(llm, EXTRACT_GOLDEN["text"], "IPUSHUP", 155), 155)
        old = EXTRACT_GOLDEN["confirm_prompts"][0]
        self.assertEqual((llm.prompts[0][0], llm.prompts[0][1]), (old["system"], old["user"]))

    def test_the_post_that_went_wrong(self):
        counts, llm = extraction({
            "IPUSHUP": [{"day": "today", "total": 155, "max_per_set": 25, "sets": PUSHUP_SETS}],
            "IMEDITATE": [{"day": "today", "total": 18, "max_per_set": 18, "sets": []}]},
            keywords=("IPUSHUP", "IMEDITATE"))
        self.assertEqual(counts["IPUSHUP"], [{"day": "today", "total": 135, "max_per_set": 25}])
        self.assertEqual(counts["IMEDITATE"], [{"day": "today", "total": 18, "max_per_set": 18}])
        self.assertIn("read as 155", llm.errors[0])
        self.assertIn("add up to 135", llm.errors[0])
        system, user = llm.prompts[0]
        self.assertEqual(system, EXTRACT_GOLDEN["extract_prompts"][0]["system"]
                         + spotter.EXTRACT_SETS_NOTE)
        self.assertIn('"max_per_set": 0, "sets": []}', user)

    def test_no_list_keeps_the_model_total(self):
        counts, llm = extraction({"IPUSHUP": [{"day": "today", "total": 40, "max_per_set": 40}]})
        self.assertEqual(counts["IPUSHUP"], [{"day": "today", "total": 40, "max_per_set": 40}])
        self.assertEqual(llm.errors, [])

    def test_a_bad_list_is_ignored(self):
        for bad in (["20", "x"], [20, -5], [True, 20], [0, 20], "20,20", [None], []):
            counts, _llm = extraction({"IPUSHUP": [
                {"day": "today", "total": 40, "max_per_set": 20, "sets": bad}]})
            self.assertEqual(counts["IPUSHUP"][0]["total"], 40, bad)
        self.assertEqual(spotter.listed_sets(["20", 20.4]), [20, 20])

    def test_sets_of_and_ranges(self):
        counts, llm = extraction({"IPUSHUP": [
            {"day": "today", "total": 36, "max_per_set": 12, "sets": [12, 12, 12]}]},
            text="ipushup 3 sets of 12")
        self.assertEqual(counts["IPUSHUP"][0], {"day": "today", "total": 36, "max_per_set": 12})
        self.assertEqual(llm.errors, [])
        # a range listed as two sets is still one amount, its lower bound
        counts, _llm = extraction({"IPUSHUP": [
            {"day": "today", "total": 40, "max_per_set": 50, "sets": [40, 50]}]},
            text="ipushup 40-50 reps")
        self.assertEqual(counts["IPUSHUP"][0], {"day": "today", "total": 40, "max_per_set": 40})

    def test_each_day_its_own_sets(self):
        counts, _llm = extraction({"IPUSHUP": [
            {"day": "yesterday", "total": 50, "max_per_set": 20, "sets": [20, 15, 10]},
            {"day": "today", "total": 70, "max_per_set": 30, "sets": [30, 30]}]},
            text="ipushup yesterday 20,15,10 today 30,30")
        self.assertEqual([(e["day"], e["total"], e["max_per_set"]) for e in counts["IPUSHUP"]],
                         [("yesterday", 45, 20), ("today", 60, 30)])

    def test_record_check_adds_in_python(self):
        text = EXTRACT_GOLDEN["text"]
        # the second read adds wrong again (155) but copies the sets right: 135 stands
        llm = FakeLLM([json.dumps({"total": 155, "sets": PUSHUP_SETS})])
        self.assertEqual(spotter.confirm_amount(llm, text, "IPUSHUP", 135, sum_sets=True), 135)
        self.assertIn(spotter.CONFIRM_SETS_NOTE, llm.prompts[0][0])
        # a different reading of the sets still withholds the record
        llm = FakeLLM([json.dumps({"total": 125, "sets": PUSHUP_SETS[:-1]})])
        self.assertEqual(spotter.confirm_amount(llm, text, "IPUSHUP", 135, sum_sets=True), 0)
        # no list: the old rule on its total
        llm = FakeLLM(['{"total": 135}'])
        self.assertEqual(spotter.confirm_amount(llm, text, "IPUSHUP", 135, sum_sets=True), 135)

    def test_switch(self):
        for value, mode in ((None, "on"), ("", "on"), ("off", "off"), (" OFF", "off"),
                            ("x", "on")):
            self.assertEqual(spotter.sum_sets_mode(value), mode, value)


class SaveEmail(unittest.TestCase):
    """The poster's email is kept on the row they log, and refreshed when Slack says another."""

    def test_the_address_in_a_users_info_answer(self):
        user = {"profile": {"email": " Idil.Hanhan@Coursera.org "}}
        self.assertEqual(spotter.email_of(user), "idil.hanhan@coursera.org")
        for bad in ({}, {"profile": {}}, {"profile": {"email": "not an address"}}, None):
            self.assertEqual(spotter.email_of(bad), "")

    def test_only_a_new_or_different_address_is_written(self):
        self.assertEqual(spotter.email_fields(None, "a@coursera.org"), {"email": "a@coursera.org"})
        self.assertEqual(spotter.email_fields({"email": "a@udemy.com"}, "a@coursera.org"), {"email": "a@coursera.org"})
        self.assertEqual(spotter.email_fields({"email": "A@Coursera.org"}, "a@coursera.org"), {})
        # Slack not giving one must never erase a saved one
        self.assertEqual(spotter.email_fields({"email": "a@coursera.org"}, ""), {})
        self.assertEqual(spotter.email_fields(None, ""), {})

    def test_switch(self):
        for value, mode in ((None, "on"), ("", "on"), ("off", "off"), (" OFF", "off"), ("x", "on")):
            self.assertEqual(spotter.save_email_mode(value), mode, value)

    def test_the_email_column_is_known_to_the_table_code(self):
        self.assertEqual(spotter.COLUMN_TYPES["email"], "string")
        table = spotter.Table("t")
        self.assertEqual(table._document({"email": "a@b.com"}), {"$" + spotter.COLUMNS["email"]: "a@b.com"})

    def test_slack_user_hands_back_the_email(self):
        class Reply(object):
            def __init__(self, body): self.body = body
            def read(self): return json.dumps(self.body).encode("utf-8")
            def __enter__(self): return self
            def __exit__(self, *a): return False
        body = {"ok": True, "user": {"tz_offset": 0, "profile": {"real_name": "Idil", "email": "I@Coursera.org"}}}
        real = spotter.urllib.request.urlopen
        spotter.urllib.request.urlopen = lambda request, timeout=0: Reply(body)
        try:
            self.assertEqual(spotter.slack_user("x", "U1")["email"], "i@coursera.org")
            body["ok"] = False
            self.assertEqual(spotter.slack_user("x", "U1")["email"], "")
        finally:
            spotter.urllib.request.urlopen = real


class SaveEmailInTheStep(unittest.TestCase):
    """The whole step, in dry run, with Slack, the model and the table faked: what it WOULD write."""

    COLUMNS = ["record_key", "row_type", "id", "name", "total", "heatmap_dates", "updated_at", "first_seen",
               "current_streak", "longest_streak", "plank_tier", "email", "total_planks", "direct_grant_count",
               "plank_duration", "personal_best_single_set", "week_count", "daily_post_count", "freeze_credits",
               "current_value", "max_of_this_set"]

    def run_step(self, email_from_slack, saved_row=None, **extra):
        reply = json.dumps({"ISTEPS": {"entries": [{"day": "today", "total": 5000, "max_per_set": 5000}]}})
        llm = FakeLLM([reply] * 3)
        rows = [saved_row] if saved_row else []

        def post(url, headers, payload, timeout=0):
            if "tables" in url:
                return ({"schema": [[{"name": c} for c in self.COLUMNS + ["$record_id"]]],
                         "data": [[[r.get(c) for c in self.COLUMNS] + ["rec-1"]] for r in rows]}, None)
            return ({"ok": True, "ts": "1"}, None)

        saved = (spotter.Azure, spotter._post_json, spotter.slack_user)
        spotter.Azure = lambda key, url=None: llm
        spotter._post_json = post
        spotter.slack_user = lambda token, uid: {"tz_offset": 0, "tz": "", "tz_label": "", "real_name": "Idil Hanhan",
                                                 "email": email_from_slack, "ok": True}
        try:
            inp = {"text": "isteps 5000", "user_id": "U0TEST00001", "channel": "C1", "message_ts": "1796000000.000100",
                   "slack_bot_token": "x", "workato_api_token": "t", "azure_api_key": "a",
                   "dry_run": "true", "skip_post": "true"}
            inp.update(extra)
            return spotter.main(inp)
        finally:
            spotter.Azure, spotter._post_json, spotter.slack_user = saved

    def written(self, result):
        return result["would_write"][0]["fields"]

    def test_a_first_log_saves_the_email(self):
        result = self.run_step("idil@coursera.org")
        self.assertEqual(self.written(result)["email"], "idil@coursera.org")

    def test_a_changed_address_is_written_again(self):
        old = {"record_key": "step_users_U0TEST00001", "row_type": "step_users", "id": "U0TEST00001", "name": "Idil Hanhan",
               "total": "4000", "heatmap_dates": "2026-12-01", "updated_at": "2026-12-01", "first_seen": "2026-12-01",
               "email": "idil@udemy.com", "plank_tier": "First Thousand", "current_streak": 1, "longest_streak": 1}
        self.assertEqual(self.written(self.run_step("idil@coursera.org", old))["email"], "idil@coursera.org")

    def test_an_unchanged_address_is_not_rewritten_and_none_from_slack_erases_nothing(self):
        old = {"record_key": "step_users_U0TEST00001", "row_type": "step_users", "id": "U0TEST00001", "name": "Idil Hanhan",
               "total": "4000", "heatmap_dates": "2026-12-01", "updated_at": "2026-12-01", "first_seen": "2026-12-01",
               "email": "idil@coursera.org", "plank_tier": "First Thousand", "current_streak": 1, "longest_streak": 1}
        self.assertNotIn("email", self.written(self.run_step("idil@coursera.org", old)))
        result = self.run_step("", old)
        self.assertNotIn("email", self.written(result))
        self.assertTrue(any("no email from Slack" in w for w in result["warnings"]))

    def test_off_is_the_old_behaviour(self):
        result = self.run_step("idil@coursera.org", save_email="off")
        self.assertNotIn("email", self.written(result))
        self.assertFalse(any("email" in w for w in result["warnings"]))


def reply_body(text):
    """What POST /v1/responses returns: a reasoning item, then the message."""
    return {"status": "completed", "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "role": "assistant",
         "content": [{"type": "output_text", "text": text}]}]}


class OpenAIResponsesCalls(unittest.TestCase):
    """The model call: right url, bearer key, Responses payload, text read back out."""

    def run_chat(self, answers, key="sk-test", url=None, **chat_kw):
        sent = []
        answers = list(answers)

        def post(u, headers, payload, timeout=0):
            sent.append((u, headers, payload))
            return answers.pop(0)

        saved = spotter._post_json
        spotter._post_json = post
        try:
            llm = spotter.Azure(key, url)
            reply = llm.chat("system text", "user text", **chat_kw)
        finally:
            spotter._post_json = saved
        return llm, reply, sent

    def test_posts_to_the_responses_endpoint_with_a_bearer_key(self):
        llm, reply, sent = self.run_chat([(reply_body("Hi."), None)])
        self.assertEqual(reply, "Hi.")
        self.assertEqual(sent[0][0], "https://api.openai.com/v1/responses")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertNotIn("api-key", sent[0][1])

    def test_a_key_pasted_with_bearer_is_not_doubled(self):
        llm, _, sent = self.run_chat([(reply_body("Hi."), None)], key="Bearer sk-test")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertEqual(llm.api_key, "sk-test")

    def test_the_old_azure_url_is_ignored(self):
        old = "https://cour-servicenow-1.openai.azure.com/openai/deployments/gpt-4o/chat/completions"
        _, _, sent = self.run_chat([(reply_body("Hi."), None)], url=old)
        self.assertEqual(sent[0][0], spotter.OPENAI_URL)

    def test_a_non_azure_url_is_used(self):
        _, _, sent = self.run_chat([(reply_body("Hi."), None)], url="https://proxy.example/v1/responses")
        self.assertEqual(sent[0][0], "https://proxy.example/v1/responses")

    def test_extraction_gets_json_mode_low_effort_and_room_to_think(self):
        _, reply, sent = self.run_chat([(reply_body('{"a": 1}'), None)], json_mode=True,
                                       temperature=0, max_tokens=700)
        payload = sent[0][2]
        self.assertEqual(payload["model"], spotter.OPENAI_MODEL)
        self.assertEqual(payload["instructions"], "system text")
        self.assertIn("Return JSON only", payload["input"])      # the user text never said JSON
        self.assertEqual(payload["text"], {"format": {"type": "json_object"}})
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertGreater(payload["max_output_tokens"], 700)
        self.assertNotIn("temperature", payload)
        self.assertFalse(payload["store"])
        self.assertEqual(reply, '{"a": 1}')

    def test_prose_gets_temperature_and_no_reasoning(self):
        _, _, sent = self.run_chat([(reply_body("Nice."), None)], temperature=1.0, max_tokens=60)
        payload = sent[0][2]
        self.assertEqual(payload["reasoning"], {"effort": "none"})
        self.assertEqual(payload["temperature"], 1.0)
        self.assertEqual(payload["max_output_tokens"], 60)
        self.assertNotIn("text", payload)
        for gone in ("presence_penalty", "frequency_penalty", "messages", "max_tokens"):
            self.assertNotIn(gone, payload)

    def test_a_rejected_parameter_retries_once_in_the_plain_shape_and_remembers(self):
        refused = (None, "HTTP 400 POST api.openai.com: Unsupported parameter: 'temperature'")
        llm, reply, sent = self.run_chat([refused, (reply_body("Nice."), None),
                                          (reply_body("Again."), None)], temperature=1.0)
        self.assertEqual(reply, "Nice.")
        self.assertEqual(llm.calls, 1)                              # one chat, one call
        self.assertNotIn("temperature", sent[1][2])
        self.assertEqual(sent[1][2]["reasoning"], {"effort": "low"})
        self.assertEqual(llm.errors, [])

    def test_other_failures_are_not_retried(self):
        llm, reply, sent = self.run_chat([(None, "HTTP 401 POST api.openai.com: bad key")])
        self.assertIsNone(reply)
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(llm.errors), 1)
        self.assertTrue(llm.errors[0].startswith("openai HTTP 401"))

    def test_out_of_tokens_before_any_text_is_an_error_not_an_empty_reply(self):
        body = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                "output": [{"type": "reasoning", "summary": []}]}
        llm, reply, _ = self.run_chat([(body, None)])
        self.assertIsNone(reply)
        self.assertIn("max_output_tokens", llm.errors[0])

    def test_text_spread_over_several_parts_is_joined(self):
        body = {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": "One. "}, {"type": "output_text", "text": "Two."}]}]}
        _, reply, _ = self.run_chat([(body, None)])
        self.assertEqual(reply, "One. Two.")

    def test_the_key_gate_for_milestone_lines(self):
        self.assertTrue(spotter.Azure("sk-test").api_key)
        self.assertFalse(spotter.Azure("").api_key)
        self.assertEqual(spotter.milestone_line(spotter.Azure(""), {}, 0), "")


class GenieRounds(unittest.TestCase):
    """The step run in rounds (ack, plan, commit) with the genie answering the questions the model used to.

    Slack, the table and the genie are faked at the HTTP layer (`_transport`), so the real plan-round
    layer in `_send_json` is what keeps the plan rounds from writing."""

    COLUMNS = SaveEmailInTheStep.COLUMNS
    EXTRACT = json.dumps({"ISTEPS": {"entries": [{"day": "today", "total": 5000, "max_per_set": 5000}]}})
    REPLY = "5,000 steps and it is only Tuesday. Nice."
    BASE = {"text": "isteps 5000", "user_id": "U0TEST00001", "channel": "C1", "message_ts": "1796000000.000100",
            "slack_bot_token": "x", "workato_api_token": "t"}

    def setUp(self):
        self.calls = []
        self.rows = []
        self.saved = (spotter._transport, spotter.slack_user)
        spotter._transport = self.transport
        spotter.slack_user = lambda token, uid: {"tz_offset": 0, "tz": "", "tz_label": "", "real_name": "Idil Hanhan",
                                                 "email": "", "ok": True}

    def tearDown(self):
        spotter._transport, spotter.slack_user = self.saved

    def transport(self, url, headers, payload, method="POST", timeout=0):
        self.calls.append((method, url, payload))
        if url.endswith("/query"):
            return ({"schema": [[{"name": c} for c in self.COLUMNS + ["$record_id"]]],
                     "data": [[[r.get(c) for c in self.COLUMNS] + ["rec-1"]] for r in self.rows]}, None)
        if "slack.com" in url:
            return {"ok": True, "ts": "1796000001.000200"}, None
        return {"id": "rec-new"}, None

    def writes(self, since=0):
        """The calls since `since` that change something: Slack posts, edits, deletes, reactions, table writes."""
        out = []
        for method, url, _payload in self.calls[since:]:
            if (url.endswith(("chat.postMessage", "chat.update", "chat.delete", "reactions.add"))
                    or (spotter.TABLE_RECORDS_URL in url and method in ("POST", "PUT"))):
                out.append((method, url.split("/")[-1]))
        return out

    def drive(self, inp, answer):
        """The recipe's loop: start at `first`, follow genie_next, ask the genie whenever a round stops at a question,
        stop when genie_more is false. `answer(kind, task)` is the genie. Returns (commit result, the questions asked,
        calls made before the commit round, {"thinking_ts"}); self.phases lists the rounds that ran."""
        phase, answers, last, answered, ts = "first", "[]", "", "no", ""
        asked, self.phases, before_commit, result = [], [], None, None
        for _ in range(30):
            if phase == "commit":
                before_commit = len(self.calls)
            result = spotter.main(dict(inp, genie_phase=phase, genie_answers=answers, genie_last_answer=last,
                                       genie_answered=answered, thinking_ts=ts))
            self.phases.append(phase)
            answers = result["genie_answers"] or answers
            ts = result["thinking_ts"] or ts
            answered = "no"
            if result["genie_need"]:
                asked.append((result["genie_kind"], result["genie_task"]))
                last = spotter.GENIE_ANSWER_MARK + answer(result["genie_kind"], result["genie_task"])
                answered = "yes"
            phase = result["genie_next"]
            if not result["genie_more"]:
                break
        return result, asked, before_commit, {"thinking_ts": ts}

    def genie(self, kind, task):
        return {"extract": self.EXTRACT, "reply": self.REPLY}.get(kind, "")

    def old_path(self, inp):
        llm = FakeLLM([self.EXTRACT, self.REPLY])
        saved = spotter.Azure
        spotter.Azure = lambda key, url=None: llm
        try:
            return spotter.main(dict(inp, azure_api_key="a"))
        finally:
            spotter.Azure = saved

    def test_the_genie_is_asked_what_the_model_was_asked_in_the_same_order(self):
        _, asked, _, _ = self.drive(dict(self.BASE, dry_run="true"), self.genie)
        self.assertEqual([k for k, _ in asked], ["extract", "reply"])
        extract_task = asked[0][1]
        self.assertTrue(extract_task.startswith("TASK: extract\n\nAnswer with only the JSON object."))
        self.assertIn("RULES\n" + spotter.EXTRACT_SYSTEM.strip()[:60], extract_task)
        self.assertIn("isteps 5000", extract_task)
        self.assertTrue(asked[1][1].startswith("TASK: reply\n\nAnswer with only the text itself."))

    def test_an_ordinary_log_takes_three_rounds(self):
        _, asked, _, _ = self.drive(dict(self.BASE, dry_run="true", skip_post="true"), self.genie)
        self.assertEqual(self.phases, ["first", "plan", "commit"])             # was ack, plan, plan, plan, commit
        self.assertEqual([k for k, _ in asked], ["extract", "reply"])

    def test_the_reply_is_not_the_last_question_when_something_can_be_asked_after_it(self):
        # enable_coach means a coach question may follow the reply, so the reply is not final: one more plan round
        # (here nothing is asked in it, a first-time user has no history to coach), then commit.
        _, asked, _, _ = self.drive(dict(self.BASE, dry_run="true", skip_post="true", enable_coach="true"), self.genie)
        self.assertEqual([k for k, _ in asked], ["extract", "reply"])
        self.assertEqual(self.phases, ["first", "plan", "plan", "commit"])

    def test_only_the_reply_can_be_the_last_question(self):
        llm = spotter.GenieLLM([self.EXTRACT])
        llm.calls = 1                                  # question 1 (extract) is answered; we are at question 2
        llm.more_after_reply = True
        with self.assertRaises(spotter.NeedGenie) as caught:
            llm.chat(spotter.COMPOSE_SYSTEM, "x")
        self.assertFalse(caught.exception.final)       # something may follow the reply
        llm.calls = 1
        llm.more_after_reply = False
        with self.assertRaises(spotter.NeedGenie) as caught:
            llm.chat(spotter.COMPOSE_SYSTEM, "x")
        self.assertTrue(caught.exception.final)        # nothing can follow it
        llm.calls = 1
        with self.assertRaises(spotter.NeedGenie) as caught:
            llm.chat(spotter.EXTRACT_SYSTEM, "x")
        self.assertFalse(caught.exception.final)       # any other question: more may follow

    def test_first_posts_thinking_once_and_the_commit_edits_it(self):
        commit, _, before_commit, ack = self.drive(dict(self.BASE), self.genie)
        pre = self.writes(0)[:len(self.writes(0)) - len(self.writes(before_commit))]
        self.assertEqual(pre, [("POST", "chat.postMessage"), ("POST", "reactions.add")])
        self.assertEqual(commit["thinking_ts"], ack["thinking_ts"])
        self.assertEqual(self.writes(before_commit).count(("POST", "chat.update")), 1)

    def test_a_plain_log_is_read_in_python_when_fast_extract_is_on(self):
        inp = dict(self.BASE, dry_run="true", skip_post="true", fast_extract="on")
        commit, asked, _, _ = self.drive(inp, self.genie)
        self.assertEqual([k for k, _ in asked], ["reply"])                   # only the reply goes to the genie
        self.assertEqual(self.phases, ["first", "commit"])                   # two rounds, one genie call
        old = self.old_path(dict(self.BASE, dry_run="true", skip_post="true"))
        for key in ("ok", "scenario", "outcome", "logged", "would_write", "needs_count", "rows_written"):
            self.assertEqual(commit[key], old[key], key)
        self.assertEqual(bare(commit["thread_text"]), bare(old["thread_text"]))
        self.assertEqual(commit["warnings"], old["warnings"])

    def test_fast_extract_is_off_unless_switched_on(self):
        for value in ("", "off", "no", None):
            inp = dict(self.BASE, dry_run="true", skip_post="true")
            if value is not None:
                inp["fast_extract"] = value
            _, asked, _, _ = self.drive(inp, self.genie)
            self.assertEqual([k for k, _ in asked], ["extract", "reply"], repr(value))

    def test_only_a_plain_log_is_read_in_python(self):
        plain = spotter.plain_log_reply
        self.assertEqual(json.loads(plain("isteps 5000", ["ISTEPS"], True)),
                         {"ISTEPS": {"entries": [{"day": "today", "total": 5000, "max_per_set": 5000, "sets": []}]}})
        self.assertEqual(json.loads(plain("  ISTEPS   12 ", ["ISTEPS"]))["ISTEPS"]["entries"][0]["total"], 12)
        for message, keywords in (
                ("isteps 5k", ["ISTEPS"]), ("isteps 5,000", ["ISTEPS"]), ("isteps 5000 steps", ["ISTEPS"]),
                ("isteps 40-50", ["ISTEPS"]), ("isteps 0", ["ISTEPS"]), ("isteps 007", ["ISTEPS"]),
                ("isteps 5000 yesterday", ["ISTEPS"]), ("isteps", ["ISTEPS"]), ("walked isteps 5000", ["ISTEPS"]),
                ("isteps 5000\nipushups 20", ["ISTEPS", "IPUSHUPS"]), ("isteps 5000", ["ISTEPS", "IPUSHUPS"]),
                ("ipushup 40", ["IPUSHUPS"]),                # typed as another word than the activity's own
                ("isteps 12345678", ["ISTEPS"]), ("", ["ISTEPS"]), (None, ["ISTEPS"])):
            self.assertIsNone(plain(message, keywords, True), repr(message))

    def test_an_unusual_log_still_goes_to_the_genie_with_fast_extract_on(self):
        _, asked, _, _ = self.drive(dict(self.BASE, text="isteps 5k", dry_run="true", skip_post="true",
                                         fast_extract="on"), self.genie)
        self.assertEqual([k for k, _ in asked][:1], ["extract"])

    def test_the_commit_says_what_the_old_path_said(self):
        inp = dict(self.BASE, dry_run="true", skip_post="true")
        commit, _, _, _ = self.drive(inp, self.genie)
        old = self.old_path(inp)
        for key in ("ok", "scenario", "outcome", "logged", "would_write", "records_broken", "detected",
                    "needs_count", "catchup_days", "rows_written", "local_date"):
            self.assertEqual(commit[key], old[key], key)
        self.assertEqual(bare(commit["thread_text"]), bare(old["thread_text"]))
        self.assertTrue(commit["llm_used"])
        self.assertEqual(commit["llm_calls"], 2)
        self.assertEqual(commit["warnings"], old["warnings"])

    def test_nothing_is_written_or_posted_until_the_commit(self):
        inp = dict(self.BASE)
        ack_only = spotter.main(dict(inp, genie_phase="ack"))
        ack_writes = self.writes(0)
        self.assertEqual(ack_writes, [("POST", "chat.postMessage"), ("POST", "reactions.add")])
        self.assertEqual(ack_only["thinking_ts"], "1796000001.000200")
        del self.calls[:]
        commit, asked, before_commit, _ack = self.drive(inp, self.genie)
        # drive() runs its own ack (the first two writes); every plan round after that wrote nothing.
        self.assertEqual(self.writes(0)[:2], ack_writes)
        self.assertEqual(self.writes(0, ) [2:len(self.writes(0)) - len(self.writes(before_commit))], [])
        # the commit: one table row, the thinking message edited into the reply, no second thinking post
        after = self.writes(before_commit)
        self.assertEqual(after.count(("POST", "records")), 1)
        self.assertEqual(after.count(("POST", "chat.update")), 1)
        self.assertNotIn(("POST", "chat.postMessage"), after)
        self.assertEqual(commit["thinking_ts"], "1796000001.000200")
        self.assertTrue(commit["posted_thread"])
        self.assertEqual(commit["rows_written"], 1)

    def test_a_message_with_no_number_needs_no_genie(self):
        commit, asked, _, _ = self.drive(dict(self.BASE, text="isteps", dry_run="true"), self.genie)
        self.assertEqual(asked, [])
        self.assertEqual(commit["scenario"], "needs_count")
        self.assertEqual(commit["llm_calls"], 0)

    def test_a_failed_genie_answer_gives_the_plain_line_and_a_warning(self):
        commit, asked, _, _ = self.drive(
            dict(self.BASE, dry_run="true", skip_post="true"),
            lambda kind, task: spotter.GENIE_FAILED + " HTTP 500")
        self.assertIn("extraction failed; counts default to 0", commit["warnings"])
        self.assertTrue(any("genie: no answer to question 1" in w for w in commit["warnings"]))
        self.assertFalse(commit["llm_used"])

    def test_the_commit_never_asks_for_more(self):
        commit = spotter.main(dict(self.BASE, dry_run="true", skip_post="true", genie_phase="commit"))
        self.assertTrue(commit["ok"])
        self.assertFalse(commit["genie_need"])
        self.assertTrue(any("had no answer ready" in w for w in commit["warnings"]))

    def test_a_plan_round_hands_back_the_answers_it_has(self):
        plan = spotter.main(dict(self.BASE, dry_run="true", genie_phase="plan"))
        self.assertTrue(plan["genie_need"])
        self.assertEqual(plan["genie_answers"], "[]")
        plan2 = spotter.main(dict(self.BASE, dry_run="true", genie_phase="plan", genie_answers="[]",
                                  genie_last_answer=self.EXTRACT, genie_answered="yes"))
        self.assertEqual(json.loads(plan2["genie_answers"]), [self.EXTRACT])
        self.assertEqual(plan2["genie_kind"], "reply")

    def test_the_recipes_answer_mark_is_taken_off(self):
        mark = spotter.GENIE_ANSWER_MARK
        plan = spotter.main(dict(self.BASE, dry_run="true", genie_phase="plan", genie_answers="[]",
                                 genie_last_answer=mark + self.EXTRACT, genie_answered="yes"))
        self.assertEqual(json.loads(plan["genie_answers"]), [self.EXTRACT])
        silent = spotter.main(dict(self.BASE, dry_run="true", genie_phase="plan", genie_answers="[]",
                                   genie_last_answer=mark, genie_answered="yes"))
        self.assertEqual(json.loads(silent["genie_answers"]), [""])

    def test_an_empty_answer_still_counts_as_an_answer(self):
        plan = spotter.main(dict(self.BASE, dry_run="true", genie_phase="plan", genie_answers="[]",
                                 genie_last_answer="", genie_answered="yes"))
        self.assertEqual(json.loads(plan["genie_answers"]), [""])

    def test_the_limit_on_questions(self):
        llm = spotter.GenieLLM([""] * spotter.MAX_GENIE_CALLS)
        self.assertIsNone(llm.chat("s", "u"))
        self.assertEqual(len(llm.errors), 1)
        for _ in range(spotter.MAX_GENIE_CALLS - 1):
            llm.chat("s", "u")
        self.assertIsNone(llm.chat("s", "u"))
        self.assertTrue(llm.errors[-1].endswith("the plain line is used"))

    def test_the_kinds(self):
        for system, kind in ((spotter.EXTRACT_SYSTEM, "extract"), (spotter.DATE_FALLBACK_SYSTEM, "date"),
                             (spotter.COMPOSE_SYSTEM, "reply"), (spotter.MILESTONE_SYSTEM, "milestone"),
                             (spotter.COACH_SYSTEM, "coach"), ("You verify a single number extracted", "verify"),
                             ("something else", "task")):
            self.assertEqual(spotter.task_kind(system), kind)

    def test_clean_reply(self):
        self.assertEqual(spotter.clean_reply('```json\n{"a": 1}\n```', True), '{"a": 1}')
        self.assertEqual(spotter.clean_reply('Here you go: {"a": 1} Done.', True), '{"a": 1}')
        self.assertEqual(spotter.clean_reply("```\nHello there.\n```", False), "Hello there.")
        self.assertEqual(spotter.clean_reply("  Hello there.  ", False), "Hello there.")

    def test_the_old_path_is_chosen_by_a_blank_phase(self):
        for value in ("", None, "openai", "x"):
            self.assertEqual(spotter.genie_phase(value), "")
        for value in ("ack", "PLAN", " commit "):
            self.assertIn(spotter.genie_phase(value), spotter.GENIE_PHASES)

    def test_no_phase_stays_off_the_plan_layer(self):
        self.assertFalse(spotter._PLAN["on"])
        spotter.main(dict(self.BASE, dry_run="true", skip_post="true", genie_phase="plan"))
        self.assertFalse(spotter._PLAN["on"])


    def test_the_rounds_say_where_they_go_next(self):
        ack = spotter.main(dict(self.BASE, genie_phase="ack", dry_run="true"))
        self.assertEqual((ack["genie_next"], ack["genie_more"]), ("plan", True))
        self.assertEqual(spotter.main(dict(self.BASE, genie_phase="ack", user_id=""))["genie_next"], "done")
        plan = spotter.main(dict(self.BASE, genie_phase="plan", dry_run="true", thinking_ts="1.2"))
        self.assertEqual((plan["genie_need"], plan["genie_next"], plan["genie_more"]), (True, "plan", True))
        self.assertEqual(plan["thinking_ts"], "1.2")                       # carried along
        nothing = spotter.main(dict(self.BASE, genie_phase="plan", text="hello", dry_run="true"))
        self.assertEqual((nothing["genie_need"], nothing["genie_next"]), (False, "commit"))
        commit = spotter.main(dict(self.BASE, genie_phase="commit", dry_run="true", skip_post="true"))
        self.assertEqual((commit["genie_next"], commit["genie_more"]), ("done", False))
        failed = spotter.main(dict(self.BASE, genie_phase="plan", user_id=""))
        self.assertEqual((failed["ok"], failed["genie_next"]), (False, "done"))

    def test_every_round_returns_every_declared_field(self):
        ack = spotter.main(dict(self.BASE, genie_phase="ack", dry_run="true"))
        plan = spotter.main(dict(self.BASE, genie_phase="plan", dry_run="true"))
        commit = spotter.main(dict(self.BASE, genie_phase="commit", dry_run="true", skip_post="true"))
        skipped = spotter.main(dict(self.BASE, genie_phase="plan", text="hello there", dry_run="true"))
        for name, result in (("ack", ack), ("plan with a question", plan), ("commit", commit), ("nothing to do", skipped)):
            for key, value in spotter.GENIE_DEFAULTS.items():
                self.assertIn(key, result, name + ": " + key)
                self.assertIs(type(result[key]), type(value), name + ": " + key)
        self.assertTrue(plan["genie_need"])
        self.assertFalse(skipped["genie_need"])


if __name__ == "__main__":
    random.seed(0)
    unittest.main(verbosity=2)
