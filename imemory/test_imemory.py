"""Tests for imemory.py. Standard library only, no network.

    python3 test_imemory.py

Run before and after every change to the step.

testdata/golden_rounds.json holds what imemory.py made BEFORE the list-growth change: 25 rounds
of iMemory and of iMemoryImage (seeded), the record post's wording and the "Correct" line.
The `list_growth` = every path, and every game saved before the change, must still make
exactly those.
"""

import json
import os
import random
import unittest

import imemory as m

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = json.load(open(os.path.join(HERE, "testdata", "golden_rounds.json"), encoding="utf-8"))


class ListGrowth(unittest.TestCase):

    def test_input(self):
        self.assertEqual(m.list_growth(""), "steady")
        self.assertEqual(m.list_growth(None), "steady")
        self.assertEqual(m.list_growth(" Every "), "every")
        self.assertEqual(m.list_growth("steady"), "steady")
        self.assertEqual(m.list_growth("nonsense"), "steady")

    def test_steady_holds_each_size(self):
        sizes = [m.words_for(score, "steady") for score in range(12)]
        self.assertEqual(sizes, [3, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 6])
        self.assertEqual(m.words_for(51, "steady"), m.MAX_WORDS)
        self.assertEqual(m.words_for(500, "steady"), m.MAX_WORDS)

    def test_every_is_the_old_rule(self):
        for score in range(40):
            self.assertEqual(m.words_for(score, "every"), m.word_count_for(score + 1))

    def test_game_saved_before_the_change_keeps_old_rule(self):
        self.assertEqual(m.growth_of({}), "every")
        self.assertEqual(m.growth_of({"growth": "steady"}), "steady")

    def test_new_game_is_steady_by_default(self):
        state = m.fresh_state("U1", "Ann", 0, "C1", "1.0", 0, "")
        self.assertEqual(m.growth_of(state), "steady")
        state = m.fresh_state("U1", "Ann", 0, "C1", "1.0", 0, "", growth="every")
        self.assertEqual(m.growth_of(state), "every")

    def test_build_round_steady_sizes_words_and_pictures(self):
        for flav in (m.WORDS_GAME, m.PICTURES_GAME):
            shelf = m.FLAVOURS[flav]["shelf"]
            for score in range(60):
                plan = m.build_round(score, score + 1, [], random.Random(score),
                                     shelf=shelf, growth="steady")
                self.assertEqual(len(plan["shown"]), m.words_for(score, "steady"))
                self.assertEqual(len(set(plan["shown"])), len(plan["shown"]))


class OldPathUnchanged(unittest.TestCase):

    def test_rounds_match_golden(self):
        for case in GOLDEN["rounds"]:
            shelf = m.FLAVOURS[case["flavour"]]["shelf"]
            rng = random.Random("golden:{}:{}".format(case["flavour"], case["step"]))
            plan = m.build_round(case["score"], case["step"], case["history"], rng,
                                 lookback=True, shelf=shelf, growth="every")
            self.assertEqual(plan, case["plan"], case["step"])

    def test_build_round_default_is_old_rule(self):
        case = GOLDEN["rounds"][7]
        rng = random.Random("golden:{}:{}".format(case["flavour"], case["step"]))
        plan = m.build_round(case["score"], case["step"], case["history"], rng,
                             lookback=True, shelf=m.FLAVOURS[case["flavour"]]["shelf"])
        self.assertEqual(plan, case["plan"])

    def test_record_detail_matches_golden(self):
        for score, text in GOLDEN["record_detail"].items():
            rec = {"score": int(score), "secs": 12.3}
            self.assertEqual(m.memory_record_detail("U1", rec), text)
            self.assertEqual(m.memory_record_detail("U1", rec, growth="every"), text)

    def test_correct_line_matches_golden(self):
        self.assertEqual(m.correct_lines({"score": 4}, False, False)[0], GOLDEN["correct_line"])


class Wording(unittest.TestCase):

    def test_correct_line_steady(self):
        # score already counts the answer just given
        grew = m.growth_line({"score": 3, "growth": "steady"})
        self.assertIn("one more word", grew)
        same = m.growth_line({"score": 4, "growth": "steady"})
        self.assertIn("*4* words again", same)
        self.assertIn("after *2* more", same)
        pics = m.growth_line({"score": 1, "growth": "steady", "pics": True})
        self.assertIn("*3* pictures again", pics)
        self.assertIn("after *2* more", pics)
        top = m.growth_line({"score": 53, "growth": "steady"})
        self.assertIn("stays at *20*", top)

    def test_rules_card(self):
        steady = m.fresh_state("U1", "Ann", 0, "C1", "1.0", 0, "")
        text = json.dumps(m.intro_blocks(steady, "U1"))
        self.assertIn("start at *3* words", text)
        old = m.fresh_state("U1", "Ann", 0, "C1", "1.0", 0, "", growth="every")
        self.assertIn("adds one more word", json.dumps(m.intro_blocks(old, "U1")))

    def test_record_detail_steady(self):
        # 7 right under steady: the last list answered right was at score 6 -> 5 words
        text = m.memory_record_detail("U1", {"score": 7, "secs": 1.0}, growth="steady")
        self.assertIn("up to *5* words", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
