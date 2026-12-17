"""
Tests for recipe_stopper.py. Run them before and after any change:

    python3 test_recipe_stopper.py          # all
    python3 test_recipe_stopper.py -v       # with names

Nothing touches the network: http_call is replaced by World, a fake of the Workato API (recipes, jobs, versions,
start / stop, the data table schema), the data tables API (query with $and / $eq, insert, update, delete) and Slack
(users.lookupByEmail, chat.postMessage, chat.update, response_url).
"""

import copy
import json
import os
import re
import sys
import unittest
from urllib import parse as urllib_parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import recipe_stopper as rs  # noqa: E402

MONDAY = "2026-12-07T07:30:00+00:00"        # 13:00 IST, Monday 7 Dec 2026
SATURDAY = "2026-12-12T07:30:00+00:00"
TABLE = rs.RECORDS_TABLE
COLUMNS = ["record_type", "record_id", "snapshot_date", "env", "kind", "part", "parts", "payload", "taken_at"]


def recipe(rid, name, last_run="2026-11-01T00:00:00Z", running=True, created="2025-01-01T00:00:00Z", version=1,
           author="dev@coursera.org", tasks=1000, ok=100):
    return {"id": rid, "name": name, "running": running, "last_run_at": last_run, "created_at": created,
            "version_no": version, "version_author_name": "Dev Person", "version_author_email": author,
            "lifetime_task_count": tasks, "job_succeeded_count": ok}


class World:
    def __init__(self):
        self.recipes = []
        self.jobs = {}                # rid -> [ {started_at} ]
        self.versions = {}            # rid -> {version_no: {...}}
        self.rows = []                # data table rows {column: value, "$record_id"}
        self.columns = list(COLUMNS)
        self.slack_users = {"dev@coursera.org": {"id": "U1", "name": "Dev Person"}}
        self.posts, self.updates, self.privates = [], [], []
        self.messages = {}                # ts -> the message as it is now
        self.refuse_input_in_attachments = False
        self.calls = []
        self.started, self.stopped = [], []
        self.fail_stop, self.fail_start, self.fail_table = set(), {}, False
        self.next = 1

    def __call__(self, method, url, headers, payload=None, timeout=20):
        self.calls.append((method, url))
        parts = urllib_parse.urlsplit(url)
        path, query = parts.path, urllib_parse.parse_qs(parts.query)
        if parts.netloc == "hooks.slack.com":
            self.privates.append(payload)
            return {}, None, 200
        if parts.netloc == "slack.com":
            return self.slack(path.rsplit("/", 1)[-1], query, payload)
        if parts.netloc == "data-tables.workato.com":
            if self.fail_table:
                return None, "data-tables.workato.com 500: boom", 500
            return self.table(method, path, payload)
        if path.startswith("/api/data_tables/"):
            if self.fail_table:
                return None, "www.workato.com 500: boom", 500
            return {"data": {"schema": [{"name": c, "field_id": "f-" + c} for c in self.columns]}}, None, 200
        if path == "/api/recipes":
            items = [r for r in self.recipes if r["running"]] if query.get("running") == ["true"] else self.recipes
            page, per = int(query.get("page", ["1"])[0]), int(query.get("per_page", ["100"])[0])
            return {"items": items[(page - 1) * per: page * per]}, None, 200
        m = re.match(r"^/api/recipes/(\d+)(/jobs|/stop|/start)?$", path)
        if m:
            rid, tail = int(m.group(1)), m.group(2)
            rec = next((r for r in self.recipes if r["id"] == rid), None)
            if rec is None:
                return None, "www.workato.com 404: not found", 404
            if tail == "/jobs":
                return {"items": self.jobs.get(rid, [])}, None, 200
            if tail == "/stop":
                if rid in self.fail_stop:
                    return None, "www.workato.com 500: cannot stop", 500
                rec["running"] = False
                self.stopped.append(rid)
                return {"success": True}, None, 200
            if tail == "/start":
                if rid in self.fail_start:
                    return None, self.fail_start[rid], 400
                rec["running"] = True
                self.started.append(rid)
                return {"success": True}, None, 200
            v = int(query.get("version_no", [rec["version_no"]])[0])
            over = self.versions.get(rid, {})
            if over and v not in over:
                return None, "www.workato.com 404: not found", 404
            return dict(rec, version_no=v, **over.get(v, {})), None, 200
        return None, "unknown " + path, 404

    def slack(self, method, query, payload):
        if method == "users.lookupByEmail":
            user = self.slack_users.get(query.get("email", [""])[0])
            if not user:
                return {"ok": False, "error": "users_not_found"}, None, 200
            return {"ok": True, "user": {"id": user["id"], "profile": {"real_name": user["name"]}}}, None, 200
        if method in ("chat.postMessage", "chat.update") and self.refuse_input_in_attachments:
            for att in payload.get("attachments") or []:
                if any(b.get("type") == "input" for b in att.get("blocks") or []):
                    return {"ok": False, "error": "invalid_blocks"}, None, 200
        if method == "chat.postMessage":
            self.posts.append(payload)
            ch = payload["channel"]
            channel = "D" + ch[1:] if ch.startswith("U") else ch
            ts = "17966.{}".format(len(self.posts))
            self.messages[ts] = dict(payload, channel=channel, ts=ts)
            return {"ok": True, "channel": channel, "ts": ts}, None, 200
        if method == "chat.update":
            self.updates.append(payload)
            self.messages[payload["ts"]] = dict(self.messages.get(payload["ts"], {}), **payload)
            return {"ok": True}, None, 200
        return {"ok": False, "error": "unknown_method"}, None, 200

    def match(self, row, where):
        if not where:
            return True
        if "$and" in where:
            return all(self.match(row, w) for w in where["$and"])
        (col, cond), = where.items()
        (op, val), = cond.items()
        return {"$eq": row.get(col) == val}[op]

    def table(self, method, path, payload):
        if path.endswith("/query"):
            rows = [r for r in self.rows if self.match(r, payload.get("where"))]
            start = int(payload.get("continuation_token") or 0)
            page = rows[start:start + payload.get("limit", 200)]
            body = {"schema": [[{"name": "$record_id"}], [{"name": c} for c in self.columns]],
                    "data": [[[r["$record_id"]], [r.get(c) for c in self.columns]] for r in page]}
            if start + len(page) < len(rows):
                body["continuation_token"] = str(start + len(page))
            return body, None, 200
        if method == "POST" and path.endswith("/records"):
            row = {k: v for k, v in payload["document"].items() if k in self.columns}
            row["$record_id"] = "r{}".format(self.next)
            self.next += 1
            self.rows.append(row)
            return {"data": row}, None, 200
        rid = path.rsplit("/", 1)[-1]
        if method == "PUT":
            for r in self.rows:
                if r["$record_id"] == rid:
                    r.update({k: v for k, v in payload["document"].items() if k in self.columns})
            return {}, None, 200
        if method == "DELETE":
            self.rows = [r for r in self.rows if r["$record_id"] != rid]
            return {}, None, 200
        return None, "404", 404

    def add_rule(self, rid, rule):
        self.rows.append({"$record_id": "x{}".format(self.next), "record_type": "recipe_stop_rule",
                          "kind": "recipe_stop_rule", "record_id": rs.rule_key(rid), "env": "dev",
                          "payload": json.dumps(dict(rule, recipe_id=str(rid))), "taken_at": "2026-12-01T00:00:00Z"})
        self.next += 1

    def kind(self, kind):
        return [r for r in self.rows if r.get("kind") == kind]


def blocks_of(msg):
    """The blocks of a posted / updated message (inside its attachment, or at the top)."""
    for att in msg.get("attachments") or []:
        if att.get("blocks"):
            return att["blocks"]
    return msg.get("blocks") or []


def action_ids(msg):
    return [e.get("action_id") for b in blocks_of(msg) if b.get("type") == "actions" for e in b["elements"]]


def run(w, now=MONDAY, **extra):
    rs.http_call = w
    inp = {"workato_api_token": "tok", "slack_bot_token": "xoxb", "now": now}
    inp.update(extra)
    return rs.main(inp)


def world():
    w = World()
    w.recipes = [
        recipe(1, "Old Poc", last_run="2026-10-01T00:00:00Z"),                     # idle 67 days: stopped
        recipe(2, "Busy Sync", last_run="2026-12-06T00:00:00Z"),                   # ran yesterday
        recipe(3, "Never Rule", last_run="2026-01-01T00:00:00Z"),                  # rule never
        recipe(4, "Keep Until", last_run="2026-01-01T00:00:00Z"),                  # rule until the future
        recipe(5, "Expired Until", last_run="2026-11-20T00:00:00Z"),               # rule until the past: stopped
        recipe(6, "Never Ran", last_run=None),                                     # no run at all
        recipe(7, "Button Recipe", last_run="2026-10-20T00:00:00Z"),               # last_run old, job yesterday
        recipe(8, "Stopped Already", running=False),
        recipe(9, "Vendor Built", last_run="2026-11-01T00:00:00Z", author="x@vendor.com"),   # no coursera owner
    ]
    w.jobs[7] = [{"started_at": "2026-12-06T10:00:00Z"}]
    w.add_rule(3, {"rule": "never", "reason": "CICD"})
    w.add_rule(4, {"rule": "until", "until": "2027-01-15"})
    w.add_rule(5, {"rule": "until", "until": "2026-12-01"})
    return w


class TestRun(unittest.TestCase):
    def test_not_on_a_weekend_and_no_calls(self):
        w = world()
        out = run(w, SATURDAY)
        self.assertTrue(out["ok"])
        self.assertIn("Saturday", out["skipped_reason"])
        self.assertEqual(w.calls, [])

    def test_stops_only_idle_recipes_the_rules_allow(self):
        w = world()
        out = run(w)
        self.assertTrue(out["ok"], out["error"])
        self.assertEqual(sorted(w.stopped), [1, 5, 9])
        self.assertEqual(out["stopped_count"], 3)
        self.assertEqual(out["skipped_by_rule"], 2)            # never + until in the future
        self.assertEqual(out["kept_by_recent_job"], 1)         # the button recipe ran yesterday
        self.assertEqual(out["rules_count"], 3)

    def test_never_ran_only_with_the_switch(self):
        w = world()
        out = run(w, stop_never_ran="yes")
        self.assertIn(6, w.stopped)

    def test_exclude_and_only(self):
        w = world()
        run(w, exclude_recipe_ids="1, 9")
        self.assertEqual(w.stopped, [5])
        w = world()
        run(w, recipe_ids="9", now=SATURDAY)                   # a test list runs on any day
        self.assertEqual(w.stopped, [9])

    def test_owner_gets_a_direct_message_with_the_choices(self):
        w = world()
        out = run(w)
        dm = [p for p in w.posts if p["channel"] == "U1"]
        self.assertEqual(len(dm), 2)                           # recipes 1 and 5 (owner dev@coursera.org)
        blocks = blocks_of(dm[0])
        self.assertEqual(dm[0]["attachments"][0]["color"], rs.COLOR_STOPPED)      # one coloured attachment
        self.assertEqual(action_ids(dm[0]), [rs.A_RUN, rs.A_PICK, rs.A_ASK, rs.A_LEAVE, "rs_link_open"])   # one row
        self.assertEqual(sum(1 for b in blocks if b["type"] == "actions"), 1)
        self.assertFalse(any(b["type"] == "input" for b in blocks))
        self.assertLessEqual(len(blocks), 4)
        text = json.dumps(blocks)
        self.assertIn("Hi <@U1>", text)
        self.assertIn("Idle *67 days* (last run 01 Oct)", text)
        self.assertNotIn("·  last run", text)                    # one idle / last-run fact, not two
        self.assertEqual(blocks[0]["text"]["text"], rs.E_STOP + " Stopped · Old Poc")
        self.assertEqual(dm[0]["text"], "")                      # no title repeated above the card
        self.assertIn("Stopped Old Poc", dm[0]["attachments"][0]["fallback"])
        lead = next(b for b in blocks if b.get("block_id") == "rs_lead")["text"]["text"]
        visible = __import__("re").sub(r"<[^|>]+\|([^>]+)>", r"\1", lead)
        self.assertTrue(all(len(line) <= 80 for line in visible.split("\n")), visible)
        self.assertIn("https://app.workato.com/recipes/1", text)
        value = json.loads(next(e for b in blocks if b["type"] == "actions" for e in b["elements"]
                                if e.get("action_id") == rs.A_RUN)["value"])
        self.assertTrue(value["l"].endswith("/recipes/1"))
        self.assertEqual(value["r"], "1")
        self.assertEqual(out["notified_count"], 3)

    def test_unknown_owner_goes_to_the_fallback_channel(self):
        w = world()
        run(w)
        fallback = [p for p in w.posts if p["channel"] == rs.FALLBACK_CHANNEL]
        self.assertEqual(len(fallback), 1)
        self.assertIn("couldn't find the owner", json.dumps(blocks_of(fallback[0])))
        w = world()
        w.slack_users = {}
        run(w, exclude_recipe_ids="9")
        self.assertTrue(all(p["channel"] == rs.FALLBACK_CHANNEL for p in w.posts))
        self.assertIn("dev@coursera.org is not in Slack", json.dumps(blocks_of(w.posts[0])))

    def test_each_stop_is_recorded_with_a_unique_key(self):
        w = world()
        run(w)
        stops = w.kind("recipe_stop")
        self.assertEqual(sorted(r["record_id"] for r in stops),
                         ["recipe_stop:dev:1:2026-12-07", "recipe_stop:dev:5:2026-12-07", "recipe_stop:dev:9:2026-12-07"])
        one = json.loads(next(r for r in stops if r["record_id"].endswith(":1:2026-12-07"))["payload"])
        self.assertEqual(one["slack"]["channel"], "D1")                     # the direct message
        self.assertTrue(one["slack"]["ts"])
        self.assertEqual(one["status"], "stopped")
        self.assertTrue(all(r["record_type"] == "recipe_stop" for r in stops))
        owners = w.kind("recipe_owners_newest")
        self.assertEqual(len(owners), 1)
        self.assertEqual(owners[0]["record_type"], "recipe_owner_newest")
        cache = json.loads(owners[0]["payload"])["o"]
        self.assertEqual(cache["1"][1], "dev@coursera.org")
        self.assertEqual(w.kind("recipe_owners"), [])                  # health_check.py's cache is not touched

    def test_owners_from_the_cache_cost_no_calls(self):
        w = world()
        run(w)
        for r in w.recipes:
            r["running"] = r["id"] in (1, 5, 9)
        w.stopped = []
        before = len([c for c in w.calls if re.search(r"/recipes/\d+\?", c[1])])
        run(w, now="2026-12-08T07:30:00+00:00")
        after = len([c for c in w.calls if re.search(r"/recipes/\d+\?", c[1])])
        self.assertEqual(before, after)

    def test_max_stops_leaves_the_rest_for_the_next_run(self):
        w = world()
        out = run(w, max_stops="1")
        self.assertEqual(w.stopped, [1])                       # the most idle first
        self.assertEqual(out["remaining_count"], 2)

    def test_dry_run_stops_nothing_and_tells_nobody(self):
        w = world()
        out = run(w, dry_run="yes", summary_channel="CSUM")
        self.assertEqual(w.stopped, [])
        self.assertEqual([p["channel"] for p in w.posts], ["CSUM"])
        self.assertIn("would be stopped", w.posts[0]["text"])
        self.assertEqual(out["stopped_count"], 3)
        self.assertEqual({s["status"] for s in out["stopped"]}, {"would_stop"})
        self.assertEqual(w.kind("recipe_stop"), [])

    def test_no_rules_no_stops(self):
        w = world()
        w.fail_table = True
        out = run(w)
        self.assertFalse(out["ok"])
        self.assertIn("nothing was stopped", out["error"])
        self.assertEqual(w.stopped, [])

    def test_a_failed_stop_is_reported_not_messaged(self):
        w = world()
        w.fail_stop = {1}
        out = run(w)
        self.assertEqual(out["failed_count"], 1)
        self.assertFalse(any("recipes/1|" in json.dumps(p) for p in w.posts))
        self.assertTrue(any("could not be stopped" in x for x in out["warnings"]))

    def test_summary_channel(self):
        w = world()
        run(w, summary_channel="CSUM")
        summary = [p for p in w.posts if p["channel"] == "CSUM"]
        self.assertEqual(len(summary), 1)
        self.assertIn("3 idle development recipes stopped", summary[0]["text"])


class TestTestRun(unittest.TestCase):
    def test_stops_the_given_recipes_now_whatever_the_day_idle_days_or_rules(self):
        w = world()
        out = run(w, SATURDAY, test_recipe_ids="2, 3, 8")       # ran yesterday, never rule, already stopped
        self.assertTrue(out["ok"], out["error"])
        self.assertTrue(out["test_run"])
        self.assertEqual(sorted(w.stopped), [2, 3])
        self.assertEqual({s["recipe_id"]: s["status"] for s in out["stopped"]},
                         {"2": "stopped", "3": "stopped", "8": "already_stopped"})
        self.assertTrue(any("has a never rule" in x for x in out["warnings"]))
        self.assertEqual([p["channel"] for p in w.posts], ["U1", "U1", "U1"])       # the owner
        text = json.dumps(blocks_of(w.posts[0]))
        self.assertIn("Test run", text)
        self.assertIn(rs.A_RUN, text)                                               # the buttons are there
        rows = [json.loads(r["payload"]) for r in w.kind("recipe_stop")]
        self.assertTrue(all(r["test"] for r in rows))

    def test_send_to_a_channel_a_user_or_an_email(self):
        for target, expect in (("C0TEST123", "C0TEST123"), ("U0ME12345", "U0ME12345"), ("dev@coursera.org", "U1")):
            w = world()
            w.recipes[8]["version_author_email"] = "x@vendor.com"                    # recipe 9: no owner
            run(w, test_recipe_ids="9", test_send_to=target)
            self.assertEqual([p["channel"] for p in w.posts], [expect], target)
            self.assertNotIn("couldn't find the owner", json.dumps(blocks_of(w.posts[0])))

    def test_the_buttons_of_a_test_message_work(self):
        w = world()
        run(w, test_recipe_ids="2")
        out = run(w, payload=json.dumps(click_payload(w, rs.A_RUN, rid=2)))
        self.assertEqual(out["result"], "restarted")
        self.assertEqual(w.started, [2])

    def test_dry_run_test_stops_nothing(self):
        w = world()
        out = run(w, test_recipe_ids="2", dry_run="yes")
        self.assertEqual(w.stopped, [])
        self.assertEqual(out["stopped"][0]["status"], "would_stop")


class TestOwnerWalk(unittest.TestCase):
    """owner_rule = first: the old rule (the first coursera.org version, read from version 1 upward), kept behind the
    switch."""

    def many_versions(self):
        """Recipe 1 has 40 versions; contractors wrote 1..34, the first coursera.org author is version 35."""
        w = world()
        w.recipes[0].update(version_no=40, version_author_email="x@vendor.com")
        w.versions[1] = {v: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"} for v in range(1, 41)}
        w.versions[1][35] = {"version_author_name": "Real Owner", "version_author_email": "real@coursera.org"}
        w.slack_users["real@coursera.org"] = {"id": "U35", "name": "Real Owner"}
        return w

    def asked(self, w):
        return [int(re.search(r"version_no=(\d+)", c[1]).group(1)) for c in w.calls if "/api/recipes/1?" in c[1]]

    def test_walks_past_version_30_until_a_coursera_author(self):
        w = self.many_versions()
        out = run(w, recipe_ids="1", owner_rule="first", show_last_updater="no")
        self.assertEqual(self.asked(w), list(range(1, 36)))                       # v1 .. v35, then stops
        self.assertEqual(out["stopped"][0]["owner_email"], "real@coursera.org")
        self.assertEqual(w.posts[0]["channel"], "U35")

    def test_a_short_call_limit_carries_on_next_run(self):
        w = self.many_versions()
        run(w, recipe_ids="1", owner_rule="first", owner_calls="10", dry_run="no", show_last_updater="no")
        self.assertEqual(self.asked(w), list(range(1, 11)))
        cache = json.loads(w.kind("recipe_owners")[0]["payload"])["o"]
        self.assertEqual(cache["1"], ["", "", 10])                                 # how far it got
        w.calls = []
        w.recipes[0]["running"] = True
        run(w, now="2026-12-08T07:30:00+00:00", recipe_ids="1", owner_rule="first", owner_calls="10", show_last_updater="no")
        self.assertEqual(self.asked(w), list(range(11, 21)))                      # carries on, not from v1
        w.calls = []
        w.recipes[0]["running"] = True
        out = run(w, now="2026-12-09T07:30:00+00:00", recipe_ids="1", owner_rule="first", owner_calls="50",
                  show_last_updater="no")
        self.assertEqual(self.asked(w), list(range(21, 36)))
        self.assertEqual(out["stopped"][0]["owner_email"], "real@coursera.org")


class TestNewestOwner(unittest.TestCase):
    """user, 2026-12-16: the owner is the author of the NEWEST version whose email ends with coursera.org: the versions
    are read from the current one (68) downward, one at a time, until a coursera.org author is found."""

    def history(self):
        """Recipe 1 has 68 versions. 68..61 were saved by a contractor / a service account / nobody, 60 by
        latest@coursera.org, 59..2 by a contractor, version 1 by first@coursera.org."""
        w = world()
        w.recipes[0].update(version_no=68, version_author_email="x@vendor.com")
        versions = {v: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"} for v in range(1, 69)}
        versions[67] = {"version_author_name": "", "version_author_email": ""}
        versions[66] = {"version_author_name": "Bot", "version_author_email": "svc@notcoursera.org"}
        versions[60] = {"version_author_name": "Latest Owner", "version_author_email": "Latest@Coursera.org"}
        versions[1] = {"version_author_name": "First Owner", "version_author_email": "first@coursera.org"}
        w.versions[1] = versions
        w.slack_users["latest@coursera.org"] = {"id": "ULATEST", "name": "Latest Owner"}
        w.slack_users["first@coursera.org"] = {"id": "UFIRST", "name": "First Owner"}
        return w

    def asked(self, w):
        return [int(re.search(r"version_no=(\d+)", c[1]).group(1)) for c in w.calls if "/api/recipes/1?" in c[1]]

    def test_reads_down_from_the_latest_version_until_a_coursera_author(self):
        w = self.history()
        out = run(w, recipe_ids="1")
        self.assertTrue(out["ok"], out["error"])
        self.assertEqual(self.asked(w), list(range(67, 59, -1)))      # 68 is free; 67, 66 ... 61, then 60 and stop
        self.assertEqual(out["stopped"][0]["owner_email"], "latest@coursera.org")
        self.assertEqual(out["stopped"][0]["owner"], "Latest Owner")
        self.assertEqual(w.posts[0]["channel"], "ULATEST")

    def test_the_old_rule_is_still_there_behind_the_switch(self):
        for value in ("first", "FIRST", " oldest "):
            w = self.history()
            out = run(w, recipe_ids="1", owner_rule=value, show_last_updater="no")
            self.assertEqual(out["stopped"][0]["owner_email"], "first@coursera.org", value)
            self.assertEqual(self.asked(w), [1], value)
            self.assertEqual(len(w.kind("recipe_owners")), 1, value)         # the shared cache, as before
            self.assertEqual(w.kind("recipe_owners_newest"), [], value)

    def test_a_coursera_author_on_the_current_version_costs_no_call(self):
        w = world()
        w.recipes[0].update(version_no=68, version_author_email="Dev@Coursera.org")
        w.versions[1] = {v: {"version_author_email": "x@vendor.com"} for v in range(1, 69)}
        w.versions[1][68] = {"version_author_email": "dev@coursera.org"}
        out = run(w, recipe_ids="1")
        self.assertEqual(out["stopped"][0]["owner_email"], "dev@coursera.org")
        self.assertEqual(self.asked(w), [])

    def test_a_gap_in_the_history_is_skipped(self):
        w = self.history()
        for v in (64, 63):
            del w.versions[1][v]                                           # these versions answer 404
        out = run(w, recipe_ids="1")
        self.assertEqual(out["stopped"][0]["owner_email"], "latest@coursera.org")
        self.assertEqual(self.asked(w), list(range(67, 59, -1)))

    def test_nobody_from_the_domain_means_no_owner_and_it_is_remembered(self):
        w = self.history()
        del w.versions[1][60], w.versions[1][1]
        w.versions[1][60] = {"version_author_email": "x@vendor.com"}
        w.versions[1][1] = {"version_author_email": "x@vendor.com"}
        out = run(w, recipe_ids="1")
        self.assertEqual(out["stopped"][0]["owner_email"], "")
        self.assertEqual(w.posts[0]["channel"], rs.FALLBACK_CHANNEL)
        self.assertEqual(self.asked(w), list(range(67, 0, -1)))
        cache = json.loads(w.kind("recipe_owners_newest")[0]["payload"])["o"]
        self.assertEqual(cache["1"], ["", "", 68])
        w.calls = []
        w.recipes[0]["running"] = True
        run(w, now="2026-12-08T07:30:00+00:00", recipe_ids="1")
        self.assertEqual(self.asked(w), [])                                # nothing new: not read again

    def test_a_remembered_owner_is_kept_until_the_recipe_gets_a_new_version(self):
        w = self.history()
        run(w, recipe_ids="1")
        cache = json.loads(w.kind("recipe_owners_newest")[0]["payload"])["o"]
        self.assertEqual(cache["1"], ["Latest Owner", "latest@coursera.org", 68])
        # two new versions by a contractor: only those are read, the remembered owner stands
        w.calls = []
        w.recipes[0].update(running=True, version_no=70)
        w.versions[1].update({69: {"version_author_email": "x@vendor.com"}, 70: {"version_author_email": "x@vendor.com"}})
        out = run(w, now="2026-12-08T07:30:00+00:00", recipe_ids="1")
        self.assertEqual(self.asked(w), [69])                              # 70 is free, 69 read, 68 is remembered
        self.assertEqual(out["stopped"][0]["owner_email"], "latest@coursera.org")
        # a new version by a different coursera.org person: they are the owner now, with no call at all
        w.calls = []
        w.recipes[0].update(running=True, version_no=71, version_author_name="Newer Owner",
                            version_author_email="newer@coursera.org")
        w.slack_users["newer@coursera.org"] = {"id": "UNEWER", "name": "Newer Owner"}
        out = run(w, now="2026-12-09T07:30:00+00:00", recipe_ids="1")
        self.assertEqual(self.asked(w), [])
        self.assertEqual(out["stopped"][0]["owner_email"], "newer@coursera.org")
        self.assertEqual(w.posts[-1]["channel"], "UNEWER")

    def test_a_short_call_limit_leaves_the_owner_unknown_and_remembers_nothing(self):
        w = self.history()
        out = run(w, recipe_ids="1", owner_calls="3")
        self.assertEqual(self.asked(w), [67, 66, 65])
        self.assertEqual(out["stopped"][0]["owner_email"], "")
        self.assertTrue(any("owner lookup limit" in x for x in out["warnings"]))
        self.assertEqual(w.kind("recipe_owners_newest"), [])
        w.calls = []
        w.recipes[0]["running"] = True
        out = run(w, now="2026-12-08T07:30:00+00:00", recipe_ids="1", owner_calls="50")
        self.assertEqual(out["stopped"][0]["owner_email"], "latest@coursera.org")

    def test_health_checks_cache_is_neither_read_nor_changed(self):
        w = self.history()
        shared = {"$record_id": "h1", "record_type": "recipe_owner", "kind": "recipe_owners", "env": "dev", "part": 1,
                  "parts": 1, "snapshot_date": "2026-12-07", "taken_at": "2026-12-07T00:00:00Z",
                  "payload": json.dumps({"v": 1, "domain": "coursera.org", "o": {"1": ["First Owner", "first@coursera.org", 1]}})}
        w.rows.append(dict(shared))
        out = run(w, recipe_ids="1")
        self.assertEqual(out["stopped"][0]["owner_email"], "latest@coursera.org")      # not the first author
        self.assertEqual(w.kind("recipe_owners"), [shared])

    def test_owner_email_domain_none_takes_the_newest_author_of_any_domain(self):
        w = self.history()
        run(w, recipe_ids="1", owner_email_domain="none")
        self.assertEqual(self.asked(w), [])                                # the current author is the owner
        self.assertEqual(w.posts[0]["channel"], rs.FALLBACK_CHANNEL)       # x@vendor.com is not in Slack

    def test_the_rule_names(self):
        for value, expect in (("", "newest"), (None, "newest"), ("newest", "newest"), ("latest", "newest"),
                              ("nonsense", "newest"), ("first", "first"), ("Oldest", "first"), (" v1 ", "first")):
            ctx = type("C", (), {"cfg": {"owner_rule": value}})()
            self.assertEqual(rs.owner_rule(ctx), expect, value)
        self.assertEqual(rs.main({"workato_api_token": "t", "slack_bot_token": "s", "owner_rule": "first",
                                  "mode": "click", "payload": "{}"})["ok"], True)

    def test_the_last_updater_is_the_owner_so_nobody_else_is_named_and_nothing_is_read(self):
        w = self.history()
        ctx = type("C", (), {"cfg": {"show_last_updater": True, "owner_email_domain": "coursera.org",
                                     "owner_rule": "newest"}})()
        w.calls = []
        self.assertEqual(rs.other_updater(ctx, w.recipes[0], "latest@coursera.org"), "")
        self.assertEqual(w.calls, [])


def click_payload(w, action, rid=1, state=None, wrap=False, user="U1"):
    """A Workbot block_actions:button payload for the message of recipe rid, as the message is now. A button that is
    not on the message at the moment (e.g. Save date before Keep until... was pressed) is made from Run again's value,
    which every button shares."""
    msg = current(w, rid)
    buttons = [e for b in blocks_of(msg) if b.get("type") == "actions" for e in b["elements"] if e.get("value")]
    if not buttons:                       # the choices are gone (decided): take the value from the first post
        first = next(p for p in w.posts if "/recipes/{}|".format(rid) in json.dumps(p))
        buttons = [e for b in blocks_of(first) if b.get("type") == "actions" for e in b["elements"] if e.get("value")]
    button = next((e for e in buttons if e.get("action_id") == action), None) or dict(buttons[0], action_id=action)
    values = {}
    for action_id, val in (state or {}).items():
        key = "selected_date" if action_id == rs.A_DATE else "value"
        values["blk_" + action_id] = {action_id: {"type": "x", key: val}}
    message = {"ts": msg["ts"], "attachments": copy.deepcopy(msg.get("attachments") or []),
               "blocks": copy.deepcopy(msg.get("blocks") or [])}
    payload = {"type": "block_actions", "user": {"id": user, "name": "dev"},
               "channel": {"id": msg["channel"]}, "container": {"channel_id": msg["channel"], "message_ts": msg["ts"]},
               "message": message, "state": {"values": values}, "response_url": "https://hooks.slack.com/actions/T/1/x",
               "actions": [dict(button, block_id="rs_ask_main", action_ts="1")]}
    return {"block_actions:button": payload} if wrap else payload


def current(w, rid=1):
    """The message posted for recipe rid, as it is now: found by its first post, then followed by its ts."""
    n = next(i for i, p in enumerate(w.posts) if "/recipes/{}|".format(rid) in json.dumps(p))
    return w.messages["17966.{}".format(n + 1)]


class TestClick(unittest.TestCase):
    def stopped_world(self):
        w = world()
        run(w)
        return w

    def test_run_again_starts_and_keeps_it_for_a_week(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_RUN, wrap=True)))
        self.assertTrue(out["ok"], out["error"])
        self.assertEqual(out["mode"], "click")
        self.assertEqual(out["result"], "restarted")
        self.assertEqual(w.started, [1])
        self.assertEqual(out["until"], "2026-12-14")            # 7 Dec + 7 = Monday 14 Dec
        rule = json.loads(next(r for r in w.kind("recipe_stop_rule") if r["record_id"] == rs.rule_key(1))["payload"])
        self.assertEqual((rule["rule"], rule["until"], rule["by"]["id"]), ("until", "2026-12-14", "U1"))
        upd = w.updates[-1]
        self.assertEqual((upd["channel"], upd["ts"]), ("D1", "17966.1"))
        self.assertEqual(upd["attachments"][0]["color"], rs.COLOR_RUNNING)
        text = json.dumps(blocks_of(upd))
        self.assertIn("Got it, it's running again.", text)
        self.assertIn("*Running until*\\nMon 14 Dec", text)              # a labelled field, one date
        self.assertIn("*On that day*", text)
        self.assertNotIn("I stopped", text)                     # the greeting is gone once decided
        self.assertIn("Set by <@U1>", text)
        self.assertEqual(upd["text"], "")                       # nothing repeated above the card
        self.assertIn("Running until 14 Dec", upd["attachments"][0]["fallback"])
        self.assertNotIn("Still need it", text)                 # the question is gone once decided
        self.assertEqual(action_ids(upd), [])                   # the choices are gone
        self.assertNotIn('"input"', text)
        stop = json.loads(next(r for r in w.kind("recipe_stop") if r["record_id"] == rs.stop_key(1, rs.parse_day("2026-12-07")))["payload"])
        self.assertEqual(stop["status"], "restarted")
        # the next run leaves it alone
        w.stopped = []
        run(w, now="2026-12-08T07:30:00+00:00")
        self.assertNotIn(1, w.stopped)

    def test_the_chosen_day_stops_it_even_if_it_ran(self):
        w = self.stopped_world()
        run(w, payload=json.dumps(click_payload(w, rs.A_RUN)))                  # until Mon 14 Dec
        rec = w.recipes[0]
        rec["last_run_at"] = "2026-12-13T10:00:00Z"                             # busy all week
        w.jobs[1] = [{"started_at": "2026-12-13T10:00:00Z"}]
        w.stopped, w.posts = [], []
        run(w, now="2026-12-11T07:30:00+00:00")
        self.assertNotIn(1, w.stopped)                                          # before the day: left alone
        out = run(w, now="2026-12-14T07:30:00+00:00")
        self.assertIn(1, w.stopped)                                             # the day: stopped, active or not
        self.assertEqual(out["due_count"], 1)
        post = next(p for p in w.posts if "/recipes/1|" in json.dumps(p))
        text = json.dumps(blocks_of(post))
        self.assertIn("the time chosen for", text)
        self.assertIn("Kept until *Mon 14 Dec*", text)
        self.assertEqual(action_ids(post)[0], rs.A_RUN)                          # the same choices again
        rule = json.loads(next(r for r in w.kind("recipe_stop_rule") if r["record_id"] == rs.rule_key(1))["payload"])
        self.assertEqual(rule["rule"], "used")
        stop = json.loads(next(r for r in w.kind("recipe_stop") if r["record_id"] == "recipe_stop:dev:1:2026-12-14")["payload"])
        self.assertEqual(stop["reason"], "chosen date reached")
        # started again by hand and busy: the used rule does not stop it again
        rec["running"], w.stopped = True, []
        rec["last_run_at"] = "2026-12-15T05:00:00Z"
        w.jobs[1] = [{"started_at": "2026-12-15T05:00:00Z"}]
        run(w, now="2026-12-15T07:30:00+00:00")
        self.assertNotIn(1, w.stopped)

    def test_old_sheet_dates_never_force_a_stop(self):
        w = world()
        w.recipes[4]["last_run_at"] = "2026-12-06T00:00:00Z"                    # recipe 5: past sheet date, but active
        run(w)
        self.assertNotIn(5, w.stopped)

    def test_weekend_end_moves_to_monday(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_RUN)), now="2026-12-09T07:30:00+00:00", keep_days="3")
        self.assertEqual(out["until"], "2026-12-14")            # Wed + 3 = Sat -> Mon

    def test_keep_until_asks_for_the_date_first(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_PICK)))
        self.assertEqual(out["result"], "asked for a date")
        self.assertEqual(w.started, [])                                         # nothing happened yet
        self.assertEqual(action_ids(current(w)), [rs.A_DATE, rs.A_UNTIL, rs.A_BACK])
        out = run(w, payload=json.dumps(click_payload(w, rs.A_BACK)))
        self.assertEqual(action_ids(current(w)), [rs.A_RUN, rs.A_PICK, rs.A_ASK, rs.A_LEAVE, "rs_link_open"])
        run(w, payload=json.dumps(click_payload(w, rs.A_PICK)))
        out = run(w, payload=json.dumps(click_payload(w, rs.A_UNTIL, state={rs.A_DATE: "2027-02-01"})))
        self.assertEqual(out["result"], "restarted_until")
        self.assertEqual(action_ids(current(w)), [])

    def test_keep_until_the_picked_date(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_UNTIL, state={rs.A_DATE: "2027-02-01"})))
        self.assertEqual(out["result"], "restarted_until")
        self.assertEqual(out["until"], "2027-02-01")
        self.assertIn("Running until 1 Feb", w.updates[-1]["attachments"][0]["fallback"])

    def test_untouched_picker_uses_its_default(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_UNTIL)))
        self.assertEqual(out["until"], "2027-01-06")            # today + 30

    def test_a_past_date_is_refused_privately(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_UNTIL, state={rs.A_DATE: "2026-12-01"})))
        self.assertEqual(out["result"], "date not allowed")
        self.assertEqual(w.started, [])
        self.assertEqual(w.updates, [])
        self.assertIn("pick a day after today", w.privates[-1]["text"])

    def test_never_asks_for_the_reason_first(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_ASK)))
        self.assertEqual(out["result"], "asked for a reason")
        msg = current(w)
        self.assertTrue(any(b["type"] == "input" for b in blocks_of(msg)))
        self.assertEqual(action_ids(msg), [rs.A_NEVER, rs.A_BACK])
        self.assertEqual(w.started, [])

    def test_an_input_box_refused_in_an_attachment_goes_plain(self):
        w = self.stopped_world()
        w.refuse_input_in_attachments = True
        out = run(w, payload=json.dumps(click_payload(w, rs.A_ASK)))
        msg = current(w)
        self.assertEqual(msg["attachments"], [])
        self.assertTrue(any(b["type"] == "input" for b in msg["blocks"]))
        self.assertTrue(any("plain message" in x for x in out["warnings"]))
        reason = "This recipe is part of the CICD flow and is called by other recipes on every release."
        out = run(w, payload=json.dumps(click_payload(w, rs.A_NEVER, state={rs.A_REASON: reason})))
        self.assertEqual(out["result"], "never_stop")
        self.assertIn("Never stopped", json.dumps(current(w)["blocks"]))

    def test_never_needs_a_reason(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_NEVER, state={rs.A_REASON: "too short"})))
        self.assertEqual(out["result"], "reason too short")
        self.assertEqual(w.started, [])
        self.assertIn("At least 50 characters", w.privates[-1]["text"])
        reason = "This recipe is part of the CICD flow and is called by other recipes on every release."
        out = run(w, payload=json.dumps(click_payload(w, rs.A_NEVER, state={rs.A_REASON: reason})))
        self.assertEqual(out["result"], "never_stop")
        self.assertEqual(w.started, [1])
        rule = json.loads(next(r for r in w.kind("recipe_stop_rule") if r["record_id"] == rs.rule_key(1))["payload"])
        self.assertEqual((rule["rule"], rule["reason"]), ("never", reason))
        final = json.dumps(blocks_of(w.updates[-1]))
        self.assertIn("Never stopped", final)
        self.assertIn("*Reason*", final)
        self.assertEqual(final.count(rs.E_NEVER), 1)            # the emoji once: in the header
        self.assertEqual(final.count("Never stopped"), 1)
        self.assertNotIn(":infinity:", final)

    def test_leave_it_stopped(self):
        w = self.stopped_world()
        out = run(w, payload=json.dumps(click_payload(w, rs.A_LEAVE)))
        self.assertEqual(out["result"], "left_stopped")
        self.assertEqual(w.started, [])
        self.assertFalse([r for r in w.kind("recipe_stop_rule") if r["record_id"] == rs.rule_key(1)])
        stop = json.loads(next(r for r in w.kind("recipe_stop") if r["record_id"].startswith("recipe_stop:dev:1:"))["payload"])
        self.assertEqual(stop["status"], "left_stopped")
        self.assertIn("Left stopped", w.updates[-1]["attachments"][0]["fallback"])
        self.assertEqual(w.updates[-1]["attachments"][0]["color"], rs.COLOR_LEFT)

    def test_a_refused_start_is_told_privately_and_nothing_saved(self):
        w = self.stopped_world()
        w.fail_start = {1: "www.workato.com 400: connection is not authorized"}
        out = run(w, payload=json.dumps(click_payload(w, rs.A_RUN)))
        self.assertEqual(out["result"], "start failed")
        self.assertIn("couldn't start", w.privates[-1]["text"])
        self.assertFalse([r for r in w.kind("recipe_stop_rule") if r["record_id"] == rs.rule_key(1)])
        self.assertEqual(w.updates, [])

    def test_one_rule_row_per_recipe(self):
        w = self.stopped_world()
        run(w, payload=json.dumps(click_payload(w, rs.A_RUN)))
        run(w, payload=json.dumps(click_payload(w, rs.A_UNTIL, state={rs.A_DATE: "2027-03-01"})))
        rows = [r for r in w.kind("recipe_stop_rule") if r["record_id"] == rs.rule_key(1)]
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows[0]["payload"])["until"], "2027-03-01")

    def test_other_buttons_are_ignored(self):
        w = self.stopped_world()
        p = click_payload(w, rs.A_RUN)
        p["actions"][0]["action_id"] = "error_notification_reprocess"
        out = run(w, payload=p)                                   # an object, not text
        self.assertEqual(out["result"], "ignored")
        self.assertEqual(w.started, [])


class TestSchemas(unittest.TestCase):
    def test_files_match_and_every_input_is_text(self):
        with open(os.path.join(HERE, "recipe_stopper_input_schema.json")) as fh:
            self.assertEqual(json.load(fh), rs.input_schema())
        with open(os.path.join(HERE, "recipe_stopper_output_schema.json")) as fh:
            self.assertEqual(json.load(fh), rs.output_schema())
        self.assertTrue(all(f["type"] == "string" and "pick_list" not in f for f in rs.input_schema()))

    def test_never_raises(self):
        rs.http_call = World()
        out = rs.main({"payload": "{not json", "mode": "click"})
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"], "ignored")
        out = rs.main({"now": MONDAY})                                       # no token on a run day
        self.assertFalse(out["ok"])
        self.assertIn("workato_api_token", out["error"])
        out = rs.main(None)                                                  # never raises, whatever the day
        self.assertIn("ok", out)


class TestLastUpdater(unittest.TestCase):
    """user, 2026-12-10: the card also names the last updater (newest @coursera.org version) when it is not the owner."""

    def ctx(self, versions, show=True):
        calls = []

        def get(ctx, method, path, query=None, *a, **k):
            calls.append(query)
            body = versions.get(query.get("version_no", max(versions)))
            return (body, None, 200) if body else (None, "not found", 404)

        ctx = type("C", (), {"cfg": {"show_last_updater": show, "owner_email_domain": "coursera.org",
                                     "owner_rule": "first"}})()
        return ctx, get, calls

    def who(self, authors, owner="a@coursera.org", show=True):
        versions = {v: {"version_no": max(authors), "version_author_name": "n%d" % v, "version_author_email": e}
                    for v, e in authors.items() if e}
        ctx, get, calls = self.ctx(versions, show)
        rec = dict(versions[max(versions)], id=1)
        real, rs.workato = rs.workato, get
        try:
            return rs.other_updater(ctx, rec, owner), len(calls)
        finally:
            rs.workato = real

    def test_the_current_author_is_free(self):
        self.assertEqual(self.who({1: "a@coursera.org", 2: "b@coursera.org"}), ("n2", 0))

    def test_others_are_skipped_counting_down(self):
        self.assertEqual(self.who({1: "a@coursera.org", 2: "b@coursera.org", 3: "", 4: "x@vendor.com"}), ("n2", 2))

    def test_nothing_when_it_is_the_owner_or_there_is_none_or_switched_off(self):
        self.assertEqual(self.who({1: "a@coursera.org", 2: "a@coursera.org"}), ("", 0))
        self.assertEqual(self.who({1: "x@vendor.com"}, owner=""), ("", 0))
        self.assertEqual(self.who({1: "a@coursera.org", 2: "b@coursera.org"}, show=False), ("", 0))


if __name__ == "__main__":
    unittest.main()
