"""
Tests for daily_nudge.py. Run them before and after any change:

    python3 test_daily_nudge.py            # all of them
    python3 test_daily_nudge.py -v         # with the name of each

Nothing here touches the network or Slack; the standard library only. The games' own steps
(imath, imemory, ibreath) are imported from their folders so a button value the nudge sends
is checked against the parser that will read the click.

THE GROUPS
    TestBreakSection   every nudge, activity or game, ends with a button for each of the nine games
    TestSuggestion     the one-line suggestion suits the activity and never suggests a game nudge's own game
    TestValues         each button's value is read back by that game step's own parser
    TestSpotter        every log command the nudge shows is a trigger spotter really has
    TestExisting       the original nudge is unchanged: the log command, the game's two buttons, limits
"""

import json
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
for folder in ("", "../imath", "../imemory", "../ibreath", "../spotter"):
    sys.path.insert(0, os.path.normpath(os.path.join(HERE, folder)))

import daily_nudge as dn  # noqa: E402
import ibreath  # noqa: E402
import imath  # noqa: E402
import imemory  # noqa: E402
import spotter  # noqa: E402

ALL_GAMES = ["iadd", "isub", "imultiple", "idivide", "iaverage",
             "imemory", "imemoryimage", "imatch", "iboxbreathe"]
ROWS = ("nudge_break_maths", "nudge_break_memory")


def nudge(activity, **extra):
    """main() as a dry run, with the blocks it would post."""
    out = dn.main(dict({"activity": activity, "channel_id": "C1", "dry_run": "yes"}, **extra))
    return out, json.loads(out["message_json"])


def break_buttons(blocks):
    """Every button of the break rows, in order."""
    return [e for b in blocks if b.get("block_id") in ROWS for e in b["elements"]]


class TestBreakSection(unittest.TestCase):
    def test_every_activity_and_game_has_a_button_for_every_game(self):
        for key in dn.ACTIVITIES:
            out, blocks = nudge(key)
            labels = [e["text"]["text"].split(" ", 1)[1].lower() for e in break_buttons(blocks)]
            self.assertEqual(labels, ALL_GAMES, key)
            self.assertTrue(out["ok"], key)

    def test_no_generic_imath_or_ibreath_button(self):
        _, blocks = nudge("plank")
        for e in break_buttons(blocks):
            self.assertNotIn(e["text"]["text"].split(" ", 1)[1], ("iMath", "iBreath"))

    def test_buttons_in_a_row_have_their_own_action_ids(self):
        _, blocks = nudge("plank")
        for block in blocks:
            if block["type"] == "actions":
                ids = [e["action_id"] for e in block["elements"]]
                self.assertEqual(len(ids), len(set(ids)), block["block_id"])

    def test_action_ids_keep_the_prefix_of_the_step_that_reads_them(self):
        _, blocks = nudge("plank")
        for e in break_buttons(blocks):
            self.assertRegex(e["action_id"], r"^(imath|imemory|ibreath)_")

    def test_two_rows_maths_then_memory_and_breathing(self):
        _, blocks = nudge("plank")
        rows = [b for b in blocks if b.get("block_id") in ROWS]
        self.assertEqual([b["block_id"] for b in rows], list(ROWS))
        self.assertEqual(len(rows[0]["elements"]), 5)
        self.assertEqual(len(rows[1]["elements"]), 4)

    def test_exactly_one_break_button_is_primary_and_it_is_the_suggested_one(self):
        for key in dn.ACTIVITIES:
            out, blocks = nudge(key)
            primary = [e for e in break_buttons(blocks) if e.get("style") == "primary"]
            self.assertEqual([e["action_id"] for e in primary],
                             [dn.click_id(dn.BREAKS[out["suggested_break"]]["action_id"])], key)

    def test_it_comes_after_the_log_command_or_the_game_buttons(self):
        _, blocks = nudge("plank")
        self.assertEqual([b["type"] for b in blocks],
                         ["section", "section", "context", "divider", "section", "actions", "actions"])
        _, blocks = nudge("imemory")
        self.assertEqual([b["type"] for b in blocks],
                         ["section", "section", "actions", "divider", "section", "actions", "actions"])

    def test_the_result_lists_the_buttons(self):
        out, _ = nudge("plank")
        self.assertEqual(out["buttons"], [dn.click_id(dn.BREAKS[k]["action_id"]) for k in ALL_GAMES])
        out, _ = nudge("iadd")
        self.assertEqual(out["buttons"][:2], ["imath_try", "imath_play"])
        self.assertEqual(len(out["buttons"]), 2 + len(ALL_GAMES))

    def test_post_body_carries_the_same_blocks(self):
        out, blocks = nudge("yoga")
        self.assertEqual(json.loads(out["post_message_body"])["blocks"], blocks)

    def test_fits_slack_limits(self):
        for key in dn.ACTIVITIES:
            _, blocks = nudge(key)
            self.assertLessEqual(len(blocks), 50)
            ids = [b["block_id"] for b in blocks if "block_id" in b]
            self.assertEqual(len(ids), len(set(ids)), "block ids are unique: " + key)
            for block in blocks:
                for element in block.get("elements", []) if block["type"] == "actions" else []:
                    self.assertLessEqual(len(element["text"]["text"]), 75)
                    self.assertLessEqual(len(element["value"]), 2000)
                    self.assertLessEqual(len(element["action_id"]), 255)


class TestSuggestion(unittest.TestCase):
    def test_calm_activities_suggest_box_breathing(self):
        for key in ("yoga", "meditate", "breathe", "read"):
            for seed in range(10):
                game, _ = dn.suggest_break(key, random.Random(seed))
                self.assertEqual(game, "iboxbreathe", key)

    def test_active_activities_suggest_a_maths_game(self):
        for key in ("plank", "pushup", "step", "workout"):
            for seed in range(10):
                game, _ = dn.suggest_break(key, random.Random(seed))
                self.assertEqual(dn.BREAKS[game]["row"], "maths", key)

    def test_writing_suggests_a_memory_game(self):
        for seed in range(10):
            game, _ = dn.suggest_break("write", random.Random(seed))
            self.assertIn(game, ("imemory", "imemoryimage", "imatch"))

    def test_a_game_nudge_never_suggests_itself(self):
        for key in dn.GAMES:
            for seed in range(30):
                game, _ = dn.suggest_break(key, random.Random(seed))
                self.assertNotEqual(game, key)

    def test_every_game_can_be_suggested_and_has_ideas(self):
        for key, game in dn.BREAKS.items():
            self.assertTrue(game["ideas"], key)
        seen = {dn.suggest_break(a, random.Random(i))[0]
                for a in ("plank", "write", "yoga") for i in range(40)}
        self.assertEqual(seen, set(ALL_GAMES))

    def test_the_idea_is_one_of_that_games_lines_and_is_shown(self):
        game, idea = dn.suggest_break("plank", random.Random(3))
        self.assertIn(idea, dn.BREAKS[game]["ideas"])
        blocks, suggested = dn.break_blocks("plank", random.Random(3))
        self.assertEqual(suggested, game)
        self.assertIn(idea, blocks[1]["text"]["text"])
        self.assertIn(dn.BREAKS[game]["label"].split(" ", 1)[1], blocks[1]["text"]["text"])

    def test_unknown_activity_still_gets_a_suggestion(self):
        out, blocks = nudge("juggling")
        self.assertEqual(len(break_buttons(blocks)), len(ALL_GAMES))
        self.assertIn(out["suggested_break"], dn.BREAKS)


class TestValues(unittest.TestCase):
    """Each button's value is read back by the parser of the step that will get the click."""

    def value(self, key):
        return dn.BREAKS[key]["value"]

    def test_the_five_imath_games_are_read_by_imath(self):
        for key in ("iadd", "isub", "imultiple", "idivide", "iaverage"):
            self.assertEqual(imath.parse_action(self.value(key)), (key, "anyone", 0, "play"), key)

    def test_imemory_words_is_read_by_imemory(self):
        value = self.value("imemory")
        self.assertEqual(imemory.parse_action(value), ("anyone", 0, "play"))
        self.assertEqual(imemory.value_flavour(value), imemory.WORDS_GAME)

    def test_imemoryimage_is_read_by_imemory_as_the_pictures_game(self):
        value = self.value("imemoryimage")
        self.assertEqual(imemory.parse_action(value), ("anyone", 0, "play"))
        self.assertEqual(imemory.value_flavour(value), imemory.PICTURES_GAME)

    def test_imatch_is_iMatchs_own_join_button(self):
        self.assertEqual(imemory.parse_match(self.value("imatch")), ("anyone", "0", "join", -1))
        self.assertEqual(dn.BREAKS["imatch"]["action_id"], imemory.match_join_button()["action_id"])
        self.assertEqual(self.value("imatch"), imemory.match_join_button()["value"])

    def test_iboxbreathe_is_read_by_ibreath(self):
        self.assertEqual(ibreath.parse_value(self.value("iboxbreathe")), ("play", "anyone", "0"))

    def test_the_values_match_the_buttons_the_games_post_themselves(self):
        self.assertEqual(self.value("imemory"), imemory.action_value("anyone", 0, "play"))
        self.assertEqual(self.value("imemoryimage"),
                         imemory.action_value("anyone", 0, "play", imemory.PICTURES_GAME))
        for key in ("iadd", "isub", "imultiple", "idivide", "iaverage"):
            self.assertEqual(self.value(key), imath.action_value(key, "anyone", 0, "play"), key)


class TestIBreathPlay(unittest.TestCase):
    """The ibreath click the nudge's button sends opens the presser's own card."""

    def click(self, value, clicker="U2", **extra):
        calls = []
        real = ibreath.open_card
        ibreath.open_card = lambda *a, **k: calls.append((a, k))
        try:
            # As the click recipe sends it: message_ts is the click's action_ts, so the
            # result's thread_ts falls back to it ("9.9"), which is not a message.
            result = {"user_id": clicker, "channel": "C1", "thread_ts": "9.9"}
            data = {"action_value": value, "action_ts": "9.9"}
            data.update(extra)
            ibreath.handle_click(data, result, None, "tok")
        finally:
            ibreath.open_card = real
        return result, calls

    def test_anyone_can_open_a_card(self):
        result, calls = self.click("play|anyone|0", source_ts="111.1")
        self.assertEqual(len(calls), 1)
        args = calls[0][0]
        self.assertEqual(args[4], "111.1", "in the thread of the nudge, a real message")
        self.assertEqual(args[5], "play:9.9")

    def test_the_card_never_goes_in_a_thread_of_the_click_time(self):
        _, calls = self.click("play|anyone|0", source_ts="111.1")
        self.assertNotEqual(calls[0][0][4], "9.9")

    def test_without_a_source_ts_the_old_thread_is_used(self):
        _, calls = self.click("play|anyone|0")
        self.assertEqual(calls[0][0][4], "9.9")

    def test_another_persons_start_is_still_refused(self):
        sent = []
        real = ibreath.slack_ephemeral
        ibreath.slack_ephemeral = lambda *a, **k: sent.append(a)
        try:
            result = {"user_id": "U2", "channel": "C1", "thread_ts": ""}
            ibreath.handle_click({"action_value": "start|U1|0"}, result, None, "tok")
        finally:
            ibreath.slack_ephemeral = real
        self.assertEqual(result["skipped"], "button belongs to another person")
        self.assertEqual(len(sent), 1)


# Spotter trackers left out of the nudge on purpose (see ENABLED_EXTRAS), plus a spotter quirk.
NOT_IN_THE_NUDGE = {"icycle", "isleep", "istairs", "ihydrate", "ilearn", "icoldshower", "eyepushups"}


class TestSpotter(unittest.TestCase):
    def setUp(self):
        self.triggers = {k.lower() for k in spotter.ACTIVITIES}

    def test_every_log_command_is_a_spotter_trigger(self):
        for key, (trigger, example) in dn.LOG_COMMANDS.items():
            self.assertIn(trigger, self.triggers, key)
            self.assertTrue(example.startswith(trigger + " "), key)

    def test_every_spotter_trigger_is_in_the_nudge_or_left_out_on_purpose(self):
        shown = {trigger for trigger, _ in dn.LOG_COMMANDS.values()}
        self.assertEqual(self.triggers - shown, NOT_IN_THE_NUDGE)


class TestClickIds(unittest.TestCase):
    """The memory buttons must carry action ids the memory click recipe lets through. That is
    a fixed list (trigger condition of "imemory - button click", recipe 82869158), NOT every id
    the memory step posts: imemory_try, imemory_play and imemory_play_img are not on it. Values
    are unchanged, so the step reads them as before."""

    ALLOWED_BY_RECIPE = ({"imemory_yes", "imemory_no", "imemory_start", "imemory_again",
                          "imemory_daily", "imemory_speed_yes", "imemory_speed_no",
                          "imemory_speed_start", "imemory_match_start", "imemory_match_again"}
                         | {"imemory_match_t{}".format(i) for i in range(20)})

    def memory_ids(self, **extra):
        _, blocks = nudge("plank", **extra)
        row = next(b for b in blocks if b.get("block_id") == "nudge_break_memory")
        return {e["value"]: e["action_id"] for e in row["elements"]}

    def test_default_memory_buttons_use_ids_the_recipe_lets_through(self):
        ids = self.memory_ids()
        self.assertEqual(ids["anyone|0|play"], "imemory_start")
        self.assertEqual(ids["img|anyone|0|play"], "imemory_again")
        self.assertEqual(ids["imatch|anyone|0|join"], "imemory_match_start")
        for key in ("anyone|0|play", "img|anyone|0|play", "imatch|anyone|0|join"):
            self.assertIn(ids[key], self.ALLOWED_BY_RECIPE)

    def test_every_action_id_is_lowercase_in_every_mode(self):
        """The recipes compare ids as written: `imemory_again` passes, `iMemory_again` would not.
        A capital M appears only in the visible labels (iMemory, iMemoryImage), never in an id."""
        for activity in list(dn.ACTIVITIES) + ["not_a_known_activity"]:
            for extra in ({}, {"button_ids": "old"}):
                _, blocks = nudge(activity, **extra)
                for block in blocks:
                    if block["type"] == "actions":
                        for e in block["elements"]:
                            self.assertEqual(e["action_id"], e["action_id"].lower(), (activity, extra))

    def test_no_default_button_uses_an_id_the_recipe_drops(self):
        for activity in ("plank", "imemory", "iadd"):
            _, blocks = nudge(activity)
            for block in blocks:
                if block["type"] != "actions":
                    continue
                for e in block["elements"]:
                    if e["action_id"].startswith("imemory_"):
                        self.assertIn(e["action_id"], self.ALLOWED_BY_RECIPE, activity)
                    else:
                        self.assertRegex(e["action_id"], r"^(imath_|ibreath_)", activity)

    def test_values_are_unchanged_by_the_new_ids(self):
        self.assertEqual(set(self.memory_ids()),
                         set(self.memory_ids(button_ids="old")))

    def test_old_switch_keeps_the_previous_ids(self):
        ids = self.memory_ids(button_ids="old")
        self.assertEqual(ids["anyone|0|play"], "imemory_play")
        self.assertEqual(ids["img|anyone|0|play"], "imemory_play_img")

    def test_blank_or_unknown_switch_means_known(self):
        for value in ("", None, "nonsense"):
            self.assertEqual(self.memory_ids(button_ids=value)["anyone|0|play"], "imemory_start")

    def test_ids_in_a_row_stay_unique(self):
        for extra in ({}, {"button_ids": "old"}):
            _, blocks = nudge("plank", **extra)
            for block in blocks:
                if block["type"] == "actions":
                    ids = [e["action_id"] for e in block["elements"]]
                    self.assertEqual(len(ids), len(set(ids)))

    def test_imemory_game_nudge_play_button(self):
        _, blocks = nudge("imemory")
        self.assertEqual([e["action_id"] for e in blocks[2]["elements"]],
                         ["imemory_daily", "imemory_start"])
        self.assertEqual([e["value"] for e in blocks[2]["elements"]],
                         ["anyone|0|try", "anyone|0|play"])
        _, blocks = nudge("imemory", button_ids="old")
        self.assertEqual([e["action_id"] for e in blocks[2]["elements"]],
                         ["imemory_try", "imemory_play"])
        self.assertEqual(blocks[2]["elements"][1]["value"], "anyone|0|play")

    def test_maths_and_breathing_ids_untouched(self):
        _, blocks = nudge("isub")
        self.assertEqual([e["action_id"] for e in blocks[2]["elements"]], ["imath_try", "imath_play"])
        self.assertEqual(dn.click_id("ibreath_play"), "ibreath_play")
        self.assertEqual(dn.click_id("imath_play_iadd"), "imath_play_iadd")


class TestExisting(unittest.TestCase):
    def test_an_activity_still_ends_its_own_part_with_the_log_command(self):
        _, blocks = nudge("plank")
        self.assertIn("iplanked 60", blocks[2]["elements"][0]["text"])

    def test_a_game_still_has_its_daily_and_play_buttons(self):
        _, blocks = nudge("isub")
        row = blocks[2]
        self.assertEqual(row["block_id"], "imath_nudge")
        self.assertEqual([e["action_id"] for e in row["elements"]], ["imath_try", "imath_play"])
        self.assertEqual(row["elements"][0]["value"], "isub|anyone|0|try")

    def test_build_blocks_without_a_break_section_is_the_old_nudge(self):
        blocks = dn.build_blocks(dn.activity_details("plank", {}), "T", "B")
        self.assertEqual([b["type"] for b in blocks], ["section", "section", "context"])

    def test_default_pool_unchanged(self):
        self.assertEqual(dn.DEFAULT_ACTIVITIES, list(dn.CORE_ACTIVITIES) + list(dn.GAMES))

    def test_choose_activity_explicit_and_pool(self):
        self.assertEqual(dn.choose_activity({"activity": "Plank"}), "plank")
        self.assertIn(dn.choose_activity({}), dn.DEFAULT_ACTIVITIES)

    def test_blank_token_returns_the_body_without_posting(self):
        out = dn.main({"activity": "plank", "channel_id": "C1"})
        self.assertTrue(out["ok"])
        self.assertFalse(out["posted"])
        self.assertTrue(out["post_message_body"])


def responses_body(text):
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


class OpenAIResponsesCalls(unittest.TestCase):
    """The model call: right url, bearer key, Responses payload, text read back out."""

    def run_chat(self, answers, key="sk-test", url=None, **chat_kw):
        sent = []
        answers = list(answers)

        def send(u, headers, payload, timeout=0):
            sent.append((u, headers, payload))
            return answers.pop(0)

        saved = dn._send_json
        dn._send_json = send
        try:
            llm = dn.Azure(key, url)
            reply = llm.chat("system text", "user text", **chat_kw)
        finally:
            dn._send_json = saved
        return llm, reply, sent

    def test_azure_name_is_the_new_class(self):
        self.assertIs(dn.Azure, dn.OpenAIResponses)
        self.assertEqual(dn.AZURE_URL, dn.OPENAI_URL)

    def test_posts_to_the_responses_endpoint_with_a_bearer_key(self):
        llm, reply, sent = self.run_chat([(responses_body("Hi."), None)])
        self.assertEqual(reply, "Hi.")
        self.assertEqual(sent[0][0], "https://api.openai.com/v1/responses")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertNotIn("api-key", sent[0][1])

    def test_a_key_pasted_with_bearer_is_not_doubled(self):
        llm, _, sent = self.run_chat([(responses_body("Hi."), None)], key="Bearer sk-test")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertEqual(llm.api_key, "sk-test")

    def test_the_old_azure_url_is_ignored(self):
        old = "https://cour-servicenow-1.openai.azure.com/openai/deployments/gpt-4o/chat/completions"
        _, _, sent = self.run_chat([(responses_body("Hi."), None)], url=old)
        self.assertEqual(sent[0][0], dn.OPENAI_URL)

    def test_a_non_azure_url_is_used(self):
        _, _, sent = self.run_chat([(responses_body("Hi."), None)], url="https://proxy.example/v1/responses")
        self.assertEqual(sent[0][0], "https://proxy.example/v1/responses")

    def test_blank_key_is_refused_without_a_call(self):
        sent = []
        saved = dn._send_json
        dn._send_json = lambda *a, **k: sent.append(a) or (None, None)
        try:
            llm = dn.Azure("")
            self.assertIsNone(llm.chat("s", "u"))
        finally:
            dn._send_json = saved
        self.assertEqual(sent, [])
        self.assertEqual(llm.errors, ["azure_api_key is blank"])
        self.assertEqual(llm.calls, 0)

    def test_prose_payload_keeps_temperature_and_no_reasoning(self):
        _, _, sent = self.run_chat([(responses_body("Nice."), None)], temperature=0.95, max_tokens=220)
        payload = sent[0][2]
        self.assertEqual(payload["model"], "gpt-5.4-mini")
        self.assertEqual(payload["instructions"], "system text")
        self.assertEqual(payload["input"], "user text\n\nReturn JSON only.")
        self.assertEqual(payload["text"], {"format": {"type": "json_object"}})
        self.assertEqual(payload["reasoning"], {"effort": "none"})
        self.assertEqual(payload["temperature"], 0.95)
        self.assertEqual(payload["max_output_tokens"], 220)
        self.assertFalse(payload["store"])
        self.assertNotIn("messages", payload)
        self.assertNotIn("presence_penalty", payload)
        self.assertNotIn("frequency_penalty", payload)

    def test_exact_payload_has_low_effort_no_temperature_and_room(self):
        _, _, sent = self.run_chat([(responses_body("Nice."), None)], temperature=0.2, max_tokens=100)
        payload = sent[0][2]
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", payload)
        self.assertEqual(payload["max_output_tokens"], 600)

    def test_json_already_in_the_prompt_is_not_repeated(self):
        sent = []
        saved = dn._send_json
        dn._send_json = lambda u, h, p, timeout=0: sent.append(p) or (responses_body("x"), None)
        try:
            dn.Azure("sk").chat("s", "reply in JSON please")
        finally:
            dn._send_json = saved
        self.assertEqual(sent[0]["input"], "reply in JSON please")

    def test_text_joins_every_output_text_part(self):
        body = {"output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [
                {"type": "output_text", "text": "{\"title\": "},
                {"type": "output_text", "text": "\"T\"}"},
            ]},
        ]}
        _, reply, _ = self.run_chat([(body, None)])
        self.assertEqual(reply, '{"title": "T"}')

    def test_top_level_output_text_is_accepted(self):
        _, reply, _ = self.run_chat([({"output_text": "plain"}, None)])
        self.assertEqual(reply, "plain")

    def test_empty_text_is_an_error_not_an_empty_reply(self):
        body = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                "output": [{"type": "reasoning", "summary": []}]}
        llm, reply, _ = self.run_chat([(body, None)])
        self.assertIsNone(reply)
        self.assertEqual(llm.calls, 1)
        self.assertEqual(llm.errors, ["openai: no text in the response (max_output_tokens)"])

    def test_http_error_is_reported_with_the_openai_prefix(self):
        llm, reply, _ = self.run_chat([(None, "HTTP 500 api.openai.com: boom")])
        self.assertIsNone(reply)
        self.assertEqual(llm.errors, ["openai HTTP 500 api.openai.com: boom"])
        self.assertFalse(llm.plain)

    def test_a_non_object_body_is_an_unexpected_shape(self):
        llm, reply, _ = self.run_chat([(["not", "an", "object"], None)])
        self.assertIsNone(reply)
        self.assertEqual(llm.errors, ["openai: unexpected response shape"])

    def test_http_400_retries_once_with_the_plain_shape_and_sticks(self):
        rejected = "HTTP 400 api.openai.com: Unsupported parameter: 'reasoning.effort'"
        llm, reply, sent = self.run_chat([(None, rejected), (responses_body("Ok."), None)],
                                         temperature=0.95, max_tokens=220)
        self.assertEqual(reply, "Ok.")
        self.assertEqual(len(sent), 2)
        self.assertTrue(llm.plain)
        self.assertEqual(llm.calls, 1)              # one call, however many requests it took
        retry = sent[1][2]
        self.assertEqual(retry["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", retry)
        self.assertEqual(retry["max_output_tokens"], 720)

        # Every later call goes straight to the plain shape.
        saved = dn._send_json
        later = []
        dn._send_json = lambda u, h, p, timeout=0: later.append(p) or (responses_body("Again."), None)
        try:
            llm.chat("s", "u", temperature=0.95, max_tokens=220)
        finally:
            dn._send_json = saved
        self.assertEqual(len(later), 1)
        self.assertNotIn("temperature", later[0])
        self.assertEqual(later[0]["reasoning"], {"effort": "low"})
        self.assertEqual(llm.calls, 2)


if __name__ == "__main__":
    unittest.main()
