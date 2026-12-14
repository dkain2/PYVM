"""
Tests for error_slack.py. Run them before and after any change:

    python3 -B -m unittest test_error_slack          # from this folder
    python3 -B -m unittest test_error_slack -v

Nothing here touches the network: http_json is replaced by a fake world that answers like the error log data table, the Workato
API and Slack, and records every call. Standard library only. This step owns the contract with the step that posts the alert
(action ids, block ids, column names): TestContract pins it, and that step's own test compares with these.

THE GROUPS
    TestContract      the action ids, block ids and column names the alert step must use
    TestRouting       what is not ours is ignored; link and fact buttons are a no-op; the payload comes in any form
    TestJob           which job a click is about: the button value, the block id, the message, the error log
    TestReprocess     the confirmed click: the Workato call, the row, the message, the thread; the guards; a failure
    TestOtherActions  acknowledge, resolve, assign, feedback
    TestCheck         the thread's 'Check status' button: still running, completed, failed again, errors
    TestMessage       the status line is stacked, the used buttons go, an attachment (plain card) is patched too
    TestColumns       a table without the new columns still gets the old ones
    TestSignature     Slack's request signature
    TestNeverFails    odd input and failing services still give an answer
    TestColumnList    data_table_new_columns.md lists exactly the columns the steps write
    TestMode / TestPost / TestRouting   post mode: what mode runs, the post, the route (a retried or deferred error posts nothing)
    TestCompactMessage  short, business first, the carousel, folded panels, technicals then actions last
    TestFeatures / TestFallback   features on and off; a refused block takes one feature out, then the plain card, then text
    TestPostButtons / TestPostShowsEveryInput / TestContract   buttons, every input shown, the notifier's facts are what this step reads
    TestShortLook     the default: short, business only, a 2 x 2 grid of boxes (never a carousel); clicks on grid buttons
    TestSchemas       the schema files match what main() reads and returns
    TestJira          Create Jira ticket: the button (allowed / via Slack / auto), the packed fields, the click, the second call
"""

import copy
import hashlib
import hmac
import json
import os
import re
import sys
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import error_slack as ec  # noqa: E402

STRANGER = "U0STRANGER9"                                                    # not on the team, not on any list
ec.TEAM_USER_IDS = frozenset(ec.TEAM_USER_IDS | {"U0ADA0001"})          # the tests' usual clicker is on the team
ec.JIRA_USER_IDS = frozenset(ec.JIRA_USER_IDS | {"U0ADA0001"})          # and may create Jira tickets

NOW = "2026-11-20T15:41:00-08:00"
MASTER, RECIPE = "j-TestJob1-abcdef-CD", "70000001"
CHANNEL, TS = "C0123ABCD", "1700000000.000100"
REPLY_TS = "1700000099.000300"                                              # a reply the step posts in the thread


class FakeClock(object):
    """The wait loop's clock: nap() moves it, nothing really sleeps."""
    t = 1000.0

    @classmethod
    def now(cls):
        return cls.t

    @classmethod
    def nap(cls, seconds):
        cls.t += seconds
        cls.naps.append(seconds)
    naps = []


ec.clock, ec.nap = FakeClock.now, FakeClock.nap


class World(object):
    """The error log table, the Workato API and Slack, in one fake."""

    def __init__(self, stored=None, repeat_error=None, repeat=None, slack_fail=(), no_columns=False, no_user=False, fail_table=False,
                 refuse=None, post_error=None, job_status=None, job_status_error=None, history=None):
        self.refuse, self.post_error = refuse, post_error
        self.history = history                      # {ts: the message as Slack stores it}; None = the app has no history scope
        self.replies = {}                           # {parent ts: [the thread's messages]}; a thread not listed has no replies
        self.stored = dict(stored or {})
        self.repeat_error, self.repeat = repeat_error, repeat
        self.slack_fail, self.no_columns, self.no_user, self.fail_table = set(slack_fail), no_columns, no_user, fail_table
        self.job_status, self.job_status_error = job_status, job_status_error
        self.calls, self.writes, self.slack, self.repeats = [], [], [], []

    def __call__(self, method, url, headers, payload=None, timeout=12):
        self.calls.append((method, url, payload))
        if url.startswith(ec.SLACK_API):
            name = url[len(ec.SLACK_API):].split("?")[0]
            if name == "users.info":
                if self.no_user:
                    return {"ok": False, "error": "missing_scope"}, None
                uid = url.rsplit("user=", 1)[1]
                return {"ok": True, "user": {"id": uid, "name": uid.lower(), "profile": {
                    "real_name": "Ada Lovelace" if uid == "U0ADA0001" else "Grace Hopper",
                    "email": ("ada" if uid == "U0ADA0001" else "grace") + "@example.com"}}}, None
            if name == "conversations.history":
                self.slack.append((name, None))
                if self.history is None:
                    return {"ok": False, "error": "missing_scope"}, None
                ts = url.split("latest=")[1].split("&")[0]
                return {"ok": True, "messages": [self.history[ts]] if ts in self.history else []}, None
            if name == "conversations.replies":
                self.slack.append((name, None))
                if self.history is None:
                    return {"ok": False, "error": "missing_scope"}, None
                ts = url.split("ts=")[1].split("&")[0]
                return {"ok": True, "messages": [self.history.get(ts, {"ts": ts})] + self.replies.get(ts, [])}, None
            if name == "chat.getPermalink":
                return {"ok": True, "permalink": "https://x.slack.com/archives/C0123ABCD/p1700000000000100"}, None
            self.slack.append((name, payload))
            if name == "chat.postMessage" and payload and "unfurl_media" in payload:      # an alert post (a click's reply has none)
                if self.post_error:
                    return {"ok": False, "error": self.post_error}, None
                pointers = self.refuse(payload) if self.refuse else None
                if pointers:
                    return {"ok": False, "error": "invalid_blocks", "response_metadata": {"messages": pointers}}, None
                return {"ok": True, "ts": TS, "channel": payload["channel"]}, None
            if name in self.slack_fail:
                return {"ok": False, "error": "invalid_blocks", "response_metadata": {"messages": ["bad [json-pointer:/blocks/2]"]}}, None
            if name == "chat.postMessage" and (payload or {}).get("thread_ts"):          # a reply in the thread has a ts of its own
                return {"ok": True, "ts": REPLY_TS}, None
            return {"ok": True, "ts": TS}, None
        if "/jobs/" in url and method == "GET":
            if self.job_status_error:
                return None, self.job_status_error
            return (self.job_status if self.job_status is not None else {"status": "running"}), None
        if url.endswith("/repeat_jobs"):
            self.repeats.append((url, payload))
            if self.repeat_error:
                return None, "www.workato.com 500: " + self.repeat_error
            return self.repeat or {"results": [{"status": "enqueued", "job": {"id": "j-NewRun-9"}}],
                                   "summary": {"total_enqueued": 1}}, None
        if "data-tables" in url:
            if self.fail_table:
                return None, "data-tables.workato.com 500: down"
            if method == "POST" and url.endswith("/query"):
                where = payload["where"]
                column, cond = next(iter(where.items()))
                hits = [(rid, doc) for rid, doc in self.stored.items() if doc.get(column) == cond["$eq"]]
                names = sorted({k for _, doc in hits for k in doc})
                return {"schema": [[{"name": "$record_id"}, {"name": "$created_at"}], [{"name": n} for n in names]],
                        "data": [[[rid, "x"], [doc.get(n) for n in names]] for rid, doc in hits]}, None
            document = (payload or {}).get("document", {})
            if self.no_columns and set(document) & set(ec.TRACK_COLUMNS.values()):
                return None, "data-tables.workato.com 422: unknown column"
            if method == "POST" and url.endswith("/records"):
                rid = "rec-{}".format(len(self.stored) + 1)
                self.stored[rid] = dict(document)
                self.writes.append(("POST", rid, dict(document)))
                return {"data": {"record_id": rid, "document": []}}, None
            if method == "PUT":
                rid = url.rsplit("/", 1)[1]
                self.stored.setdefault(rid, {}).update(document)
                self.writes.append(("PUT", rid, dict(document)))
                return {"data": {"record_id": rid, "document": []}}, None
        return None, "unexpected url " + url

    def slack_calls(self, name):
        return [p for n, p in self.slack if n == name]


def button_value(**extra):
    value = {"v": 1, "m": MASTER, "r": RECIPE, "j": MASTER, "n": "Lead Sync - RealTime", "e": "Production", "p": "High", "s": "260e58db"}
    value.update(extra)
    return json.dumps(value, separators=(",", ":"))


def message_blocks(extra_status=None):
    """An alert as Slack hands it back in a click, trimmed to what a click needs to see."""
    return [
        {"type": "header", "block_id": "en_title_1", "text": {"type": "plain_text", "text": "High · Lead Sync - RealTime"}},
        {"type": "context", "block_id": ec.STATUS_BLOCK_ID, "elements": [{"type": "mrkdwn", "text": extra_status or "🆕 *Open*  ·  nobody has picked this up yet"}]},
        {"type": "actions", "block_id": "en_links_1", "elements": [
            {"type": "button", "action_id": "error_link_1", "text": {"type": "plain_text", "text": "View job"}, "url": "https://x"}]},
        {"type": "actions", "block_id": "{}|{}|{}".format(ec.ACTIONS_BLOCK_ID, MASTER, RECIPE), "elements": [
            {"type": "button", "action_id": ec.ACT_REPROCESS, "text": {"type": "plain_text", "text": "Reprocess"}, "value": button_value()},
            {"type": "button", "action_id": ec.ACT_ACK, "text": {"type": "plain_text", "text": "Acknowledge"}, "value": button_value()},
            {"type": "button", "action_id": ec.ACT_RESOLVE, "text": {"type": "plain_text", "text": "Resolve"}, "value": button_value()},
            {"type": "users_select", "action_id": ec.ACT_ASSIGN, "placeholder": {"type": "plain_text", "text": "Assign"}}]},
    ]


def payload(action_id=ec.ACT_REPROCESS, value=None, user="U0ADA0001", blocks=None, attachments=None, **action):
    act = {"action_id": action_id, "block_id": "{}|{}|{}".format(ec.ACTIONS_BLOCK_ID, MASTER, RECIPE), "type": "button",
           "value": button_value() if value is None else value}
    act.update(action)
    message = {"ts": TS, "text": "High | Failure in Lead Sync"}
    if attachments is not None:
        message["attachments"] = attachments
    else:
        message["blocks"] = blocks if blocks is not None else message_blocks()
    return {"type": "block_actions", "user": {"id": user, "name": user.lower()}, "channel": {"id": CHANNEL},
            "container": {"message_ts": TS, "channel_id": CHANNEL}, "message": message, "actions": [act]}


def stored_row(**extra):
    row = {"Master Job ID": MASTER, "Job Id": MASTER, "Recipie Id": RECIPE, "Recipe Name": "Lead Sync - RealTime",
           "Status": "Notified", "Reprocess Count": 0, "Reprocess_Flag": False, "Slack Message TS": TS}
    row.update(extra)
    return {"rec-1": row}


class Patched(unittest.TestCase):
    def click(self, pl=None, world=None, **extra):
        world = world or World(stored=stored_row())
        data = {"payload": json.dumps(pl if pl is not None else payload()), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW,
                "check_wait": "0"}                       # the tests of the old behaviour: one check per click (the loop has its own class)
        data.update(extra)
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main(data)
        finally:
            ec.http_json = original
        return out, world


# The columns Error Notification - TBL had before the tracking columns (read from the live table on 2026-11-20).
OLD_COLUMNS = {"Date", "Reprocess_Flag", "Status", "Reprocess Count", "Error TimeStamp", "Recipe Name", "Error Message", "Frequency",
               "Error Limit", "Recipie Id", "Master Job ID", "Job URL", "Job Id", "Email", "Source System", "Source Object",
               "Target System", "Target Object", "Error File Path", "Error File Sharable URL", "Sharable Link Expires on"}
AUTO_ACTOR = "error_notification (auto)"


class TestActionContract(unittest.TestCase):
    def test_every_action_that_does_something_starts_with_the_one_prefix(self):
        self.assertEqual(ec.ACTION_PREFIX, "error_notification_")
        for action_id, name in ec.ACTIONS.items():
            self.assertEqual(action_id, ec.ACTION_PREFIX + name)

    def test_links_and_facts_do_not_start_with_it(self):
        # so the trigger filter (action_id starts with the prefix) never lets a click on them run the recipe
        self.assertFalse(ec.INFO_PREFIX.startswith(ec.ACTION_PREFIX))
        self.assertFalse(ec.LINK_PREFIX.startswith(ec.ACTION_PREFIX))
        self.assertFalse(ec.INFO_PREFIX.startswith(ec.LINK_PREFIX) or ec.LINK_PREFIX.startswith(ec.INFO_PREFIX))

    def test_the_block_ids_the_status_line_and_the_buttons_use(self):
        self.assertEqual((ec.STATUS_BLOCK_ID, ec.ACTIONS_BLOCK_ID), ("error_notification_status", "error_notification_actions"))
        self.assertEqual(ec.job_from_block_id("error_notification_actions|j-1|123"), ("j-1", "123"))
        self.assertEqual(ec.job_from_block_id("en_links_1"), ("", ""))

    def test_there_are_26_new_columns_none_of_them_old(self):
        self.assertEqual(len(ec.TRACK_COLUMNS), 26)
        self.assertEqual(len(set(ec.TRACK_COLUMNS.values())), 26)
        self.assertFalse(OLD_COLUMNS & set(ec.TRACK_COLUMNS.values()))

    def test_the_old_columns_this_step_uses_exist_in_the_table(self):
        self.assertTrue(set(ec.BASE_COLUMNS.values()) <= OLD_COLUMNS)

    def test_the_date_columns_are_columns(self):
        self.assertTrue(ec.TRACK_DATE_KEYS <= set(ec.TRACK_COLUMNS))

    def test_what_a_button_carries_is_read_back(self):
        value = json.dumps({"v": 1, "m": MASTER, "r": RECIPE, "j": MASTER, "n": "Lead Sync - RealTime", "e": "Production",
                            "p": "High", "s": "260e58db", "d": "tbl-1"})
        job = ec.job_context(ec.parse_click({"payload": json.dumps(payload(value=value))}))
        self.assertEqual((job["master"], job["recipe_id"], job["recipe_name"], job["table"]), (MASTER, RECIPE, "Lead Sync - RealTime", "tbl-1"))


class TestRouting(Patched):
    def test_a_link_button_is_a_no_op(self):
        out, world = self.click(payload(action_id="error_link_1", value=""))
        self.assertEqual((out["ok"], out["action"], out["handled"]), (True, "noop", False))
        self.assertFalse(world.calls)

    def test_a_fact_button_is_a_no_op(self):
        out, world = self.click(payload(action_id="error_info_3", value="info"))
        self.assertEqual(out["action"], "noop")
        self.assertFalse(world.calls)

    def test_an_action_that_is_not_ours_is_ignored(self):
        out, world = self.click(payload(action_id="genie_feedback"))
        self.assertEqual((out["ok"], out["action"]), (True, "ignored"))
        self.assertFalse(world.calls)

    def test_an_unknown_action_with_our_prefix(self):
        out, world = self.click(payload(action_id="error_notification_selfdestruct"))
        self.assertEqual((out["ok"], out["action"]), (True, "unknown"))
        self.assertFalse(world.calls)

    def test_the_payload_may_come_form_encoded(self):
        import urllib.parse
        raw = "payload=" + urllib.parse.quote(json.dumps(payload(action_id=ec.ACT_ACK)))
        out, _ = self.click(pl=None, **{"payload": raw})
        self.assertEqual(out["action"], "acknowledge")

    def test_the_payload_may_be_an_object(self):
        out, _ = self.click(pl=None, **{"payload": payload(action_id=ec.ACT_ACK)})
        self.assertEqual(out["action"], "acknowledge")

    def test_plain_inputs_win_over_the_payload(self):
        out, _ = self.click(payload(action_id=ec.ACT_ACK), action_id=ec.ACT_RESOLVE)
        self.assertEqual(out["action"], "resolve")

    def test_inputs_alone_are_enough(self):
        out, world = self.click(pl={}, **{"payload": "", "action_id": ec.ACT_ACK, "value": button_value(), "user_id": "U0ADA0001",
                                           "channel": CHANNEL, "message_ts": TS})
        self.assertEqual((out["ok"], out["action"], out["user_name"]), (True, "acknowledge", "Ada Lovelace"))

    def test_nothing_at_all(self):
        out, world = self.click(pl={}, **{"payload": ""})
        self.assertFalse(out["ok"])
        self.assertIn("nothing to do", out["error"])
        self.assertEqual((out["mode"], world.calls), ("", []))

    def test_an_empty_payload_with_an_action_is_still_a_click(self):
        out, _ = self.click(pl={}, **{"payload": "", "action_id": "genie_feedback"})
        self.assertEqual((out["mode"], out["action"], out["ok"]), ("click", "ignored", True))


class TestJob(Patched):
    def test_from_the_button_value(self):
        job = ec.job_context(ec.parse_click({"payload": json.dumps(payload())}))
        self.assertEqual((job["master"], job["recipe_id"], job["environment"], job["priority"]), (MASTER, RECIPE, "Production", "High"))

    def test_a_users_select_has_no_value_so_the_block_id_says(self):
        pl = payload(action_id=ec.ACT_ASSIGN, value="", type="users_select", selected_user="U0GRACE02")
        job = ec.job_context(ec.parse_click({"payload": json.dumps(pl)}))
        self.assertEqual((job["master"], job["recipe_id"]), (MASTER, RECIPE))

    def test_failing_both_the_message_is_searched(self):
        pl = payload(action_id=ec.ACT_FEEDBACK, value="positive", block_id="en_feedback_1")
        job = ec.job_context(ec.parse_click({"payload": json.dumps(pl)}))
        self.assertEqual(job["master"], MASTER)

    def test_failing_all_three_the_error_log_is_searched_by_message_ts(self):
        pl = payload(action_id=ec.ACT_FEEDBACK, value="positive", block_id="en_feedback_1", blocks=[
            {"type": "context", "block_id": "en_feedback_1", "elements": [{"type": "mrkdwn", "text": "x"}]}])
        out, world = self.click(pl)
        self.assertEqual((out["ok"], out["master_job_id"], out["feedback"]), (True, MASTER, "positive"))
        self.assertEqual(world.writes[0][1], "rec-1")

    def test_a_click_that_names_no_job_does_nothing(self):
        pl = payload(value="", block_id="x", blocks=[])
        out, world = self.click(pl, world=World())
        self.assertEqual((out["refused"], world.repeats), ("no job", []))
        self.assertTrue(out["ok"])


class TestReprocess(Patched):
    def test_a_confirmed_click_repeats_the_job(self):
        out, world = self.click()
        self.assertEqual(len(world.repeats), 1)
        url, body = world.repeats[0]
        self.assertTrue(url.endswith("/recipes/{}/repeat_jobs".format(RECIPE)))
        self.assertEqual(body, {"job_ids": [MASTER]})
        self.assertEqual((out["ok"], out["action"], out["reprocess_enqueued"], out["reprocess_job_id"], out["error"]),
                         (True, "reprocess", True, "j-NewRun-9", ""))
        self.assertEqual(out["result"], "Reprocess queued as job j-NewRun-9")

    def test_who_when_and_which_job_are_written_down(self):
        out, world = self.click()
        row = world.stored["rec-1"]
        self.assertEqual((row["Reprocessed By"], row["Reprocessed By Slack ID"], row["Reprocessed By Email"]),
                         ("Ada Lovelace", "U0ADA0001", "ada@example.com"))
        self.assertTrue(row["Reprocessed At"].startswith("2026-11-20T15:41"))
        self.assertEqual((row["Reprocess Job ID"], row["Reprocess Source"], row["Reprocess Result"]), ("j-NewRun-9", "Slack button", "enqueued"))
        self.assertEqual((row["Last Action"], row["Last Action By"], row["Last Action Result"]), ("Reprocess", "Ada Lovelace", "queued as job j-NewRun-9"))
        self.assertIn("Ada Lovelace (U0ADA0001) | Reprocess | queued as job j-NewRun-9", row["Action Log"])
        self.assertEqual(out["row_action"], "updated")

    def test_the_old_columns_the_old_recipes_use_are_kept_in_step(self):
        _, world = self.click()
        row = world.stored["rec-1"]
        self.assertEqual((row["Status"], row["Reprocess Count"], row["Reprocess_Flag"]), ("Reprocessed", 1, False))

    def test_the_count_goes_up_from_what_is_stored(self):
        _, world = self.click(world=World(stored=stored_row(**{"Reprocess Count": 1})))
        self.assertEqual(world.stored["rec-1"]["Reprocess Count"], 2)

    def test_the_status_line_and_the_buttons_change(self):
        out, world = self.click()
        update = world.slack_calls("chat.update")[0]
        self.assertEqual((update["channel"], update["ts"]), (CHANNEL, TS))
        status = [b for b in update["blocks"] if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        text = status["elements"][0]["text"]
        self.assertIn("♻️ *Reprocess queued* by <@U0ADA0001>", text)
        self.assertIn("job `j-NewRun-9`", text)
        self.assertIn("<!date^", text)
        self.assertNotIn("🆕", text)
        actions = [b for b in update["blocks"] if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)][0]
        ids = [e["action_id"] for e in actions["elements"]]
        self.assertNotIn(ec.ACT_REPROCESS, ids)
        self.assertIn(ec.ACT_RESOLVE, ids)
        self.assertTrue(out["message_updated"])

    def test_the_link_buttons_are_left_alone(self):
        _, world = self.click()
        update = world.slack_calls("chat.update")[0]
        self.assertIn("error_link_1", [e["action_id"] for b in update["blocks"] if b["type"] == "actions" for e in b["elements"]])

    def test_a_reply_in_the_thread_carries_a_check_status_button(self):
        out, world = self.click()
        reply = world.slack_calls("chat.postMessage")[0]
        self.assertEqual((reply["channel"], reply["thread_ts"]), (CHANNEL, TS))
        self.assertIn("j-NewRun-9", reply["text"])
        block = reply["blocks"][0]
        self.assertEqual(block["block_id"], ec.CHECK_BLOCK_ID)
        self.assertIn("In progress", block["text"]["text"])
        self.assertIs(block["expand"], True)                 # never folded behind "Show more"
        button = block["accessory"]
        self.assertEqual((button["action_id"], button["text"]["text"]), (ec.ACT_CHECK, "🔄 Check status"))
        value = json.loads(button["value"])
        self.assertEqual((value["m"], value["r"], value["j"]), (MASTER, RECIPE, "j-NewRun-9"))
        self.assertTrue(out["thread_posted"])

    def test_the_check_reply_says_who_reprocessed_and_the_button_carries_them(self):
        out, world = self.click()
        reply = world.slack_calls("chat.postMessage")[0]
        self.assertIn("Reprocessed by *Ada Lovelace*", reply["blocks"][1]["elements"][0]["text"])
        self.assertNotIn("Reprocessed by", reply["blocks"][0]["text"]["text"])          # not in the main block: it is the grey line at the end
        self.assertEqual(reply["blocks"][1]["elements"][0]["text"], "Reprocessed by *Ada Lovelace*")
        self.assertEqual(reply["blocks"][1]["block_id"], ec.CHECK_CONTEXT_ID)
        value = json.loads(reply["blocks"][0]["accessory"]["value"])
        self.assertEqual((value["u"], value["un"]), ("U0ADA0001", "Ada Lovelace"))
        self.assertLessEqual(len(reply["blocks"][0]["accessory"]["value"]), 2000)

    def test_without_a_new_job_id_the_thread_reply_is_plain_text(self):
        repeat = {"results": [{"status": "enqueued", "job": {}}], "summary": {"total_enqueued": 1}}
        out, world = self.click(world=World(stored=stored_row(), repeat=repeat))
        reply = world.slack_calls("chat.postMessage")[0]
        self.assertNotIn("blocks", reply)
        self.assertIn("Ada Lovelace reprocessed this job", reply["text"])

    def test_the_message_edit_and_the_reply_can_be_switched_off(self):
        out, world = self.click(update_message="no", thread_reply="no")
        self.assertFalse(world.slack)
        self.assertTrue(out["ok"] and out["reprocess_enqueued"])

    def test_a_second_click_within_the_cooldown_is_refused(self):
        when = (datetime.fromisoformat(NOW) - timedelta(minutes=3)).isoformat()
        world = World(stored=stored_row(**{"Reprocessed At": when, "Reprocessed By": "Grace Hopper", "Reprocess Job ID": "j-Old-1", "Reprocess Count": 1}))
        out, world = self.click(world=world)
        self.assertEqual((out["refused"], world.repeats), ("cooldown", []))
        self.assertIn("3 min ago by Grace Hopper (job j-Old-1)", out["result"])
        self.assertEqual(world.writes, [])
        whisper = world.slack_calls("chat.postEphemeral")[0]
        self.assertEqual((whisper["user"], whisper["channel"]), ("U0ADA0001", CHANNEL))
        self.assertTrue(out["private_message_sent"])
        self.assertFalse(world.slack_calls("chat.update"))                  # the message is not touched by a refusal

    def test_after_the_cooldown_it_goes_through(self):
        when = (datetime.fromisoformat(NOW) - timedelta(minutes=30)).isoformat()
        out, world = self.click(world=World(stored=stored_row(**{"Reprocessed At": when, "Reprocess Count": 1})))
        self.assertTrue(out["reprocess_enqueued"])

    def test_someone_else_just_reprocessed_it(self):
        when = (datetime.fromisoformat(NOW) - timedelta(minutes=2)).isoformat()
        out, world = self.click(world=World(stored=stored_row(**{"Reprocessed At": when, "Reprocessed By": AUTO_ACTOR})))
        self.assertEqual(out["refused"], "cooldown")
        self.assertIn(AUTO_ACTOR, out["result"])

    def test_the_cooldown_can_be_turned_off(self):
        when = (datetime.fromisoformat(NOW) - timedelta(minutes=1)).isoformat()
        out, _ = self.click(world=World(stored=stored_row(**{"Reprocessed At": when})), cooldown_minutes=0)
        self.assertTrue(out["reprocess_enqueued"])

    def test_the_limit_on_reprocesses(self):
        out, world = self.click(world=World(stored=stored_row(**{"Reprocess Count": 3})))
        self.assertEqual((out["refused"], world.repeats), ("max reprocess", []))
        out, world = self.click(world=World(stored=stored_row(**{"Reprocess Count": 3})), max_reprocess=5)
        self.assertTrue(out["reprocess_enqueued"])

    def test_there_are_no_guards_in_development(self):
        when = (datetime.fromisoformat(NOW) - timedelta(minutes=1)).isoformat()
        for env, enqueued in (("Development", True), ("development", True), ("Production", False), ("", False)):
            pl = payload(value=button_value(e=env))
            out, world = self.click(pl, world=World(stored=stored_row(**{"Reprocess Count": 9})))                  # over the limit
            self.assertEqual(out["reprocess_enqueued"], enqueued, env)
            self.assertEqual(out["refused"], "" if enqueued else "max reprocess", env)
            out, world = self.click(pl, world=World(stored=stored_row(**{"Reprocessed At": when})))                # a minute ago
            self.assertEqual(out["reprocess_enqueued"], enqueued, env)
            self.assertEqual(out["refused"], "" if enqueued else "cooldown", env)

    def test_in_development_two_reprocesses_in_a_row_both_go(self):
        world = World(stored=stored_row())
        pl = payload(value=button_value(e="Development"))
        for _ in range(5):
            out, world = self.click(pl, world=world)
            self.assertTrue(out["reprocess_enqueued"])
        self.assertEqual(len(world.repeats), 5)

    def test_the_team_may_always_reprocess_and_others_only_when_listed(self):
        out, world = self.click(payload(user=STRANGER))
        self.assertEqual((out["refused"], world.repeats), ("not allowed", []))
        out, world = self.click(payload(user=STRANGER), allowed_user_ids="u0stranger9")             # old plain list: every channel
        self.assertTrue(out["reprocess_enqueued"])
        out, world = self.click(payload(user="U029BCDA22K"), allowed_user_ids="U0GRACE02")
        self.assertTrue(out["reprocess_enqueued"])
        for team in ("U029BCDA22K", "U038ZCDAY6P", "U05KF0K2NP4", "U05NQAA7NP6"):
            self.assertIn(team, ec.TEAM_USER_IDS)

    def test_allowed_user_ids_is_a_json_object_per_channel(self):
        channel = payload()["channel"]["id"]
        other = '{"CELSEWHERE": "%s", "%s": ["U0GRACE02", "U0OTHER03"]}' % (STRANGER, channel)
        out, world = self.click(payload(user=STRANGER), allowed_user_ids=other)                    # listed for another channel only
        self.assertEqual(out["refused"], "not allowed")
        out, world = self.click(payload(user="U0GRACE02"), allowed_user_ids=other)
        self.assertTrue(out["reprocess_enqueued"])
        out, world = self.click(payload(user=STRANGER), allowed_user_ids='{"*": "%s"}' % STRANGER)
        self.assertTrue(out["reprocess_enqueued"])
        out, world = self.click(payload(user=STRANGER), allowed_user_ids="{not json")               # unreadable: read as a plain list
        self.assertEqual(out["refused"], "not allowed")

    def popup_payload(self, user="U0ADA0001"):
        pl = payload(user=user)
        pl["trigger_id"] = "trig-123.456"
        return pl

    def test_someone_not_allowed_gets_a_popup_with_an_okay_button(self):
        out, world = self.click(self.popup_payload(STRANGER), allowed_user_ids="U0GRACE02, U0OTHER03")
        self.assertEqual((out["refused"], out["ok"], world.repeats), ("not allowed", True, []))
        opened = world.slack_calls("views.open")
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0]["trigger_id"], "trig-123.456")
        view = opened[0]["view"]
        self.assertEqual((view["type"], view["close"]["text"]), ("modal", "Okay"))
        self.assertNotIn("submit", view)
        self.assertEqual(view["blocks"][0]["text"]["text"], "Sorry, you do not have privilege to reprocess this job.")
        self.assertEqual(world.slack_calls("chat.postEphemeral"), [])           # the pop-up replaces the private message
        self.assertEqual(world.slack_calls("chat.update"), [])                  # the alert is left alone, the buttons stay

    def test_the_popup_is_opened_before_any_slow_lookup(self):
        out, world = self.click(self.popup_payload(STRANGER), allowed_user_ids="U0GRACE02")
        urls = [c[1] for c in world.calls]
        self.assertTrue(urls[0].endswith("views.open"), urls)
        self.assertFalse([u for u in urls if "users.info" in u or "data-tables" in u])
        self.assertEqual(world.writes, [])                                      # a refusal writes nothing to the error log

    def test_without_a_trigger_id_or_when_the_popup_fails_it_is_a_private_message(self):
        out, world = self.click(payload(user=STRANGER), allowed_user_ids="U0GRACE02")   # no trigger_id in this payload
        self.assertEqual(world.slack_calls("views.open"), [])
        self.assertEqual(world.slack_calls("chat.postEphemeral")[0]["text"], "Sorry, you do not have privilege to reprocess this job.")
        out, world = self.click(self.popup_payload(STRANGER), world=World(stored=stored_row(), slack_fail={"views.open"}),
                                allowed_user_ids="U0GRACE02")
        self.assertEqual(len(world.slack_calls("chat.postEphemeral")), 1)
        self.assertEqual((out["refused"], out["ok"]), ("not allowed", True))
        self.assertTrue([w for w in out["warnings"] if "pop-up not opened" in w])

    def test_an_allowed_person_gets_no_popup(self):
        out, world = self.click(self.popup_payload(), allowed_user_ids="U0ADA0001")
        self.assertTrue(out["reprocess_enqueued"])
        self.assertEqual(world.slack_calls("views.open"), [])

    def test_without_a_workato_token_nothing_is_reprocessed(self):
        out, world = self.click(workato_api_token="")
        self.assertEqual((out["refused"], world.repeats), ("no workato_api_token", []))

    def test_a_failed_repeat_is_reported_and_leaves_the_old_columns_alone(self):
        out, world = self.click(world=World(stored=stored_row(), repeat_error="boom"))
        self.assertFalse(out["ok"])
        self.assertIn("boom", out["error"])
        self.assertEqual((out["reprocess_attempted"], out["reprocess_enqueued"]), (True, False))
        row = world.stored["rec-1"]
        self.assertEqual((row["Status"], row["Reprocess Count"]), ("Notified", 0))        # nothing was reprocessed
        self.assertEqual((row["Reprocess Result"], row["Last Action"]), ("failed", "Reprocess"))
        self.assertIn("boom", row["Reprocess Error"])
        self.assertIn("failed", row["Action Log"])
        self.assertNotIn("Reprocessed By", row)                                            # nobody reprocessed it
        update = world.slack_calls("chat.update")[0]
        actions = [b for b in update["blocks"] if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)][0]
        self.assertIn(ec.ACT_REPROCESS, [e["action_id"] for e in actions["elements"]])      # the button stays: try again
        self.assertIn("Reprocess failed", update["blocks"][1]["elements"][0]["text"])
        self.assertTrue(out["private_message_sent"])

    def test_workato_saying_no_is_a_failure_too(self):
        refused = {"results": [{"status": "failed", "error": "job not repeatable"}], "summary": {"total_enqueued": 0, "total_failed": 1}}
        out, world = self.click(world=World(stored=stored_row(), repeat=refused))
        self.assertFalse(out["reprocess_enqueued"])
        self.assertIn("job not repeatable", out["reprocess_error"])

    def test_a_job_without_a_row_gets_one(self):
        out, world = self.click(world=World())
        self.assertEqual((out["row_action"], world.writes[0][0]), ("inserted", "POST"))
        row = world.stored["rec-1"]
        self.assertEqual((row["Master Job ID"], row["Recipie Id"], row["Recipe Name"], row["Status"]), (MASTER, RECIPE, "Lead Sync - RealTime", "Reprocessed"))
        self.assertEqual(row["Date"], "2026-11-20")

    def test_the_action_log_keeps_what_was_there(self):
        old = "2026-11-19T10:00:00-08:00 | Dev One (U1) | Acknowledge | acknowledged"
        _, world = self.click(world=World(stored=stored_row(**{"Action Log": old})))
        log = world.stored["rec-1"]["Action Log"].splitlines()
        self.assertEqual(log[0], old)
        self.assertIn("Reprocess", log[-1])

    def test_a_table_that_cannot_be_written_does_not_undo_the_reprocess(self):
        out, world = self.click(world=World(stored=stored_row(), fail_table=True))
        self.assertTrue(out["reprocess_enqueued"])
        self.assertTrue(any("error log" in w for w in out["warnings"]))
        self.assertTrue(world.repeats)

    def test_the_users_name_falls_back_to_the_payload(self):
        out, world = self.click(world=World(stored=stored_row(), no_user=True))
        self.assertEqual(out["user_name"], "u0ada0001")
        self.assertEqual(world.stored["rec-1"]["Reprocessed By Slack ID"], "U0ADA0001")
        self.assertTrue(any("user not looked up" in w for w in out["warnings"]))


def check_value(**extra):
    value = {"v": 1, "m": MASTER, "r": RECIPE, "j": "j-NewRun-9", "t": NOW, "u": "U0ADA0001", "un": "Ada Lovelace"}
    value.update(extra)
    return json.dumps(value, separators=(",", ":"))


def check_block(value=None, with_button=True, text="⏳ *In progress* · job `j-NewRun-9`"):
    block = {"type": "section", "block_id": ec.CHECK_BLOCK_ID, "text": {"type": "mrkdwn", "text": text}}
    if with_button:
        block["accessory"] = {"type": "button", "action_id": ec.ACT_CHECK,
                              "text": {"type": "plain_text", "text": "🔄 Check status"},
                              "value": value if value is not None else check_value()}
    return block


def check_payload(value=None, **extra):
    return payload(action_id=ec.ACT_CHECK, value=value if value is not None else check_value(),
                   blocks=[check_block(value if value is not None else check_value())], **extra)


class TestCheck(Patched):
    """The 'Check status' button a successful reprocess posts in the thread."""

    def check(self, world=None, value=None, **extra):
        return self.click(check_payload(value), world=world or World(stored=stored_row()), **extra)

    def test_still_running_relabels_the_button(self):
        out, world = self.check(world=World(stored=stored_row(), job_status={"status": "running"}))
        self.assertEqual((out["ok"], out["action"], out["check_result"], out["result"]), (True, "check", "running", "still running"))
        update = world.slack_calls("chat.update")[0]
        block = update["blocks"][0]
        self.assertEqual(block["block_id"], ec.CHECK_BLOCK_ID)
        self.assertIn("Still running", block["text"]["text"])
        self.assertEqual(block["accessory"]["text"]["text"], "🔄 Check again")
        self.assertEqual(json.loads(block["accessory"]["value"]), json.loads(check_value()))   # the same job, for the next click
        self.assertFalse(world.slack_calls("chat.postMessage"))                                 # nothing new in the thread yet

    def test_completed_closes_the_button_and_logs_it(self):
        out, world = self.check(world=World(stored=stored_row(), job_status={"status": "succeeded", "completed_at": "2026-11-20T16:00:00Z"}))
        self.assertEqual((out["check_result"], out["result"]), ("completed", "completed"))
        update = world.slack_calls("chat.update")[0]
        block = update["blocks"][0]
        self.assertIn("The job finished", block["text"]["text"])
        self.assertIn("No error has been reported for it so far", block["text"]["text"])               # not "Completed": a finished job is not a resolved error
        self.assertNotIn("accessory", block)
        self.assertFalse(world.slack_calls("chat.postMessage"))
        row = world.stored["rec-1"]
        self.assertEqual((row["Reprocess Result"], row["Last Action"]), ("completed", "Check"))

    def test_failed_again_brings_the_error_back_and_closes_the_button(self):
        fake = World(stored=stored_row(Status="Failed Again", **{"Error TimeStamp": "2026-11-20T16:05:00-08:00",
                                                                  "Error Message": "INVALID_SESSION_ID: Salesforce sign-in failed"}),
                    job_status={"status": "failed", "completed_at": "2026-11-20T16:06:00Z"})
        out, world = self.check(world=fake)
        self.assertEqual((out["check_result"], out["result"]), ("failed_again", "failed again"))
        update = world.slack_calls("chat.update")[0]
        self.assertIn("Failed again", update["blocks"][0]["text"]["text"])
        self.assertNotIn("accessory", update["blocks"][0])
        reply = world.slack_calls("chat.postMessage")[0]
        self.assertEqual(reply["thread_ts"], TS)
        self.assertIn("failed again", reply["text"])
        self.assertIn("INVALID_SESSION_ID: Salesforce sign-in failed", reply["text"])
        row = world.stored["rec-1"]
        self.assertEqual(row["Reprocess Result"], "failed_again")

    def test_every_check_names_the_person_who_reprocessed_not_the_one_checking(self):
        # Grace clicks Check status on a reprocess Ada started: the thread still says Ada
        for status, expected in (({"status": "running"}, "Still running"),
                                 ({"status": "succeeded", "completed_at": "2026-11-20T16:00:00Z"}, "The job finished")):
            pl = check_payload(user="U0GRACE02")
            out, world = self.click(pl, world=World(stored=stored_row(), job_status=status))
            blocks = world.slack_calls("chat.update")[0]["blocks"]
            self.assertIn(expected, blocks[0]["text"]["text"])
            text = blocks[1]["elements"][0]["text"]                                   # the grey line under the main one
            self.assertEqual(blocks[1]["type"], "context")
            self.assertIn("Reprocessed by *Ada Lovelace*", text)
            self.assertNotIn("Grace", text + blocks[0]["text"]["text"])

    def test_a_failed_again_check_names_them_once_in_the_grey_line_not_in_the_error_message(self):
        fake = World(stored=stored_row(Status="Failed Again", **{"Error Message": "boom"}),
                    job_status={"status": "failed", "completed_at": "2026-11-20T16:06:00Z"})
        out, world = self.check(world=fake)
        self.assertIn("Reprocessed by *Ada Lovelace*", world.slack_calls("chat.update")[0]["blocks"][1]["elements"][0]["text"])
        reply = world.slack_calls("chat.postMessage")[0]["text"]
        self.assertNotIn("Reprocessed by", reply)                                  # said once, in the grey line right above it (user, 2026-12-04)
        self.assertEqual(reply, "*The reprocessed job failed again*\n```boom```")

    def test_an_old_button_without_the_person_falls_back_to_the_error_log_row(self):
        value = json.dumps({"v": 1, "m": MASTER, "r": RECIPE, "j": "j-NewRun-9", "t": NOW}, separators=(",", ":"))
        world = World(stored=stored_row(**{"Reprocessed By": "Ada Lovelace", "Reprocessed By Slack ID": "U0ADA0001"}),
                      job_status={"status": "running"})
        out, world = self.check(world=world, value=value)
        self.assertIn("Reprocessed by *Ada Lovelace*", world.slack_calls("chat.update")[0]["blocks"][1]["elements"][0]["text"])

    def test_with_nobody_recorded_the_line_says_so(self):
        value = json.dumps({"v": 1, "m": MASTER, "r": RECIPE, "j": "j-NewRun-9", "t": NOW}, separators=(",", ":"))
        out, world = self.check(world=World(stored=stored_row(), job_status={"status": "running"}), value=value)
        self.assertIn("Reprocessed by someone (not recorded)", world.slack_calls("chat.update")[0]["blocks"][1]["elements"][0]["text"])
        by_id = json.dumps({"v": 1, "m": MASTER, "r": RECIPE, "j": "j-NewRun-9", "t": NOW, "u": "U0ADA0001"}, separators=(",", ":"))
        out, world = self.check(world=World(stored=stored_row(), job_status={"status": "running"}), value=by_id)
        self.assertIn("Reprocessed by <@U0ADA0001>", world.slack_calls("chat.update")[0]["blocks"][1]["elements"][0]["text"])

    def test_a_reply_posted_before_the_grey_line_existed_gets_one(self):
        out, world = self.check(world=World(stored=stored_row(), job_status={"status": "running"}))
        blocks = world.slack_calls("chat.update")[0]["blocks"]
        self.assertEqual([x["type"] for x in blocks], ["section", "context"])           # the fixture's reply had only the section
        self.assertEqual(blocks[1]["block_id"], ec.CHECK_CONTEXT_ID)

    def test_a_stale_failed_again_from_before_this_reprocess_reads_as_completed(self):
        fake = World(stored=stored_row(Status="Failed Again", **{"Error TimeStamp": "2026-11-19T10:00:00-08:00",
                                                                  "Error Message": "an older failure"}),
                    job_status={"status": "succeeded", "completed_at": "2026-11-20T16:00:00Z"})
        out, world = self.check(world=fake, value=check_value(t="2026-11-20T15:41:00-08:00"))
        self.assertEqual(out["check_result"], "completed")
        self.assertFalse(world.slack_calls("chat.postMessage"))

    def test_without_a_reprocessed_at_a_failed_again_row_is_still_trusted(self):
        fake = World(stored=stored_row(Status="Failed Again", **{"Error Message": "boom"}),
                    job_status={"status": "failed", "completed_at": "2026-11-20T16:00:00Z"})
        out, world = self.check(world=fake, value=check_value(t=""))
        self.assertEqual(out["check_result"], "failed_again")

    def test_without_a_job_id_in_the_button_it_is_refused(self):
        out, world = self.check(value=check_value(j=""))
        self.assertEqual((out["refused"], out["ok"]), ("no job", True))
        self.assertFalse([c for c in world.calls if "/jobs/" in c[1]])          # never asked Workato for a status

    def test_without_a_workato_token_it_is_refused(self):
        out, world = self.click(check_payload(), workato_api_token="")
        self.assertEqual(out["refused"], "no workato_api_token")

    def test_a_failed_check_call_is_only_a_warning_not_an_error(self):
        out, world = self.check(world=World(stored=stored_row(), job_status_error="www.workato.com 500: down"))
        self.assertTrue(out["ok"])
        self.assertIn("check failed", out["result"])
        self.assertFalse(world.slack_calls("chat.update"))
        self.assertTrue(world.slack_calls("chat.postEphemeral"))
        self.assertTrue(any("job status not read" in w for w in out["warnings"]))

    def test_the_action_id_is_wired_through_detect_mode_and_handlers(self):
        self.assertEqual(ec.ACTIONS[ec.ACT_CHECK], "check")
        self.assertIn("check", ec.HANDLERS)
        self.assertTrue(ec.ACT_CHECK.startswith(ec.ACTION_PREFIX))                 # the one trigger filter still catches it


class TestOtherActions(Patched):
    def test_acknowledge(self):
        out, world = self.click(payload(action_id=ec.ACT_ACK))
        row = world.stored["rec-1"]
        self.assertEqual((row["Acknowledged By"], row["Last Action"]), ("Ada Lovelace", "Acknowledge"))
        self.assertTrue(row["Acknowledged At"].startswith("2026-11-20T15:41"))
        text = world.slack_calls("chat.update")[0]["blocks"][1]["elements"][0]["text"]
        self.assertIn("🙋 <@U0ADA0001> *is looking into it*", text)
        self.assertEqual(row["Status"], "Notified")                                       # acknowledging does not change the old columns
        actions = [b for b in world.slack_calls("chat.update")[0]["blocks"] if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)][0]
        self.assertNotIn(ec.ACT_ACK, [e["action_id"] for e in actions["elements"]])
        self.assertIn(ec.ACT_REPROCESS, [e["action_id"] for e in actions["elements"]])

    def test_resolve_closes_the_buttons(self):
        out, world = self.click(payload(action_id=ec.ACT_RESOLVE))
        row = world.stored["rec-1"]
        self.assertEqual((row["Resolved By"], row["Last Action"]), ("Ada Lovelace", "Resolve"))
        update = world.slack_calls("chat.update")[0]
        self.assertFalse([b for b in update["blocks"] if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)])
        self.assertIn("✅ *Resolved*", update["blocks"][1]["elements"][0]["text"])

    def test_resolve_follows_the_allowed_list(self):
        out, world = self.click(payload(action_id=ec.ACT_RESOLVE, user=STRANGER), allowed_user_ids="U0GRACE02")
        self.assertEqual((out["refused"], world.writes), ("not allowed", []))

    def test_assign(self):
        pl = payload(action_id=ec.ACT_ASSIGN, value="", type="users_select", selected_user="U0GRACE02")
        out, world = self.click(pl)
        self.assertEqual(world.stored["rec-1"]["Assigned To"], "Grace Hopper (U0GRACE02)")
        reply = world.slack_calls("chat.postMessage")[0]["text"]
        self.assertIn("<@U0GRACE02>", reply)                                              # the assignee is tagged
        self.assertEqual(out["assigned_user_id"], "U0GRACE02")
        text = world.slack_calls("chat.update")[0]["blocks"][1]["elements"][0]["text"]
        self.assertIn("🙋 *Assigned to* <@U0GRACE02> by <@U0ADA0001>", text)

    def test_assign_without_a_person(self):
        out, world = self.click(payload(action_id=ec.ACT_ASSIGN, value="", type="users_select"))
        self.assertEqual(out["refused"], "no user")

    def test_feedback_is_logged_and_thanked_in_private(self):
        pl = payload(action_id=ec.ACT_FEEDBACK, value="negative", type="feedback_buttons")
        out, world = self.click(pl)
        row = world.stored["rec-1"]
        self.assertEqual(row["AI Feedback"], "negative")
        self.assertIn("AI feedback | negative", row["Action Log"])
        self.assertEqual(out["feedback"], "negative")
        self.assertTrue(world.slack_calls("chat.postEphemeral"))
        self.assertFalse(world.slack_calls("chat.update"))                                # the message is left alone
        self.assertNotIn("Last Action", row)                                              # feedback is not an action on the error

    def test_feedback_that_is_neither(self):
        out, _ = self.click(payload(action_id=ec.ACT_FEEDBACK, value="meh", type="feedback_buttons"))
        self.assertEqual(out["refused"], "bad feedback")


class TestMessage(unittest.TestCase):
    def blocks(self):
        return [dict(b) for b in message_blocks()]

    def test_lines_are_stacked_newest_first_without_the_open_line(self):
        self.assertEqual(ec.stacked("🆕 *Open*  ·  x", "new"), "new")
        self.assertEqual(ec.stacked("a\nb", "new"), "new\na\nb")
        self.assertEqual(len(ec.stacked("\n".join("l{}".format(i) for i in range(20)), "new").splitlines()), ec.STATUS_LINES)

    def test_patch_blocks(self):
        blocks = self.blocks()
        self.assertTrue(ec.patch_blocks(blocks, "line", {ec.ACT_REPROCESS}))
        self.assertEqual(ec.status_text(blocks), "line")
        actions = [b for b in blocks if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)][0]
        self.assertNotIn(ec.ACT_REPROCESS, [e["action_id"] for e in actions["elements"]])

    def test_an_emptied_actions_block_goes(self):
        blocks = self.blocks()
        ec.patch_blocks(blocks, "x", {ec.ACT_REPROCESS, ec.ACT_ACK, ec.ACT_RESOLVE, ec.ACT_ASSIGN})
        self.assertFalse([b for b in blocks if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)])

    def test_the_original_message_is_not_changed_in_place(self):
        message = payload()["message"]
        before = json.dumps(message)
        ec.edit_message(message, lambda blocks: ec.patch_blocks(blocks, "x", {ec.ACT_REPROCESS}))
        self.assertEqual(json.dumps(message), before)


class TestAttachmentMessage(Patched):
    def test_the_plain_card_is_patched_inside_its_attachment(self):
        attachments = [{"color": "#EA580C", "fallback": "x", "blocks": message_blocks()}]
        out, world = self.click(payload(attachments=attachments))
        update = world.slack_calls("chat.update")[0]
        self.assertNotIn("blocks", update)
        status = [b for b in update["attachments"][0]["blocks"] if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertIn("Reprocess queued", status["elements"][0]["text"])
        self.assertEqual(update["attachments"][0]["color"], "#EA580C")
        self.assertTrue(out["message_updated"])

    def test_an_edit_never_puts_error_alert_above_the_red_bar_card(self):
        # user, 2026-11-22: "remove this text from top: Error alert". The card is posted with no top-level text (Slack would show it
        # above the card), so an edit must not invent one -- and must clear the one an earlier edit already put there.
        for text in (None, "", "Error alert"):
            pl = payload(attachments=[{"color": ec.BAR_COLOR, "fallback": "x", "blocks": message_blocks()}])
            if text is None:
                pl["message"].pop("text")
            else:
                pl["message"]["text"] = text
            _, world = self.click(pl)
            update = world.slack_calls("chat.update")[0]
            self.assertEqual(update["text"], "", repr(text))

    def test_an_edit_keeps_the_text_a_message_really_has(self):
        pl = payload(attachments=[{"color": ec.BAR_COLOR, "fallback": "x", "blocks": message_blocks()}])
        _, world = self.click(pl)
        self.assertEqual(world.slack_calls("chat.update")[0]["text"], "High | Failure in Lead Sync")
        _, world = self.click(payload(blocks=message_blocks()))                              # blocks at the top: the text is only a fallback
        self.assertEqual(world.slack_calls("chat.update")[0]["text"], "High | Failure in Lead Sync")
        pl = payload(blocks=message_blocks())
        pl["message"].pop("text")
        _, world = self.click(pl)
        self.assertEqual(world.slack_calls("chat.update")[0]["text"], "Error alert")        # a notification needs some text


class TestMessageFailures(Patched):
    def test_a_message_that_cannot_be_edited_is_only_a_warning(self):
        out, world = self.click(world=World(stored=stored_row(), slack_fail=("chat.update",)))
        self.assertTrue(out["ok"] and out["reprocess_enqueued"])
        self.assertFalse(out["message_updated"])
        self.assertTrue(any("message not updated" in w for w in out["warnings"]))
        self.assertTrue(out["thread_posted"])                                              # the thread reply still says it

    def test_a_click_without_the_message_still_works(self):
        pl = payload()
        pl["message"] = {}
        out, world = self.click(pl)
        self.assertTrue(out["reprocess_enqueued"])
        self.assertFalse(world.slack_calls("chat.update"))
        self.assertTrue(any("message" in w for w in out["warnings"]))

    def test_without_a_slack_token_the_job_is_still_reprocessed(self):
        out, world = self.click(slack_bot_token="")
        self.assertTrue(out["reprocess_enqueued"])
        self.assertFalse(world.slack)
        self.assertEqual(out["user_name"], "u0ada0001")


class TestColumns(Patched):
    def test_a_table_without_the_new_columns_still_gets_the_old_ones(self):
        out, world = self.click(world=World(stored=stored_row(), no_columns=True))
        row = world.stored["rec-1"]
        self.assertEqual((row["Status"], row["Reprocess Count"], row["Reprocess_Flag"]), ("Reprocessed", 1, False))
        self.assertNotIn("Reprocessed By", row)
        self.assertTrue(any("tracking columns are not in the error log table" in w for w in out["warnings"]))
        self.assertTrue(out["reprocess_enqueued"])

    def test_an_action_with_only_new_columns_is_skipped_not_failed(self):
        out, world = self.click(payload(action_id=ec.ACT_ACK), world=World(stored=stored_row(), no_columns=True))
        self.assertEqual(out["row_action"], "skipped")
        self.assertTrue(out["ok"])
        self.assertTrue(world.slack_calls("chat.update"))                                  # the message still says it


class TestSignature(Patched):
    SECRET = "s3cret"

    def signed(self, body, stamp=None, secret=None):
        stamp = stamp or str(int(datetime.fromisoformat(NOW).timestamp()))
        digest = hmac.new((secret or self.SECRET).encode(), "v0:{}:{}".format(stamp, body).encode(), hashlib.sha256).hexdigest()
        return {"raw_body": body, "slack_request_timestamp": stamp, "slack_signature": "v0=" + digest, "slack_signing_secret": self.SECRET}

    def test_a_good_signature_goes_through(self):
        body = "payload=whatever"
        out, world = self.click(**self.signed(body))
        self.assertTrue(out["signature_checked"])
        self.assertTrue(out["reprocess_enqueued"])

    def test_a_wrong_signature_does_nothing(self):
        out, world = self.click(**self.signed("payload=x", secret="other"))
        self.assertEqual((out["ok"], out["refused"], out["handled"]), (False, "bad signature", False))
        self.assertFalse(world.calls)

    def test_a_tampered_body_does_nothing(self):
        data = self.signed("payload=x")
        data["raw_body"] = "payload=y"
        out, world = self.click(**data)
        self.assertEqual(out["refused"], "bad signature")
        self.assertFalse(world.calls)

    def test_an_old_request_does_nothing(self):
        old = str(int(datetime.fromisoformat(NOW).timestamp()) - 3600)
        out, world = self.click(**self.signed("payload=x", stamp=old))
        self.assertIn("too old", out["error"])
        self.assertFalse(world.calls)

    def test_a_secret_with_no_signature_does_nothing(self):
        out, world = self.click(slack_signing_secret=self.SECRET)
        self.assertEqual(out["refused"], "bad signature")
        self.assertFalse(world.calls)

    def test_no_secret_no_check(self):
        out, _ = self.click()
        self.assertFalse(out["signature_checked"])


class TestNeverFails(Patched):
    def test_odd_inputs(self):
        for bad in (None, {}, {"payload": 5}, {"payload": "{not json"}, {"payload": json.dumps({"actions": "x"})},
                    {"payload": json.dumps({"actions": [None]})}, {"payload": json.dumps({"actions": [{"action_id": ec.ACT_REPROCESS}]})},
                    "a string", []):
            out = ec.main(bad)
            self.assertIn("ok", out)
            self.assertIsInstance(out["warnings"], list)

    def test_a_click_with_nothing_but_the_action(self):
        out, world = self.click({"actions": [{"action_id": ec.ACT_REPROCESS}]}, world=World())
        self.assertTrue(out["ok"])
        self.assertEqual((out["refused"], world.repeats), ("not allowed", []))

    def test_every_service_down(self):
        class Down(object):
            def __call__(self, *a, **k):
                return None, "everything is down"
        original = ec.http_json
        ec.http_json = Down()
        try:
            out = ec.main({"payload": json.dumps(payload()), "workato_api_token": "t", "slack_bot_token": "s", "now": NOW})
        finally:
            ec.http_json = original
        self.assertFalse(out["reprocess_enqueued"])
        self.assertIn("reprocess failed", out["error"])
        self.assertIsInstance(out["warnings"], list)

    def test_an_exception_inside_is_caught(self):
        original = ec.repeat_job
        ec.repeat_job = lambda *a: 1 / 0
        try:
            out, _ = self.click()
        finally:
            ec.repeat_job = original
        self.assertFalse(out["ok"])
        self.assertIn("ZeroDivisionError", out["error"])

    def test_the_time_budget_is_respected(self):
        out, world = self.click(time_budget=5, http_timeout=3)
        self.assertTrue(out["ok"])


class TestColumnList(unittest.TestCase):
    """data_table_new_columns.md is what the user adds to the table by hand: it must list exactly the columns the steps write."""

    def test_the_file_lists_every_tracking_column_once_with_its_type(self):
        with open(os.path.join(HERE, "data_table_new_columns.md"), encoding="utf-8") as handle:
            rows = [re.split(r"\s*\|\s*", line.strip().strip("|")) for line in handle if re.match(r"^\|\s*\d+\s*\|", line)]
        listed = [(r[1], r[2]) for r in rows]
        expected = [(column, "date_time" if key in ec.TRACK_DATE_KEYS else "string") for key, column in ec.TRACK_COLUMNS.items()]
        self.assertEqual(listed, expected)
        self.assertEqual(len(listed), 26)


# ================================================================================================ POST mode

NOTIFIER = os.path.join(os.path.dirname(HERE), "error_notification")


def notifier_facts(**extra):
    """The alert_json the real notifier produces for the sample input: the fixture, and the contract between the two steps."""
    sys.path.insert(0, NOTIFIER)
    import error_notification as en
    with open(os.path.join(NOTIFIER, "testdata", "sample_input.json"), encoding="utf-8") as handle:
        data = json.load(handle)
    # ai on with no key = the built-in playbook write-up, as ai = no gave before 2026-12-07; all = the signals and the job too
    # the Jira button is on by default since 2026-12-09; most tests pin the layout without it (TestJira turns it on or leaves it blank)
    data.update(dict(ai="on", ai_reprocess="no", show_sections="all", allowed_jira_ticket_creation="false"), **extra)
    out = en.main(data)
    return json.loads(out["alert_json"])


def walk(blocks):
    """Every block, nested ones too (layout rows, container children, condition cases, carousel cards)."""
    for block in blocks:
        yield block
        kids = list(block.get("child_blocks") or []) + list(block.get("elements") or []) if block.get("type") in ("container", "carousel") else []
        for row in block.get("rows") or []:
            if block.get("type") == "layout":
                kids += [item["block"] for item in row["items"]]
        for case in block.get("cases") or []:
            kids += case["blocks"]
        kids += block.get("default") or []
        for kid in walk(kids):
            yield kid


def meta_text(block):
    """The text of a section or a context block (the meta line is either, by the meta_context switch)."""
    if block.get("type") == "section":
        return block["text"]["text"]
    if block.get("type") == "context":
        return " ".join(e.get("text", "") for e in block.get("elements", []))
    return ""


def all_text(value):
    if isinstance(value, str):
        return value + "\n"
    if isinstance(value, dict):
        return "".join(all_text(v) for v in value.values())
    if isinstance(value, list):
        return "".join(all_text(v) for v in value)
    return ""


def slack_problems(blocks):
    """What Slack would refuse, from the limits it has told us about (friday_summary, the genie responder, the Block Kit docs)."""
    bad, ids, tables, markdown = [], set(), 0, 0
    if len(blocks) > ec.SL_MAX_BLOCKS:
        bad.append("{} blocks".format(len(blocks)))
    if len(json.dumps(blocks).encode("utf-8")) > ec.SL_MAX_BYTES + 5000:
        bad.append("message too big")
    for b in walk(blocks):
        kind = b.get("type")
        if b.get("block_id"):
            if b["block_id"] in ids:
                bad.append("duplicate block_id " + b["block_id"])
            ids.add(b["block_id"])
            if len(b["block_id"]) > 255:
                bad.append("block_id too long")
        if kind == "header" and len(b["text"]["text"]) > 150:
            bad.append("header over 150")
        if kind == "section":
            if len(b.get("text", {}).get("text", "")) > 3000:
                bad.append("section text over 3000")
            if len(b.get("fields", [])) > 10 or any(len(f["text"]) > 2000 for f in b.get("fields", [])):
                bad.append("fields over the limit")
            if not b.get("text") and not b.get("fields"):
                bad.append("empty section")
        if kind == "context" and len(b["elements"]) > 10:
            bad.append("context over 10")
        if kind == "actions":
            if len(b["elements"]) > 25:
                bad.append("actions over 25")
            action_ids = [e["action_id"] for e in b["elements"]]
            if len(set(action_ids)) != len(action_ids):
                bad.append("duplicate action_id in a block")
            for e in b["elements"]:
                if e["type"] == "button":
                    if len(e["text"]["text"]) > 75 or len(e.get("value", "")) > 2000 or e.get("style") not in (None, "primary", "danger"):
                        bad.append("bad button")
                    if e.get("confirm"):
                        c = e["confirm"]
                        if len(c["title"]["text"]) > 100 or len(c["text"]["text"]) > 300 or len(c["confirm"]["text"]) > 30 or len(c["deny"]["text"]) > 30:
                            bad.append("confirm too long")
        if kind == "carousel":
            if len(b["elements"]) > 10:
                bad.append("carousel over 10")
            for card in b["elements"]:
                if len(card.get("title", {}).get("text", "")) > 150 or len(card.get("subtitle", {}).get("text", "")) > 150:
                    bad.append("card title/subtitle over 150")
                if len(card.get("body", {}).get("text", "")) > 200:
                    bad.append("card body over 200")
                if len(card.get("actions", [])) > 3:
                    bad.append("card with more than three buttons")
        if kind == "table":
            tables += 1
        if kind in ("table", "data_table"):
            if len(b["rows"]) > 100 or any(len(r) > 20 for r in b["rows"]) or any(len(r) != len(b["rows"][0]) for r in b["rows"]):
                bad.append(kind + " rows or columns wrong")
            if sum(len(all_text(r)) for r in b["rows"]) > 12000:
                bad.append(kind + " too many characters")
            if kind == "table" and any(s is None for s in b.get("column_settings", [])):
                bad.append("a null column setting")
        if kind == "markdown":
            markdown += len(b["text"])
        if kind == "container" and b.get("has_header_divider") and b.get("is_collapsible"):
            bad.append("a container with both a divider and a fold")
        if kind in ("container", "layout"):
            for kid in ([i["block"] for r in b.get("rows", []) for i in r["items"]] + b.get("child_blocks", [])):
                if not kid.get("block_id"):
                    bad.append("a block inside {} without a block_id".format(kind))
        if kind == "data_visualization" and b["chart"]["type"] in ("bar", "line", "area"):
            cats = b["chart"]["axis_config"]["categories"]
            if any([d["label"] for d in s["data"]] != cats for s in b["chart"]["series"]):
                bad.append("series labels differ from the categories")
    if tables > 1:
        bad.append("more than one table block")
    if markdown > 12000:
        bad.append("markdown over 12000")
    return bad


def action_ids(blocks):
    """Every action id in a message: button rows, buttons in cards, a section's button (the Take it on the status line)."""
    ids = []
    for b in walk(blocks):
        if b.get("type") == "actions":
            ids += [e["action_id"] for e in b["elements"]]
        ids += [a["action_id"] for a in b.get("actions", [])] if b.get("type") == "card" else []
        if (b.get("accessory") or {}).get("action_id"):
            ids.append(b["accessory"]["action_id"])
    return ids


def sent_blocks(sent):
    """The blocks of a posted message: at the top level, or inside its one attachment (the short look's red bar)."""
    return sent.get("blocks") or (sent.get("attachments") or [{}])[0].get("blocks") or []


def logged_row(**extra):
    """The error log row as the notifier leaves it, before anything was posted: no Slack message yet."""
    rows = stored_row(**extra)
    rows["rec-1"].pop("Slack Message TS", None)
    return rows


class PostCase(unittest.TestCase):
    def post(self, facts=None, world=None, **extra):
        world = world or World(stored=logged_row())
        data = {"slack_channel_id": CHANNEL, "slack_bot_token": "xoxb-t", "workato_api_token": "wt", "now": NOW, "slack_look": "full",
                "alert_json": json.dumps(notifier_facts() if facts is None else facts)}
        data.update(extra)
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main(data)
        finally:
            ec.http_json = original
        return out, world

    def blocks(self, facts=None, **extra):
        out, world = self.post(facts, **extra)
        return sent_blocks(world.slack_calls("chat.postMessage")[0]), out, world


class TestSecondChannelClicks(Patched):
    """user, 2026-12-07: a click on the copy of the alert in the second channel. The row keeps the FIRST channel's post; the click
    finds the row by the job in the button and edits the message that was clicked, in the channel it is in."""
    OTHER, OTHER_TS, TEAM, STRANGER = "C0999ZZZZ", "1700000099.000900", sorted(ec.TEAM_USER_IDS)[0], "U0STRANGER"

    def in_other(self, action_id, user, value=None):
        pl = payload(action_id=action_id, user=user, value=value)
        pl["channel"] = {"id": self.OTHER}
        pl["container"] = {"message_ts": self.OTHER_TS, "channel_id": self.OTHER}
        pl["message"]["ts"] = self.OTHER_TS
        return self.click(pl, world=World(stored=stored_row(**{"Slack Channel": CHANNEL})))

    def test_anyone_in_the_channel_may_ask_for_a_diagnosis(self):
        out, world = self.in_other(ec.ACT_GENIE, self.STRANGER)
        self.assertTrue(out["genie_requested"])
        posts = world.slack_calls("chat.postMessage")
        self.assertTrue(posts and all(c["channel"] == self.OTHER for c in posts))       # "Diagnosing..." in this channel's thread
        self.assertEqual(json.loads(out["genie_context"])["channel"], self.OTHER)       # the answer comes back here too

    def test_take_it_works_for_anyone_and_edits_this_channels_message(self):
        out, world = self.in_other(ec.ACT_ACK, self.STRANGER)
        self.assertFalse(out.get("refused"), out)
        update = world.slack_calls("chat.update")[0]
        self.assertEqual((update["channel"], update["ts"]), (self.OTHER, self.OTHER_TS))

    def test_reprocess_and_resolve_follow_the_same_rules_as_the_first_channel(self):
        for action in (ec.ACT_REPROCESS, ec.ACT_RESOLVE):
            out, _ = self.in_other(action, self.STRANGER)
            self.assertEqual(out.get("refused"), "not allowed", action)                 # not on the list: the pop-up
        out, world = self.in_other(ec.ACT_RESOLVE, self.TEAM)
        self.assertFalse(out.get("refused"), out)
        self.assertEqual(world.slack_calls("chat.update")[0]["channel"], self.OTHER)

    def test_a_person_listed_for_that_channel_may_reprocess(self):
        value = json.loads(button_value())
        value["au"] = self.STRANGER                                                     # allowed_user_ids {"C0999ZZZZ": "U0STRANGER"}
        out, _ = self.in_other(ec.ACT_RESOLVE, self.STRANGER, value=json.dumps(value))
        self.assertFalse(out.get("refused"), out)

    def test_create_jira_follows_the_jira_list(self):
        out, _ = self.in_other(ec.ACT_JIRA, self.STRANGER)
        self.assertEqual(out.get("refused"), "not allowed")
        out, _ = self.in_other(ec.ACT_JIRA, self.TEAM)
        self.assertNotEqual(out.get("refused"), "not allowed")


class TestAiOff(PostCase):
    """user, 2026-12-07: ai off (the default) = no AI write-up in Slack either: no plain-words text, no next steps, no under the
    hood, no thumbs. The re-run answer and the Diagnosis button stay; the signals and the job follow the email's sections."""

    def test_no_write_up_and_no_thumbs(self):
        facts = notifier_facts(ai="off", show_sections="")
        self.assertEqual((facts["story"]["source"], facts["signals"], facts["job"]), ("off", [], None))
        blocks, _, _ = self.blocks(facts)
        text = json.dumps(blocks)
        for gone in ("What to do next", "Under the hood", "Helpful analysis", "Worth knowing"):
            self.assertNotIn(gone, text)
        self.assertIn(ec.ACT_GENIE, text)                               # Diagnosis is asked for on purpose: it stays

    def test_the_plain_card_has_no_empty_line(self):
        out, world = self.post(notifier_facts(ai="off"), slack_look="old")
        call = world.slack_calls("chat.postMessage")[0]
        text = json.dumps(call, ensure_ascii=False)
        self.assertIn("📉", text)
        self.assertNotIn("\\n\\n📉", text)                           # no blank line where the plain words used to be


class TestMode(PostCase):
    def test_a_channel_means_post_and_a_payload_means_click(self):
        out, _ = self.post()
        self.assertEqual(out["mode"], "post")
        out, _ = self.click_like()
        self.assertEqual(out["mode"], "click")

    def click_like(self):
        original = ec.http_json
        ec.http_json = World(stored=stored_row())
        try:
            return ec.main({"payload": json.dumps(payload(action_id=ec.ACT_ACK)), "now": NOW}), None
        finally:
            ec.http_json = original

    def test_mode_can_be_forced(self):
        out, _ = self.post(mode="click")
        self.assertEqual((out["mode"], out["action"]), ("click", "ignored"))       # no action id: not one of ours

    def test_a_channel_wins_nothing_over_a_payload(self):
        original = ec.http_json
        ec.http_json = World(stored=stored_row())
        try:
            out = ec.main({"payload": json.dumps(payload(action_id=ec.ACT_ACK)), "slack_channel_id": CHANNEL, "now": NOW})
        finally:
            ec.http_json = original
        self.assertEqual(out["mode"], "click")

    def test_alert_json_without_a_channel_is_an_error_not_a_guess(self):
        out, world = self.post(slack_channel_id="")
        self.assertEqual((out["mode"], out["ok"]), ("post", False))
        self.assertIn("slack_channel_id", out["error"])
        self.assertFalse(world.slack)


class TestPost(PostCase):
    def test_the_message_is_posted_with_the_token(self):
        out, world = self.post()
        call = [c for c in world.calls if c[1].endswith("chat.postMessage")][0]
        self.assertEqual(call[0], "POST")
        payload_ = world.slack_calls("chat.postMessage")[0]
        self.assertEqual(payload_["channel"], CHANNEL)
        self.assertIs(payload_["unfurl_links"], False)
        self.assertTrue(payload_["text"] and payload_["blocks"])
        self.assertEqual((out["ok"], out["posted"], out["message_ts"], out["look_used"], out["alert_source"]), (True, True, TS, "new", "alert_json"))
        self.assertIn("p1700000000000100", out["permalink"])
        self.assertEqual(json.loads(out["blocks_json"]), payload_["blocks"])
        self.assertEqual(out["blocks"], len(payload_["blocks"]))

    def test_the_text_is_the_subject_headline_and_verdict(self):
        _, world = self.post()
        text = world.slack_calls("chat.postMessage")[0]["text"]
        self.assertIn("Failure in Salesforce", text)
        self.assertIn("Will not auto retry", text)
        self.assertIn("https://app.workato.com/recipes/70000001/job/", text)

    def test_a_thread_reply(self):
        _, world = self.post(slack_thread_ts="1699999999.000100")
        self.assertEqual(world.slack_calls("chat.postMessage")[0]["thread_ts"], "1699999999.000100")

    def test_the_mention_is_for_critical_and_high_only(self):
        facts = notifier_facts()
        blocks, _, world = self.blocks(facts, slack_mention="<!subteam^S01>")
        self.assertEqual(facts["sev"]["label"], "High")
        self.assertIn("<!subteam^S01>", all_text(blocks))
        self.assertIn("<!subteam^S01>", world.slack_calls("chat.postMessage")[0]["text"])
        facts["sev"] = {"label": "Medium", "emoji": "⚠️", "color": "#D97706"}
        blocks, _, _ = self.blocks(facts, slack_mention="<!subteam^S01>")
        self.assertNotIn("<!subteam^S01>", all_text(blocks))

    def test_several_channels_get_the_alert_and_the_first_is_saved(self):
        """user, 2026-12-07: slack_channel_id can be a comma list."""
        out, world = self.post(slack_channel_id=" C0123ABCD, C0999ZZZZ ,C0123ABCD")
        channels = [c["channel"] for c in world.slack_calls("chat.postMessage")]
        self.assertEqual(channels, ["C0123ABCD", "C0999ZZZZ"])                  # each once, in order
        self.assertEqual(out["channels_posted"], "C0123ABCD,C0999ZZZZ")
        self.assertTrue(out["ok"])
        self.assertEqual(out["channel"], "C0123ABCD")
        row = world.stored["rec-1"]
        self.assertEqual(row["Slack Channel"], CHANNEL)                          # the first channel is the one the row keeps

    def test_one_channel_works_as_before(self):
        out, world = self.post()
        self.assertEqual(out["channels_posted"], CHANNEL)
        self.assertEqual(len(world.slack_calls("chat.postMessage")), 1)

    def test_email_only_posts_nothing(self):
        facts = notifier_facts(notify_via="email", slack_channel_id=CHANNEL)
        out, world = self.post(facts)
        self.assertFalse(world.slack_calls("chat.postMessage"))
        self.assertIn("email only", out["skipped"])
        self.assertTrue(out["ok"])

    def test_slack_only_is_logged_as_slack(self):
        facts = notifier_facts(notify_via="slack", slack_channel_id=CHANNEL)
        out, world = self.post(facts)
        self.assertEqual(world.stored["rec-1"]["Notified Via"], "Slack")

    def test_where_the_message_is_goes_to_the_error_log_row(self):
        out, world = self.post()
        row = world.stored["rec-1"]
        self.assertEqual((row["Slack Channel"], row["Slack Message TS"], row["Notified Via"]), (CHANNEL, TS, "Email + Slack"))
        self.assertIn("p1700000000000100", row["Slack Message URL"])
        self.assertTrue(row["Notified At"].startswith("2026-11-20T15:41"))
        self.assertEqual(row["Status"], "Notified")                                    # the rest of the row is left alone
        self.assertEqual(out["row_action"], "updated")

    def test_a_table_without_the_columns_is_only_a_warning(self):
        out, world = self.post(world=World(stored=stored_row(), no_columns=True))
        self.assertTrue(out["posted"])
        self.assertEqual(out["row_action"], "skipped")
        self.assertTrue(any("tracking columns are not in the error log table" in w for w in out["warnings"]))

    def test_no_row_for_the_job_is_only_a_warning(self):
        out, _ = self.post(world=World())
        self.assertTrue(out["posted"])
        self.assertTrue(any("no row for this job yet" in w for w in out["warnings"]))

    def test_without_a_workato_token_the_post_still_goes(self):
        out, world = self.post(workato_api_token="")
        self.assertTrue(out["posted"])
        self.assertFalse(world.writes)

    def test_a_slack_error_is_final_and_never_raises(self):
        out, world = self.post(world=World(stored=stored_row(), post_error="not_in_channel"))
        self.assertFalse(out["ok"])
        self.assertIn("not_in_channel", out["error"])
        self.assertEqual(len(world.slack_calls("chat.postMessage")), 1)                # no other look would do better
        self.assertFalse(out["posted"])

    def test_without_a_token_nothing_is_posted(self):
        out, world = self.post(slack_bot_token="")
        self.assertEqual(out["error"], "no slack_bot_token")
        self.assertFalse(world.slack)

    def test_a_part_that_cannot_be_built_is_left_out_not_fatal(self):
        original = ec.b_technical
        ec.b_technical = lambda f, look, cfg: 1 / 0
        try:
            out, world = self.post()
        finally:
            ec.b_technical = original
        self.assertTrue(out["posted"])
        self.assertTrue(any("b_technical left out" in w for w in out["warnings"]))

    def test_an_exception_in_the_whole_build_falls_back_to_the_plain_card(self):
        original = ec.build_slack
        ec.build_slack = lambda *a: 1 / 0
        try:
            out, _ = self.post()
        finally:
            ec.build_slack = original
        self.assertEqual(out["look_used"], "old")
        self.assertTrue(any("building the Slack message failed" in w for w in out["warnings"]))


class TestRouting(PostCase):
    def test_a_retried_error_posts_nothing(self):
        facts = notifier_facts()
        facts["send_email"] = False
        out, world = self.post(facts)
        self.assertFalse(world.slack_calls("chat.postMessage"))
        self.assertIn("retried", out["skipped"])
        self.assertTrue(out["ok"])

    def test_a_deferred_call_posts_nothing(self):
        facts = notifier_facts()
        facts["deferred"] = True
        out, world = self.post(facts)
        self.assertFalse(world.slack_calls("chat.postMessage"))
        self.assertIn("deferral", out["skipped"])

    def test_no_alert_json_posts_a_short_alert_from_the_inputs(self):
        out, world = self.post(alert_json="", subject="Failure in Lead Sync", recipe_name="Lead Sync - RealTime", priority="Critical",
                               error_details="<p>Salesforce connection is broken</p>",
                               job_url="https://app.workato.com/recipes/70000001/job/j-TestJob1-abcdef-CD")
        self.assertEqual((out["posted"], out["alert_source"]), (True, "inputs"))
        text = all_text(world.slack_calls("chat.postMessage")[0]["blocks"])
        self.assertIn("Lead Sync - RealTime", text)
        self.assertIn("Salesforce connection is broken", text)
        self.assertIn("Critical", text)
        self.assertTrue(any("no alert_json" in w for w in out["warnings"]))

    def test_alert_json_that_is_not_json_is_a_warning_and_a_short_alert(self):
        out, _ = self.post(alert_json="{nope", recipe_name="x")
        self.assertTrue(out["posted"])
        self.assertTrue(any("not valid JSON" in w for w in out["warnings"]))

    def test_alert_json_may_be_an_object(self):
        out, _ = self.post(alert_json=notifier_facts())
        self.assertEqual(out["alert_source"], "alert_json")


class TestCompactMessage(PostCase):
    """The message is short, and reads business first, the technical part and the actions last."""

    def test_it_is_compact_and_within_slacks_limits(self):
        blocks, _, _ = self.blocks()
        self.assertLessEqual(len(blocks), 16)
        self.assertEqual(slack_problems(blocks), [])

    def test_the_default_is_one_carousel_two_folded_panels_and_no_charts(self):
        blocks, _, _ = self.blocks()
        kinds = [b["type"] for b in blocks]
        self.assertEqual(kinds.count("carousel"), 1)
        panels = [b for b in blocks if b["type"] == "container"]
        self.assertEqual(len(panels), 2)
        self.assertTrue(all(p["default_collapsed"] for p in panels))
        self.assertTrue({"data_visualization", "layout", "condition", "markdown"}.isdisjoint({b["type"] for b in walk(blocks)}))

    def test_the_order_is_business_then_the_carousel_then_technicals_then_actions(self):
        blocks, _, _ = self.blocks()
        kinds = [(b["type"], b.get("title", {}).get("text", "") if b["type"] == "container" else "") for b in blocks]
        index = lambda pred: [i for i, k in enumerate(kinds) if pred(k)]
        business = [i for i, b in enumerate(blocks) if b["type"] == "section" and "What" in all_text(b) or b.get("block_id", "").startswith("en_business")][0]
        carousel = index(lambda k: k[0] == "carousel")[0]
        records = index(lambda k: k[1].startswith("Failed records"))[0]
        tech = index(lambda k: k[1] == "Technical details")[0]
        actions = index(lambda k: k[0] == "actions")
        self.assertLess(business, carousel)
        self.assertLess(carousel, records)
        self.assertLess(records, tech)
        self.assertLess(tech, min(actions))                                          # the buttons come last
        self.assertEqual(blocks[-1]["type"], "context")                              # then only the footer

    def test_the_first_visible_text_after_the_title_is_the_business_message(self):
        blocks, _, _ = self.blocks()
        section = [b for b in blocks if b.get("block_id", "").startswith("en_business")][0]
        text = section["text"]["text"]
        self.assertIn("didn't reach SFDC Services", text)
        self.assertNotIn("DUPLICATE_VALUE:Duplicate external id", text)               # the raw error is not first

    def test_the_cards_run_from_business_to_developer(self):
        blocks, _, _ = self.blocks()
        cards = [b for b in blocks if b["type"] == "carousel"][0]["elements"]
        audiences = [c["subtitle"]["text"].split(" · ")[0] for c in cards]
        order = [ec.AUDIENCE[k] for k in ("business", "alert", "stats", "tech")]
        self.assertEqual(sorted(audiences, key=order.index), audiences)
        self.assertEqual(audiences[0], "For the business")
        self.assertEqual(audiences[-1], "For developers")
        self.assertLessEqual(len(cards), 10)

    def test_the_technical_cards_have_the_links(self):
        blocks, _, _ = self.blocks()
        cards = [b for b in blocks if b["type"] == "carousel"][0]["elements"]
        ids = [c for c in cards if "Where to look" in c["title"]["text"]][0]
        self.assertEqual([a["text"]["text"] for a in ids["actions"]], ["View job"])
        self.assertTrue(all(a["action_id"].startswith(ec.LINK_PREFIX) for a in ids["actions"]))

    def test_no_card_is_empty_and_every_card_has_an_id(self):
        blocks, _, _ = self.blocks()
        for c in [b for b in blocks if b["type"] == "carousel"][0]["elements"]:
            self.assertTrue(c["body"]["text"].strip())
            self.assertTrue(c["block_id"])

    def test_the_failed_records_are_a_folded_table_with_page_navigation(self):
        blocks, _, _ = self.blocks()
        panel = [b for b in blocks if b["type"] == "container" and b["title"]["text"].startswith("Failed records")][0]
        table = [k for k in panel["child_blocks"] if k["type"] == "data_table"][0]
        self.assertEqual([c["text"] for c in table["rows"][0]], ["Application Id", "Application Primary Id", "Error Message"])
        self.assertEqual(len(table["rows"]), 5)

    def test_the_technical_panel_holds_the_details_and_the_full_error(self):
        blocks, _, _ = self.blocks()
        panel = [b for b in blocks if b["type"] == "container" and b["title"]["text"] == "Technical details"][0]
        text = all_text(panel)
        for needle in ("Full error message", "Error time", "Recipe ID", "70000001", "Systems", "Handling", "Notification",
                       "applications", "Application__c"):
            self.assertIn(needle, text, needle)

    def test_a_long_error_message_is_in_the_technical_panel_only(self):
        facts = notifier_facts(error_details="Boom: " + "x" * 6000, dataArray=[])
        facts["details"] = {"headline": "", "facts": [], "extra": []}
        blocks, _, _ = self.blocks(facts)
        text = all_text([b for b in blocks if b["type"] != "container"])
        self.assertNotIn("x" * 400, text)
        panel = [b for b in blocks if b["type"] == "container" and b["title"]["text"] == "Technical details"][0]
        self.assertIn("x" * 400, all_text(panel))
        pre = [e for b in walk(panel["child_blocks"]) if b["type"] == "rich_text" for e in b["elements"] if e["type"] == "rich_text_preformatted"]
        self.assertTrue(pre and len(pre[0]["elements"][0]["text"]) <= 2800)
        self.assertEqual(slack_problems(blocks), [])

    def test_the_card_texts_never_exceed_slacks_limits_even_with_huge_facts(self):
        facts = notifier_facts()
        facts["story"]["functional"] = facts["story"]["technical"] = "word " * 500
        facts["story"]["steps"] = ["step " * 100] * 6
        facts["signals"] = [{"icon": "💡", "text": "signal " * 80, "tone": "warn"}] * 8
        facts["details"]["facts"] = [["Label %d" % i, "value " * 50] for i in range(12)]
        blocks, _, _ = self.blocks(facts)
        self.assertEqual(slack_problems(blocks), [])

    def test_with_nothing_but_the_basics_there_are_few_cards(self):
        blocks, _, _ = self.blocks(ec.minimal_facts({"recipe_name": "R", "error_details": "boom", "priority": "High",
                                                      "job_url": "https://app.workato.com/recipes/1/job/j-1"}))
        self.assertEqual(slack_problems(blocks), [])
        self.assertLessEqual(len(blocks), 12)


class TestFeatures(PostCase):
    def kinds(self, **extra):
        blocks, _, _ = self.blocks(**extra)
        return {b["type"] for b in walk(blocks)}

    def test_what_is_off_by_default_can_be_added(self):
        facts = notifier_facts()
        facts["history"] = {"days": 90, "same": 3, "week_total": 2, "occurrence": 4, "trend": "rising", "reprocessed": 1, "failed_again": 1,
                            "first_seen": "Nov 1", "last_seen": "Nov 18", "top": [["Duplicate record", 5], ["Timeout", 2]],
                            "chart": [["Nov %d" % d, d % 3, d % 2] for d in range(1, 31)],
                            "recent": [{"when": "Nov 18", "status": "Notified", "job": "j-1"}]}
        blocks, _, _ = self.blocks(facts, slack_features="+charts,+tiles,+adaptive,+chips,+markdown")
        kinds = {b["type"] for b in walk(blocks)}
        for kind in ("data_visualization", "layout", "condition", "markdown"):
            self.assertIn(kind, kinds)
        chips = [b for b in blocks if b["type"] == "actions" and b["elements"][0]["action_id"].startswith(ec.INFO_PREFIX)]
        self.assertTrue(chips)
        for e in chips[0]["elements"]:
            self.assertNotIn("url", e)
            self.assertFalse(e["action_id"].startswith(ec.ACTION_PREFIX))
        self.assertEqual(slack_problems(blocks), [])

    def test_without_cards_the_same_words_come_as_sections(self):
        blocks, _, _ = self.blocks(slack_features="-cards")
        self.assertNotIn("carousel", {b["type"] for b in blocks})
        text = all_text(blocks)
        self.assertIn("For developers", text)
        self.assertIn("For the business", text)
        self.assertEqual(slack_problems(blocks), [])

    def test_without_panels_the_records_and_details_are_open(self):
        blocks, _, _ = self.blocks(slack_features="-panels")
        self.assertNotIn("container", {b["type"] for b in blocks})
        self.assertIn("data_table", {b["type"] for b in blocks})
        self.assertIn("Technical details", all_text(blocks))
        self.assertEqual(slack_problems(blocks), [])

    def test_the_table_degrades_to_the_native_table_then_text(self):
        kinds = self.kinds(slack_features="-datatables")
        self.assertIn("table", kinds)
        self.assertNotIn("data_table", kinds)
        blocks, _, _ = self.blocks(slack_features="-datatables,-tables")
        self.assertFalse({"table", "data_table"} & {b["type"] for b in walk(blocks)})
        self.assertIn("Application Id", all_text(blocks))

    def test_none_is_just_sections(self):
        blocks, _, _ = self.blocks(slack_features="none")
        self.assertTrue({"carousel", "container", "data_table", "table", "context_actions"}.isdisjoint({b["type"] for b in walk(blocks)}))
        self.assertNotIn("level", [b for b in blocks if b["type"] == "header"][0])
        self.assertEqual(slack_problems(blocks), [])

    def test_the_choice_grammar(self):
        U, D = ec.SLACK_FEATURES, ec.DEFAULT_FEATURES
        self.assertEqual(ec.slack_choice("", U, D), frozenset(D))
        self.assertEqual(ec.slack_choice("all", U, D), frozenset(U))
        self.assertEqual(ec.slack_choice("cards, panels", U, D), frozenset({"cards", "panels"}))
        self.assertEqual(ec.slack_choice("+charts -cards", U, D), (frozenset(D) | {"charts"}) - {"cards"})
        self.assertEqual(ec.slack_choice("all -charts", U, D), frozenset(U) - {"charts"})
        self.assertEqual(ec.slack_choice("none", U, D), frozenset())
        self.assertEqual(ec.slack_choice("nonsense", U, D), frozenset(D))

    def test_sl_section_defaults_to_expanded_so_slack_never_folds_it(self):
        self.assertIs(ec.sl_section("hello")["expand"], True)
        self.assertIs(ec.sl_section("hello", expand=False)["expand"], False)

    def test_the_old_look_is_one_plain_card_with_a_colour_bar(self):
        out, world = self.post(slack_look="old")
        sent = world.slack_calls("chat.postMessage")[0]
        self.assertNotIn("blocks", sent)
        card_ = sent["attachments"][0]
        self.assertEqual(card_["color"], "#EA580C")
        self.assertTrue({"layout", "container", "carousel", "card", "data_table", "data_visualization", "markdown", "header",
                         "condition", "rich_text", "context_actions"}.isdisjoint({b["type"] for b in walk(card_["blocks"])}))
        self.assertEqual(slack_problems(card_["blocks"]), [])
        self.assertEqual(out["look_used"], "old")
        self.assertIn(ec.STATUS_BLOCK_ID, [b.get("block_id") for b in card_["blocks"]])
        self.assertIn("Application Id", all_text(card_["blocks"]))

    def test_fit_blocks_drops_the_least_important_and_keeps_dividers_tidy(self):
        items = [(0, {"type": "section", "text": {"type": "mrkdwn", "text": "keep"}})] + \
                [(7, {"type": "section", "text": {"type": "mrkdwn", "text": "drop"}}) for _ in range(60)]
        kept = ec.fit_blocks(items)
        self.assertEqual((len(kept), kept[0]["text"]["text"]), (50, "keep"))
        div, sec = (9, {"type": "divider"}), (0, {"type": "section", "text": {"type": "mrkdwn", "text": "a"}})
        self.assertEqual([b["type"] for b in ec.fit_blocks([div, sec, div, div, sec, div])], ["section", "divider", "section"])


class TestFallback(PostCase):
    """Slack names the block it refused in an invalid_blocks answer: that feature goes, the rest stays."""

    @staticmethod
    def refuse_type(*kinds):
        def refuse(payload):
            blocks = payload.get("blocks") or []
            hits = ["unsupported type: {} [json-pointer:/blocks/{}/type]".format(b["type"], i) for i, b in enumerate(blocks) if b["type"] in kinds]
            return hits[:1]
        return refuse

    def test_a_refused_carousel_becomes_sections(self):
        out, world = self.post(world=World(stored=stored_row(), refuse=self.refuse_type("carousel")))
        posts = world.slack_calls("chat.postMessage")
        self.assertEqual(len(posts), 2)
        self.assertEqual(out["look_used"], "new (without cards)")
        self.assertNotIn("carousel", [b["type"] for b in posts[1]["blocks"]])
        self.assertIn("For developers", all_text(posts[1]["blocks"]))
        self.assertTrue(any("refused cards" in w for w in out["warnings"]))

    def test_a_refused_container_that_holds_the_table_keeps_the_table(self):
        def refuse(payload):
            blocks = payload.get("blocks") or []
            return ["bad [json-pointer:/blocks/{}/child_blocks/0/type]".format(i) for i, b in enumerate(blocks) if b["type"] == "container"][:1]
        out, world = self.post(world=World(stored=stored_row(), refuse=refuse))
        last = world.slack_calls("chat.postMessage")[-1]["blocks"]
        self.assertNotIn("container", [b["type"] for b in last])
        self.assertIn("data_table", [b["type"] for b in last])
        self.assertIn("carousel", [b["type"] for b in last])                          # the rest of the new look stayed

    def test_each_refusal_costs_one_feature(self):
        out, world = self.post(world=World(stored=stored_row(), refuse=self.refuse_type("data_table", "carousel")))
        self.assertTrue(out["posted"])
        self.assertLessEqual(len(world.slack_calls("chat.postMessage")), 4)
        self.assertIn("without", out["look_used"])

    def test_a_refusal_that_names_no_block_peels_the_likeliest_feature(self):
        state = {"n": 0}

        def refuse(payload):
            state["n"] += 1
            return ["something odd"] if state["n"] == 1 else None
        out, world = self.post(world=World(stored=stored_row(), refuse=refuse))
        self.assertEqual(len(world.slack_calls("chat.postMessage")), 2)
        self.assertEqual(out["look_used"], "new (without datatables)")

    def test_when_nothing_new_is_accepted_the_plain_card_goes(self):
        def refuse(payload):
            return ["bad [json-pointer:/blocks/0/type]"] if "blocks" in payload else None
        out, world = self.post(world=World(stored=stored_row(), refuse=refuse))
        self.assertEqual(out["look_used"], "old")
        self.assertIn("attachments", world.slack_calls("chat.postMessage")[-1])
        self.assertTrue(out["posted"])

    def test_when_even_the_card_is_refused_text_goes(self):
        def refuse(payload):
            return None if set(payload) <= {"channel", "unfurl_links", "unfurl_media", "text", "thread_ts"} else ["bad"]
        out, world = self.post(world=World(stored=stored_row(), refuse=refuse))
        self.assertEqual(out["look_used"], "text")
        self.assertNotIn("blocks", world.slack_calls("chat.postMessage")[-1])

    def test_the_warning_carries_slacks_own_words(self):
        out, _ = self.post(world=World(stored=stored_row(), refuse=lambda p: ["unsupported type: x [json-pointer:/blocks/99/type]"]))
        self.assertTrue(any("json-pointer" in w for w in out["warnings"]))


class TestPostButtons(PostCase):
    def elements(self, **extra):
        blocks, _, _ = self.blocks(**extra)
        return [e for b in blocks if b["type"] == "actions" for e in b["elements"]]

    def test_every_button_that_does_something_starts_with_the_one_prefix(self):
        for e in self.elements():
            if e["action_id"].startswith(ec.INFO_PREFIX):
                continue
            if "url" in e:
                self.assertTrue(e["action_id"].startswith(ec.LINK_PREFIX), e["action_id"])
            else:
                self.assertTrue(e["action_id"].startswith("error_notification_"), e["action_id"])
                self.assertIn(e["action_id"], ec.ACTIONS)

    def test_reprocess_asks_for_confirmation_and_carries_the_job(self):
        button = [e for e in self.elements() if e["action_id"] == ec.ACT_REPROCESS][0]
        self.assertEqual(button["confirm"]["confirm"]["text"], "Yes, reprocess")
        self.assertIn(MASTER, button["confirm"]["text"]["text"])
        value = json.loads(button["value"])
        self.assertEqual((value["v"], value["m"], value["r"]), (1, MASTER, RECIPE))
        self.assertLessEqual(len(button["value"]), 2000)

    def test_the_value_the_post_builds_is_what_the_click_reads(self):
        button = [e for e in self.elements() if e["action_id"] == ec.ACT_REPROCESS][0]
        job = ec.job_context(ec.parse_click({"payload": json.dumps(payload(value=button["value"]))}))
        self.assertEqual((job["master"], job["recipe_id"]), (MASTER, RECIPE))

    def test_a_message_the_post_built_can_be_clicked_and_updated(self):
        blocks, _, _ = self.blocks()
        button = [e for b in blocks if b["type"] == "actions" for e in b["elements"] if e["action_id"] == ec.ACT_REPROCESS][0]
        actions_block = [b for b in blocks if b["type"] == "actions" and b["block_id"].startswith(ec.ACTIONS_BLOCK_ID)][0]
        pl = payload(action_id=ec.ACT_REPROCESS, value=button["value"], blocks=blocks, block_id=actions_block["block_id"])
        out, world = self.click_with(pl)
        self.assertEqual((out["ok"], out["reprocess_enqueued"], out["message_updated"]), (True, True, True))
        update = world.slack_calls("chat.update")[0]
        self.assertIn("Reprocess queued", all_text([b for b in update["blocks"] if b.get("block_id") == ec.STATUS_BLOCK_ID]))
        remaining = action_ids(update["blocks"])
        self.assertNotIn(ec.ACT_REPROCESS, remaining)
        self.assertIn(ec.ACT_ACK, remaining)                                        # Take it, on the status line

    def click_with(self, pl):
        world = World(stored=stored_row())
        original = ec.http_json
        ec.http_json = world
        try:
            return ec.main({"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW}), world
        finally:
            ec.http_json = original

    def test_the_status_block_and_the_actions_block_have_stable_ids(self):
        blocks, _, _ = self.blocks()
        ids = [b.get("block_id") for b in blocks]
        self.assertIn(ec.STATUS_BLOCK_ID, ids)
        self.assertIn("{}|{}|{}".format(ec.ACTIONS_BLOCK_ID, MASTER, RECIPE), ids)

    def test_buttons_can_be_switched_off_one_by_one_or_all(self):
        ids = set(action_ids(self.blocks(slack_buttons="-reprocess")[0]))
        self.assertNotIn(ec.ACT_REPROCESS, ids)
        self.assertIn(ec.ACT_ACK, ids)
        ids = {e["action_id"] for e in self.elements(slack_buttons="none")}
        self.assertFalse([i for i in ids if i.startswith("error_notification_")])
        self.assertTrue([i for i in ids if i.startswith(ec.LINK_PREFIX)])

    def test_a_retry_already_queued_has_no_reprocess_button(self):
        facts = notifier_facts()
        facts["repeat"] = dict(facts["repeat"], attempted=True, enqueued=True, job_id="j-9")
        ids = set(action_ids(self.blocks(facts)[0]))
        self.assertNotIn(ec.ACT_REPROCESS, ids)
        self.assertIn(ec.ACT_ACK, ids)

    def test_a_good_analysis_makes_reprocess_the_primary_button(self):
        facts = notifier_facts()
        facts["decision"] = {"reprocessable": True, "source": "ai", "confidence": "high", "reason": "x"}
        button = [e for e in self.elements(facts=facts) if e["action_id"] == ec.ACT_REPROCESS][0]
        self.assertEqual(button.get("style"), "primary")
        self.assertIn("should work", button["confirm"]["text"]["text"])

    def test_the_link_buttons_come_first_and_view_job_is_primary(self):
        links = [e for e in self.elements() if e.get("url")]
        self.assertEqual([e["text"]["text"] for e in links][:3], ["View job", "Error file"])
        self.assertEqual(links[0]["style"], "primary")

    def test_no_job_means_no_buttons_that_need_one(self):
        facts = notifier_facts()
        facts["master"] = facts["job_handle"] = facts["recipe_id"] = ""
        ids = {e["action_id"] for e in self.elements(facts=facts)}
        self.assertFalse([i for i in ids if i.startswith("error_notification_")])

    def test_feedback_buttons_only_after_an_ai_explanation(self):
        self.assertNotIn("context_actions", {b["type"] for b in self.blocks()[0]})
        facts = notifier_facts()
        facts["story"]["source"] = "ai"
        feedback = [b for b in self.blocks(facts)[0] if b["type"] == "context_actions"][0]
        self.assertEqual(feedback["elements"][0]["action_id"], ec.ACT_FEEDBACK)


class TestPostShowsEveryInput(PostCase):
    """The point of a custom alert: what the caller passes is shown, not dropped."""

    def text(self, facts=None, **extra):
        blocks, _, world = self.blocks(facts, **extra)
        return all_text(blocks) + world.slack_calls("chat.postMessage")[0]["text"]

    def test_the_inputs_appear(self):
        facts = notifier_facts(mail_msg="Please look at this before the 9am sync", to_email_address="data.team@example.com",
                               error_file_path="/Error_Files/x.csv", error_file_expires_in=604800, file_name="applications.csv",
                               file_content="id,name\n1,Ada\n", retry_count=2, subject="Custom subject here", stepNumber="12",
                               ErroredApp="salesforce", ErroredAction="upsert_sobject")
        text = self.text(facts)
        for needle in ("Salesforce - AWS S3 UOL Application files Process - Function", "Please look at this before the 9am sync",
                       "Total Records", "35,909", "SFDC Services", "Amazon S3", "UOL Application files", "Application__c",
                       "Application Primary Id", "DUPLICATE_VALUE", "/Error_Files/x.csv", "applications.csv", "id,name",
                       "Custom subject here", "High", "https://example.com/error-file.csv", "upsert_sobject", "12",
                       "j-TestJob1-abcdef-CD", "70000001", "Production"):
            self.assertIn(needle, text, needle)

    def test_a_cells_link_bold_and_colour_are_kept(self):
        facts = notifier_facts(column1Name="Name", column2Name="Status", column3Name="", dataArray=[
            {"value1": "Ada", "url1": "https://crm.example/ada", "column1_bold": "Yes", "value2": "Failed", "column2_color": "#ff6347"}])
        blocks, _, _ = self.blocks(facts)
        table = [k for b in blocks if b["type"] == "container" for k in b["child_blocks"] if k["type"] == "data_table"][0]
        first, second = table["rows"][1]
        link = first["elements"][0]["elements"][0]
        self.assertEqual((link["type"], link["url"], link["text"], link["style"]), ("link", "https://crm.example/ada", "Ada", {"bold": True}))
        self.assertIn("🔴", all_text(second))

    def test_numeric_columns_are_numbers_so_the_table_can_sort_them(self):
        facts = notifier_facts(column1Name="Row", column2Name="Qty", column3Name="", dataArray=[{"value1": "a", "value2": "10"}, {"value1": "b", "value2": "2"}])
        blocks, _, _ = self.blocks(facts)
        table = [k for b in blocks if b["type"] == "container" for k in b["child_blocks"] if k["type"] == "data_table"][0]
        self.assertEqual(table["rows"][1][1], {"type": "raw_number", "value": 10, "text": "10"})
        self.assertEqual(table["rows"][1][0]["type"], "raw_text")

    def test_emails_are_shown_by_default_and_can_be_masked(self):
        facts = notifier_facts(error_details="Could not email jane.doe@example.com", to_email_address="data.team@example.com",
                               dataArray=[{"value1": "x@learner.org", "value2": "y", "value3": "BAD_THING:z"}], file_content="mail me at q@r.io")
        text = self.text(facts, slack_mask_pii="yes")
        for address in ("jane.doe@example.com", "x@learner.org", "q@r.io", "data.team@example.com"):
            self.assertNotIn(address, text)
        self.assertIn("•••@example.com", text)
        self.assertIn("jane.doe@example.com", self.text(facts))
        self.assertNotIn("•••@", self.text(facts))

    def test_mrkdwn_is_escaped(self):
        facts = notifier_facts()
        facts["recipe_name"] = "A <b>&</b> recipe"
        button = [e for b in self.blocks(facts)[0] if b["type"] == "actions" for e in b["elements"] if e["action_id"] == ec.ACT_REPROCESS][0]
        self.assertIn("A &lt;b&gt;&amp;&lt;/b&gt; recipe", button["confirm"]["text"]["text"])
        self.assertEqual(ec.sx("<@U1> & <!here>"), "&lt;@U1&gt; &amp; &lt;!here&gt;")

    def test_a_big_table_stays_within_slacks_character_limit(self):
        rows = [{"value1": "id{}".format(i), "value2": "v" * 270, "value3": "E_RROR:" + "m" * 270} for i in range(100)]
        blocks, _, _ = self.blocks(notifier_facts(dataArray=rows), max_table_rows=500)
        self.assertEqual(slack_problems(blocks), [])
        table = [k for b in blocks if b["type"] == "container" for k in b["child_blocks"] if k["type"] == "data_table"][0]
        self.assertLess(len(table["rows"]), 101)
        self.assertIn("Showing the first", all_text(blocks))


class TestContract(PostCase):
    """What the notifier hands over is what this step reads."""

    def test_the_facts_have_what_the_step_reads(self):
        facts = notifier_facts()
        for key in ("recipe_name", "recipe_id", "job_url", "master", "sev", "category", "headline", "details", "error_plain", "rows", "cols",
                    "rec", "retry", "decision", "repeat", "story", "tiles", "signals", "links", "team", "send_email", "deferred", "subject",
                    "signature", "error_time", "now_text", "version"):
            self.assertIn(key, facts, key)
        self.assertEqual(sorted(facts["sev"]), ["color", "emoji", "label"])
        self.assertEqual(sorted(facts["retry"]), ["detail", "head", "icon", "state"])
        self.assertEqual(len(facts["rows"][0]), 5)
        self.assertEqual(sorted(facts["rows"][0][0]), ["bold", "color", "url", "value"])

    def test_the_facts_are_plain_json(self):
        json.dumps(notifier_facts())

    def test_a_deferred_call_posts_nothing(self):
        # user, 2026-12-02: "if frequency and threshold is set, no Slack alert". The live recipe calls this step whenever a channel
        # is set, so the notifier's alert_json for a deferred call must stop the post: it once was empty, and this step then posted
        # its bare fallback alert (priority High, no analysis, no Jira button) for every deferred error.
        sys.path.insert(0, NOTIFIER)
        import error_notification as en
        with open(os.path.join(NOTIFIER, "testdata", "sample_input.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        for extra in ({"frequency": 2, "error_limit": 50}, {"frequency": 7}, {"error_limit": 50}):
            out = en.main(dict(data, ai="no", jira_ticket_via_slack="true", **extra))
            post_out, world = self.post(alert_json=out["alert_json"], recipe_name="x")
            self.assertEqual((post_out["ok"], post_out["posted"], post_out["alert_source"]), (True, False, "alert_json"), extra)
            self.assertEqual(post_out["skipped"], "not notified: the call asked for deferral (frequency / error_limit)")
            self.assertEqual(world.slack_calls("chat.postMessage"), [], extra)
        post_out, _ = self.post(alert_json="", recipe_name="x")                       # a notifier that failed: the bare alert still goes
        self.assertEqual((post_out["posted"], post_out["alert_source"]), (True, "inputs"))



class TestReprocessViaSlack(PostCase):
    """user, 2026-12-01: the notifier's reprocess_via_slack (true by default); false = no Reprocess button on the Slack post."""

    def test_true_or_missing_keeps_the_reprocess_button(self):
        for facts in (notifier_facts(), notifier_facts(reprocess_via_slack="true")):
            for look in ("new", "full", "old"):
                blocks, _, _ = self.blocks(facts, slack_look=look)
                self.assertIn(ec.ACT_REPROCESS, action_ids(blocks), look)
        old = notifier_facts()
        old.pop("reprocess_via_slack")                                  # an alert_json from before the switch
        blocks, _, _ = self.blocks(old)
        self.assertIn(ec.ACT_REPROCESS, action_ids(blocks))

    def test_false_leaves_only_the_reprocess_button_out(self):
        facts = notifier_facts(reprocess_via_slack=False)
        self.assertIs(facts["reprocess_via_slack"], False)
        for look in ("new", "full", "old"):
            blocks, out, _ = self.blocks(facts, slack_look=look)
            ids = action_ids(blocks)
            self.assertNotIn(ec.ACT_REPROCESS, ids, look)
            self.assertIn(ec.ACT_RESOLVE, ids, look)                    # the other buttons stay
            self.assertIn(ec.ACT_ACK, ids, look)
            self.assertEqual(out["warnings"], [], look)
        blocks, _, _ = self.blocks(facts, slack_features="-bar +grid")
        self.assertNotIn(ec.ACT_REPROCESS, action_ids(blocks))


class TestShortLook(PostCase):
    """The default: short, business only, one red-bar attachment (bar), plain section cards -- never a carousel. +grid (needs
    -bar) swaps the cards for a 2 x 2 grid of boxes instead. Nobody should have to scroll far."""

    def short(self, facts=None, **extra):
        """The short look WITH its headline line: most of these tests pin the layout around it (the line itself is off by default now,
        see TestHeadlineLine, which uses short_default)."""
        extra["slack_features"] = (extra.get("slack_features", "") + " +headline_line").strip()
        return self.blocks(facts, slack_look="new", **extra)

    def short_default(self, facts=None, **extra):
        return self.blocks(facts, slack_look="new", **extra)

    def pro(self, facts=None, features="", **extra):
        """The summary-first look (+professional, off by default), with the headline line."""
        return self.blocks(facts, slack_look="new", slack_features=(features + " +professional +headline_line").strip(), **extra)

    @staticmethod
    def error_of(blocks):
        """The error block: the rich_text with its own id, or (without rich) the section under the red label."""
        return next(b for b in blocks if b.get("block_id", "").startswith("en_error")
                    or "*Error*" in b.get("text", {}).get("text", "") and "```" in b.get("text", {}).get("text", ""))

    def test_it_is_short_and_within_slacks_limits(self):
        blocks, out, _ = self.short()
        self.assertLessEqual(len(blocks), 19)
        # headline, error, the records | meta line | where it broke | what happened, impact, next, the buttons | the status
        self.assertEqual([b["type"] for b in blocks],
                         ["header", "context", "divider", "rich_text", "divider", "data_table", "context", "divider", "context",
                          "divider", "context", "divider", "section", "section", "section", "actions", "divider", "section"])
        self.assertEqual(slack_problems(blocks), [])
        self.assertEqual(out["look_used"], "new")
        self.assertEqual(out["warnings"], [])                                   # no grid asked by default: no wasted retry

    def test_the_error_is_outside_the_cards_in_a_code_block(self):
        blocks, _, _ = self.short()
        error = self.error_of(blocks)
        self.assertEqual(error["type"], "rich_text")
        label, code = error["elements"]
        self.assertEqual(code["type"], "rich_text_preformatted")
        self.assertIn("Error", all_text(label))
        text = code["elements"][0]["text"]
        self.assertTrue(text.startswith("Error Occred while processing UOL Application records"))
        self.assertRegex(text, r"\nTotal Records +: 35,909\n")                      # one fact a line, the labels lined up
        self.assertRegex(text, r"\nRecords Failed +: 4\n")
        cards = all_text([b for b in blocks if b["type"] == "carousel"])
        self.assertNotIn("Total Records", cards)

    def test_an_error_without_facts_is_shown_as_it_is(self):
        facts = notifier_facts(error_details="Salesforce connection is broken. Please refresh", dataArray=[])
        blocks, _, _ = self.short(facts)
        code = [b for b in blocks if b.get("block_id", "").startswith("en_error")][0]["elements"][1]
        self.assertEqual(code["elements"][0]["text"], "Salesforce connection is broken. Please refresh")

    def test_without_rich_text_the_error_is_a_code_fence(self):
        blocks, _, _ = self.short(slack_features="-rich")
        error = self.error_of(blocks)
        self.assertIn("```", error["text"]["text"])
        self.assertTrue(error["text"]["text"].startswith("*Error*"))                      # siren (default): no icon before Error
        old = self.error_of(self.short(slack_features="-rich -siren")[0])
        self.assertTrue(old["text"]["text"].startswith("🚨 *Error*"))
        plain = self.error_of(self.pro(features="-rich")[0])
        self.assertTrue(plain["text"]["text"].startswith("*Error*"))
        self.assertNotIn("🚨", plain["text"]["text"])

    def test_a_long_error_is_cut(self):
        blocks, _, _ = self.short(notifier_facts(error_details="Boom " + "x" * 5000, dataArray=[]))
        code = self.error_of(blocks)["elements"][1]["elements"][0]["text"]
        self.assertLessEqual(len(code), 900)
        self.assertEqual(slack_problems(blocks), [])

    def test_by_default_it_sits_in_one_red_attachment_with_no_text_above_it(self):
        # bar is the default (user, 2026-11-21: "bring this format back"); grid is not, so there is nothing to refuse
        out, world = self.post(slack_look="new")
        sent = world.slack_calls("chat.postMessage")[0]
        self.assertNotIn("blocks", sent)
        self.assertNotIn("text", sent)                                               # Slack would show it above the card
        self.assertEqual(len(sent["attachments"]), 1)
        self.assertEqual(sent["attachments"][0]["color"], ec.BAR_COLOR)
        self.assertIn("Failure in Salesforce", sent["attachments"][0]["fallback"])     # what a notification shows
        self.assertEqual(out["warnings"], [])                                        # no grid asked: no refusal round-trip

    def test_without_bar_plus_grid_posts_plain_top_level_blocks_with_the_grid(self):
        _, world = self.post(slack_look="new", slack_features="-bar +grid")
        sent = world.slack_calls("chat.postMessage")[0]
        self.assertTrue(sent["blocks"] and sent["text"])
        self.assertNotIn("attachments", sent)
        self.assertIn("layout", [b["type"] for b in sent["blocks"]])

    def test_the_grid_is_two_by_two_small_boxes(self):
        blocks, _, _ = self.short(slack_features="-bar +grid")
        grid = [b for b in blocks if b["type"] == "layout"][0]
        titles = [[i["block"]["title"]["text"] for i in row["items"]] for row in grid["rows"]]
        # no leading emoji: a container's title bar shows one as the literal ':name:' text instead of the glyph (confirmed live)
        self.assertEqual(titles, [["What happened", "Impact"], ["What to do next", "Open"]])
        boxes = [i["block"] for row in grid["rows"] for i in row["items"]]
        self.assertTrue(all(b["type"] == "container" for b in boxes))
        self.assertTrue(all(len(k["text"]["text"]) <= 200 for b in boxes for k in b["child_blocks"] if k["type"] == "section"))
        self.assertIn("didn't reach SFDC Services", all_text(boxes[1]))

    def test_a_box_title_never_starts_with_an_emoji_but_its_subtitle_still_can(self):
        # Slack shows a container's title-bar emoji as the literal ':name:' text, not the glyph (confirmed live, 2026-11-21);
        # its subtitle renders the same emoji fine, so only the title has its leading icon stripped
        for features, subtitle_has_emoji in (("-bar +grid", False), ("-bar +grid +card_icons", True), ("-bar +grid +professional", False)):
            blocks, _, _ = self.short(slack_features=features)
            boxes = [i["block"] for b in blocks if b["type"] == "layout" for row in b["rows"] for i in row["items"]]
            self.assertTrue(boxes)
            for box in boxes:
                self.assertEqual(box["title"]["text"], ec.strip_lead_emoji(box["title"]["text"]))
            subtitles = [box.get("subtitle", {}).get("text", "") for box in boxes]
            self.assertEqual(any(sub != ec.strip_lead_emoji(sub) for sub in subtitles), subtitle_has_emoji)

    def test_a_box_body_is_rich_text_so_slack_never_folds_it_behind_show_more(self):
        # a section's text folds behind "Show more" inside a container even with expand: true (confirmed live); rich_text does not
        blocks, _, _ = self.short(slack_features="-bar +grid")
        boxes = [i["block"] for b in blocks if b["type"] == "layout" for row in b["rows"] for i in row["items"]]
        bodies = [k for b in boxes for k in b["child_blocks"] if "_text_" in k["block_id"]]
        self.assertTrue(bodies)
        self.assertTrue(all(k["type"] == "rich_text" for k in bodies), bodies)
        self.assertIn("didn't reach SFDC Services", all_text(bodies))
        self.assertIn("Check the source for repeated keys", all_text(bodies))
        # no mrkdwn escaping leaks into a rich_text element: it takes the display string as is, unlike a section's text
        facts = notifier_facts()
        facts["recipe_name"] = facts["story"]["functional"] = "A <b>&</b> recipe"
        blocks, _, _ = self.short(facts, slack_features="-bar +grid")
        boxes = [i["block"] for b in blocks if b["type"] == "layout" for row in b["rows"] for i in row["items"]]
        body = [k for b in boxes for k in b["child_blocks"] if k["block_id"] == "en_what_text_1"][0]
        self.assertEqual(body["elements"][0]["elements"][0]["text"], "A <b>&</b> recipe")

    def test_without_rich_a_box_body_falls_back_to_an_expanded_section(self):
        blocks, _, _ = self.short(slack_features="-bar +grid -rich")
        boxes = [i["block"] for b in blocks if b["type"] == "layout" for row in b["rows"] for i in row["items"]]
        bodies = [k for b in boxes for k in b["child_blocks"] if "_text_" in k["block_id"]]
        self.assertTrue(bodies)
        self.assertTrue(all(k["type"] == "section" and k["expand"] is True for k in bodies), bodies)

    def test_no_section_anywhere_is_folded_behind_show_more(self):
        # Slack collapses a section's text unless expand is on; every section this step builds is meant to be read in full
        for variant in (self.short(), self.short(slack_features="-grid")):
            blocks, _, _ = variant
            sections = [b for b in walk(blocks) if b.get("type") == "section" and "text" in b]
            self.assertTrue(sections)
            self.assertTrue(all(b.get("expand") is True for b in sections), sections)

    def test_without_the_grid_the_same_come_as_plain_sections_never_a_carousel(self):
        blocks, _, _ = self.short(slack_features="-grid")
        self.assertNotIn("layout", [b["type"] for b in blocks])
        self.assertTrue({"carousel", "container"}.isdisjoint({b["type"] for b in walk(blocks)}))
        text = all_text(blocks)
        for title in ("What happened", "Impact", "What to do next"):
            self.assertIn(title, text, title)

    def test_blank_look_is_the_short_one(self):
        blocks, out, world = self.blocks(slack_look="")
        self.assertEqual(out["look_used"], "new")
        self.assertIn("attachments", world.slack_calls("chat.postMessage")[0])    # the short look's red bar, the default
        self.assertTrue({"layout", "container", "carousel"}.isdisjoint({b["type"] for b in blocks}))

    def test_three_sections_in_business_order(self):
        blocks, _, _ = self.short(slack_features="-grid")
        titles = ("What happened", "Impact", "What to do next")
        sections = [b for b in blocks if b["type"] == "section" and any("*" + t + "*" in b["text"]["text"] for t in titles)]
        self.assertEqual([re.search(r"\*(.+?)\*", b["text"]["text"]).group(1) for b in sections], list(titles))
        self.assertIn("didn't reach SFDC Services", sections[1]["text"]["text"])

    def test_the_retry_verdict_is_not_repeated_in_the_what_to_do_next_card(self):
        # user, 2026-11-21: "Will not auto retry coming twice, remove it from bottom" -- it already sits in the top line
        for variant in (self.short(), self.short(slack_features="-grid")):
            blocks, _, _ = variant
            self.assertEqual(all_text(blocks).count("Will not auto retry"), 1)
        nxt = [b for b in self.short(slack_features="-grid")[0]
               if b["type"] == "section" and b["text"]["text"].startswith("✅ *What to do next*")][0]
        self.assertNotIn("·", nxt["text"]["text"].splitlines()[0])            # no dangling " · _ _" with nothing after it

    def test_nothing_technical(self):
        blocks, _, _ = self.short()
        text = all_text(blocks)
        for word in ("Technical details", "Recipe ID", "Full error", "Under the hood", "DUPLICATE_VALUE:Duplicate external id"):
            self.assertNotIn(word, text, word)
        self.assertTrue({"table", "context_actions", "carousel"}.isdisjoint({b["type"] for b in walk(blocks)}))

    def test_the_failed_records_are_the_paged_table_under_the_cards(self):
        blocks, _, _ = self.short()
        kinds = [b["type"] for b in blocks]
        self.assertLess(kinds.index("rich_text"), kinds.index("data_table"))     # the error, then the cards, then the table
        table = blocks[kinds.index("data_table")]
        self.assertEqual([c["text"] for c in table["rows"][0]], ["Application Id", "Application Primary Id", "Error Message"])
        self.assertEqual(len(table["rows"]), 5)
        blocks, _, _ = self.short(slack_features="-datatables")
        self.assertIn("table", [b["type"] for b in blocks])
        blocks, _, _ = self.short(slack_features="-datatables,-tables")
        self.assertFalse({"table", "data_table"} & {b["type"] for b in blocks})

    def test_no_records_no_table(self):
        blocks, _, _ = self.short(notifier_facts(dataArray=[]))
        self.assertNotIn("data_table", [b["type"] for b in blocks])

    # ---- sections: dividers around the error and the Take it line, and the Source > Workato > Target chain (user, 2026-11-21)

    OLD_LAYOUT = ["header", "section", "rich_text", "section", "section", "section", "section", "actions", "data_table",
                  "context", "context"]                                          # the short look before dividers and flow

    @staticmethod
    def flow_of(blocks):
        found = [b for b in blocks if b.get("block_id", "").startswith("en_flow")]
        return found[0]["elements"][0]["text"] if found else ""

    def flow_facts(self, **extra):
        facts = notifier_facts()
        facts.update(extra)
        return facts

    def test_dividers_separate_the_error_the_flow_the_summary_the_status_and_the_records(self):
        blocks, _, _ = self.short()
        kinds = [b["type"] for b in blocks]
        ids = [b.get("block_id", "") for b in blocks]
        status, error = ids.index(ec.STATUS_BLOCK_ID), kinds.index("rich_text")
        flow = next(i for i, x in enumerate(ids) if x.startswith("en_flow"))
        self.assertEqual((kinds[error - 1], kinds[error + 1]), ("divider", "divider"))
        self.assertEqual((kinds[flow - 1], kinds[flow + 1]), ("divider", "divider"))
        table = kinds.index("data_table")
        self.assertEqual(kinds[status - 1], "divider")                                     # the status is the last section, a divider above it
        self.assertEqual(status, len(kinds) - 1)
        self.assertEqual(kinds[table - 1], "divider")                                      # the records sit between the error and the flow
        self.assertEqual(kinds[kinds.index("actions") + 1], "divider")                     # after the summary and its buttons
        self.assertEqual(kinds.count("divider"), 6)                                        # error | records | meta | flow | summary | status

    def test_the_status_with_take_it_comes_after_what_to_do_next_and_the_buttons(self):
        # user, 2026-11-22: "keep the old formatting only, just bring the status section after What to do next"
        blocks, _, _ = self.short()
        kinds = [b["type"] for b in blocks]
        ids = [b.get("block_id", "") for b in blocks]
        status, buttons, error = ids.index(ec.STATUS_BLOCK_ID), kinds.index("actions"), kinds.index("rich_text")
        flow = next(i for i, x in enumerate(ids) if x.startswith("en_flow"))
        nxt = next(i for i, b in enumerate(blocks) if b["type"] == "section" and "What to do next" in b["text"]["text"])
        self.assertLess(error, flow)                                                       # the error and the flow stay first
        self.assertLess(flow, nxt)
        self.assertLess(nxt, buttons)
        self.assertEqual(kinds[buttons + 1:status], ["divider"])                           # only a divider between the buttons and the status
        self.assertEqual(blocks[status]["accessory"]["action_id"], ec.ACT_ACK)
        self.assertEqual(action_ids(blocks).count(ec.ACT_ACK), 1)

    def test_the_failed_records_come_right_after_the_error_and_before_where_it_broke(self):
        # user, 2026-11-22: "failed record section should come after error section"
        blocks, _, _ = self.short()
        kinds = [b["type"] for b in blocks]
        ids = [b.get("block_id", "") for b in blocks]
        flow = next(i for i, x in enumerate(ids) if x.startswith("en_flow"))
        error, table = kinds.index("rich_text"), kinds.index("data_table")
        nxt = next(i for i, b in enumerate(blocks) if b["type"] == "section" and "What to do next" in b["text"]["text"])
        self.assertEqual(kinds[error + 1:table], ["divider"])                              # only a divider between the error and the records
        self.assertLess(table, flow)
        self.assertLess(flow, nxt)
        self.assertIn("records_after_error", ec.DEFAULT_FEATURES)
        self.assertEqual(slack_problems(blocks), [])

    def test_minus_records_after_error_puts_the_failed_records_back_at_the_bottom(self):
        for features in ("-records_after_error", "-records_after_error -status_last"):
            blocks, _, _ = self.short(slack_features=features)
            kinds = [b["type"] for b in blocks]
            flow = next(i for i, b in enumerate(blocks) if b.get("block_id", "").startswith("en_flow"))
            actions = kinds.index("actions")
            self.assertLess(flow, kinds.index("data_table"), features)
            self.assertLess(actions, kinds.index("data_table"), features)
            self.assertFalse(any(a == b == "divider" for a, b in zip(kinds, kinds[1:])), kinds)
            self.assertEqual(slack_problems(blocks), [], features)

    def test_minus_status_last_puts_the_status_back_between_the_flow_and_the_summary(self):
        blocks, _, _ = self.short(slack_features="-status_last")
        ids = [b.get("block_id", "") for b in blocks]
        flow = next(i for i, x in enumerate(ids) if x.startswith("en_flow"))
        nxt = next(i for i, b in enumerate(blocks) if b["type"] == "section" and "What to do next" in b["text"]["text"])
        self.assertLess(flow, ids.index(ec.STATUS_BLOCK_ID))
        self.assertLess(ids.index(ec.STATUS_BLOCK_ID), nxt)
        self.assertEqual(slack_problems(blocks), [])

    def test_dividers_are_never_first_last_or_twice_in_a_row(self):
        for facts, features in ((None, ""), (notifier_facts(dataArray=[]), ""), (None, "-flow"), (None, "-bar +grid"),
                                (self.flow_facts(source="", target=""), ""), (None, "-rich")):
            blocks, _, _ = self.short(facts, slack_features=features)
            kinds = [b["type"] for b in blocks]
            self.assertNotEqual(kinds[0], "divider")
            self.assertNotEqual(kinds[-1], "divider")
            self.assertFalse(any(a == b == "divider" for a, b in zip(kinds, kinds[1:])), kinds)
            self.assertEqual(slack_problems(blocks), [], features)
            ids = [b["block_id"] for b in blocks if b["type"] == "divider"]
            self.assertEqual(len(ids), len(set(ids)))                              # each has its own block id

    def test_without_an_error_the_dividers_close_up_instead_of_doubling(self):
        facts = self.flow_facts(error_plain="", details={"facts": []})
        blocks, _, _ = self.short(facts)
        self.assertFalse([b for b in blocks if b.get("block_id", "").startswith("en_error")])   # really no error block
        kinds = [b["type"] for b in blocks]
        self.assertEqual(kinds[:4], ["header", "context", "divider", "data_table"])   # the records take the error's place
        self.assertTrue(any(b.get("block_id", "").startswith("en_flow") for b in blocks))
        self.assertFalse(any(a == b == "divider" for a, b in zip(kinds, kinds[1:])), kinds)
        self.assertEqual(slack_problems(blocks), [])

    def test_where_it_broke_keeps_the_tick_and_cross_and_drops_the_decorative_icons(self):
        # user, 2026-11-22: "remove emojis from this section: Where it broke", then "that green tick and cross was good"
        blocks, _, _ = self.short()
        flow = [b for b in blocks if b.get("block_id", "").startswith("en_flow")]
        self.assertEqual(len(flow), 1)
        self.assertEqual(flow[0]["type"], "context")
        lines = self.flow_of(blocks).split("\n")
        self.assertEqual(lines[0], "*Where it broke*")                                 # no compass, no legend after the label
        self.assertEqual(lines[1], "✅ Amazon S3   ➜   ✅ Workato   ➜   ❌ *SFDC Services*")   # the tick and the cross stay; the failed one is bold
        self.assertEqual(lines[2], "Source object: UOL Application files   ·   Target object: Application__c")
        self.assertEqual(sorted(set(self.EMOJI.findall(self.flow_of(blocks).replace("➜", "")))), ["✅", "❌"])   # nothing else
        kinds = [b["type"] for b in blocks]
        at = [b.get("block_id", "") for b in blocks].index(flow[0]["block_id"])
        self.assertEqual((kinds[at - 1], kinds[at + 1]), ("divider", "divider"))     # dividers around it, as asked

    def test_plus_flow_icons_brings_the_compass_and_the_detail_icons_back(self):
        self.assertIn("flow_icons", ec.SLACK_FEATURES)
        self.assertNotIn("flow_icons", ec.DEFAULT_FEATURES)                          # off by default
        lines = self.flow_of(self.short(slack_features="+flow_icons")[0]).split("\n")
        self.assertEqual(lines[0], "🧭 *Where it broke*")
        self.assertEqual(lines[1], "✅ Amazon S3   ➜   ✅ Workato   ➜   ❌ *SFDC Services*")      # the same marks with or without the switch
        self.assertEqual(lines[2], "📤 UOL Application files   ·   📥 Application__c")
        text = self.flow_of(self.short(self.flow_facts(failing=""), slack_features="+flow_icons")[0])
        self.assertEqual(text.split("\n")[1], "📤 Amazon S3   ➜   ⚙️ Workato   ➜   📥 SFDC Services")
        facts = self.flow_facts(step="12", errored_app="Salesforce", errored_action="Create record")
        self.assertEqual(self.flow_of(self.short(facts, slack_features="+flow_icons")[0]).split("\n")[2],
                         "📤 UOL Application files   ·   🔧 Step 12 · Salesforce › Create record   ·   📥 Application__c")
        self.assertEqual(slack_problems(self.short(slack_features="+flow_icons")[0]), [])

    def test_professional_where_it_broke_and_the_error_come_after_the_summary_and_its_buttons(self):
        blocks, _, _ = self.pro()
        ids = [b.get("block_id", "") for b in blocks]
        kinds = [b["type"] for b in blocks]
        error = next(i for i, x in enumerate(ids) if x.startswith("en_error"))
        flow = next(i for i, x in enumerate(ids) if x.startswith("en_flow"))
        self.assertLess(ids.index(ec.STATUS_BLOCK_ID), kinds.index("actions"))             # who has it, then what to do
        self.assertLess(kinds.index("actions"), flow)                                      # the plain-language part first ...
        self.assertLess(flow, error)                                                       # ... then where, then the raw error

    def test_a_workato_failure_crosses_workato_and_leaves_the_target_unreached(self):
        # the alert in the user's screenshot: the recipe's own `if` step on line 6 failed, nothing reached Salesforce
        facts = self.flow_facts(failing="workato", source="EDS", target="SFDC Customer Pulse Data", source_obj="", target_obj="",
                                step="6", step_title="if", errored_app="", errored_action="")
        text = self.flow_of(self.short(facts)[0])
        self.assertEqual(text.split("\n")[0], "*Where it broke*")
        self.assertEqual(text.split("\n")[1], "✅ EDS   ➜   ❌ *Workato*   ➜   ⚪ SFDC Customer Pulse Data")
        self.assertEqual(text.split("\n")[2], "Step 6 · if")
        old = self.flow_of(self.short(facts, slack_features="+flow_icons")[0])
        self.assertEqual(old.split("\n")[1], "✅ EDS   ➜   ❌ *Workato*   ➜   ⚪ SFDC Customer Pulse Data")
        self.assertEqual(old.split("\n")[2], "🔧 Step 6 · if")                          # only the detail line's icon differs

    def test_there_is_no_legend_line_ever(self):
        for failing in ("source", "workato", "target", ""):
            for features in ("", "+flow_icons"):
                text = self.flow_of(self.short(self.flow_facts(failing=failing), slack_features=features)[0])
                for word in ("not reached", " ok", "failed"):
                    self.assertNotIn(word, text.split("\n")[0])
                self.assertEqual(len(text.split("\n")[0]), len("🧭 *Where it broke*" if features else "*Where it broke*"))

    def test_a_source_failure_crosses_the_source_and_nothing_after_it_was_reached(self):
        text = self.flow_of(self.short(self.flow_facts(failing="source"))[0])
        self.assertEqual(text.split("\n")[1], "❌ *Amazon S3*   ➜   ⚪ Workato   ➜   ⚪ SFDC Services")
        self.assertNotIn("✅", text)
        self.assertNotIn("(failed)", text)

    def test_the_step_and_the_app_that_failed_are_in_the_line_under_the_chain(self):
        facts = self.flow_facts(step="12", errored_app="Salesforce", errored_action="Create record")
        self.assertEqual(self.flow_of(self.short(facts)[0]).split("\n")[2],
                         "Source object: UOL Application files   ·   Step 12 · Salesforce › Create record   ·   Target object: Application__c")

    def test_when_nobody_can_say_which_system_failed_there_is_no_verdict(self):
        text = self.flow_of(self.short(self.flow_facts(failing=""))[0])
        self.assertEqual(text.split("\n")[0], "*Where it broke*")
        self.assertEqual(text.split("\n")[1], "Amazon S3   ➜   Workato   ➜   SFDC Services")        # no verdict, so no mark and no idle icon
        for mark in ("✅", "❌", "⚪", "(failed)", "📤", "⚙️", "📥"):
            self.assertNotIn(mark, text)

    def test_with_only_one_end_known_the_other_gets_a_word(self):
        text = self.flow_of(self.short(self.flow_facts(source="", source_obj=""))[0])
        self.assertIn("Source system", text.split("\n")[1])

    def test_without_a_source_and_a_target_there_is_no_where_it_broke(self):
        blocks, _, _ = self.short(self.flow_facts(source="", target=""))
        self.assertEqual(self.flow_of(blocks), "")
        self.assertEqual(blocks[-1].get("block_id"), ec.STATUS_BLOCK_ID)             # the status with Take it closes the message
        self.assertEqual(slack_problems(blocks), [])

    def test_system_names_are_escaped_and_cannot_break_the_bold(self):
        text = self.flow_of(self.short(self.flow_facts(target="Acme <CRM> & *Co*", target_obj="a@b.com"), slack_mask_pii="yes")[0])
        self.assertIn("❌ *Acme &lt;CRM&gt; &amp; Co*", text)
        self.assertIn("Target object: •••@b.com", text)                               # emails are masked here as everywhere
        old = self.flow_of(self.short(self.flow_facts(target="Acme <CRM> & *Co*", target_obj="a@b.com"), slack_features="+flow_icons", slack_mask_pii="yes")[0])
        self.assertIn("❌ *Acme &lt;CRM&gt; &amp; Co*", old)
        self.assertIn("📥 •••@b.com", old)

    def test_a_long_name_is_cut_and_the_block_stays_within_slacks_limits(self):
        blocks, _, _ = self.short(self.flow_facts(source="S" * 500, target="T" * 500, source_obj="x" * 500, target_obj="y" * 500,
                                                  step="9" * 100, step_title="z" * 500))
        self.assertLessEqual(len(self.flow_of(blocks)), 600)
        self.assertEqual(slack_problems(blocks), [])

    # ---- the headline in context, and the diagnosis in sections (user, 2026-11-22)

    def test_the_headline_is_a_small_grey_context_block_under_the_title(self):
        facts = notifier_facts()
        blocks, _, _ = self.short(facts, slack_features="-meta_after_records")
        self.assertEqual([b["type"] for b in blocks[:3]], ["header", "context", "context"])
        head = blocks[1]
        self.assertTrue(head["block_id"].startswith("en_headline"))
        self.assertEqual(len(head["elements"]), 1)
        self.assertEqual(head["elements"][0]["text"], ec.sx(facts["headline"]))               # the headline itself, not bold
        self.assertFalse(head["elements"][0]["text"].startswith("*"))
        line = meta_text(blocks[2])
        self.assertIn("Will not auto retry", line)                                           # the retry line is a block of its own
        self.assertNotIn(facts["headline"][:30], line)

    def test_the_meta_line_is_a_small_grey_context_block(self):
        # user, 2026-11-23: "bring this section as context: Will not auto retry · 21 Nov · 8:52 PM PST · DEVELOPMENT"
        facts = notifier_facts()
        blocks, out, _ = self.short(facts, slack_features="-meta_after_records")
        meta = blocks[2]
        self.assertEqual(meta["type"], "context")
        self.assertTrue(meta["block_id"].startswith("en_meta"))
        self.assertEqual(len(meta["elements"]), 1)
        self.assertIn("*Will not auto retry*", meta["elements"][0]["text"])                 # the verdict stays bold, with its icon
        self.assertIn("⛔", meta["elements"][0]["text"])
        self.assertIn(facts["env"].upper(), meta["elements"][0]["text"])
        self.assertEqual(slack_problems(blocks), [])
        self.assertIn("meta_context", ec.SLACK_FEATURES)
        self.assertIn("meta_context", ec.DEFAULT_FEATURES)

    def test_minus_meta_context_puts_the_meta_line_back_as_a_section(self):
        facts = notifier_facts()
        old, _, _ = self.short(facts, slack_features="-meta_context -meta_after_records")
        self.assertEqual([b["type"] for b in old[:3]], ["header", "context", "section"])
        self.assertIn("Will not auto retry", old[2]["text"]["text"])
        new, _, _ = self.short(facts, slack_features="-meta_after_records")
        self.assertEqual(meta_text(old[2]), meta_text(new[2]))                              # the same words, only the block differs

    def test_the_meta_line_comes_after_the_error_and_the_records_before_where_it_broke(self):
        # user, 2026-12-01: "bring this part after failed record tables divider, before where it broke ... want people to pay
        # attention to error"
        facts = notifier_facts()
        blocks, _, _ = self.short(facts)
        kinds = [b["type"] for b in blocks]
        ids = [b.get("block_id", "") for b in blocks]
        meta = next(i for i, x in enumerate(ids) if x.startswith("en_meta"))
        flow = next(i for i, x in enumerate(ids) if x.startswith("en_flow"))
        error, table = kinds.index("rich_text"), kinds.index("data_table")
        self.assertEqual(kinds[:3], ["header", "context", "divider"])                     # the headline, then straight to the error
        self.assertLess(error, table)
        self.assertLess(table, meta)
        self.assertEqual(flow, meta + 2)
        self.assertEqual((kinds[meta - 1], kinds[meta + 1]), ("divider", "divider"))
        self.assertIn("*Will not auto retry*", meta_text(blocks[meta]))
        self.assertIn(facts["env"].upper(), meta_text(blocks[meta]))
        self.assertFalse(any(a == b == "divider" for a, b in zip(kinds, kinds[1:])), kinds)
        self.assertEqual(slack_problems(blocks), [])
        self.assertIn("meta_after_records", ec.SLACK_FEATURES)
        self.assertIn("meta_after_records", ec.DEFAULT_FEATURES)

    def test_minus_meta_after_records_puts_the_meta_line_back_under_the_headline(self):
        facts = notifier_facts()
        new, _, _ = self.short(facts)
        old, _, _ = self.short(facts, slack_features="-meta_after_records")
        self.assertEqual([b["type"] for b in old[:4]], ["header", "context", "context", "divider"])
        self.assertTrue(old[2]["block_id"].startswith("en_meta"))
        moved = next(b for b in new if b.get("block_id", "").startswith("en_meta"))
        self.assertEqual(meta_text(old[2]), meta_text(moved))                             # the same words, only the place differs
        for features in ("-status_last", "-records_after_error", "-flow", "-meta_context", "-dividers"):
            blocks, _, _ = self.short(facts, slack_features=features)
            kinds = [b["type"] for b in blocks]
            self.assertEqual(sum("Will not auto retry" in meta_text(b) for b in blocks), 1, features)
            self.assertFalse(any(a == b == "divider" for a, b in zip(kinds, kinds[1:])), (features, kinds))
            self.assertEqual(slack_problems(blocks), [], features)

    def test_without_the_headline_feature_it_is_the_old_bold_section(self):
        facts = notifier_facts()
        blocks, _, _ = self.short(facts, slack_features="-headline")
        self.assertEqual([b["type"] for b in blocks[:2]], ["header", "section"])
        self.assertTrue(blocks[1]["text"]["text"].startswith("*" + ec.sx(facts["headline"])))
        self.assertIn("headline", ec.SLACK_FEATURES)
        self.assertIn("headline", ec.DEFAULT_FEATURES)

    def test_the_headline_context_is_escaped_masked_and_never_empty(self):
        facts = self.flow_facts(headline="Failed <b> & mail me at a@b.com")
        blocks, _, _ = self.short(facts, slack_mask_pii="yes")
        self.assertEqual(blocks[1]["elements"][0]["text"], "Failed &lt;b&gt; &amp; mail me at •••@b.com")
        facts = self.flow_facts(headline="", error_plain="")
        blocks, _, _ = self.short(facts)
        self.assertEqual(slack_problems(blocks), [])
        for b in blocks:
            if b["type"] == "context":
                self.assertTrue(all(e["text"].strip() for e in b["elements"]))

    # ---- professional: summary first, details after, few emojis, local time (user, 2026-11-22)

    EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B50\u2B1C\u23F0\uFE0F]")      # arrows (➜) are U+279C: excluded below

    def test_the_status_and_take_it_come_right_under_the_title_not_in_the_middle(self):
        blocks, _, _ = self.pro()
        ids = [b.get("block_id", "") for b in blocks]
        self.assertEqual(ids.index(ec.STATUS_BLOCK_ID), 3)                               # title, headline, meta line, then the status
        self.assertEqual(blocks[ids.index(ec.STATUS_BLOCK_ID)]["accessory"]["action_id"], ec.ACT_ACK)

    def test_the_plain_language_part_comes_before_anything_technical(self):
        blocks, _, _ = self.pro(self.flow_facts())
        text = [all_text(b) for b in blocks]
        first = lambda needle: next(i for i, t in enumerate(text) if needle in t)
        self.assertLess(first("What happened"), first("Where it broke"))
        error = [b["type"] for b in blocks].index("rich_text")
        self.assertLess(first("What to do next"), first("Where it broke"))
        self.assertLess(first("Where it broke"), error)
        self.assertLess(first("Impact"), error)

    def test_professional_the_buttons_follow_what_to_do_next_before_the_technical_part(self):
        blocks, _, _ = self.pro()
        kinds = [b["type"] for b in blocks]
        ids = [b.get("block_id", "") for b in blocks]
        self.assertEqual(kinds[kinds.index("actions") - 1], "section")                     # right after the three sections
        self.assertIn("What to do next", all_text(blocks[kinds.index("actions") - 1]))
        self.assertLess(kinds.index("actions"), next(i for i, x in enumerate(ids) if x.startswith("en_flow")))

    def test_professional_keeps_emojis_for_the_severity_and_the_failed_system_only(self):
        blocks, _, _ = self.pro()
        title, flow = blocks[0], next(b for b in blocks if b.get("block_id", "").startswith("en_flow"))
        body = [b for b in blocks if b is not title and b is not flow]
        found = [c for c in self.EMOJI.findall(all_text(body)) if c != "➜"]
        self.assertEqual(found, [], "emoji left in the body: {}".format(found))             # buttons, titles, status, error, records
        marks = [c for c in self.EMOJI.findall(all_text(flow)) if c != "➜"]
        self.assertEqual(sorted(set(marks)), ["✅", "❌"])                                     # the tick and the cross, nothing else
        self.assertEqual(len(self.EMOJI.findall(all_text(title))), 0)                      # none: the siren is a :name:, the priority a word
        self.assertIn(":orange_alert:", all_text(title))
        self.assertEqual(self.flow_of(blocks).count("➜"), 2)                               # the arrows are not emoji and stay

    def test_the_default_keeps_the_old_wording_and_emojis_and_plus_professional_drops_them(self):
        blocks, _, _ = self.short()
        text = all_text(blocks)
        for old in ("🆕", "⛔", "✅ *What to do next*", "🙋 Take it", "♻️ Reprocess", "✅ Mark resolved", ":ai-: Diagnosis"):
            self.assertIn(old, text, old)
        self.assertNotIn("rotating_light", text)                                             # siren (default): no icon before Error, one in the title
        self.assertIn(":orange_alert: High", text)
        self.assertIn("rotating_light", all_text(self.short(slack_features="-siren")[0]))     # -siren: the old label
        for gone in ("📣", "📉", "🧭", "⏰", "🧠", notifier_facts()["category"]["icon"]):       # What happened, its category icon, Impact, Where it broke, the clock
            self.assertNotIn(gone, text, gone)
        self.assertIn("professional", ec.SLACK_FEATURES)
        self.assertNotIn("professional", ec.DEFAULT_FEATURES)                                 # opt-in
        self.assertIn("status_last", ec.DEFAULT_FEATURES)
        plain = all_text(self.pro()[0])
        for gone in ("🧭", "📣", "📉", "🆕", "⏰", "⛔", "🙋", "♻️", "🧠", ":ai-:", "rotating_light"):
            self.assertNotIn(gone, plain, gone)
        self.assertIn("Diagnosis", plain)                                                    # the button keeps its word, without the emoji
        self.assertNotIn("Diagnose with AI", plain)

    def test_professional_flow_has_no_icons_only_the_marks(self):
        text = self.flow_of(self.pro()[0])
        self.assertEqual(text.split("\n")[0], "*Where it broke*")
        self.assertEqual(text.split("\n")[2], "Source object: UOL Application files   ·   Target object: Application__c")
        text = self.flow_of(self.pro(self.flow_facts(failing=""))[0])
        self.assertEqual(text.split("\n")[1], "Amazon S3   ➜   Workato   ➜   SFDC Services")

    def test_professional_draws_the_time_in_each_readers_own_time_zone(self):
        facts = self.flow_facts()
        blocks, _, _ = self.pro(facts)
        meta = meta_text(blocks[2])
        stamp = int(ec.parse_when(facts["now"]).timestamp())
        self.assertIn("<!date^{}^{{date_short_pretty}} at {{time}}|".format(stamp), meta)
        self.assertIn("*Will not auto retry*", meta)                                        # the verdict is bold, no icon
        self.assertIn("Production" if facts["env"] == "Production" else facts["env"], meta)    # as written, not shouted in capitals
        self.assertNotIn(facts["env"].upper(), meta.replace(facts["env"], "")) if facts["env"].upper() != facts["env"] else None
        facts["now"] = ""
        blocks, _, _ = self.pro(facts)
        self.assertIn(facts["error_time"], meta_text(blocks[2]))                       # without a time the notifier's text is used

    def test_the_open_line_goes_when_slack_hands_the_emoji_back_as_its_name(self):
        # the bug in the screenshot: ":new: *Open* ..." was kept under every click because only the emoji itself was matched
        for old in (":new: *Open*  ·  nobody has picked this up yet", "🆕 *Open*  ·  nobody has picked this up yet",
                    "*Open*  ·  Nobody has taken this yet"):
            self.assertEqual(ec.stacked(old, "🙋 <@U1> *is looking into it*"), "🙋 <@U1> *is looking into it*", old)
        self.assertEqual(ec.stacked("🙋 <@U1> *is looking into it*\n:new: *Open*  ·  nobody has picked this up yet", "✅ *Resolved*"),
                         "✅ *Resolved*\n🙋 <@U1> *is looking into it*")

    def test_a_click_on_take_it_leaves_one_status_line_not_two(self):
        blocks, _, _ = self.short()
        status = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        slack_form = dict(status, text={"type": "mrkdwn", "text": "*Open*  ·  Nobody has taken this yet"})
        patched = [dict(slack_form) if b.get("block_id") == ec.STATUS_BLOCK_ID else dict(b) for b in blocks]
        self.assertTrue(ec.patch_blocks(patched, "🙋 <@U1> *is looking into it*", {ec.ACT_ACK}))
        text = [b for b in patched if b.get("block_id") == ec.STATUS_BLOCK_ID][0]["text"]["text"]
        self.assertEqual(text, "🙋 <@U1> *is looking into it*")
        self.assertNotIn("Open", text)

    def test_there_is_no_footer_line_by_default_and_plus_footer_brings_it_back(self):
        # user, 2026-11-22: "remove this part: Full details are in the email to IT Integration Solutions · #2ebf7001"
        facts = notifier_facts()
        blocks, _, _ = self.short(facts)
        text = all_text(blocks)
        self.assertNotIn("Full details are in the email", text)
        self.assertNotIn("#" + facts["signature"], text)
        self.assertNotEqual(blocks[-1].get("elements", [{}])[0].get("text", "")[:12], "Full details")
        self.assertIn("footer", ec.SLACK_FEATURES)
        self.assertNotIn("footer", ec.DEFAULT_FEATURES)
        for features in ("+footer", "+footer +professional"):
            back, _, _ = self.blocks(facts, slack_look="new", slack_features=features)
            self.assertIn("Full details are in the email", all_text(back[-1]), features)         # last again, as it was
            self.assertIn("#" + facts["signature"], all_text(back[-1]))
        for blocks in (self.short(facts)[0], self.pro(facts)[0], self.short(facts, slack_features="-bar +grid")[0]):
            self.assertNotIn("Full details are in the email", all_text(blocks))
            self.assertEqual(slack_problems(blocks), [])

    def test_without_the_footer_the_message_ends_on_the_records_and_never_on_a_divider(self):
        for facts in (None, notifier_facts(dataArray=[])):
            blocks, _, _ = self.short(facts)
            self.assertNotEqual(blocks[-1]["type"], "divider")
        blocks, _, _ = self.short(notifier_facts(dataArray=[]))
        self.assertEqual(blocks[-1]["type"], "section")                                       # the status with Take it is the last thing

    def test_what_happened_and_impact_have_no_emoji_but_what_to_do_next_keeps_its_tick(self):
        # user, 2026-11-22: "remove emojis from this section: What happened · Formula / data shape ... Impact"
        for features in ("", "-grid"):
            blocks, _, _ = self.short(slack_features=features)
            by_title = {}
            for b in blocks:
                if b["type"] == "section":
                    first = b["text"]["text"].splitlines()[0]
                    for title in ("What happened", "Impact", "What to do next"):
                        if title in first:
                            by_title[title] = first
            self.assertEqual(sorted(by_title), ["Impact", "What happened", "What to do next"])
            self.assertTrue(by_title["What happened"].startswith("*What happened*  ·  _"), by_title["What happened"])
            self.assertEqual(self.EMOJI.findall(by_title["What happened"]), [])               # not the megaphone, not the category icon
            self.assertTrue(by_title["Impact"].startswith("*Impact*"), by_title["Impact"])
            self.assertEqual(self.EMOJI.findall(by_title["Impact"]), [])
            self.assertTrue(by_title["What to do next"].startswith("✅ *What to do next*"))   # not named, so kept
        self.assertIn(notifier_facts()["category"]["label"], all_text(self.short()[0]))        # the category is still named, in words

    def test_plus_card_icons_brings_the_icons_back(self):
        blocks, _, _ = self.short(slack_features="+card_icons")
        text = all_text(blocks)
        for icon in ("📣", "📉", notifier_facts()["category"]["icon"]):
            self.assertIn(icon, text, icon)
        self.assertIn("card_icons", ec.SLACK_FEATURES)
        self.assertNotIn("card_icons", ec.DEFAULT_FEATURES)
        self.assertNotIn("✅ *What to do next*", all_text(self.pro()[0]))                    # professional drops that tick as well

    def test_the_alarm_clock_is_off_by_default_and_plus_clock_icon_brings_it_back(self):
        # user, 2026-11-22: "also remove the emoji clock"
        facts = self.flow_facts()
        meta = [meta_text(b) for b in self.short(facts)[0] if "Will not auto retry" in meta_text(b)][0]
        self.assertNotIn("⏰", meta)
        self.assertIn("⛔", meta)                                                          # the retry verdict keeps its icon
        self.assertIn(facts["error_time"], meta)                                           # the time itself is still there
        back = [meta_text(b) for b in self.short(facts, slack_features="+clock_icon")[0] if "Will not auto retry" in meta_text(b)][0]
        self.assertIn("⏰ " + facts["error_time"], back)
        self.assertIn("clock_icon", ec.SLACK_FEATURES)
        self.assertNotIn("clock_icon", ec.DEFAULT_FEATURES)
        self.assertNotIn("⏰", all_text(self.short(facts, slack_features="-headline")[0]))   # the old bold heading too

    def test_the_old_layout_is_one_input_away(self):
        # -dividers -flow -headline -status_last +footer = the short look exactly as it was before them (the old path is kept, behind the switch)
        blocks, out, _ = self.short(slack_features="-dividers -flow -headline -status_last -records_after_error +footer +card_icons +clock_icon")
        self.assertEqual([b["type"] for b in blocks], self.OLD_LAYOUT)
        self.assertEqual(self.flow_of(blocks), "")
        self.assertEqual(out["warnings"], [])
        self.assertEqual(slack_problems(blocks), [])

    def test_each_of_the_two_can_be_switched_off_alone(self):
        blocks, _, _ = self.short(slack_features="-flow")
        self.assertEqual(self.flow_of(blocks), "")
        self.assertEqual([b["type"] for b in blocks].count("divider"), 5)            # the flow's own divider goes with it
        blocks, _, _ = self.short(slack_features="-dividers")
        self.assertNotEqual(self.flow_of(blocks), "")
        self.assertNotIn("divider", [b["type"] for b in blocks])

    def test_dividers_and_flow_are_features_on_by_default(self):
        for name in ("dividers", "flow"):
            self.assertIn(name, ec.SLACK_FEATURES)
            self.assertIn(name, ec.DEFAULT_FEATURES)
        self.assertTrue({"dividers", "flow"} <= set(ec.slack_choice("all", ec.SLACK_FEATURES, ec.DEFAULT_FEATURES)))
        self.assertTrue({"dividers", "flow"}.isdisjoint(ec.slack_choice("none", ec.SLACK_FEATURES, ec.DEFAULT_FEATURES)))

    def test_slack_never_has_a_reason_to_peel_them(self):
        # a refusal that names no block peels the likeliest feature: a divider or a context block is never that one
        self.assertTrue({"dividers", "flow"}.isdisjoint(ec.SL_PEEL))
        self.assertTrue({"divider", "context"}.isdisjoint(ec.SL_FEATURE_OF))

    def test_the_grid_look_has_the_same_sections(self):
        blocks, _, _ = self.short(slack_features="-bar +grid")
        kinds = [b["type"] for b in blocks]
        self.assertEqual(kinds.count("divider"), 6)
        self.assertIn("layout", kinds)
        self.assertNotEqual(self.flow_of(blocks), "")
        self.assertEqual(slack_problems(blocks), [])

    def test_the_full_look_is_left_alone(self):
        out, world = self.post(slack_look="full")
        blocks = sent_blocks(world.slack_calls("chat.postMessage")[0])
        self.assertEqual(self.flow_of(blocks), "")                                   # it has its own 'Where it broke' card
        self.assertEqual(out["warnings"], [])

    def test_a_click_edits_the_status_line_and_leaves_the_dividers_and_the_chain_alone(self):
        blocks, _, _ = self.short()
        before = [(b["type"], b.get("block_id")) for b in blocks]
        flow = self.flow_of(blocks)
        patched = [dict(b) for b in blocks]
        self.assertTrue(ec.patch_blocks(patched, "🙋 *Taken* by <@U1>", {ec.ACT_ACK}))
        self.assertEqual([(b["type"], b.get("block_id")) for b in patched], before)   # nothing added, nothing lost
        self.assertEqual(self.flow_of(patched), flow)
        status = [b for b in patched if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertIn("Taken", status["text"]["text"])
        self.assertNotIn("accessory", status)                                        # the Take it button goes

    def test_a_click_in_the_attachment_still_finds_the_job_and_updates_the_message(self):
        blocks, _, _ = self.short()
        pl = payload(action_id=ec.ACT_ACK, value=json.loads(json.dumps(
            [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]["accessory"]["value"])),
            attachments=[{"color": ec.BAR_COLOR, "blocks": blocks}])
        world = World(stored=stored_row())
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main({"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW})
        finally:
            ec.http_json = original
        self.assertEqual((out["ok"], out["message_updated"]), (True, True))
        update = world.slack_calls("chat.update")[0]
        self.assertEqual([b["type"] for b in update["attachments"][0]["blocks"]], [b["type"] for b in blocks])

    def test_the_preview_file_is_blocks_only(self):
        with open(os.path.join(HERE, "testdata", "slack_preview.json"), encoding="utf-8") as handle:
            self.assertEqual(list(json.load(handle)), ["blocks"])               # Block Kit Builder refuses anything else

    REPEAT_MSG = ('422 Unprocessable Entity: {"error":{"type":"INVALID_VALUE_FOR_COLUMN",'
                  '"message":"Cannot update more than one record for fields to merge on"}}')

    @staticmethod
    def texts(blocks):
        return json.dumps(blocks, ensure_ascii=False)

    def test_what_happened_is_left_out_when_it_only_repeats_the_error(self):
        # user, 2026-12-09: with AI off the card was the raw message a second time
        facts = notifier_facts(ai="off", error_details=self.REPEAT_MSG, dataArray=[], show_sections="")
        blocks, _, _ = self.short(facts)
        plain = [b for b in blocks if b["type"] == "section" and "What happened" in b["text"]["text"]]
        self.assertEqual(plain, [])
        self.assertIn("*Impact*", self.texts(blocks))
        buttons = [e["text"]["text"] for b in blocks if b["type"] == "actions" for e in b["elements"]]
        self.assertIn("View job", buttons)                                    # the button of the left-out card stays
        grid, _, _ = self.short(facts, slack_features="+grid")
        text = self.texts(grid)
        self.assertNotIn('"title": {"type": "plain_text", "text": "What happened"', text)
        self.assertIn('"text": "Impact"', text)

    def test_a_short_error_is_not_shown_twice_either(self):
        # user, 2026-12-09: an error that was just "theer" showed in the Error block and again under What happened
        facts = notifier_facts(ai="off", error_details="theer", dataArray=[], show_sections="")
        blocks, _, _ = self.short_default(facts)                     # the default look: no headline line either
        self.assertNotIn("*What happened*", self.texts(blocks))
        self.assertEqual(self.texts(blocks).count("theer"), 1)
        self.assertFalse(ec.repeats_error("error", dict(facts, error_plain="Unknown error happened", details={}), {"slack_mask_pii": False}))   # a word inside a longer error is not a repeat

    def test_what_happened_stays_when_it_says_something_the_error_does_not(self):
        facts = notifier_facts(ai="off", error_details=self.REPEAT_MSG, dataArray=[], show_sections="")
        facts["story"] = dict(facts.get("story") or {}, functional="The upsert into Airtable found two people with the same email.")
        blocks, _, _ = self.short(facts)
        self.assertIn("*What happened*", self.texts(blocks))
        self.assertIn("two people with the same email", self.texts(blocks))

    def test_the_chip_leaves_out_codes_the_error_text_already_has(self):
        text = self.REPEAT_MSG
        self.assertEqual(ec.new_codes([["INVALID_VALUE_FOR_COLUMN", 1], ["HTTP 422", 1]], text), [])
        self.assertEqual(ec.new_codes([["INVALID_VALUE_FOR_COLUMN", 1], ["HTTP 500", 2]], text), [("HTTP 500", 2)])
        self.assertEqual(ec.new_codes([["HTTP 422", 1]], "35,422 records failed"), [("HTTP 422", 1)])   # a part of a bigger number is not it
        facts = notifier_facts(ai="off", error_details=text, dataArray=[], show_sections="")
        blocks, _, _ = self.short(facts)
        error = [b for b in blocks if b.get("block_id", "").startswith("en_error")][0]
        label = error["elements"][0]["elements"]
        self.assertEqual([e["text"] for e in label], ["Error"])               # no chip left: both codes are in the message

    def test_the_buttons_sit_in_the_boxes(self):
        blocks, _, _ = self.short(slack_features="-bar +grid")
        boxes = {i["block"]["title"]["text"]: i["block"] for b in blocks if b["type"] == "layout" for r in b["rows"] for i in r["items"]}
        nxt = [k for k in boxes["What to do next"]["child_blocks"] if k["type"] == "actions"][0]
        self.assertEqual(nxt["block_id"], "{}|{}|{}".format(ec.ACTIONS_BLOCK_ID, MASTER, RECIPE))
        self.assertEqual([e["action_id"] for e in nxt["elements"]], [ec.ACT_REPROCESS, ec.ACT_RESOLVE, ec.ACT_GENIE])
        self.assertEqual(nxt["elements"][0]["confirm"]["confirm"]["text"], "Yes, reprocess")
        opened = [k for k in boxes["Open"]["child_blocks"] if k["type"] == "actions"][0]
        self.assertEqual([e["text"]["text"] for e in opened["elements"]], ["View job", "Error file"])
        self.assertTrue(all(e["action_id"].startswith(ec.LINK_PREFIX) for e in opened["elements"]))

    def test_without_the_grid_the_buttons_are_one_row(self):
        blocks, _, _ = self.short(slack_features="-grid")
        rows = [b for b in blocks if b["type"] == "actions"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["block_id"], "{}|{}|{}".format(ec.ACTIONS_BLOCK_ID, MASTER, RECIPE))
        labels_and_ids = [(e["text"]["text"], e.get("action_id")) for e in row["elements"]]
        self.assertIn("View job", [label for label, _ in labels_and_ids])
        self.assertIn(ec.ACT_REPROCESS, [action_id for _, action_id in labels_and_ids])
        self.assertIn(ec.ACT_RESOLVE, [action_id for _, action_id in labels_and_ids])
        reprocess = next(e for e in row["elements"] if e["action_id"] == ec.ACT_REPROCESS)
        self.assertEqual(reprocess["confirm"]["confirm"]["text"], "Yes, reprocess")

    def test_a_click_in_a_grid_box_works_and_takes_the_button_away(self):
        blocks, _, _ = self.short(slack_features="-bar +grid")
        grid = [b for b in blocks if b["type"] == "layout"][0]
        nxt = [k for i in grid["rows"][1]["items"] for k in i["block"]["child_blocks"] if k.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)][0]
        button = nxt["elements"][0]
        message = {"attachments": [{"color": ec.BAR_COLOR, "blocks": blocks}]}
        pl = payload(action_id=ec.ACT_REPROCESS, value=button["value"], attachments=message["attachments"], block_id=nxt["block_id"])
        world = World(stored=stored_row())
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main({"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW})
        finally:
            ec.http_json = original
        self.assertEqual((out["ok"], out["reprocess_enqueued"], out["message_updated"]), (True, True, True))
        update = world.slack_calls("chat.update")[0]
        self.assertEqual(update["attachments"][0]["color"], ec.BAR_COLOR)          # the red bar stays
        left = action_ids(update["attachments"][0]["blocks"])
        self.assertNotIn(ec.ACT_REPROCESS, left)
        self.assertIn(ec.ACT_RESOLVE, left)
        self.assertIn("Reprocess queued", all_text([b for b in update["attachments"][0]["blocks"] if b.get("block_id") == ec.STATUS_BLOCK_ID]))

    def test_a_click_finds_the_job_in_a_grid_box_without_a_value(self):
        blocks, _, _ = self.short()
        click = ec.parse_click({"payload": json.dumps(payload(action_id=ec.ACT_ACK, value="", block_id="x",
                                                              attachments=[{"blocks": blocks}]))})
        self.assertEqual(ec.job_context(click)["master"], MASTER)

    def test_a_click_on_the_button_row_works_and_takes_the_button_away(self):
        blocks, _, _ = self.short(slack_features="-grid")
        row = [b for b in blocks if b["type"] == "actions"][0]
        button = next(e for e in row["elements"] if e["action_id"] == ec.ACT_REPROCESS)
        pl = payload(action_id=ec.ACT_REPROCESS, value=button["value"], blocks=blocks, block_id=row["block_id"])
        world = World(stored=stored_row())
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main({"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW})
        finally:
            ec.http_json = original
        self.assertEqual((out["ok"], out["reprocess_enqueued"], out["message_updated"]), (True, True, True))
        update = world.slack_calls("chat.update")[0]
        left = action_ids(update["blocks"])
        self.assertNotIn(ec.ACT_REPROCESS, left)
        self.assertIn(ec.ACT_RESOLVE, left)
        self.assertIn(ec.ACT_ACK, left)                                             # nobody has taken it yet
        self.assertIn("Reprocess queued", all_text([b for b in update["blocks"] if b.get("block_id") == ec.STATUS_BLOCK_ID]))

    def test_the_status_line_has_a_take_it_button(self):
        blocks, _, _ = self.short()
        status = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertEqual(status["type"], "section")
        self.assertIn("Open", status["text"]["text"])
        self.assertTrue(status["text"]["text"].startswith("🆕"))
        button = status["accessory"]
        self.assertEqual((button["text"]["text"], button["action_id"]), ("🙋 Take it", ec.ACT_ACK))
        self.assertEqual(json.loads(button["value"])["m"], MASTER)
        self.assertEqual(action_ids(blocks).count(ec.ACT_ACK), 1)                     # only there

    def test_taking_it_shows_who_and_takes_the_button_away(self):
        blocks, _, _ = self.short()
        status = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        pl = payload(action_id=ec.ACT_ACK, value=status["accessory"]["value"], blocks=blocks, block_id=ec.STATUS_BLOCK_ID)
        world = World(stored=stored_row())
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main({"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW})
        finally:
            ec.http_json = original
        self.assertEqual((out["ok"], out["action"], out["result"]), (True, "acknowledge", "Taken by Ada Lovelace"))
        update = world.slack_calls("chat.update")[0]
        new = [b for b in update["blocks"] if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertEqual(new["type"], "section")
        self.assertTrue(new["text"]["text"].startswith("🙋 <@U0ADA0001> *is looking into it*"))
        self.assertNotIn("Open", new["text"]["text"])
        self.assertNotIn("accessory", new)                                         # nobody takes it twice
        self.assertIn(ec.ACT_REPROCESS, action_ids(update["blocks"]))               # the rest stays
        self.assertEqual(world.stored["rec-1"]["Acknowledged By"], "Ada Lovelace")

    def test_without_a_job_the_status_is_a_plain_line(self):
        facts = notifier_facts()
        facts["master"] = facts["job_handle"] = facts["recipe_id"] = ""
        blocks, _, _ = self.short(facts)
        status = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertEqual(status["type"], "context")

    def test_the_plain_card_has_take_it_too(self):
        _, world = self.post(slack_look="old")
        card = world.slack_calls("chat.postMessage")[0]["attachments"][0]
        status = [b for b in card["blocks"] if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertEqual(status["accessory"]["action_id"], ec.ACT_ACK)

    def test_a_click_without_a_value_finds_the_job_in_the_card(self):
        blocks, _, _ = self.short(slack_features="-grid")
        click = ec.parse_click({"payload": json.dumps(payload(action_id=ec.ACT_ACK, value="", blocks=blocks, block_id="x"))})
        self.assertEqual(ec.job_context(click)["master"], MASTER)

    def test_a_retry_already_queued_has_no_reprocess_button(self):
        facts = notifier_facts()
        facts["repeat"] = dict(facts["repeat"], attempted=True, enqueued=True)
        blocks, _, _ = self.short(facts)
        ids = action_ids(blocks)
        self.assertNotIn(ec.ACT_REPROCESS, ids)
        self.assertIn(ec.ACT_ACK, ids)

    def test_without_buttons_the_row_is_links_only(self):
        blocks, _, _ = self.short(slack_buttons="none", slack_features="-grid")
        rows = [b for b in blocks if b["type"] == "actions"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(all("url" in e for e in rows[0]["elements"]))
        self.assertFalse([e for e in rows[0]["elements"] if e["action_id"].startswith(ec.ACTION_PREFIX)])

    def test_a_refused_grid_goes_straight_to_plain_sections_in_one_retry(self):
        # there is no carousel stage left to fall back to in between: a refused grid goes straight to sections. -bar here
        # since grid is requested on purpose (+grid): with bar also on this is the exact live failure below, not this one
        def refuse(p):
            return ["unsupported type: layout [json-pointer:/blocks/{}/type]".format(i)
                    for i, b in enumerate(sent_blocks(p)) if b["type"] == "layout"][:1]
        out, world = self.post(world=World(stored=stored_row(), refuse=refuse), slack_look="new", slack_features="-bar +grid")
        posts = world.slack_calls("chat.postMessage")
        self.assertEqual(len(posts), 2)                                          # one refusal, one retry: no carousel in between
        last = sent_blocks(posts[-1])
        self.assertEqual(out["look_used"], "new (without grid)")
        self.assertTrue({"layout", "carousel", "container"}.isdisjoint({b["type"] for b in last}))
        self.assertNotIn("attachments", posts[-1])                               # -bar: nothing to keep
        row = [b for b in last if b["type"] == "actions"][0]
        self.assertTrue(row["block_id"].startswith(ec.ACTIONS_BLOCK_ID))
        self.assertIn(ec.ACT_REPROCESS, [e["action_id"] for e in row["elements"]])
        self.assertLessEqual(len(last), 19)                                      # headline, meta, error, flow, status, five dividers, three sections, the button row, the table, two context lines
        self.assertEqual(slack_problems(last), [])

    def test_plus_bar_a_refused_grid_falls_back_but_keeps_the_attachment(self):
        # this is exactly what happened live (2026-11-21): the grid's layout block was refused inside the attachment. bar is
        # already the default; +grid asks for the grid on top of it, which is what triggers the conflict
        def refuse(p):
            return ["ERROR] Block type is not supported in this container [json-pointer:/attachments/0/blocks/{}".format(i)
                    for i, b in enumerate(sent_blocks(p)) if b["type"] == "layout"][:1]
        out, world = self.post(world=World(stored=stored_row(), refuse=refuse), slack_look="new", slack_features="+grid")
        posts = world.slack_calls("chat.postMessage")
        self.assertEqual(len(posts), 2)
        last = sent_blocks(posts[-1])
        self.assertEqual(out["look_used"], "new (without grid)")
        self.assertTrue({"layout", "carousel", "container"}.isdisjoint({b["type"] for b in last}))
        self.assertIn("attachments", posts[-1])
        self.assertEqual(posts[-1]["attachments"][0]["color"], ec.BAR_COLOR)

    def test_emails_are_masked_and_the_mention_is_kept(self):
        facts = notifier_facts(error_details="Could not email jane.doe@example.com")
        facts["headline"] = "Could not email jane.doe@example.com"
        blocks, _, _ = self.short(facts, slack_mention="<!subteam^S01>", slack_mask_pii="yes")
        text = all_text(blocks)
        self.assertNotIn("jane.doe@example.com", text)
        self.assertIn("<!subteam^S01>", text)

    def test_huge_texts_still_fit(self):
        facts = notifier_facts()
        facts["story"]["functional"] = "word " * 400
        facts["story"]["steps"] = ["step " * 80] * 5
        facts["headline"] = "h" * 900
        blocks, _, _ = self.short(facts)
        self.assertEqual(slack_problems(blocks), [])

    def test_a_short_alert_from_the_inputs_alone(self):
        blocks, _, _ = self.short(ec.minimal_facts({"recipe_name": "R", "error_details": "boom", "priority": "Critical",
                                                    "job_url": "https://app.workato.com/recipes/1/job/j-1"}))
        self.assertEqual(slack_problems(blocks), [])
        self.assertIn("Critical", all_text(blocks))


class TestSchemas(unittest.TestCase):
    def load(self, name):
        with open(os.path.join(HERE, name), encoding="utf-8") as handle:
            return json.load(handle)

    def test_input_schema(self):
        self.assertEqual([f["name"] for f in self.load("error_slack_input_schema.json")], list(ec.INPUT_NAMES))

    def test_output_schema(self):
        names = [f["name"] for f in self.load("error_slack_output_schema.json")]
        self.assertEqual(names, [k for k, _ in ec.OUTPUT_DEFAULTS])
        out = ec.main({})
        self.assertEqual(set(out), set(names))

    def test_the_sample_payload_runs(self):
        with open(os.path.join(HERE, "testdata", "click_reprocess.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        world = World(stored=stored_row())
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main(dict(data, workato_api_token="t", slack_bot_token="s", now=NOW))
        finally:
            ec.http_json = original
        self.assertEqual((out["ok"], out["action"], out["reprocess_enqueued"]), (True, "reprocess", True))


class WorldBlocksRefused(World):
    """A Slack that refuses any message with blocks (invalid_blocks) and takes plain text."""

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if url.startswith(ec.SLACK_API) and url.endswith("chat.postMessage") and (payload or {}).get("blocks"):
            self.calls.append((method, url, payload))
            self.slack.append(("chat.postMessage(refused)", payload))
            return {"ok": False, "error": "invalid_blocks", "response_metadata": {"messages": ["bad [json-pointer:/blocks/1]"]}}, None
        return World.__call__(self, method, url, headers, payload, timeout)


class TestDiagnose(PostCase):
    """'Diagnosis' (:ai-:): the click returns a prompt for the genie and where to answer; the second call puts the analysis into the
    "Diagnosing..." reply."""

    ANSWER = ("## In plain words\nThe **customer data** did not reach Salesforce.\n\n"
              "**What happened, step by step**\n- ✅ Trigger received the file\n- ❌ Step 6 `if` failed: <@U0EVIL999> & more\n\n"
              "See [the job](https://app.workato.com/recipes/1/job/j-1) for details.\n\n---\n\n*Confidence*: high")

    def alert(self, **extra):
        blocks, _, _ = self.blocks(None, slack_look="new", **extra)
        return blocks

    def diagnose(self, blocks=None, world=None, **extra):
        blocks = blocks if blocks is not None else self.alert()
        status = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        pl = payload(action_id=ec.ACT_GENIE, value=status["accessory"]["value"], attachments=[{"color": ec.BAR_COLOR, "blocks": blocks}])
        world = world or World(stored=stored_row(**{"Error Message": "Error calculating input for field 'condition': (missing field value) greater than 0",
                                                    "Source System": "EDS", "Target System": "SFDC", "Job URL": "https://app.workato.com/recipes/70000001/job/j-1"}))
        data = {"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW}
        data.update(extra)
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main(data)
        finally:
            ec.http_json = original
        return out, world

    def answer(self, context, world=None, **extra):
        world = world or World(stored=stored_row())
        data = {"genie_response": self.ANSWER, "genie_context": context, "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW}
        data.update(extra)
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main(data)
        finally:
            ec.http_json = original
        return out, world

    # ---- the button
    def test_the_action_id_is_the_one_the_recipe_filters_on(self):
        self.assertEqual(ec.ACT_GENIE, "error_notification_call_genie")
        self.assertTrue(ec.ACT_GENIE.startswith(ec.ACTION_PREFIX))                      # the one trigger filter catches it
        self.assertEqual(ec.ACTIONS[ec.ACT_GENIE], "call_genie")
        self.assertIn("call_genie", ec.HANDLERS)

    def test_the_alert_has_a_diagnose_button_and_the_row_has_five(self):
        blocks = self.alert(slack_features="-flow")
        row = [b for b in blocks if b["type"] == "actions"][0]
        labels = [e["text"]["text"] for e in row["elements"]]
        self.assertIn(":ai-: Diagnosis", labels)                                        # the workspace emoji and one word
        self.assertEqual(len(labels), 5)                                                  # View job, Error file, Reprocess, Resolve, Diagnose
        button = [e for e in row["elements"] if e["action_id"] == ec.ACT_GENIE][0]
        self.assertEqual(json.loads(button["value"])["m"], MASTER)                        # it carries the job like the others
        self.assertNotIn("confirm", button)                                               # read-only: no popup
        self.assertEqual(ec.slack_choice("-diagnose", ec.SLACK_BUTTONS, ec.SLACK_BUTTONS) & {"diagnose"}, frozenset())
        self.assertEqual(slack_problems(blocks), [])

    def test_the_button_can_be_switched_off_and_is_in_the_full_look_and_the_grid(self):
        out, world = self.post(slack_look="new", slack_buttons="-diagnose")
        self.assertNotIn(ec.ACT_GENIE, action_ids(sent_blocks(world.slack_calls("chat.postMessage")[0])))
        for extra in ({"slack_look": "full"}, {"slack_look": "new", "slack_features": "-bar +grid"}):
            blocks, _, _ = self.blocks(None, **extra)
            self.assertEqual(action_ids(blocks).count(ec.ACT_GENIE), 1, extra)

    # ---- the click
    def test_the_click_returns_a_prompt_and_where_to_answer(self):
        out, world = self.diagnose()
        self.assertEqual((out["ok"], out["action"], out["genie_requested"], out["result"]), (True, "call_genie", True, "AI diagnosis requested"))
        prompt = out["genie_prompt"]
        for needle in (MASTER, RECIPE, "missing field value", "EDS > Workato > SFDC", "Priority: High", "Walk the job from its start",
                       "Business impact", "Root cause", "How to fix it", "Do not guess what a tool can tell you"):
            self.assertIn(needle, prompt, needle)
        self.assertLessEqual(len(prompt), 12000)
        context = json.loads(out["genie_context"])
        self.assertEqual((context["channel"], context["thread_ts"], context["progress_ts"], context["master"]), (CHANNEL, TS, REPLY_TS, MASTER))
        self.assertEqual((context["user_id"], context["user_name"]), ("U0ADA0001", "Ada Lovelace"))

    def test_the_prompt_carries_the_alert_text_but_never_the_failed_records(self):
        blocks = self.alert()
        table = [b for b in blocks if b["type"] == "data_table"][0]
        table["rows"].append([{"type": "raw_text", "text": "learner.person@example.com"}, {"type": "raw_text", "text": "SECRET-LEARNER-ID-777"},
                              {"type": "raw_text", "text": "bad value"}])
        out, _ = self.diagnose(blocks)
        prompt = out["genie_prompt"]
        self.assertNotIn("SECRET-LEARNER-ID-777", prompt)
        self.assertNotIn("learner.person@example.com", prompt)
        self.assertIn("didn't reach SFDC Services", prompt)                                # what the alert says is there
        self.assertNotIn("Take it", prompt)                                                # not a button's label

    def test_emails_in_the_error_are_masked_in_the_prompt(self):
        world = World(stored=stored_row(**{"Error Message": "no access for jane.doe@example.com"}))
        out, _ = self.diagnose(world=world)
        self.assertNotIn("jane.doe@example.com", out["genie_prompt"])
        self.assertIn("•••@example.com", out["genie_prompt"])

    def test_the_click_tells_the_thread_and_puts_the_request_in_grey_at_the_bottom(self):
        # user, 2026-11-23: "take it button is going up when someone asked for a diagnosis ... keep this update in context at the bottom"
        before = self.alert()
        status_before = [b for b in before if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        out, world = self.diagnose(before)
        progress = world.slack_calls("chat.postMessage")[0]
        self.assertEqual((progress["channel"], progress["thread_ts"]), (CHANNEL, TS))
        self.assertEqual(progress["text"], ":ai-: Diagnosing…")
        self.assertEqual([b["type"] for b in progress["blocks"]], ["section", "context"])
        self.assertEqual(progress["blocks"][0]["text"]["text"], ":ai-: Diagnosing…  :loading-2:")   # just the line and the spinner
        self.assertEqual(progress["blocks"][1]["elements"][0]["text"], "Asked by Ada Lovelace")      # who asked, small and grey
        self.assertNotIn("minute", all_text(progress))                                             # the long sentence is gone
        update = world.slack_calls("chat.update")[0]
        blocks = update["attachments"][0]["blocks"]
        status = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertEqual(status["text"]["text"], status_before["text"]["text"])                     # the status is untouched: Open ...
        self.assertEqual(status["accessory"]["action_id"], ec.ACT_ACK)                              # ... with Take it beside it
        last = blocks[-1]
        self.assertEqual((last["type"], last["block_id"]), ("context", ec.ACTIVITY_BLOCK_ID))       # the request, small and grey, last
        self.assertEqual(len(last["elements"]), 1)
        self.assertTrue(last["elements"][0]["text"].startswith(":ai-: *Diagnosis requested* by <@U0ADA0001>"))
        self.assertEqual(len(blocks), len(before) + 1)                                              # nothing else moved
        left = action_ids(blocks)
        for keep in (ec.ACT_REPROCESS, ec.ACT_RESOLVE, ec.ACT_GENIE, ec.ACT_ACK):          # nothing is used up: it can be asked again
            self.assertIn(keep, left)
        self.assertEqual(world.stored["rec-1"]["Last Action"], "Diagnose")
        self.assertEqual(slack_problems(blocks), [])

    def test_asking_again_stacks_in_the_same_grey_block_newest_first(self):
        blocks = self.alert()
        ec.patch_activity(blocks, "first")
        ec.patch_activity(blocks, "second")
        activity = [b for b in blocks if b.get("block_id") == ec.ACTIVITY_BLOCK_ID]
        self.assertEqual(len(activity), 1)
        self.assertIs(blocks[-1], activity[0])
        self.assertEqual(activity[0]["elements"][0]["text"], "second\nfirst")
        for n in range(8):
            ec.patch_activity(blocks, "line {}".format(n))
        self.assertEqual(len(activity[0]["elements"][0]["text"].split("\n")), ec.STATUS_LINES)    # capped like the status line
        out, world = self.diagnose(blocks)                                                          # a real click on that message
        last = world.slack_calls("chat.update")[0]["attachments"][0]["blocks"][-1]
        self.assertTrue(last["elements"][0]["text"].startswith(":ai-: *Diagnosis requested*"))
        self.assertEqual(len([b for b in world.slack_calls("chat.update")[0]["attachments"][0]["blocks"]
                              if b.get("block_id") == ec.ACTIVITY_BLOCK_ID]), 1)

    def test_diagnosis_on_status_is_the_old_way_the_request_above_open(self):
        out, world = self.diagnose(diagnosis_on_status="yes")
        update = world.slack_calls("chat.update")[0]
        blocks = update["attachments"][0]["blocks"]
        status = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        lines = status["text"]["text"].split("\n")
        self.assertTrue(lines[0].startswith(":ai-: *Diagnosis requested* by <@U0ADA0001>"))         # the request first ...
        self.assertEqual(lines[1], "🆕 *Open*  ·  nobody has picked this up yet")                    # ... Open stays under it
        self.assertEqual(status["accessory"]["action_id"], ec.ACT_ACK)
        self.assertNotIn(ec.ACTIVITY_BLOCK_ID, [b.get("block_id") for b in blocks])
        self.assertIn("diagnosis_on_status", ec.INPUT_NAMES)

    def test_asking_twice_keeps_one_open_line_last_and_taking_it_then_replaces_it(self):
        once = ":ai-: *Diagnosis requested* by <@U1> · t1\n:new: *Open*  ·  nobody has picked this up yet"
        twice = ec.stacked(once, ":ai-: *Diagnosis requested* by <@U2> · t2", keep_open=True)
        self.assertEqual(twice.split("\n"), [":ai-: *Diagnosis requested* by <@U2> · t2", ":ai-: *Diagnosis requested* by <@U1> · t1",
                                              ":new: *Open*  ·  nobody has picked this up yet"])
        taken = ec.stacked(twice, "🙋 <@U3> *is looking into it* · t3")                    # a click that changes the owner: Open goes
        self.assertEqual(taken.split("\n")[0], "🙋 <@U3> *is looking into it* · t3")
        self.assertNotIn("Open", taken)
        many = once
        for n in range(8):                                                                  # the cap never pushes the Open line out
            many = ec.stacked(many, ":ai-: *Diagnosis requested* by <@U{}> · t".format(n), keep_open=True)
        self.assertEqual(len(many.split("\n")), ec.STATUS_LINES)
        self.assertTrue(many.split("\n")[-1].startswith(":new:"))

    def test_without_thread_replies_there_is_still_a_prompt(self):
        out, world = self.diagnose(thread_reply=False)
        self.assertTrue(out["genie_requested"])
        self.assertFalse(world.slack_calls("chat.postMessage"))
        self.assertEqual(json.loads(out["genie_context"])["progress_ts"], "")

    def test_without_a_job_it_is_refused(self):
        pl = payload(action_id=ec.ACT_GENIE, value="", block_id="x", blocks=[])
        out, world = Patched.click(self, pl, world=World(stored={}))
        self.assertEqual((out["refused"], out["genie_requested"]), ("no job", False))

    def test_without_the_error_log_the_prompt_still_has_the_ids_and_the_alert(self):
        out, _ = self.diagnose(workato_api_token="")
        self.assertTrue(out["genie_requested"])
        self.assertIn(MASTER, out["genie_prompt"])
        self.assertIn("no workato_api_token", " ".join(out["warnings"]))

    # ---- the answer
    def test_the_answer_replaces_the_diagnosing_reply_in_the_same_place(self):
        # user, 2026-11-22: "i dont want to see 'AI diagnosis . ready below' ... just update this message with the diagnosis, store the thread id"
        context = json.loads(self.diagnose()[0]["genie_context"])
        out, world = self.answer(json.dumps(context))
        self.assertEqual((out["ok"], out["mode"], out["genie_posted"], out["result"]), (True, "genie", True, "AI diagnosis posted"))
        self.assertFalse(world.slack_calls("chat.postMessage"))                          # no second message, no "ready below"
        edits = world.slack_calls("chat.update")
        self.assertEqual(len(edits), 1)
        edit = edits[0]
        self.assertEqual((edit["channel"], edit["ts"]), (CHANNEL, context["progress_ts"]))   # the reply the click stored, not the alert
        self.assertNotIn("thread_ts", edit)
        kinds = [b["type"] for b in edit["blocks"]]
        self.assertEqual((kinds[0], kinds[-2], kinds[-1]), ("header", "context", "context_actions"))   # the thumbs close it
        self.assertEqual(edit["blocks"][0]["text"]["text"], ":ai-: In plain words")         # the answer's own # title, behind the emoji
        self.assertIn("Asked by Ada Lovelace", all_text(edit["blocks"][-2]))
        self.assertEqual(edit["blocks"][-1]["block_id"], "{}|{}|{}".format(ec.ACTIONS_BLOCK_ID, MASTER, RECIPE))   # a click finds the job
        self.assertNotIn("ready below", all_text(edit) + edit["text"])
        self.assertNotIn("Diagnosing", all_text(edit["blocks"]))
        self.assertEqual(slack_problems(edit["blocks"]), [])
        self.assertEqual(world.stored["rec-1"]["Last Action"], "Diagnose")
        self.assertEqual(world.stored["rec-1"]["Last Action Result"], "AI diagnosis posted")

    def test_a_reply_that_cannot_be_edited_gets_the_diagnosis_as_a_new_thread_reply(self):
        class NoEdit(World):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                if url.endswith("chat.update"):
                    self.calls.append((method, url, payload))
                    self.slack.append(("chat.update(refused)", payload))
                    return {"ok": False, "error": "message_not_found"}, None
                return World.__call__(self, method, url, headers, payload, timeout)
        context = json.loads(self.diagnose()[0]["genie_context"])
        out, world = self.answer(json.dumps(context), world=NoEdit(stored=stored_row()))
        self.assertTrue(out["genie_posted"])
        post = world.slack_calls("chat.postMessage")[0]
        self.assertEqual((post["channel"], post["thread_ts"]), (CHANNEL, TS))
        self.assertTrue(post["blocks"][0]["text"]["text"].startswith(":ai-: "))
        self.assertTrue(any("not updated" in w and "new reply" in w for w in out["warnings"]))

    def test_refused_blocks_in_an_edit_still_put_the_analysis_in_the_same_message(self):
        class EditRefused(World):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                thumbs = any(b.get("type") == "context_actions" for b in (payload or {}).get("blocks", []))
                if url.endswith("chat.update") and thumbs:
                    self.calls.append((method, url, payload))
                    self.slack.append(("chat.update(refused)", payload))
                    return {"ok": False, "error": "invalid_blocks", "response_metadata": {"messages": ["bad [json-pointer:/blocks/9]"]}}, None
                return World.__call__(self, method, url, headers, payload, timeout)
        context = json.loads(self.diagnose()[0]["genie_context"])
        out, world = self.answer(json.dumps(context), world=EditRefused(stored=stored_row()))
        self.assertTrue(out["genie_posted"])
        self.assertFalse(world.slack_calls("chat.postMessage"))
        edit = world.slack_calls("chat.update")[0]                                      # the one that went through: without the thumbs
        self.assertEqual(edit["ts"], context["progress_ts"])
        self.assertNotIn("context_actions", [b["type"] for b in edit["blocks"]])
        self.assertEqual(edit["blocks"][0]["type"], "header")                              # the layout survived
        self.assertTrue(any("without them" in w for w in out["warnings"]))

    def test_when_every_block_is_refused_the_edit_carries_the_text_as_sections(self):
        class EditsNeedText(World):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                blocks = (payload or {}).get("blocks", [])
                if url.endswith("chat.update") and any(b.get("type") != "section" for b in blocks):
                    self.calls.append((method, url, payload))
                    self.slack.append(("chat.update(refused)", payload))
                    return {"ok": False, "error": "invalid_blocks", "response_metadata": {"messages": ["bad [json-pointer:/blocks/0]"]}}, None
                return World.__call__(self, method, url, headers, payload, timeout)
        context = json.loads(self.diagnose()[0]["genie_context"])
        out, world = self.answer(json.dumps(context), world=EditsNeedText(stored=stored_row()))
        self.assertTrue(out["genie_posted"])
        self.assertFalse(world.slack_calls("chat.postMessage"))
        edit = world.slack_calls("chat.update")[-1]
        self.assertTrue(edit["blocks"] and all(b["type"] == "section" for b in edit["blocks"]))   # an edit keeps old blocks unless given new
        self.assertNotIn("Diagnosing", all_text(edit["blocks"]))
        self.assertIn("customer data", all_text(edit["blocks"]))
        self.assertTrue(any("refused the diagnosis blocks" in w for w in out["warnings"]))

    def test_no_message_in_the_diagnose_flow_says_ready_below_or_diagnosis_with_ai(self):
        out, world = self.diagnose()
        context = out["genie_context"]
        out2, world2 = self.answer(context)
        said = all_text([p for n, p in world.slack + world2.slack]) if False else json.dumps(world.slack + world2.slack, ensure_ascii=False)
        for gone in ("ready below", "with AI", "AI diagnosis ·", "🧠"):
            self.assertNotIn(gone, said.replace("written by AI", ""), gone)

    def test_markdown_becomes_slack_text_and_nothing_can_mention_anyone(self):
        text = ec.md_to_mrkdwn(ec.neutralize(self.ANSWER), [])
        self.assertIn("*In plain words*", text)                                          # # heading
        self.assertIn("*customer data*", text)                                           # **bold**
        self.assertNotIn("**", text)
        self.assertIn("• ✅ Trigger received the file", text)                            # - bullet
        self.assertIn("<https://app.workato.com/recipes/1/job/j-1|the job>", text)       # [t](u)
        self.assertIn("&lt;@U0EVIL999&gt; &amp; more", text)                             # escaped: it cannot ping
        self.assertNotIn("---", text)

    def test_an_answer_may_be_the_object_a_genie_action_returns(self):
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada Lovelace"})
        for raw in (json.dumps({"response": "Everything is on fire"}), {"answer": "Everything is on fire"}, "Everything is on fire"):
            out, world = self.answer(context, genie_response=raw)
            self.assertIn("Everything is on fire", all_text(world.slack_calls("chat.postMessage")[0]["blocks"]))

    def test_a_long_answer_is_split_into_sections_within_slacks_limits(self):
        long = "\n\n".join("Paragraph {} ".format(i) + "word " * 120 for i in range(400))
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})
        out, world = self.answer(context, genie_response=long)
        blocks = world.slack_calls("chat.postMessage")[0]["blocks"]
        self.assertLessEqual(len(blocks), 50)
        self.assertTrue(all(len(b["text"]["text"]) <= 2900 for b in blocks if b["type"] == "section"))
        self.assertIn("was cut short", all_text(blocks))                                  # and it says it was cut
        self.assertEqual(slack_problems(blocks), [])
        one = ec.split_sections("x" * 7000)
        self.assertTrue(all(len(c) <= 2900 for c in one) and len(one) >= 3)

    def test_each_section_of_the_diagnosis_is_on_its_own_with_a_divider_between(self):
        answer = ("*In plain words*: The load did not run.\n\n*Business impact*: Customer Pulse is a day late.\n\n"
                  "*Root cause*: step 6 compared nothing to 0.\n\n*Confidence*: high")
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})
        out, world = self.answer(context, genie_response=answer)
        blocks = world.slack_calls("chat.postMessage")[0]["blocks"]
        self.assertEqual([b["type"] for b in blocks], ["header", "section", "divider", "section", "divider", "section",
                                                       "divider", "section", "context"])
        self.assertTrue(blocks[1]["text"]["text"].startswith("*In plain words*"))
        self.assertTrue(blocks[7]["text"]["text"].startswith("*Confidence*"))
        self.assertNotEqual(blocks[-2]["type"], "divider")                                    # none before the footer
        self.assertEqual(slack_problems(blocks), [])
        self.assertTrue(out["genie_posted"])

    def test_an_answer_without_titles_has_no_dividers(self):
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})
        out, world = self.answer(context, genie_response="Just a plain paragraph of explanation.")
        self.assertNotIn("divider", [b["type"] for b in world.slack_calls("chat.postMessage")[0]["blocks"]])

    def test_a_markdown_answer_with_headings_gets_dividers_too(self):
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})
        out, world = self.answer(context)          # the default ANSWER has ## and ** titles
        blocks = world.slack_calls("chat.postMessage")[0]["blocks"]
        self.assertIn("divider", [b["type"] for b in blocks])
        self.assertEqual(slack_problems(blocks), [])

    def test_too_many_sections_fall_back_to_pieces_that_fit_slack(self):
        answer = "\n\n".join("*Section {}*: {}".format(i, "word " * 200) for i in range(40))
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})
        out, world = self.answer(context, genie_response=answer)
        blocks = world.slack_calls("chat.postMessage")[0]["blocks"]
        self.assertLessEqual(len(blocks), 50)
        self.assertEqual(slack_problems(blocks), [])
        self.assertTrue(out["genie_posted"])

    def test_diagnosis_sections_splits_only_at_a_bold_title_at_the_start_of_a_line(self):
        parts = ec.diagnosis_sections("*One*: a\n\n• *not a title* here\n\n*Two*: b")
        self.assertEqual(len(parts), 2)
        self.assertIn("• *not a title* here", parts[0])
        self.assertEqual(ec.diagnosis_sections("plain"), ["plain"])

    # ---- laid out the way the genie responder lays out an answer (genie_console/responder/responder.py)

    CTX = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})

    def posted(self, answer, world=None, context=None):
        out, world = self.answer(context or self.CTX, genie_response=answer, world=world)
        return world.slack_calls("chat.postMessage")[0], out

    def test_a_markdown_table_becomes_a_native_table_block(self):
        answer = "*Steps*: what ran\n\n| Step | Result |\n|---|---|\n| 3 | `ok` |\n| 6 | **failed** |\n\nDone."
        post, out = self.posted(answer)
        tables = [b for b in post["blocks"] if b["type"] == "table"]
        self.assertEqual(len(tables), 1)
        rows = tables[0]["rows"]
        self.assertEqual(len(rows), 3)                                                         # header + two rows
        self.assertEqual(rows[0][0]["type"], "rich_text")                                      # the header row is bold
        self.assertEqual(rows[1][0], {"type": "raw_text", "text": "3"})
        self.assertEqual(rows[1][1]["elements"][0]["elements"][0]["style"], {"code": True})   # `ok` stays code in its cell
        self.assertEqual(tables[0]["column_settings"], [{"align": "left", "is_wrapped": True}] * 2)
        self.assertNotIn("|---|", all_text(post["blocks"]))
        self.assertEqual(slack_problems(post["blocks"]), [])

    def test_only_one_table_block_per_message_later_tables_are_code(self):
        answer = "| a | b |\n|--|--|\n| 1 | 2 |\n\ntext\n\n| c | d |\n|--|--|\n| 3 | 4 |"
        post, _ = self.posted(answer)
        self.assertEqual(len([b for b in post["blocks"] if b["type"] == "table"]), 1)
        self.assertIn("c | d", all_text(post["blocks"]))
        self.assertEqual(slack_problems(post["blocks"]), [])

    def test_a_rule_in_the_text_is_a_divider_and_never_doubles_or_ends_the_body(self):
        post, _ = self.posted("First part.\n\n---\n\nSecond part.\n\n---\n\n---\n\nThird.")
        kinds = [b["type"] for b in post["blocks"]]
        self.assertEqual(kinds.count("divider"), 2)
        self.assertFalse(any(a == b == "divider" for a, b in zip(kinds, kinds[1:])))
        self.assertEqual(slack_problems(post["blocks"]), [])

    def test_a_title_on_the_first_line_becomes_the_header(self):
        post, _ = self.posted("# Why the load stopped\n\n*Root cause*: step 6.")
        self.assertEqual(post["blocks"][0]["text"]["text"], ":ai-: Why the load stopped")
        self.assertNotIn("Why the load stopped", all_text(post["blocks"][1:]))
        post, _ = self.posted("*Root cause*: step 6.")
        self.assertEqual(post["blocks"][0]["text"]["text"], ":ai-: Diagnosis")
        self.assertEqual(ec.split_title("# Only a title"), ("", "# Only a title"))              # no title when it is all there is

    def test_slack_links_stay_links_but_mentions_and_channel_pings_are_defused(self):
        post, _ = self.posted("*Where*: <https://app.workato.com/recipes/1|the recipe> and <@U0EVIL999> and <!channel> and a & b <script>")
        text = all_text(post["blocks"])
        self.assertIn("<https://app.workato.com/recipes/1|the recipe>", text)
        for bad in ("<@U0EVIL999>", "<!channel>", "<script>"):
            self.assertNotIn(bad, text)
        self.assertIn("&lt;@U0EVIL999&gt;", text)
        self.assertIn("a &amp; b", text)

    def test_the_thumbs_follow_the_clicks_job_and_a_click_on_them_is_logged(self):
        post, _ = self.posted("*Root cause*: step 6.", context=json.dumps(
            {"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada", "master": MASTER, "recipe_id": RECIPE}))
        thumbs = post["blocks"][-1]
        self.assertEqual(thumbs["type"], "context_actions")
        self.assertEqual(thumbs["elements"][0]["action_id"], ec.ACT_FEEDBACK)
        click = payload(action_id=ec.ACT_FEEDBACK, value="positive", block_id=thumbs["block_id"], blocks=post["blocks"])
        out, world = Patched.click(self, click, world=World(stored=stored_row()))
        self.assertEqual((out["ok"], out["action"], out["feedback"]), (True, "feedback", "positive"))
        self.assertEqual(world.stored["rec-1"]["AI Feedback"], "positive")                    # written to the job's row

    def test_without_a_job_in_the_context_there_are_no_thumbs(self):
        post, _ = self.posted("*Root cause*: step 6.")
        self.assertNotIn("context_actions", [b["type"] for b in post["blocks"]])

    def test_refused_thumbs_cost_only_the_thumbs(self):
        class NoThumbs(World):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                if url.endswith("chat.postMessage") and any(b.get("type") == "context_actions" for b in (payload or {}).get("blocks", [])):
                    self.calls.append((method, url, payload))
                    self.slack.append(("chat.postMessage(refused)", payload))
                    return {"ok": False, "error": "invalid_blocks", "response_metadata": {"messages": ["bad [json-pointer:/blocks/9]"]}}, None
                return World.__call__(self, method, url, headers, payload, timeout)
        ctx = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada", "master": MASTER, "recipe_id": RECIPE})
        out, world = self.answer(ctx, world=NoThumbs(stored=stored_row()))
        post = world.slack_calls("chat.postMessage")[0]
        self.assertTrue(out["genie_posted"])
        self.assertIn("header", [b["type"] for b in post["blocks"]])                          # the layout survived
        self.assertNotIn("context_actions", [b["type"] for b in post["blocks"]])
        self.assertTrue(any("without them" in w for w in out["warnings"]))

    def test_the_text_fallback_keeps_tables_and_rules_readable(self):
        text = ec.flat_text("# T\n\nBefore\n\n---\n\n| a | b |\n|--|--|\n| 1 | 2 |")
        self.assertIn("――――――", text)
        self.assertIn("a | b", text)
        self.assertNotIn("\x00", text)
        self.assertNotIn("# T", text)

    # ---- recipe names, not recipe ids (user, 2026-11-22)

    NAMES = {"52902528": "Salesforce - Get failed records - Function", "53454507": "Customer Pulse | EDS <load> *main*"}

    def names_world(self):
        names = self.NAMES

        class W(World):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                match = re.search(r"/api/recipes/(\d+)\?exclude_code=yes", url)
                if match:
                    self.calls.append((method, url, payload))
                    if match.group(1) in names:
                        return {"id": int(match.group(1)), "name": names[match.group(1)]}, None
                    return None, "www.workato.com 404: not found"
                return World.__call__(self, method, url, headers, payload, timeout)
        return W(stored=stored_row())

    def named(self, text, world=None, known=None, token="wt"):
        warnings, world = [], world or self.names_world()
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.name_recipes(text, ec.settings({"workato_api_token": token}), ec.time.time() + 20, warnings, known)
        finally:
            ec.http_json = original
        return out, warnings, world

    def test_a_recipe_id_in_code_becomes_the_recipes_name_as_a_link(self):
        out, _, world = self.named("Recipe `52902528` was stopped.")
        self.assertIn("<https://app.workato.com/recipes/52902528|Salesforce - Get failed records - Function>", out)
        self.assertNotIn("`52902528`", out)
        self.assertEqual(len([c for c in world.calls if "/recipes/" in c[1]]), 1)

    def test_recipe_words_and_id_in_brackets_are_replaced_too(self):
        out, _, _ = self.named("Called recipe 52902528 (id: 52902528) failed.")
        link = "<https://app.workato.com/recipes/52902528|Salesforce - Get failed records - Function>"
        self.assertEqual(out, "Called recipe {} ({}) failed.".format(link, link))

    def test_inside_a_code_block_the_plain_name_goes_not_a_link(self):
        out, _, _ = self.named('```\n"Message":"Can\'t call a stopped recipe (id: 52902528)"\n```\nand `Error: 52902528 stopped`')
        self.assertIn("(Salesforce - Get failed records - Function)", out)
        self.assertIn("`Error: Salesforce - Get failed records - Function stopped`", out)
        self.assertNotIn("52902528", out)
        self.assertNotIn("<https://", out)

    def test_a_number_that_is_not_a_recipe_is_left_alone(self):
        out, _, _ = self.named("The connection `12038039` is unconnected and `35909909` rows ran. Recipe `52902528` is stopped.")
        self.assertIn("`12038039`", out)                                         # Workato said 404: not a recipe
        self.assertIn("`35909909`", out)
        self.assertNotIn("`52902528`", out)

    def test_names_that_hold_pipes_or_markup_cannot_break_the_link(self):
        out, _, _ = self.named("Recipe `53454507` failed.")
        self.assertIn("|Customer Pulse / EDS &lt;load&gt; *main*>", out)         # the | is turned into /, < and > escaped
        self.assertEqual(out.count("<https://"), 1)

    def test_a_known_recipe_needs_no_lookup(self):
        out, _, world = self.named("Recipe `53454444` failed.", known={"53454444": "Salesforce - EDS to SFDC Customer Pulse Data - Function"})
        self.assertIn("|Salesforce - EDS to SFDC Customer Pulse Data - Function>", out)
        self.assertFalse([c for c in world.calls if "/recipes/" in c[1]])

    def test_without_a_token_or_when_every_lookup_fails_the_ids_stay(self):
        out, warnings, _ = self.named("Recipe `52902528` stopped.", token="")
        self.assertEqual(out, "Recipe `52902528` stopped.")
        class Down(World):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                return (None, "www.workato.com 500: down") if "/recipes/" in url else World.__call__(self, method, url, headers, payload, timeout)
        out, warnings, _ = self.named("Recipe `52902528` stopped.", world=Down(stored=stored_row()))
        self.assertEqual(out, "Recipe `52902528` stopped.")
        self.assertTrue(any("recipe names not looked up" in w for w in warnings))

    def test_there_are_at_most_six_lookups(self):
        ids = ["10000{:02d}".format(i) for i in range(12)]
        out, _, world = self.named(" ".join("`{}`".format(i) for i in ids))
        self.assertEqual(len([c for c in world.calls if "/recipes/" in c[1]]), ec.MAX_RECIPE_LOOKUPS)

    def test_the_posted_diagnosis_shows_names_and_no_recipe_ids(self):
        answer = ("*Root cause*: recipe `52902528` was stopped, so recipe 53454444 (id: 52902528) failed at step 6.\n\n"
                  "*How to fix it*: start `52902528` first.")
        ctx = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada", "master": MASTER,
                          "recipe_id": "53454444", "recipe_name": "Salesforce - EDS to SFDC Customer Pulse Data - Function"})
        post, out = self.posted(answer, world=self.names_world(), context=ctx)
        text = all_text(post["blocks"])
        self.assertNotIn("`52902528`", text)
        self.assertIn("|Salesforce - Get failed records - Function>", text)
        self.assertIn("|Salesforce - EDS to SFDC Customer Pulse Data - Function>", text)      # from the click's own context: no lookup
        self.assertEqual(slack_problems(post["blocks"]), [])

    def test_the_prompt_tells_the_genie_to_name_recipes_not_number_them(self):
        self.assertIn("never write a recipe id", ec.GENIE_BRIEF)
        self.assertIn("<https://app.workato.com/recipes/RECIPE_ID|Recipe name>", ec.GENIE_BRIEF)

    def test_an_empty_answer_says_the_diagnosis_failed(self):
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": TS, "user_name": "Ada"})
        out, world = self.answer(context, genie_response="", genie_error="the genie timed out")
        self.assertEqual((out["mode"], out["ok"]), ("genie", False))
        self.assertIn("no diagnosis", out["error"])
        edit = world.slack_calls("chat.update")[0]                                      # the Diagnosing reply becomes the failure notice
        self.assertFalse(world.slack_calls("chat.postMessage"))
        self.assertEqual(edit["ts"], TS)
        self.assertIn("the genie timed out", all_text(edit["blocks"]))
        self.assertIn("Click *Diagnosis* to try again", all_text(edit["blocks"]))
        self.assertIn("Asked by Ada", all_text(edit["blocks"]))
        self.assertNotIn("Diagnosing", all_text(edit["blocks"]))

    def test_without_the_context_nothing_is_posted(self):
        out, world = self.answer("")
        self.assertEqual(out["ok"], False)
        self.assertIn("genie_context", out["error"])
        self.assertFalse(world.slack_calls("chat.postMessage"))

    def test_refused_blocks_cost_nothing_the_analysis_goes_as_text(self):
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})
        out, world = self.answer(context, world=WorldBlocksRefused(stored=stored_row()))
        self.assertTrue(out["genie_posted"])
        self.assertTrue(world.slack_calls("chat.postMessage"))
        self.assertIn(":ai-: *Diagnosis*", world.slack_calls("chat.postMessage")[0]["text"])
        self.assertTrue(any("refused the diagnosis blocks" in w for w in out["warnings"]))

    def test_a_failed_post_is_an_error_not_a_crash(self):
        context = json.dumps({"channel": CHANNEL, "thread_ts": TS, "progress_ts": "", "user_name": "Ada"})
        out, _ = self.answer(context, world=World(stored=stored_row(), slack_fail={"chat.postMessage"}))
        self.assertFalse(out["ok"])
        self.assertFalse(out["genie_posted"])

    def test_the_mode_is_decided_from_what_is_passed(self):
        cfg = ec.settings({})
        self.assertEqual(ec.detect_mode({"genie_response": "x"}, cfg), "genie")
        self.assertEqual(ec.detect_mode({"genie_error": "x", "payload": "{}"}, cfg), "genie")        # the answer wins over a mapped payload
        self.assertEqual(ec.detect_mode({"genie_context": "{}"}, cfg), "genie")
        self.assertEqual(ec.detect_mode({"payload": "{}"}, cfg), "click")
        self.assertEqual(ec.detect_mode({"mode": "genie"}, cfg), "genie")
        self.assertEqual(ec.detect_mode({}, ec.settings({"slack_channel_id": "C1"})), "post")


class AzureWorld(World):
    """World plus a fake OpenAI Responses endpoint: `answer` is the JSON the model returns, or an error text."""
    answer = {"summary": "Payments failed to sync to Salesforce", "what_happened": "Some payments did not reach Salesforce.",
              "impact": "Finance reports miss these payments.", "business_value": "Keeps finance numbers right.",
              "likely_causes": ["A required field is empty"], "next_steps": ["Fill the field", "Reprocess the failed rows"]}

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if "api.openai.com" in url:
            self.calls.append((method, url, payload))
            if isinstance(self.answer, str):
                return None, self.answer
            return {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(self.answer)}]}]}, None
        return World.__call__(self, method, url, headers, payload, timeout)


class TestJiraAi(PostCase):
    """user, 2026-12-07: a Create Jira ticket click lets Azure write the ticket when the alert had no AI write-up (AI off)."""
    alert, jira_button, click_jira = None, None, None

    def azure_calls(self, world):
        return [c for c in world.calls if "api.openai.com/v1/responses" in c[1]]

    def test_a_playbook_ticket_is_written_by_azure_on_click(self):
        blocks, _ = self.alert()
        world = AzureWorld(stored=stored_row())
        out, world = self.click_jira(blocks, world=world, azure_api_key="k")
        self.assertEqual(len(self.azure_calls(world)), 1)
        self.assertEqual(out["jira_ai"], "written by AI")
        self.assertEqual(out["jira_summary"], "Payments failed to sync to Salesforce")
        desc = out["jira_description"]
        self.assertIn("Some payments did not reach Salesforce.", desc)
        self.assertIn("# Reprocess the failed rows", desc)
        self.assertIn("h3. Error", desc)                                         # the error and the details are kept
        self.assertIn("h3. Details", desc)
        self.assertIn("Requested from Slack by", desc)
        self.assertNotIn("From the playbook", desc)
        self.assertEqual(out["jira_business_value"], "Keeps finance numbers right.")
        sent = json.dumps(self.azure_calls(world)[0][2])
        self.assertNotIn("@example.com", sent)                                   # no addresses go to Azure

    def test_no_key_or_switched_off_keeps_the_playbook_ticket(self):
        blocks, _ = self.alert()
        out, world = self.click_jira(blocks, world=AzureWorld(stored=stored_row()))
        self.assertEqual((out["jira_ai"], len(self.azure_calls(world))), ("no azure_api_key", 0))
        out, world = self.click_jira(blocks, world=AzureWorld(stored=stored_row()), azure_api_key="k", jira_ai="no")
        self.assertEqual((out["jira_ai"], len(self.azure_calls(world))), ("off (jira_ai = no)", 0))
        self.assertTrue(out["jira_summary"])

    def test_azure_failing_never_stops_the_ticket(self):
        blocks, _ = self.alert()
        world = AzureWorld(stored=stored_row())
        world.answer = "HTTP 500"
        out, _ = self.click_jira(blocks, world=world, azure_api_key="k")
        self.assertEqual(out["jira_ai"], "failed")
        self.assertTrue(out["jira_requested"] and out["jira_summary"])
        self.assertTrue(any("Azure failed" in w for w in out["warnings"]))

    def test_an_ai_ticket_is_not_written_twice(self):
        facts = notifier_facts(allowed_jira_ticket_creation="true")
        facts["jira"]["source"] = "ai"
        blocks, _ = self.alert(facts)
        out, world = self.click_jira(blocks, world=AzureWorld(stored=stored_row()), azure_api_key="k")
        self.assertEqual((out["jira_ai"], len(self.azure_calls(world))), ("already written by AI", 0))


class TestOpenAiText(PostCase):
    """The model call: OpenAI Responses API, bearer key, effort/temperature rule, text parsing, one retry on HTTP 400."""

    @staticmethod
    def reply(text):
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}, None

    def run_call(self, answers, key="sk-test", url="", temperature=0.2, max_tokens=700, user="user text", left=30):
        sent, answers = [], list(answers)

        def fake(method, u, headers, payload=None, timeout=12):
            sent.append((method, u, headers, payload))
            return answers.pop(0)
        original = ec.http_json
        ec.http_json = fake
        try:
            result = ec.openai_text(url, key, "system text", user, temperature, max_tokens, ec.time.time() + left)
        finally:
            ec.http_json = original
        return result, sent

    def test_posts_to_the_responses_endpoint_with_a_bearer_key(self):
        (text, err), sent = self.run_call([self.reply("hi")])
        self.assertEqual((text, err), ("hi", None))
        self.assertEqual((sent[0][0], sent[0][1]), ("POST", "https://api.openai.com/v1/responses"))
        self.assertEqual(sent[0][2]["Authorization"], "Bearer sk-test")
        self.assertEqual(sent[0][2]["Content-Type"], "application/json")
        self.assertNotIn("api-key", sent[0][2])

    def test_a_key_pasted_with_bearer_is_not_doubled(self):
        _, sent = self.run_call([self.reply("hi")], key="  Bearer sk-test ")
        self.assertEqual(sent[0][2]["Authorization"], "Bearer sk-test")

    def test_the_old_azure_url_is_ignored_and_other_urls_are_used(self):
        old = "https://cour-servicenow-1.openai.azure.com/openai/deployments/gpt-4o/chat/completions?api-version=2024-10-21"
        _, sent = self.run_call([self.reply("hi")], url=old)
        self.assertEqual(sent[0][1], ec.OPENAI_URL)
        _, sent = self.run_call([self.reply("hi")], url="https://proxy.example/v1/responses")
        self.assertEqual(sent[0][1], "https://proxy.example/v1/responses")
        self.assertEqual(ec.AZURE_URL, ec.OPENAI_URL)

    def test_an_exact_call_reasons_low_has_room_and_no_temperature(self):
        _, sent = self.run_call([self.reply("{}")], user="the facts")
        payload = sent[0][3]
        self.assertEqual(payload["model"], ec.OPENAI_MODEL)
        self.assertEqual(payload["instructions"], "system text")
        self.assertEqual(payload["input"], "the facts\n\nReturn JSON only.")          # the user text never said json
        self.assertEqual(payload["text"], {"format": {"type": "json_object"}})
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(payload["max_output_tokens"], 1200)
        self.assertNotIn("temperature", payload)
        self.assertIs(payload["store"], False)
        self.assertNotIn("messages", payload)

    def test_a_json_prompt_is_left_alone(self):
        _, sent = self.run_call([self.reply("{}")], user='{"json": 1}')
        self.assertEqual(sent[0][3]["input"], '{"json": 1}')

    def test_a_warmer_call_keeps_temperature_and_reasons_none(self):
        _, sent = self.run_call([self.reply("{}")], temperature=0.7, max_tokens=60)
        payload = sent[0][3]
        self.assertEqual(payload["reasoning"], {"effort": "none"})
        self.assertEqual(payload["temperature"], 0.7)
        self.assertEqual(payload["max_output_tokens"], 60)
        _, sent = self.run_call([self.reply("{}")], temperature=0.7, max_tokens=5)
        self.assertEqual(sent[0][3]["max_output_tokens"], 16)

    def test_text_parts_are_joined_and_output_text_is_accepted(self):
        body = {"output": [{"type": "reasoning", "summary": []},
                           {"type": "message", "content": [{"type": "output_text", "text": "a"}, {"type": "refusal", "refusal": "x"},
                                                           {"type": "output_text", "text": "b"}]}]}
        self.assertEqual(self.run_call([(body, None)])[0], ("ab", None))
        self.assertEqual(self.run_call([({"output_text": "plain"}, None)])[0], ("plain", None))

    def test_no_text_is_an_error(self):
        body = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [{"type": "reasoning"}]}
        (text, err), sent = self.run_call([(body, None)])
        self.assertIsNone(text)
        self.assertIn("no text in the response (max_output_tokens)", err)
        self.assertEqual(len(sent), 1)
        self.assertTrue(self.run_call([({"error": {"message": "boom"}}, None)])[0][1].startswith("openai: "))

    def test_a_400_is_retried_once_in_the_plain_shape(self):
        (text, err), sent = self.run_call([(None, "HTTP 400: bad parameter"), self.reply("ok")], temperature=0.7, max_tokens=60)
        self.assertEqual((text, err), ("ok", None))
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0][3]["reasoning"], {"effort": "none"})
        retry = sent[1][3]
        self.assertEqual(retry["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", retry)
        self.assertEqual(retry["max_output_tokens"], 560)

    def test_the_real_http_json_wording_of_a_400_is_retried_too(self):
        _, sent = self.run_call([(None, "api.openai.com 400: unsupported"), self.reply("ok")])
        self.assertEqual(len(sent), 2)

    def test_a_second_400_is_an_openai_error_and_is_not_retried_again(self):
        (text, err), sent = self.run_call([(None, "HTTP 400: a"), (None, "HTTP 400: b")])
        self.assertIsNone(text)
        self.assertEqual(err, "openai HTTP 400: b")
        self.assertEqual(len(sent), 2)

    def test_other_errors_are_not_retried(self):
        for failure in ("HTTP 500: down", "HTTP 429: slow", "api.openai.com 401: bad key", "api.openai.com: TimeoutError: slow"):
            (text, err), sent = self.run_call([(None, failure)])
            self.assertEqual((text, err, len(sent)), (None, "openai " + failure, 1))

    def test_no_retry_when_the_time_budget_is_nearly_spent(self):
        (text, err), sent = self.run_call([(None, "HTTP 400: bad")], left=2)
        self.assertEqual(len(sent), 1)
        self.assertEqual(err, "openai HTTP 400: bad")

    def test_a_click_with_the_old_azure_url_still_calls_openai(self):
        blocks, _ = self.alert()
        old = "https://cour-servicenow-1.openai.azure.com/openai/deployments/gpt-4o/chat/completions"
        out, world = self.click_jira(blocks, world=AzureWorld(stored=stored_row()), azure_api_key="k", azure_url=old)
        self.assertEqual(out["jira_ai"], "written by AI")
        call = [c for c in world.calls if "api.openai.com/v1/responses" in c[1]][0]
        self.assertIn("input", call[2])
        self.assertNotIn("messages", call[2])


class TestJira(PostCase):
    """user, 2026-12-02: 'Create Jira ticket'. The button carries the notifier's ticket fields; the click hands them to the recipe's
    Jira step and says so; the second call (mode jira) posts the ticket in the thread and links the alert to it."""

    SELF = "https://coursera.atlassian.net/rest/api/2/issue/10234"
    BROWSE = "https://coursera.atlassian.net/browse/DI-123"

    def alert(self, facts=None, **extra):
        facts = facts if facts is not None else notifier_facts(allowed_jira_ticket_creation="true")
        blocks, out, _ = self.blocks(facts, **dict({"slack_look": "new"}, **extra))
        return blocks, out

    def jira_button(self, blocks):
        found = [e for b in walk(blocks) if b.get("type") == "actions" for e in b["elements"] if e.get("action_id") == ec.ACT_JIRA]
        return found[0] if found else None

    def click_jira(self, blocks, world=None, value=None, user="U0ADA0001", **extra):
        button = self.jira_button(blocks)
        pl = payload(action_id=ec.ACT_JIRA, value=button["value"] if value is None else value, user=user,
                     attachments=[{"color": ec.BAR_COLOR, "blocks": blocks}])
        world = world or World(stored=stored_row())
        data = {"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW}
        data.update(extra)
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main(data)
        finally:
            ec.http_json = original
        return out, world

    def second(self, context, world=None, **extra):
        world = world or World(stored=stored_row())
        data = {"jira_context": context, "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW}
        data.update(extra)
        original = ec.http_json
        ec.http_json = world
        try:
            out = ec.main(data)
        finally:
            ec.http_json = original
        return out, world

    # ---- the button
    def test_the_action_id_is_caught_by_the_click_recipes_filter(self):
        self.assertEqual(ec.ACT_JIRA, "error_notification_create_jira")
        self.assertTrue(ec.ACT_JIRA.startswith(ec.ACTION_PREFIX))
        self.assertEqual(ec.ACTIONS[ec.ACT_JIRA], "create_jira")
        self.assertIn("create_jira", ec.HANDLERS)

    def test_the_button_is_there_by_default(self):
        # user, 2026-12-09: the recipe passes the Jira switches blank, and the alert still has the button; a false hides it
        for look in ("new", "full", "old"):
            blocks, _ = self.alert(notifier_facts(allowed_jira_ticket_creation="", jira_ticket_via_slack=""), slack_look=look)
            self.assertIn(ec.ACT_JIRA, action_ids(blocks), look)
        blocks, _ = self.alert(notifier_facts(allowed_jira_ticket_creation="", jira_ticket_via_slack="false"))
        self.assertNotIn(ec.ACT_JIRA, action_ids(blocks))

    def test_no_button_unless_the_notifier_asks(self):
        for look in ("new", "full", "old"):
            blocks, _ = self.alert(notifier_facts(), slack_look=look)
            self.assertNotIn(ec.ACT_JIRA, action_ids(blocks), look)
        old = notifier_facts()
        for key in ("jira", "jira_button", "jira_auto", "jira_via_slack"):
            old.pop(key)                                                       # an alert_json from before the feature
        blocks, out = self.alert(old)
        self.assertNotIn(ec.ACT_JIRA, action_ids(blocks))
        self.assertTrue(out["posted"])

    def test_allowed_puts_the_button_in_every_look(self):
        for extra in ({"slack_look": "new"}, {"slack_look": "full"}, {"slack_look": "old"}, {"slack_look": "new", "slack_features": "-bar +grid"}):
            blocks, out = self.alert(**extra)
            self.assertEqual(action_ids(blocks).count(ec.ACT_JIRA), 1, extra)
            self.assertEqual(slack_problems(blocks), [], extra)
            self.assertEqual(out["warnings"], [], extra)
        blocks, _ = self.alert()
        button = self.jira_button(blocks)
        self.assertEqual(button["text"]["text"], ":jira-new: Create Jira ticket")
        self.assertEqual(button["confirm"]["confirm"]["text"], "Yes, create it")
        row = [b for b in blocks if b["type"] == "actions" and b["block_id"].startswith(ec.ACTIONS_BLOCK_ID)][0]
        self.assertEqual([e["action_id"] for e in row["elements"]][-1], ec.ACT_JIRA)     # after Diagnosis, nothing cut off
        self.assertEqual(len(row["elements"]), 6)                                         # View job, Error file + four

    def test_the_button_carries_the_job_and_the_packed_ticket(self):
        facts = notifier_facts(allowed_jira_ticket_creation="true")
        blocks, _ = self.alert(facts)
        value = self.jira_button(blocks)["value"]
        self.assertLessEqual(len(value), ec.JIRA_VALUE_MAX)
        data = json.loads(value)
        self.assertEqual((data["m"], data["r"]), (facts["master"] or facts["job_handle"], facts["recipe_id"]))
        draft = ec.unpack_jira(data["z"])
        self.assertEqual((draft["s"], draft["p"], draft["l"]), (facts["jira"]["summary"], "High (P1)", "workato-error,duplicate"))
        self.assertEqual(draft["d"], facts["jira"]["description"])                        # the whole description fits
        self.assertEqual(draft["b"], facts["jira"]["business_value"])

    def test_a_long_ticket_is_made_shorter_until_it_fits(self):
        facts = notifier_facts(allowed_jira_ticket_creation="true")
        noise = " ".join("word{}x{}".format(n, n * 7919 % 104729) for n in range(1500))   # text that does not compress
        facts["jira"]["description"] = noise
        facts["jira"]["business_value"] = noise
        value = ec.jira_value(facts)
        self.assertLessEqual(len(value), ec.JIRA_VALUE_MAX)
        draft = ec.unpack_jira(json.loads(value)["z"])
        self.assertEqual(draft["s"], facts["jira"]["summary"])
        self.assertNotEqual(draft["d"], noise)

    def test_via_slack_off_and_minus_jira_take_the_button_away(self):
        blocks, _ = self.alert(notifier_facts(allowed_jira_ticket_creation="true", jira_ticket_via_slack="false"))
        self.assertNotIn(ec.ACT_JIRA, action_ids(blocks))
        blocks, _ = self.alert(slack_buttons="-jira")
        self.assertNotIn(ec.ACT_JIRA, action_ids(blocks))
        blocks, _ = self.alert()
        self.assertIn(ec.ACT_RESOLVE, action_ids(blocks))                                  # the others stay

    def test_an_auto_ticket_is_a_link_and_a_missing_one_gives_the_button(self):
        facts = notifier_facts(auto_create_jira_ticket="true")
        blocks, out = self.alert(facts, jira_issue_key="DI-123", jira_issue_self=self.SELF)
        self.assertNotIn(ec.ACT_JIRA, action_ids(blocks))
        link = [e for b in walk(blocks) if b.get("type") == "actions" for e in b["elements"] if e.get("action_id") == ec.JIRA_LINK_ID][0]
        self.assertEqual((link["text"]["text"], link["url"]), (":jira-new: DI-123", self.BROWSE))
        self.assertEqual((out["jira_issue_key"], out["jira_issue_url"]), ("DI-123", self.BROWSE))
        blocks, _ = self.alert(facts)                                                      # the Jira step failed: a person can make one
        self.assertIn(ec.ACT_JIRA, action_ids(blocks))
        blocks, _ = self.alert(notifier_facts(auto_create_jira_ticket="true", jira_ticket_via_slack="no"))
        self.assertNotIn(ec.ACT_JIRA, action_ids(blocks))
        blocks, _ = self.alert(facts, slack_look="new", slack_features="-bar +grid", jira_issue_key="DI-123", jira_issue_self=self.SELF)
        self.assertIn(ec.JIRA_LINK_ID, action_ids(blocks))                                 # the grid keeps the link too

    # ---- the click
    def test_the_click_hands_the_recipe_the_ticket(self):
        facts = notifier_facts(allowed_jira_ticket_creation="true")
        blocks, _ = self.alert(facts)
        out, world = self.click_jira(blocks)
        self.assertEqual((out["ok"], out["mode"], out["action"], out["jira_requested"], out["result"]),
                         (True, "click", "create_jira", True, "Jira ticket requested"))
        self.assertEqual(out["jira_summary"], facts["jira"]["summary"])
        self.assertEqual(out["jira_business_value"], facts["jira"]["business_value"])
        self.assertEqual((out["jira_priority"], out["jira_labels"]), ("High (P1)", "workato-error,duplicate"))
        self.assertTrue(out["jira_description"].startswith(facts["jira"]["description"]))
        self.assertIn("----\n_Requested from Slack by Ada Lovelace (ada@example.com) on 20 Nov 2026, 15:41 PST · "
                      "[Slack alert|https://x.slack.com/archives/C0123ABCD/p1700000000000100]._", out["jira_description"])
        context = json.loads(out["jira_context"])
        self.assertEqual((context["channel"], context["thread_ts"], context["progress_ts"], context["master"], context["user_id"]),
                         (CHANNEL, TS, REPLY_TS, MASTER, "U0ADA0001"))
        self.assertEqual(context["button"]["action_id"], ec.ACT_JIRA)                     # to put back if the ticket fails
        self.assertNotIn(ec.ACT_JIRA, action_ids(context["message"]["attachments"][0]["blocks"]))

    def test_the_click_takes_the_button_away_and_tells_the_thread(self):
        blocks, _ = self.alert()
        status_before = [b for b in blocks if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        out, world = self.click_jira(blocks)
        update = world.slack_calls("chat.update")[0]
        after = update["attachments"][0]["blocks"]
        self.assertNotIn(ec.ACT_JIRA, action_ids(after))
        self.assertIn(ec.ACT_RESOLVE, action_ids(after))                                   # nothing else goes
        status = [b for b in after if b.get("block_id") == ec.STATUS_BLOCK_ID][0]
        self.assertEqual(status["text"]["text"], status_before["text"]["text"])            # who owns it is unchanged
        last = after[-1]
        self.assertEqual(last["block_id"], ec.ACTIVITY_BLOCK_ID)
        self.assertIn(":jira-new: *Jira ticket requested* by <@U0ADA0001>", last["elements"][0]["text"])
        progress = world.slack_calls("chat.postMessage")[0]
        self.assertEqual((progress["channel"], progress["thread_ts"], progress["text"]), (CHANNEL, TS, ":jira-new: Creating a Jira ticket…"))
        self.assertEqual(progress["blocks"][1]["elements"][0]["text"], "Asked by Ada Lovelace")

    def test_a_second_click_while_it_is_on_its_way_is_refused(self):
        blocks, _ = self.alert()
        out, world = self.click_jira(blocks)
        sent = world.slack_calls("chat.update")[0]["attachments"][0]["blocks"]
        stale = list(sent)
        row = [b for b in stale if b["type"] == "actions" and b["block_id"].startswith(ec.ACTIONS_BLOCK_ID)][0]
        row["elements"] = row["elements"] + [self.jira_button(blocks)]                     # a reader whose Slack still shows it
        out, world = self.click_jira(stale, value=self.jira_button(blocks)["value"])
        self.assertEqual((out["refused"], out["jira_requested"]), ("already requested", False))
        self.assertEqual(world.slack_calls("chat.postMessage"), [])
        self.assertEqual(len(world.slack_calls("chat.postEphemeral")), 1)

    def test_only_the_team_and_the_listed_people_may_ask_for_a_ticket(self):
        """user, 2026-12-02: "like reprocessing, only a few people may create Jira tickets, the seeded ones by default"."""
        blocks, _ = self.alert()
        out, world = self.click_jira(blocks, user=STRANGER)                      # nobody listed: the seeded team only
        self.assertEqual((out["jira_requested"], out["refused"], out["ok"]), (False, "not allowed", True))
        said = world.slack_calls("chat.postEphemeral")                           # no trigger_id in this payload: a private message, as for reprocess
        self.assertEqual(said[0]["text"], "Sorry, you do not have privilege to create Jira tickets.")
        self.assertEqual(world.slack_calls("chat.update") + world.slack_calls("chat.postMessage"), [])   # the alert is left alone
        out, _ = self.click_jira(blocks, user=ec.TEAM_USER_IDS and sorted(ec.TEAM_USER_IDS)[0])          # a seeded person
        self.assertEqual((out["jira_requested"], out["refused"]), (True, ""))
        for seeded in ("U0303FYUNCR", "UHBV9J927", "U0A5R6E57T5"):                                        # tyler.teschon, josh.keller, vignesh.s
            self.assertTrue(self.click_jira(blocks, user=seeded)[0]["jira_requested"], seeded)
            self.assertNotIn(seeded, ec.TEAM_USER_IDS)                                                    # no reprocess right came with it
        out, _ = self.click_jira(blocks, user=STRANGER, allowed_jira_user_ids=STRANGER)                   # listed for every channel
        self.assertTrue(out["jira_requested"])
        out, _ = self.click_jira(blocks, user=STRANGER, allowed_jira_user_ids=json.dumps({"*": [STRANGER]}))
        self.assertTrue(out["jira_requested"])
        out, _ = self.click_jira(blocks, user=STRANGER, allowed_jira_user_ids=json.dumps({"COTHERCHAN": STRANGER}))
        self.assertFalse(out["jira_requested"])                                                           # listed for another channel
        out, _ = self.click_jira(blocks, user=STRANGER, allowed_user_ids=STRANGER)                        # the reprocess list is not the Jira list
        self.assertFalse(out["jira_requested"])

    def test_a_button_without_the_fields_makes_the_ticket_from_the_alert(self):
        blocks, _ = self.alert()
        out, _ = self.click_jira(blocks, value=button_value())
        self.assertTrue(out["jira_requested"])
        self.assertTrue(out["jira_summary"].startswith("Lead Sync - RealTime: "))
        self.assertIn("{noformat}", out["jira_description"])
        self.assertEqual(out["jira_priority"], "High (P1)")
        self.assertIn("the button carried no ticket fields: the ticket was made from the alert's text", out["warnings"])

    # ---- the second call
    def test_the_second_call_posts_the_ticket_and_links_the_alert(self):
        blocks, _ = self.alert()
        first, _ = self.click_jira(blocks)
        out, world = self.second(first["jira_context"], jira_issue_key="DI-123", jira_issue_id="10234", jira_issue_self=self.SELF)
        self.assertEqual((out["ok"], out["mode"], out["action"], out["result"], out["jira_posted"]),
                         (True, "jira", "create_jira", "Jira ticket DI-123 created", True))
        self.assertEqual((out["jira_issue_key"], out["jira_issue_url"], out["user_id"]), ("DI-123", self.BROWSE, "U0ADA0001"))
        updates = world.slack_calls("chat.update")
        reply = [u for u in updates if "blocks" in u and "attachments" not in u][0]           # the Creating reply, edited
        self.assertEqual(reply["ts"], REPLY_TS)
        text = reply["blocks"][0]["text"]["text"]
        self.assertIn(":jira-new: *Jira ticket <{}|DI-123> created*".format(self.BROWSE), text)
        self.assertIn("*Summary:* [PROD] Salesforce - AWS S3 UOL Application files Process - Function", text)
        self.assertIn("*Priority:* High (P1)", text)
        self.assertTrue(reply["blocks"][1]["elements"][0]["text"].startswith("Requested by <@U0ADA0001> · "))
        alert = [u for u in updates if "attachments" in u][0]["attachments"][0]["blocks"]
        self.assertIn(ec.JIRA_LINK_ID, action_ids(alert))
        self.assertNotIn(ec.ACT_JIRA, action_ids(alert))
        bottom = alert[-1]["elements"][0]["text"]
        self.assertIn("Jira ticket <{}|DI-123> created* · requested by <@U0ADA0001>".format(self.BROWSE), bottom)
        self.assertNotIn("requested* by", bottom)                                          # the "requested" line is replaced
        self.assertEqual(slack_problems(alert), [])
        self.assertEqual(world.slack_calls("chat.postMessage"), [])                       # no new reply when the edit worked

    # ---- the Jira host (user, 2026-12-02: the link opened on https://api.atlassian.com/browse/DI-335)
    OAUTH_SELF = "https://api.atlassian.com/ex/jira/0b1c2d3e-4f50-6789-abcd-ef0123456789/rest/api/2/issue/10234"

    def test_an_oauth_self_link_never_becomes_the_page(self):
        for host in ("", "https://coursera.atlassian.net", "coursera.atlassian.net", "https://coursera.atlassian.net/",
                     "https://coursera.atlassian.net/jira/software/projects/DI/boards/1", "  COURSERA.atlassian.net  "):
            self.assertEqual(ec.jira_browse_url("DI-335", self.OAUTH_SELF, "", host), "https://coursera.atlassian.net/browse/DI-335", host)
        self.assertEqual(ec.jira_browse_url("DI-335", self.OAUTH_SELF), "https://coursera.atlassian.net/browse/DI-335")   # the default
        self.assertEqual(ec.jira_browse_url("DI-335", self.OAUTH_SELF, "", "https://other.atlassian.net"),
                         "https://other.atlassian.net/browse/DI-335")                          # a host passed in wins
        self.assertEqual(ec.jira_browse_url("DI-335", "https://jira.example.com/rest/api/2/issue/1"), "https://jira.example.com/browse/DI-335")
        self.assertEqual(ec.jira_browse_url("DI-335", "", "https://x.atlassian.net/browse/DI-335"), "https://x.atlassian.net/browse/DI-335")
        self.assertEqual(ec.jira_site("not a host"), "")
        self.assertEqual(ec.jira_site("http://localhost:8080/x"), "http://localhost:8080")

    def test_the_auto_link_uses_the_host_input(self):
        facts = notifier_facts(auto_create_jira_ticket="true")
        blocks, out = self.alert(facts, jira_issue_key="DI-335", jira_issue_self=self.OAUTH_SELF)
        link = [e for b in walk(blocks) if b.get("type") == "actions" for e in b["elements"] if e.get("action_id") == ec.JIRA_LINK_ID][0]
        self.assertEqual((link["url"], out["jira_issue_url"]), ("https://coursera.atlassian.net/browse/DI-335",) * 2)
        blocks, out = self.alert(facts, jira_issue_key="DI-335", jira_issue_self=self.OAUTH_SELF, jira_host="https://other.atlassian.net/")
        self.assertEqual(out["jira_issue_url"], "https://other.atlassian.net/browse/DI-335")

    def test_the_host_given_at_the_click_is_remembered_for_the_second_call(self):
        blocks, _ = self.alert()
        first, _ = self.click_jira(blocks, jira_host="https://other.atlassian.net")
        self.assertEqual(json.loads(first["jira_context"])["jira_host"], "https://other.atlassian.net")
        out, world = self.second(first["jira_context"], jira_issue_key="DI-335", jira_issue_self=self.OAUTH_SELF)    # no host passed now
        self.assertEqual(out["jira_issue_url"], "https://other.atlassian.net/browse/DI-335")
        out, _ = self.second(first["jira_context"], jira_issue_key="DI-335", jira_issue_self=self.OAUTH_SELF, jira_host="https://third.atlassian.net")
        self.assertEqual(out["jira_issue_url"], "https://third.atlassian.net/browse/DI-335")                         # the input wins
        blocks, _ = self.alert()
        first, _ = self.click_jira(blocks)                                                  # nothing passed anywhere: the company's site
        out, world = self.second(first["jira_context"], jira_issue_key="DI-335", jira_issue_self=self.OAUTH_SELF)
        self.assertEqual(out["jira_issue_url"], "https://coursera.atlassian.net/browse/DI-335")
        reply = [u for u in world.slack_calls("chat.update") if "attachments" not in u][0]
        self.assertIn("<https://coursera.atlassian.net/browse/DI-335|DI-335>", reply["blocks"][0]["text"]["text"])
        self.assertNotIn("api.atlassian.com", json.dumps(world.slack))

    # ---- the confirm pop-up (user, 2026-12-02: show what is being created in Jira, not how it gets posted)
    def test_the_popup_shows_the_ticket_about_to_be_made(self):
        facts = notifier_facts(allowed_jira_ticket_creation="true")
        blocks, _ = self.alert(facts)
        confirm = self.jira_button(blocks)["confirm"]
        text = confirm["text"]["text"]
        self.assertEqual(confirm["title"]["text"], "Create this Jira ticket?")
        self.assertEqual(confirm["text"]["type"], "plain_text")                             # the pop-up draws no markup (user, 2026-12-02)
        lines = text.split("\n")
        self.assertTrue(lines[0].startswith("Summary: [PROD] Salesforce - AWS S3 UOL Application files Process - Function: 4 of 35,909"))
        self.assertEqual(lines[1], "Priority: High (P1)")
        self.assertTrue(lines[2].startswith("Impact: 4 of 35,909 UOL Application records didn't reach SFDC Services"))
        self.assertEqual(len(lines), 3)
        self.assertNotRegex(text, r"[*_`~]|&amp;|&lt;")                                     # no markers, no escapes: they would show as they are
        self.assertNotIn("thread", text.lower())                                            # how it is posted is of no interest here
        self.assertNotIn("Will not auto retry", text)                                       # only the first sentence of the impact
        self.assertLessEqual(len(text), 300)
        self.assertEqual((confirm["confirm"]["text"], confirm["deny"]["text"]), ("Yes, create it", "Cancel"))
        self.assertEqual(slack_problems(blocks), [])

    def test_the_popup_text_is_plain_labelled_lines_that_always_fit(self):
        base = {"summary": "S", "priority": "High (P1)", "impact": "It broke. More."}
        for draft in (dict(base, summary="word " * 200, impact="An impact. " * 100),
                      dict(base, summary="a & b <c> *bold* _it_ `code` ~x~", impact="x < y & z > w. Next."),
                      dict(base, summary="x" * 400, priority="P" * 100, impact="y" * 900),
                      dict(base, impact=""), dict(base, priority="", impact=""), {}, {"summary": "", "priority": "", "impact": ""}):
            text = ec.jira_confirm_text(draft)
            self.assertTrue(0 < len(text) <= ec.CONFIRM_TEXT_MAX, draft)
            self.assertFalse(any(not line.strip() for line in text.split("\n")), text)         # no empty line
        # what is typed is shown as typed: plain text needs no escaping, and an underscore in a name stays
        text = ec.jira_confirm_text(dict(base, summary="a & b <c> *bold* UOL_Application", impact="x < y & z > w. Next."))
        self.assertEqual(text, "Summary: a & b <c> *bold* UOL_Application\nPriority: High (P1)\nImpact: x < y & z > w.")
        self.assertEqual(ec.jira_confirm_text(dict(base, impact="")), "Summary: S\nPriority: High (P1)")
        self.assertEqual(ec.jira_confirm_text({}), "Create a Jira ticket for this error.")
        # a long summary is cut with an ellipsis; the impact takes only the room that is left, cut the same way
        long = ec.jira_confirm_text(dict(base, summary="x" * 400, impact="y" * 900))
        self.assertEqual(long.split("\n")[0], "Summary: " + "x" * 149 + "…")
        self.assertTrue(long.split("\n")[2].startswith("Impact: yyy") and long.endswith("…"))
        self.assertLessEqual(len(long), 300)

    def test_a_ticket_already_made_refuses_a_stale_click(self):
        blocks, _ = self.alert()
        first, _ = self.click_jira(blocks)
        _, world = self.second(first["jira_context"], jira_issue_key="DI-123", jira_issue_self=self.SELF)
        alert = [u for u in world.slack_calls("chat.update") if "attachments" in u][0]["attachments"][0]["blocks"]
        self.assertTrue(ec.jira_in_progress({"attachments": [{"blocks": alert}]}))

    def test_a_failed_jira_step_says_why_and_puts_the_button_back(self):
        blocks, _ = self.alert()
        first, _ = self.click_jira(blocks)
        out, world = self.second(first["jira_context"], jira_error="Field 'customfield_13456' is required")
        self.assertEqual((out["ok"], out["result"]), (False, "Jira ticket not created"))
        self.assertIn("customfield_13456", out["error"])
        reply = [u for u in world.slack_calls("chat.update") if "attachments" not in u][0]
        self.assertIn("⚠️ *The Jira ticket could not be created*: Field 'customfield_13456' is required", reply["blocks"][0]["text"]["text"])
        alert = [u for u in world.slack_calls("chat.update") if "attachments" in u][0]["attachments"][0]["blocks"]
        self.assertEqual(action_ids(alert).count(ec.ACT_JIRA), 1)                          # back, so a person can try again
        self.assertIn("Jira ticket not created", alert[-1]["elements"][0]["text"])
        self.assertFalse(ec.jira_in_progress({"attachments": [{"blocks": alert}]}))
        again, _ = self.click_jira(alert, value=self.jira_button(blocks)["value"])
        self.assertEqual((again["jira_requested"], again["refused"]), (True, ""))

    def test_no_key_and_no_error_is_a_failure_too(self):
        blocks, _ = self.alert()
        first, _ = self.click_jira(blocks)
        out, _ = self.second(first["jira_context"])
        self.assertIn("the Jira step gave back no ticket key", out["error"])

    def test_the_reply_is_posted_new_when_it_cannot_be_edited(self):
        blocks, _ = self.alert()
        first, _ = self.click_jira(blocks)
        context = json.loads(first["jira_context"])
        context["progress_ts"] = ""
        out, world = self.second(json.dumps(context), jira_issue_key="DI-123", jira_issue_self=self.SELF)
        posted = world.slack_calls("chat.postMessage")[0]
        self.assertEqual((posted["thread_ts"], posted["text"][:29]), (TS, "Jira ticket DI-123 created: ["))
        self.assertTrue(out["jira_posted"])

    def test_without_a_context_it_says_what_is_missing(self):
        out, _ = self.second("", mode="jira", jira_issue_key="DI-1")
        self.assertFalse(out["ok"])
        self.assertIn("jira_context is needed", out["error"])

    def test_the_mode_is_read_from_the_inputs(self):
        cfg = ec.settings({})
        self.assertEqual(ec.detect_mode({"jira_context": "{}"}, cfg), "jira")
        self.assertEqual(ec.detect_mode({"jira_context": "{}", "payload": "{}"}, cfg), "click")
        self.assertEqual(ec.detect_mode({"jira_context": "{}", "genie_response": "x"}, cfg), "genie")
        self.assertEqual(ec.detect_mode({"jira_issue_key": "DI-1", "slack_channel_id": "C1"}, ec.settings({"slack_channel_id": "C1"})), "post")
        self.assertEqual(ec.jira_browse_url("DI-1", "", "https://jira.example.com/browse/DI-1"), "https://jira.example.com/browse/DI-1")
        self.assertEqual(ec.jira_browse_url("DI-1", "not a url"), "https://coursera.atlassian.net/browse/DI-1")   # the company's site
        self.assertEqual(ec.jira_browse_url("", self.SELF), "")                              # no key, no link


def summary_facts(jira=True, rows=3, **extra):
    """alert_json of one summary message, as error_notification.py's run_mode = summary builds it."""
    import error_notification as en
    logged = [{"$record_id": "r{}".format(n), "Date": "2026-11-0{}".format(n + 1), "Recipe Name": "Lead Sync", "Recipie Id": "70000001",
               "Error Message": "no access for jane.doe@example.com", "Status": "Created", "Frequency": 7, "Email": "team@example.com",
               "Job Id": "j-{}".format(n), "Master Job ID": "j-{}".format(n),
               "Job URL": "https://app.workato.com/recipes/70000001/job/j-{}".format(n),
               "Alert Slack Channel": CHANNEL, "Alert Jira Allowed": "yes" if jira else "no",
               "Alert Jira Users": "U0STORED01"} for n in range(rows)]
    out = en.main({"run_mode": "summary", "to_email_address": "t@example.com", "job_url": "https://app.workato.com/recipes/1/job/j",
                   "env": "prod", "now": "2026-11-19T10:00:00-08:00", "history_rows_json": json.dumps(logged)})
    facts = json.loads(out["slack_summaries"][0]["alert_json"])
    facts.update(extra)
    return facts


CSV_URL = "https://file-storage.workato.com/sharing/files/" + "".join(hashlib.sha256(str(n).encode()).hexdigest() for n in range(8))
CSV_PATH = "/Error_Files/summary/error_summary_Lead_Sync_C0123ABCD_20261119_100000.csv"


class EditorWorld(World):
    """The Workato recipe API also says who saved the recipe last."""

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if "/recipes/" in url and "exclude_code" in url:
            self.calls.append((method, url, payload))
            return {"version_author_name": "Grace Hopper", "version_author_email": "grace@coursera.org"}, None
        return World.__call__(self, method, url, headers, payload, timeout)


class TestLastUpdater(unittest.TestCase):
    """user, 2026-12-10: the Jira assignee is the newest @coursera.org author, counting down from the current version."""
    CFG = {"workato_api_token": "t", "workato_api_base": "https://app.workato.com/api"}

    def editor(self, authors, gone=()):
        calls = []

        def get(cfg, path, deadline):
            calls.append(path)
            version = int(path.split("version_no=")[1]) if "version_no=" in path else max(authors)
            if version in gone:
                raise ec.FetchError("GET 404: not found")
            return {"version_no": max(authors), "version_author_name": "n%d" % version, "version_author_email": authors[version]}

        real, ec.workato_get = ec.workato_get, get
        try:
            return ec.recipe_editor(self.CFG, "123", 0), len(calls)
        finally:
            ec.workato_get = real

    def test_the_current_author_costs_one_call(self):
        self.assertEqual(self.editor({1: "a@coursera.org", 2: "b@coursera.org"}), (("n2", "b@coursera.org", ""), 1))

    def test_others_and_gaps_are_skipped(self):
        found, calls = self.editor({1: "a@coursera.org", 2: "b@coursera.org", 3: "x@agency.com", 4: "bot@other.io"}, gone=(3,))
        self.assertEqual((found, calls), (("n2", "b@coursera.org", ""), 3))

    def test_nobody_from_the_company(self):
        (name, email, why), _ = self.editor({1: "a@agency.com"})
        self.assertEqual((name, email), ("", ""))
        self.assertIn("@coursera.org", why)


class TestSummaryMessage(PostCase):
    """user, 2026-12-02: a recipe's deferred errors as one Slack table, with one ticket for all of them."""

    alert, jira_button, click_jira, second = TestJira.alert, TestJira.jira_button, TestJira.click_jira, TestJira.second

    def summary(self, facts=None, world=None, **extra):
        data = dict({"slack_look": "new", "error_file_url": CSV_URL, "error_file_path": CSV_PATH}, **extra)
        return self.post(facts or summary_facts(), world=world, **data)

    def sent(self, world):
        return sent_blocks(world.slack_calls("chat.postMessage")[0])

    def test_one_message_with_a_table_a_ticket_button_and_the_csv(self):
        out, world = self.summary()
        self.assertTrue(out["posted"], out["error"])
        blocks = self.sent(world)
        self.assertEqual(slack_problems(blocks), [])
        self.assertIn("3 errors · Lead Sync", blocks[0]["text"]["text"])
        table = [b for b in blocks if b["type"] == "data_table"][0]
        self.assertEqual(len(table["rows"]), 4)
        self.assertIn("jane.doe@example.com", json.dumps(table))
        ids = [e["action_id"] for b in blocks if b["type"] == "actions" for e in b["elements"]]
        self.assertEqual(ids[0], ec.ACT_JIRA)
        self.assertIn("error_link_csv", ids)
        self.assertLessEqual(len(self.jira_button(blocks)["value"]), 2000)
        self.assertFalse(world.writes)                                   # a summary has no error log row of its own

    def outline(self, blocks):
        return [b["type"] for b in blocks], [e["text"]["text"] for b in blocks if b["type"] == "actions" for e in b["elements"]]

    def test_the_reason_line_follows_the_table_and_the_buttons_have_emojis(self):
        _, world = self.summary()
        kinds, labels = self.outline(self.sent(world))
        self.assertEqual(kinds, ["header", "data_table", "divider", "section", "divider", "actions", "context"])
        self.assertIn("*  ·  ", self.sent(world)[3]["text"]["text"])
        self.assertEqual(labels[1:], ["📄 All errors (CSV)", "⚙️ View recipe"])

    def test_the_switches_bring_the_first_layout_back(self):
        _, world = self.summary(slack_features="-meta_after_records +professional")
        kinds, labels = self.outline(self.sent(world))
        self.assertEqual(kinds[:3], ["header", "section", "data_table"])
        self.assertEqual(labels[1:], ["All errors (CSV)", "View recipe"])

    def test_no_error_log_button_unless_asked_for(self):
        def urls(blocks):
            return [e.get("url", "") for b in walk(blocks) if b.get("type") == "actions" for e in b["elements"]]
        facts = notifier_facts()
        facts["links"]["error_log"] = "https://app.workato.com/data_tables/abc"
        for look in ("new", "full"):
            blocks, _, _ = self.blocks(facts, slack_look=look)
            self.assertNotIn(facts["links"]["error_log"], urls(blocks), look)
        blocks, _, _ = self.blocks(facts, slack_look="full", slack_features="+error_log_button")
        self.assertIn(facts["links"]["error_log"], urls(blocks))
        _, world = self.summary(slack_features="+error_log_button")
        self.assertEqual(self.outline(self.sent(world))[1][-1], "📋 Error log")

    def test_a_refused_table_is_sent_as_text(self):
        world = World(refuse=lambda payload: ["bad [json-pointer:/blocks/2]"] if '"type": "data_table"' in json.dumps(payload) else None)
        out, world = self.summary(world=world)
        self.assertEqual((out["posted"], out["look_used"]), (True, "summary (text table)"))

    def test_no_button_when_the_recipe_did_not_allow_jira(self):
        out, world = self.summary(summary_facts(jira=False))
        self.assertIsNone(self.jira_button(self.sent(world)))

    def test_the_click_hands_the_recipe_the_file_the_two_people_and_the_link_last(self):
        out, world = self.summary()
        blocks = self.sent(world)
        clicked, world = self.click_jira(blocks, world=EditorWorld())
        self.assertTrue(clicked["jira_requested"], clicked["error"])
        self.assertEqual((clicked["jira_reporter_email"], clicked["jira_assignee_email"]), ("ada@example.com", "grace@coursera.org"))
        self.assertEqual((clicked["jira_attachment_path"], clicked["jira_attachment_name"]), (CSV_PATH, CSV_PATH.rsplit("/", 1)[1]))
        self.assertTrue(clicked["jira_description"].endswith(CSV_URL))
        self.assertIn("3 errors", clicked["jira_summary"])
        self.assertFalse(world.writes)
        done, world = self.second(clicked["jira_context"], jira_issue_key="DI-9", jira_assignee_id="abc",
                                  jira_attachment=clicked["jira_attachment_name"])
        reply = json.dumps(world.slack, ensure_ascii=False)
        self.assertIn("*Assignee:* Grace Hopper (last updated the recipe)", reply)
        self.assertIn("attached", reply)
        self.assertFalse(world.writes)

    def test_the_reply_says_when_nobody_was_found_or_nothing_attached(self):
        out, world = self.summary()
        clicked, _ = self.click_jira(self.sent(world), world=EditorWorld())
        done, world = self.second(clicked["jira_context"], jira_issue_key="DI-9")
        reply = json.dumps(world.slack, ensure_ascii=False)
        self.assertIn("no Jira account found for Grace Hopper", reply)
        self.assertIn("could not be attached", reply)

    def test_an_ordinary_alert_ticket_also_names_the_two_people(self):
        blocks, _ = self.alert()
        clicked, _ = self.click_jira(blocks, world=EditorWorld(stored=stored_row()))
        self.assertEqual((clicked["jira_reporter_email"], clicked["jira_assignee_email"]), ("ada@example.com", "grace@coursera.org"))
        self.assertEqual(clicked["jira_attachment_path"], "")


class TestPeopleInTheButtons(PostCase):
    """user, 2026-12-02: each recipe names its own extra people, comma separated. A click never sees the recipe's inputs, so the
    post writes them into the buttons."""

    def values(self, blocks):
        return {e.get("action_id"): json.loads(e["value"]) for b in walk(blocks) for e in
                (b.get("elements") or []) + ([b["accessory"]] if b.get("accessory") else []) if isinstance(e, dict)
                and text_of_value(e)}

    def posted(self, facts=None, **extra):
        blocks, _, _ = self.blocks(facts or notifier_facts(allowed_jira_ticket_creation="true"), slack_look="new", **extra)
        return blocks, self.values(blocks)

    def press(self, blocks, action, user, **extra):
        value = self.values(blocks)[action]
        pl = payload(action_id=action, value=json.dumps(value), user=user, attachments=[{"color": ec.BAR_COLOR, "blocks": blocks}])
        world, original = World(stored=stored_row()), ec.http_json
        ec.http_json = world
        try:
            return ec.main(dict({"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW}, **extra))
        finally:
            ec.http_json = original

    def test_the_lists_go_into_the_buttons_they_apply_to(self):
        _, values = self.posted(allowed_user_ids="u0extra001, U0EXTRA002", allowed_jira_user_ids="U0JIRA0001")
        for action in (ec.ACT_REPROCESS, ec.ACT_RESOLVE):
            self.assertEqual(values[action]["au"], "U0EXTRA001,U0EXTRA002")
            self.assertNotIn("aj", values[action])
        self.assertEqual(values[ec.ACT_JIRA]["aj"], "U0JIRA0001")
        self.assertNotIn("au", values[ec.ACT_ACK])

    def test_a_named_person_may_click_and_others_may_not(self):
        blocks, _ = self.posted(allowed_user_ids="U0EXTRA001", allowed_jira_user_ids="U0JIRA0001")
        self.assertEqual(self.press(blocks, ec.ACT_REPROCESS, "U0EXTRA001")["refused"], "")
        self.assertEqual(self.press(blocks, ec.ACT_REPROCESS, "U0JIRA0001")["refused"], "not allowed")
        self.assertEqual(self.press(blocks, ec.ACT_JIRA, "U0JIRA0001")["refused"], "")
        self.assertEqual(self.press(blocks, ec.ACT_JIRA, "U0EXTRA001")["refused"], "not allowed")

    def test_without_lists_the_buttons_are_as_they_were(self):
        _, values = self.posted()
        self.assertFalse([v for v in values.values() if "au" in v or "aj" in v])

    def test_a_summary_button_carries_the_list_stored_with_the_errors(self):
        _, world = self.post(summary_facts(), slack_look="new", error_file_url=CSV_URL, error_file_path=CSV_PATH)
        blocks = sent_blocks(world.slack_calls("chat.postMessage")[0])
        self.assertEqual(self.values(blocks)[ec.ACT_JIRA]["aj"], "U0STORED01")
        self.assertEqual(self.press(blocks, ec.ACT_JIRA, "U0STORED01")["refused"], "")


class TestSirenAndResolvedTitle(PostCase, Patched):
    """user, 2026-12-04: a siren in front of the recipe name whatever the priority, none before Error; a green check and 'Resolved' once
    the error is resolved (Mark resolved, or a reprocess that Check status found completed)."""

    def title_of(self, blocks):
        return next(b for b in blocks if b["type"] == "header")["text"]["text"]

    def test_the_title_icon_follows_the_priority(self):
        """user, 2026-12-07: one icon per priority level (was one siren for all)."""
        for label, emoji, icon in (("Critical", "🔴", ":alert:"), ("High", "❗", ":orange_alert:"), ("Medium", "⚠️", ":purple_alert:"),
                                   ("Low", "ℹ️", ":alert-blue:"), ("Info", "🟢", ":green_alert:"), ("Odd", "❓", ":alert:")):
            for look in ("new", "full"):
                facts = notifier_facts()
                facts["sev"] = {"label": label, "emoji": emoji, "color": "#DC2626"}
                blocks, _, _ = self.blocks(facts, slack_look=look)
                title = self.title_of(blocks)
                self.assertTrue(title.startswith("{} {} · ".format(icon, label)), title)
                self.assertNotIn(emoji, title)

    def test_reopening_puts_back_the_icon_of_the_priority(self):
        for label, icon in (("Critical", ":alert:"), ("Medium", ":purple_alert:"), ("Info", ":green_alert:")):
            blocks = [{"type": "header", "block_id": "en_title_1", "text": {"type": "plain_text", "text": ":alert: {} · A".format(label)}}]
            ec.retitle(blocks, "resolved")
            ec.retitle(blocks, "open")
            self.assertEqual(blocks[0]["text"]["text"], "{} {} · A".format(icon, label))

    def test_the_minimal_alert_knows_info(self):
        self.assertEqual(ec.minimal_facts({"priority": "Info"})["sev"]["label"], "Info")

    def test_minus_siren_is_the_old_title_with_the_priority_emoji(self):
        blocks, _, _ = self.blocks(slack_look="new", slack_features="-siren")
        self.assertTrue(self.title_of(blocks).startswith(notifier_facts()["sev"]["emoji"] + " High"))

    def test_resolve_turns_the_title_into_the_green_check(self):
        out, world = self.click(payload(action_id=ec.ACT_RESOLVE))
        title = world.slack_calls("chat.update")[0]["blocks"][0]["text"]
        self.assertEqual(title["text"], ":white_check_mark: Resolved · High · Lead Sync - RealTime")
        self.assertIs(title["emoji"], True)

    def test_resolve_replaces_whatever_icon_led_the_title(self):
        for before in (":alert: High · Lead Sync", "❗ High · Lead Sync", ":exclamation: High · Lead Sync", "High · Lead Sync"):
            blocks = message_blocks()
            blocks[0]["text"]["text"] = before
            _, world = self.click(payload(action_id=ec.ACT_RESOLVE, blocks=blocks))
            self.assertEqual(world.slack_calls("chat.update")[0]["blocks"][0]["text"]["text"],
                             ":white_check_mark: Resolved · High · Lead Sync", before)

    def test_title_status_no_leaves_the_title_alone(self):
        _, world = self.click(payload(action_id=ec.ACT_RESOLVE), title_status="no")
        self.assertEqual(world.slack_calls("chat.update")[0]["blocks"][0]["text"]["text"], "High · Lead Sync - RealTime")

    def test_other_clicks_leave_the_title_alone(self):
        for action in (ec.ACT_ACK, ec.ACT_REPROCESS):
            blocks = message_blocks()
            blocks[0]["text"]["text"] = ":alert: High · Lead Sync"
            _, world = self.click(payload(action_id=action, blocks=blocks))
            self.assertEqual(world.slack_calls("chat.update")[0]["blocks"][0]["text"]["text"], ":alert: High · Lead Sync", action)

    def test_retitle_is_idempotent_and_reversible(self):
        blocks = [{"type": "header", "block_id": "en_title_1", "text": {"type": "plain_text", "text": ":alert: High · A: B"}}]
        for state, expected in (("resolved", ":white_check_mark: Resolved · High · A: B"), ("resolved", ":white_check_mark: Resolved · High · A: B"),
                                ("open", ":orange_alert: High · A: B"), ("open", ":orange_alert: High · A: B")):
            ec.retitle(blocks, state)
            self.assertEqual(blocks[0]["text"]["text"], expected)

    def thread_check(self, world, **extra):
        pl = check_payload()
        pl["message"]["ts"], pl["message"]["thread_ts"] = "1700000050.000200", TS
        pl["container"]["message_ts"] = "1700000050.000200"
        return self.click(pl, world=world, **extra)

    def alert_message(self):
        blocks = message_blocks()
        blocks[0]["text"]["text"] = ":alert: High · Lead Sync - RealTime"
        return {"ts": TS, "text": "", "attachments": [{"id": 1, "color": "#DC2626", "fallback": "x", "blocks": blocks}]}

    def test_a_completed_reprocess_resolves_the_alert_itself(self):
        done = {"status": "succeeded", "completed_at": "2026-11-20T16:00:00Z"}
        out, world = self.thread_check(World(stored=stored_row(), job_status=done, history={TS: self.alert_message()}), resolve_on_complete="yes")
        self.assertTrue(out["alert_updated"])
        edits = {p["ts"]: p for p in world.slack_calls("chat.update")}
        self.assertIn("Completed", edits["1700000050.000200"]["blocks"][0]["text"]["text"])          # the thread reply, as before
        alert = edits[TS]
        blocks = alert["attachments"][0]["blocks"]
        self.assertEqual(blocks[0]["text"]["text"], ":white_check_mark: Resolved · High · Lead Sync - RealTime")
        self.assertIn("Resolved", blocks[1]["elements"][0]["text"])
        self.assertIn("Reprocessed by *Ada Lovelace* and it completed", blocks[1]["elements"][0]["text"])
        actions = [b for b in blocks if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)]
        self.assertFalse(actions)                                                                    # nothing left to press
        self.assertEqual(alert["text"], "")                                                          # still no text above the card

    def test_without_the_history_scope_the_thread_still_closes_and_the_warning_says_what_is_missing(self):
        done = {"status": "succeeded", "completed_at": "2026-11-20T16:00:00Z"}
        out, world = self.thread_check(World(stored=stored_row(), job_status=done), resolve_on_complete="yes")
        self.assertTrue(out["ok"])
        self.assertFalse(out["alert_updated"])
        self.assertTrue(any("channels:history" in w and "not marked resolved" in w for w in out["warnings"]), out["warnings"])
        self.assertEqual([p["ts"] for p in world.slack_calls("chat.update")], ["1700000050.000200"])

    def test_a_finished_job_is_not_a_resolved_error_by_default(self):
        # user, 2026-12-04: the recipes catch their errors, so a job Workato calls a success may have failed, and the error recipe's row can
        # come after any wait. A finished job therefore leaves the alert as it is (no Resolved title, no history read, no edit of the alert)
        done = {"status": "succeeded", "completed_at": "2026-11-20T16:00:00Z"}
        out, world = self.thread_check(World(stored=stored_row(), job_status=done, history={TS: self.alert_message()}))
        self.assertEqual((out["ok"], out["check_result"], out["alert_updated"]), (True, "completed", False))
        self.assertEqual([p["ts"] for p in world.slack_calls("chat.update")], ["1700000050.000200"])    # only the thread reply was edited
        self.assertFalse(world.slack_calls("conversations.history"))
        block = world.slack_calls("chat.update")[0]["blocks"][0]
        self.assertIn("*The job finished*", block["text"]["text"])
        self.assertIn("No error has been reported for it so far", block["text"]["text"])
        self.assertNotIn("Completed", block["text"]["text"])
        self.assertNotIn("accessory", block)

    def test_still_running_and_failed_again_leave_the_alert_alone(self):
        for status, row in (({"status": "running"}, stored_row()),
                            ({"status": "failed", "completed_at": "2026-11-20T16:06:00Z"},
                             stored_row(Status="Failed Again", **{"Error TimeStamp": "2026-11-20T16:05:00-08:00", "Error Message": "x"}))):
            _, world = self.thread_check(World(stored=row, job_status=status, history={TS: self.alert_message()}))
            self.assertNotIn(TS, [p["ts"] for p in world.slack_calls("chat.update")])

    def test_title_status_no_leaves_the_alert_alone_after_a_completed_check(self):
        done = {"status": "succeeded", "completed_at": "2026-11-20T16:00:00Z"}
        _, world = self.thread_check(World(stored=stored_row(), job_status=done, history={TS: self.alert_message()}), title_status="no")
        self.assertNotIn(TS, [p["ts"] for p in world.slack_calls("chat.update")])
        self.assertFalse(world.slack_calls("conversations.history"))


class TestRepeatsUpdateTheSamePost(PostCase):
    """user, 2026-12-04: when the same job fails again (a reprocess, an automatic retry), the first post is updated with the count of
    retries; no second post is made."""

    def first_post(self):
        _, world = self.post(slack_look="new", world=World(stored=logged_row()))
        return {"ts": TS, "text": "", "attachments": world.slack_calls("chat.postMessage")[0]["attachments"]}

    def again(self, message=None, count=1, facts=None, **extra):
        message = message or self.first_post()
        row = stored_row(**{"Reprocess Count": count, "Status": "Failed Again"})
        world = World(stored=row, history={TS: message})
        out, world = self.post(facts, world=world, slack_look="new", **extra)
        return out, world

    def blocks_of(self, world):
        return world.slack_calls("chat.update")[0]["attachments"][0]["blocks"]

    def test_a_second_failure_edits_the_first_post_and_makes_no_new_alert_but_says_so_in_the_thread(self):
        out, world = self.again()
        self.assertEqual((out["ok"], out["posted"], out["alert_updated"], out["retries"], out["message_ts"]), (True, False, True, 1, TS))
        posts = world.slack_calls("chat.postMessage")
        self.assertFalse([p for p in posts if not p.get("thread_ts")])                                    # no second alert
        self.assertEqual(len(posts), 1)                                                                  # a notice, because an edit notifies nobody
        self.assertEqual((posts[0]["thread_ts"], posts[0]["reply_broadcast"]), (TS, True))
        self.assertTrue(posts[0]["text"].startswith("*The job failed again* · retry 1\n```"))
        update = world.slack_calls("chat.update")[0]
        self.assertEqual((update["channel"], update["ts"], update["text"]), (CHANNEL, TS, ""))
        retry = next(b for b in self.blocks_of(world) if b.get("block_id") == ec.RETRY_BLOCK_ID)
        self.assertIn("Retried 1 time · failed again", retry["elements"][0]["text"])
        self.assertEqual(self.blocks_of(world)[1]["block_id"], ec.RETRY_BLOCK_ID)                    # right under the title

    def test_the_count_follows_the_error_log_and_is_replaced_not_stacked(self):
        message = self.first_post()
        out, world = self.again(message, count=2)
        self.assertIn("Retried 2 times", next(b for b in self.blocks_of(world) if b.get("block_id") == ec.RETRY_BLOCK_ID)["elements"][0]["text"])
        edited = {"ts": TS, "attachments": world.slack_calls("chat.update")[0]["attachments"]}
        out, world = self.again(edited, count=3)
        lines = [b for b in self.blocks_of(world) if b.get("block_id") == ec.RETRY_BLOCK_ID]
        self.assertEqual(len(lines), 1)
        self.assertIn("Retried 3 times", lines[0]["elements"][0]["text"])
        self.assertEqual(out["retries"], 3)

    def test_a_repeat_the_log_did_not_count_still_adds_one_to_the_post(self):
        # the user's live test: the job was repeated outside the Reprocess button, so Reprocess Count stayed 12 and every alert said 12
        out, world = self.again(count=12)
        self.assertEqual(out["retries"], 12)
        edited = {"ts": TS, "attachments": world.slack_calls("chat.update")[0]["attachments"]}
        out, world = self.again(edited, count=12)                                                        # the log still says 12, the post says 12
        self.assertEqual(out["retries"], 13)
        self.assertIn("Retried 13 times", next(b for b in self.blocks_of(world) if b.get("block_id") == ec.RETRY_BLOCK_ID)["elements"][0]["text"])
        self.assertIn("retry 13", world.slack_calls("chat.postMessage")[-1]["text"])                     # the thread notice agrees
        saved = [w for w in world.writes if w[0] == "PUT"]
        self.assertEqual(saved[-1][2].get("Reprocess Count"), 13)                                        # and the log follows

    def test_a_click_that_counted_is_not_counted_twice(self):
        out, world = self.again(count=12)
        edited = {"ts": TS, "attachments": world.slack_calls("chat.update")[0]["attachments"]}
        out, world = self.again(edited, count=13)                                                        # a Reprocess click made it 13 in the log
        self.assertEqual(out["retries"], 13)

    def check_reply(self, head="*Job is being processed* :hourglass-timer:", ts=REPLY_TS):
        """The thread reply a Reprocess left, as Slack stores it."""
        return {"ts": ts, "text": "Reprocess queued", "blocks": [
            {"type": "section", "block_id": ec.CHECK_BLOCK_ID, "text": {"type": "mrkdwn", "text": head + "\nJob `j-NewRun-9`"},
             "accessory": {"type": "button", "action_id": ec.ACT_CHECK, "text": {"type": "plain_text", "text": "Checking in 5 seconds"}, "value": "{}"}},
            {"type": "context", "block_id": ec.CHECK_CONTEXT_ID, "elements": [{"type": "mrkdwn", "text": "Reprocessed by *Ada Lovelace*"}]}]}

    def again_with_thread(self, replies, **kw):
        message = self.first_post()
        world = World(stored=stored_row(**{"Reprocess Count": 1, "Status": "Failed Again"}), history={TS: message})
        world.replies = {TS: replies}
        return self.post(world=world, slack_look="new", **kw)

    def test_a_late_failure_updates_the_threads_check_reply_and_posts_the_error_in_the_thread(self):
        # the error recipe is slower than the wait: the reply said the job finished, then the failure arrived and updated the alert
        out, world = self.again_with_thread([self.check_reply("*The job finished*")])
        self.assertTrue(out["alert_updated"])
        edits = {p["ts"]: p for p in world.slack_calls("chat.update")}
        reply = edits[REPLY_TS]["blocks"]
        self.assertTrue(reply[0]["text"]["text"].startswith("{} *Failed again*".format(ec.ERROR_ICON)))
        self.assertNotIn("accessory", reply[0])
        self.assertEqual(reply[1]["elements"][0]["text"], "Reprocessed by *Ada Lovelace*")               # the grey line stays
        post = world.slack_calls("chat.postMessage")
        self.assertEqual(len(post), 1)
        self.assertEqual(post[0]["thread_ts"], TS)                                                       # in the alert's own thread
        self.assertTrue(post[0]["text"].startswith("*The reprocessed job failed again* · retry 1\n```"))
        self.assertIs(post[0]["reply_broadcast"], True)                                                  # shown in the channel: that is what notifies
        self.assertNotIn("Reprocessed by", post[0]["text"])                                              # the grey line of the check reply has it
        self.assertNotIn(ec.ERROR_ICON, post[0]["text"])                                                 # the icon stays on the check reply above it
        self.assertIn("```", post[0]["text"])

    def test_a_failure_the_wait_loop_already_reported_is_not_reported_twice(self):
        # the check reply was written a moment ago: the wait loop has just told the thread
        with mock.patch.object(ec, "clock", lambda: float(REPLY_TS) + 20):
            out, world = self.again_with_thread([self.check_reply("{} *Failed again*".format(ec.ERROR_ICON))])
        self.assertTrue(out["alert_updated"])
        self.assertFalse(world.slack_calls("chat.postMessage"))
        self.assertNotIn(REPLY_TS, [p["ts"] for p in world.slack_calls("chat.update")])

    def test_an_old_failed_again_reply_does_not_hide_the_next_failure(self):
        # the user's live test: a reprocess failed once (reply says Failed again), then the same job failed again hours later and the thread
        # stayed silent because that old reply was taken for this failure
        with mock.patch.object(ec, "clock", lambda: float(REPLY_TS) + 3600):
            out, world = self.again_with_thread([self.check_reply("{} *Failed again*".format(ec.ERROR_ICON))])
        post = world.slack_calls("chat.postMessage")
        self.assertEqual(len(post), 1)
        self.assertIs(post[0]["reply_broadcast"], True)
        self.assertTrue(out["thread_posted"])
        self.assertNotIn(REPLY_TS, [p["ts"] for p in world.slack_calls("chat.update")])               # the old reply is left as it was

    def test_a_thread_with_no_check_reply_still_gets_the_notice(self):
        out, world = self.again_with_thread([])                                                          # an automatic retry: no Reprocess click
        self.assertTrue(out["alert_updated"])
        post = world.slack_calls("chat.postMessage")
        self.assertEqual(len(post), 1)
        self.assertTrue(post[0]["text"].startswith("*The job failed again* · retry 1\n```"))             # not "reprocessed": nobody clicked
        self.assertIs(post[0]["reply_broadcast"], True)
        self.assertFalse(world.slack_calls("chat.update")[1:] and [p for p in world.slack_calls("chat.update") if p["ts"] == REPLY_TS])

    def test_repeat_notice_thread_posts_in_the_thread_only(self):
        out, world = self.again_with_thread([], repeat_notice="thread")
        post = world.slack_calls("chat.postMessage")
        self.assertEqual((len(post), post[0]["thread_ts"], "reply_broadcast" in post[0]), (1, TS, False))

    def test_repeat_notice_none_only_edits(self):
        out, world = self.again_with_thread([self.check_reply("*The job finished*")], repeat_notice="none")
        self.assertTrue(out["alert_updated"])
        self.assertFalse(world.slack_calls("chat.postMessage"))
        self.assertFalse(world.slack_calls("conversations.replies"))                                      # the thread is not even read
        self.assertNotIn(REPLY_TS, [p["ts"] for p in world.slack_calls("chat.update")])

    def test_an_unknown_repeat_notice_word_means_channel(self):
        self.assertEqual(ec.settings({"repeat_notice": "loud"})["repeat_notice"], "channel")
        self.assertEqual([ec.settings({"repeat_notice": w})["repeat_notice"] for w in ("", "Thread", "NONE", "channel")], ["channel", "thread", "none", "channel"])

    def test_an_unreadable_thread_only_warns(self):
        class NoReplies(World):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                if "conversations.replies" in url:
                    return {"ok": False, "error": "missing_scope"}, None
                return World.__call__(self, method, url, headers, payload, timeout)
        message = self.first_post()
        world = NoReplies(stored=stored_row(**{"Reprocess Count": 1}), history={TS: message})
        out, world = self.post(world=world, slack_look="new")
        self.assertTrue(out["alert_updated"])
        self.assertTrue(any("thread was not updated" in w for w in out["warnings"]), out["warnings"])

    def test_the_grace_covers_the_error_recipes_delay(self):
        self.assertGreaterEqual(ec.CHECK_GRACE, 40)                       # it took about 25 s to write its row in the live test

    def test_a_failed_repeat_the_log_did_not_count_is_still_one_retry(self):
        out, world = self.again(count=0)
        self.assertEqual(out["retries"], 1)

    def test_a_resolved_alert_is_open_again_with_its_buttons_back(self):
        message = self.first_post()
        blocks = message["attachments"][0]["blocks"]
        _, _ = None, None
        click_world = World(stored=stored_row())
        pl = payload(action_id=ec.ACT_RESOLVE, attachments=[dict(message["attachments"][0])])
        pl["message"]["attachments"][0]["blocks"] = blocks
        pl["actions"][0]["block_id"] = next(b["block_id"] for b in blocks if b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID))
        original = ec.http_json
        ec.http_json = click_world
        try:
            ec.main({"payload": json.dumps(pl), "workato_api_token": "wt", "slack_bot_token": "xoxb-t", "now": NOW})
        finally:
            ec.http_json = original
        resolved = {"ts": TS, "text": "", "attachments": click_world.slack_calls("chat.update")[0]["attachments"]}
        rblocks = resolved["attachments"][0]["blocks"]
        self.assertTrue(rblocks[0]["text"]["text"].startswith(":white_check_mark: Resolved"))
        self.assertFalse([e for b in rblocks if b.get("type") == "actions" for e in b["elements"] if e.get("action_id") == ec.ACT_RESOLVE])
        out, world = self.again(resolved)
        after = self.blocks_of(world)
        title = next(b for b in after if b["type"] == "header")["text"]["text"]
        self.assertTrue(title.startswith(":orange_alert: High · "), title)
        self.assertNotIn("Resolved", title)
        ids = {e["action_id"] for b in after if b.get("type") == "actions" for e in b["elements"]}
        self.assertIn(ec.ACT_REPROCESS, ids)
        self.assertIn(ec.ACT_RESOLVE, ids)
        order = lambda bl: [e["action_id"] for b in bl if b.get("type") == "actions" and b.get("block_id", "").startswith(ec.ACTIONS_BLOCK_ID)   # noqa: E731
                            for e in b["elements"]]
        self.assertEqual(order(after), order(blocks))                          # the buttons are back in the order the alert was posted with
        self.assertLess(order(after).index(ec.ACT_RESOLVE), order(after).index(ec.ACT_GENIE))   # Mark resolved before Diagnosis, as at first
        status = next(b for b in after if b.get("block_id") == ec.STATUS_BLOCK_ID)
        self.assertIn("Failed again", status["text"]["text"])
        self.assertIn("Open", status["text"]["text"])
        self.assertEqual(status["accessory"]["action_id"], ec.ACT_ACK)                                # Take it is back

    def test_someone_who_took_it_keeps_it_and_the_error_does_not_say_open(self):
        message = self.first_post()
        for b in message["attachments"][0]["blocks"]:
            if b.get("block_id") == ec.STATUS_BLOCK_ID:
                b["text"] = {"type": "mrkdwn", "text": "🙋 <@U0ADA0001> *is looking into it* · Nov 20 at 3:41 PM"}
                b.pop("accessory", None)
        out, world = self.again(message)
        status = next(b for b in self.blocks_of(world) if b.get("block_id") == ec.STATUS_BLOCK_ID)
        self.assertIn("looking into it", status["text"]["text"])
        self.assertIn("Failed again", status["text"]["text"])
        self.assertNotIn("Open", status["text"]["text"])
        self.assertNotIn("accessory", status)

    def test_without_the_history_scope_a_new_post_is_made_and_the_warning_says_why(self):
        world = World(stored=stored_row(**{"Reprocess Count": 1}))
        out, world = self.post(world=world, slack_look="new")
        self.assertTrue(out["posted"])
        self.assertFalse(out["alert_updated"])
        self.assertEqual(len(world.slack_calls("chat.postMessage")), 1)
        self.assertTrue(any("channels:history" in w and "a new one was posted" in w for w in out["warnings"]), out["warnings"])

    def test_merge_repeats_no_posts_every_time_as_before(self):
        out, world = self.again(merge_repeats="no")
        self.assertTrue(out["posted"])
        self.assertFalse(world.slack_calls("conversations.history"))
        self.assertEqual(len(world.slack_calls("chat.postMessage")), 1)

    def test_a_post_in_another_channel_is_not_the_same_post(self):
        message = self.first_post()
        row = stored_row(**{"Reprocess Count": 1, "Slack Channel": "C0OTHER999"})
        out, world = self.post(world=World(stored=row, history={TS: message}), slack_look="new")
        self.assertTrue(out["posted"])
        self.assertFalse(world.slack_calls("chat.update"))

    def test_a_thread_post_is_never_merged(self):
        out, world = self.again(slack_thread_ts="1699999999.000100")
        self.assertTrue(out["posted"])

    def test_a_first_alert_that_already_has_retries_says_so_under_its_title(self):
        # an automatic retry failed: this is the first time anyone is told, and it says how many retries there were
        out, world = self.post(world=World(stored=logged_row(**{"Reprocess Count": 1})), slack_look="new")
        blocks = sent_blocks(world.slack_calls("chat.postMessage")[0])
        self.assertEqual(blocks[1]["block_id"], ec.RETRY_BLOCK_ID)
        self.assertIn("Retried 1 time", blocks[1]["elements"][0]["text"])
        self.assertEqual(out["retries"], 1)

    def test_a_first_alert_with_no_retries_has_no_retry_line(self):
        _, world = self.post(slack_look="new")
        self.assertFalse([b for b in sent_blocks(world.slack_calls("chat.postMessage")[0]) if b.get("block_id") == ec.RETRY_BLOCK_ID])

    def queued(self, message, count, **extra):
        facts = notifier_facts()
        facts["send_email"] = False
        row = stored_row(**{"Reprocess Count": count, "Status": "Reprocessed"})
        return self.post(facts, world=World(stored=row, history={TS: message} if message else None), slack_look="new", **extra)

    def test_a_retry_the_notifier_queued_adds_to_the_count_of_the_existing_post(self):
        out, world = self.queued(self.first_post(), 2)
        self.assertEqual((out["ok"], out["posted"], out["alert_updated"], out["retries"]), (True, False, True, 2))
        self.assertFalse(world.slack_calls("chat.postMessage"))
        retry = next(b for b in self.blocks_of(world) if b.get("block_id") == ec.RETRY_BLOCK_ID)
        self.assertIn("Retried 2 times · retry queued", retry["elements"][0]["text"])
        title = next(b for b in self.blocks_of(world) if b["type"] == "header")["text"]["text"]
        self.assertTrue(title.startswith(":orange_alert:"), title)                                            # nothing else about the post changed

    def test_a_retry_with_no_post_yet_posts_nothing_as_before(self):
        facts = notifier_facts()
        facts["send_email"] = False
        out, world = self.post(facts, world=World(stored=logged_row(**{"Reprocess Count": 1})), slack_look="new")
        self.assertEqual((out["posted"], out["alert_updated"]), (False, False))
        self.assertIn("being retried", out["skipped"])
        self.assertFalse(world.slack_calls("chat.postMessage"))

    def test_a_deferred_call_never_touches_a_post(self):
        facts = {"v": 1, "deferred": True, "send_email": False}
        out, world = self.post(facts, world=World(stored=stored_row(**{"Reprocess Count": 1}), history={TS: self.first_post()}),
                               slack_look="new")
        self.assertIn("deferral", out["skipped"])
        self.assertFalse(world.slack_calls("chat.update"))
        self.assertFalse(world.slack_calls("conversations.history"))

    def test_a_refused_edit_falls_back_to_a_new_post(self):
        message = self.first_post()
        world = World(stored=stored_row(**{"Reprocess Count": 1}), history={TS: message}, slack_fail={"chat.update"})
        out, world = self.post(world=world, slack_look="new")
        self.assertTrue(out["posted"])
        self.assertFalse(out["alert_updated"])
        self.assertTrue(any("a new one was posted" in w for w in out["warnings"]), out["warnings"])


class WorldJobs(World):
    """A Workato whose job answers follow a script: each look at the job takes the next answer (the last one repeats). `after` = {n: a
    function} runs just before the n-th look, e.g. to let the error recipe write its row."""

    def __init__(self, script, after=None, **kw):
        World.__init__(self, **kw)
        self.script, self.after, self.looks = list(script), after or {}, 0

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if "/jobs/" in url and method == "GET" and not url.startswith(ec.SLACK_API):
            self.looks += 1
            self.calls.append((method, url, payload))
            if self.looks in self.after:
                self.after[self.looks](self)
            item = self.script[min(self.looks, len(self.script)) - 1]
            if item is None:
                return None, "www.workato.com 500: down"
            return item, None
        return World.__call__(self, method, url, headers, payload, timeout)


RUNNING = {"status": "running"}
DONE = {"status": "succeeded", "completed_at": "2020-01-01T00:00:00Z"}                 # finished long ago: no grace needed
DONE_JUST_NOW = {"status": "succeeded"}                                                  # finished, no time given: the grace applies


class TestHeadlineLine(PostCase):
    """user, 2026-12-04: "what is this third line at the top ... please remove it": the one-sentence headline under the title is off by
    default; +headline_line brings it back. The retry line and the meta line are separate."""

    def ids(self, blocks):
        return [b.get("block_id", "") for b in blocks]

    def test_the_headline_line_is_gone_by_default(self):
        blocks, _, _ = self.blocks(slack_look="new")
        self.assertFalse([i for i in self.ids(blocks) if i.startswith("en_headline")])
        self.assertNotIn(notifier_facts()["headline"], all_text(blocks[:3]))                 # not under the title
        self.assertEqual(blocks[0]["type"], "header")
        self.assertIn("en_error_1", self.ids(blocks))                                          # the Error block is still there
        self.assertIn("What happened", all_text(blocks))                                       # and so is What happened

    def test_plus_headline_line_brings_it_back(self):
        blocks, _, _ = self.blocks(slack_look="new", slack_features="+headline_line")
        ids = self.ids(blocks)
        self.assertEqual(ids.index("en_headline_1"), 1)                                        # right under the title, as before
        self.assertIn(notifier_facts()["headline"], all_text(blocks[1]))

    def test_the_retry_line_stays_when_the_headline_goes(self):
        out, world = self.post(world=World(stored=logged_row(**{"Reprocess Count": 2})), slack_look="new")
        blocks = sent_blocks(world.slack_calls("chat.postMessage")[0])
        self.assertEqual(blocks[1]["block_id"], ec.RETRY_BLOCK_ID)
        self.assertIn("Retried 2 times", blocks[1]["elements"][0]["text"])

    def test_the_meta_line_stays(self):
        blocks, _, _ = self.blocks(slack_look="new")
        self.assertTrue([i for i in self.ids(blocks) if i.startswith("en_meta")])

    def test_it_is_a_feature_off_by_default(self):
        self.assertIn("headline_line", ec.SLACK_FEATURES)
        self.assertNotIn("headline_line", ec.DEFAULT_FEATURES)


class TestWaitLoop(Patched):
    """user, 2026-12-04: after a Reprocess (and after a click on the button) the step checks the job itself every 5 seconds for check_wait
    seconds, with :hourglass-timer: on the button; a job still running at the end hands the check back to the button."""

    def setUp(self):
        FakeClock.t, FakeClock.naps[:] = 1000.0, []

    def alert(self):
        blocks = message_blocks()
        blocks[0]["text"]["text"] = ":alert: High · Lead Sync - RealTime"
        return {"ts": TS, "text": "", "attachments": [{"id": 1, "color": "#DC2626", "fallback": "x", "blocks": blocks}]}

    def reprocess(self, world, **extra):
        return self.click(payload(attachments=self.alert()["attachments"]), world=world, check_wait="70", **extra)

    def edits(self, world, ts=REPLY_TS):
        return [p for p in world.slack_calls("chat.update") if p["ts"] == ts]

    def test_the_reply_starts_with_the_hourglass_and_has_no_button_while_the_step_checks(self):
        out, world = self.reprocess(WorldJobs([RUNNING, DONE], stored=stored_row(), history={TS: self.alert()}))
        reply = [p for p in world.slack_calls("chat.postMessage") if p.get("thread_ts")][0]
        block = reply["blocks"][0]
        self.assertIn("*Job is being processed* :hourglass-timer:", block["text"]["text"])
        self.assertNotIn("accessory", block)                                                  # nothing to press while the step watches the job

    def test_a_job_that_finishes_while_it_waits_completes_and_resolves_the_alert(self):
        out, world = self.reprocess(WorldJobs([RUNNING, RUNNING, DONE], stored=stored_row(), history={TS: self.alert()}), resolve_on_complete="yes")
        self.assertEqual((out["ok"], out["check_result"], out["result"]), (True, "completed", "Reprocess queued as job j-NewRun-9"))
        self.assertEqual(world.looks, 3)
        self.assertEqual(FakeClock.naps, [5, 5])                                                    # two waits, three looks
        edits = self.edits(world)
        self.assertTrue(all("accessory" not in e["blocks"][0] and ":hourglass-timer:" in e["blocks"][0]["text"]["text"] for e in edits[:-1]))
        last = edits[-1]["blocks"][0]
        self.assertIn("Completed", last["text"]["text"])
        self.assertIn("Reprocessed by *Ada Lovelace*", edits[-1]["blocks"][1]["elements"][0]["text"])
        self.assertNotIn("accessory", last)
        alert = [p for p in world.slack_calls("chat.update") if p["ts"] == TS][-1]
        self.assertTrue(alert["attachments"][0]["blocks"][0]["text"]["text"].startswith(":white_check_mark: Resolved"))
        self.assertTrue(out["alert_updated"])
        self.assertEqual(world.stored["rec-1"]["Reprocess Result"], "completed")

    def test_a_finished_job_after_a_reprocess_does_not_resolve_the_alert(self):
        out, world = self.reprocess(WorldJobs([RUNNING, DONE], stored=stored_row(), history={TS: self.alert()}))
        self.assertEqual(out["check_result"], "completed")
        self.assertFalse(out["alert_updated"])
        self.assertFalse(world.slack_calls("conversations.history"))
        titles = [p["attachments"][0]["blocks"][0]["text"]["text"] for p in world.slack_calls("chat.update") if "attachments" in p]
        self.assertFalse([t for t in titles if "Resolved" in t], titles)                                  # the alert keeps its siren
        last = self.edits(world)[-1]["blocks"][0]["text"]["text"]
        self.assertIn("No error has been reported for it so far", last)

    def test_the_first_update_is_skipped_right_after_posting_and_the_hourglass_is_on_each_one_after(self):
        out, world = self.reprocess(WorldJobs([RUNNING, RUNNING, RUNNING, DONE], stored=stored_row(), history={TS: self.alert()}))
        edits = self.edits(world)
        self.assertEqual(len(edits), 3 + 1)                                                          # three waits' updates after the first + the end
        lines = edits[0]["blocks"][0]["text"]["text"].split("\n")
        self.assertEqual(lines[0], "*Job is being processed* :hourglass-timer:")
        self.assertIn("Job `j-NewRun-9` · ", lines[1])
        self.assertIn("s so far", lines[1])
        self.assertEqual(edits[0]["blocks"][1]["elements"][0]["text"], "Reprocessed by *Ada Lovelace*")

    def test_a_job_that_never_finishes_is_handed_back_to_the_button_after_70_seconds(self):
        out, world = self.reprocess(WorldJobs([RUNNING], stored=stored_row(), history={TS: self.alert()}))
        self.assertEqual(sum(FakeClock.naps), 70)
        self.assertEqual(out["check_result"], "running")
        last = self.edits(world)[-1]["blocks"][0]
        self.assertIn("*The job is still in progress*", last["text"]["text"])
        self.assertIn("Click the button to check again by hand.", last["text"]["text"])
        self.assertTrue(all("accessory" not in e["blocks"][0] for e in self.edits(world)[:-1]))      # the button only appears at the very end
        self.assertEqual(last["accessory"]["text"]["text"], "🔄 Click to check status")
        self.assertEqual(last["accessory"]["action_id"], ec.ACT_CHECK)
        self.assertEqual(json.loads(last["accessory"]["value"])["j"], "j-NewRun-9")                  # the same job on the next click
        self.assertNotIn(TS, [p["ts"] for p in world.slack_calls("chat.update") if p["ts"] != REPLY_TS and "attachments" in p
                              and p["attachments"][0]["blocks"][0]["text"]["text"].startswith(":white_check_mark:")])
        self.assertFalse(out["alert_updated"])                                                       # still running: nothing is resolved

    def test_the_wait_never_runs_past_what_the_step_may_take(self):
        self.assertEqual(ec.settings({"check_wait": "500"})["check_wait"], 80)
        self.assertEqual(ec.settings({})["check_wait"], 70)
        self.assertEqual(ec.settings({"check_wait": "0"})["check_wait"], 0)
        self.assertLessEqual(ec.CHECK_HARD, 85)

    def thread_reply_click(self, world, wait="70", **extra):
        pl = check_payload()
        pl["message"]["ts"], pl["message"]["thread_ts"] = REPLY_TS, TS
        pl["container"]["message_ts"] = REPLY_TS
        return self.click(pl, world=world, check_wait=wait, **extra)

    def test_a_click_on_click_to_check_status_runs_the_same_cycle(self):
        out, world = self.thread_reply_click(WorldJobs([RUNNING, DONE], stored=stored_row(), history={TS: self.alert()}))
        self.assertEqual(out["check_result"], "completed")
        edits = self.edits(world)
        self.assertNotIn("accessory", edits[0]["blocks"][0])                                              # at once: the clicked button goes while it checks
        self.assertIn("The job finished", edits[-1]["blocks"][0]["text"]["text"])
        self.assertFalse(out["alert_updated"])                                                           # a finished job does not resolve the alert

    def test_failed_again_is_found_while_waiting_and_uses_the_error_icon(self):
        def error_recipe_writes_its_row(world):
            world.stored["rec-1"].update({"Status": "Failed Again", "Error TimeStamp": "2026-11-20T15:41:30-08:00",
                                          "Error Message": "INVALID_SESSION_ID: sign-in failed"})
        world = WorldJobs([RUNNING, DONE_JUST_NOW, DONE_JUST_NOW], stored=stored_row(), history={TS: self.alert()},
                          after={3: error_recipe_writes_its_row})
        out, world = self.thread_reply_click(world)
        self.assertEqual(out["check_result"], "failed_again")
        self.assertEqual(FakeClock.naps, [5, 5])                                  # the job finished at look 2; its row arrived before look 3
        last = self.edits(world)[-1]["blocks"][0]
        self.assertIn("{} *Failed again*".format(ec.ERROR_ICON), last["text"]["text"])
        self.assertNotIn("accessory", last)
        reply = [p for p in world.slack_calls("chat.postMessage") if p.get("thread_ts")][0]
        self.assertIs(reply["reply_broadcast"], True)                              # shown in the channel too (repeat_notice, default channel)
        self.assertNotIn(ec.ERROR_ICON, reply["text"])                            # the icon is on the status message only (user, 2026-12-04)
        self.assertTrue(reply["text"].startswith("*The reprocessed job failed again*"))
        self.assertIn("INVALID_SESSION_ID: sign-in failed", reply["text"])
        self.assertFalse(out["alert_updated"])                                    # a failure never resolves the alert

    def test_a_finished_job_whose_row_says_nothing_yet_gets_a_grace_before_it_counts_as_completed(self):
        out, world = self.thread_reply_click(WorldJobs([DONE_JUST_NOW], stored=stored_row(), history={TS: self.alert()}))
        self.assertEqual(out["check_result"], "completed")
        self.assertEqual(sum(FakeClock.naps), ec.CHECK_GRACE)
        mid = self.edits(world)[1]["blocks"]
        self.assertEqual(mid[0]["text"]["text"].split("\n")[0], "*The job finished* :hourglass-timer:")        # the state on its own line
        self.assertIn("confirming the result", mid[0]["text"]["text"].split("\n")[1])                       # what is happening under it
        self.assertIn("Reprocessed by *Ada Lovelace*", mid[1]["elements"][0]["text"])                       # only the person in the grey line
        self.assertNotIn("confirming", mid[1]["elements"][0]["text"])

    def test_a_job_that_finished_long_ago_needs_no_grace(self):
        out, world = self.thread_reply_click(WorldJobs([DONE], stored=stored_row(), history={TS: self.alert()}))
        self.assertEqual(FakeClock.naps, [])
        self.assertEqual(out["check_result"], "completed")

    def test_an_old_failure_in_the_row_is_not_this_reprocess(self):
        row = stored_row(Status="Failed Again", **{"Error TimeStamp": "2020-01-01T00:00:00-08:00", "Error Message": "old"})
        out, _ = self.thread_reply_click(WorldJobs([DONE], stored=row, history={TS: self.alert()}))
        self.assertEqual(out["check_result"], "completed")

    def test_one_failed_look_is_tried_again_two_in_a_row_until_the_time_is_up(self):
        out, world = self.thread_reply_click(WorldJobs([None, DONE], stored=stored_row(), history={TS: self.alert()}))
        self.assertEqual(out["check_result"], "completed")
        self.assertTrue(any("job status not read" in w for w in out["warnings"]))
        out, world = self.thread_reply_click(WorldJobs([None], stored=stored_row()))
        self.assertIn("check failed", out["result"])
        last = self.edits(world)[-1]["blocks"][0]
        self.assertIn(ec.ERROR_ICON, last["text"]["text"])
        self.assertEqual(last["accessory"]["text"]["text"], "🔄 Click to check status")

    def test_check_wait_zero_is_the_old_single_look(self):
        out, world = self.thread_reply_click(WorldJobs([RUNNING, DONE], stored=stored_row()), wait="0")
        self.assertEqual((world.looks, FakeClock.naps), (1, []))
        self.assertEqual(self.edits(world)[0]["blocks"][0]["accessory"]["text"]["text"], "🔄 Check again")

    def test_check_wait_zero_posts_the_old_check_status_button(self):
        out, world = self.click(payload(), world=WorldJobs([RUNNING], stored=stored_row()), check_wait="0")
        reply = [p for p in world.slack_calls("chat.postMessage") if p.get("thread_ts")][0]["blocks"][0]
        self.assertEqual(reply["accessory"]["text"]["text"], "🔄 Check status")
        self.assertIn("In progress", reply["text"]["text"])
        self.assertEqual(world.looks, 0)


def text_of_value(element):
    return str(element.get("value", "")).startswith("{")


TestJiraAi.alert, TestJiraAi.jira_button, TestJiraAi.click_jira = TestJira.alert, TestJira.jira_button, TestJira.click_jira
TestOpenAiText.alert, TestOpenAiText.click_jira = TestJira.alert, TestJira.click_jira
TestOpenAiText.jira_button = TestJira.jira_button

if __name__ == "__main__":
    unittest.main()

