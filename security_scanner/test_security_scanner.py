"""
Tests for security_scanner.py. Run them before and after any change:

    python3 test_security_scanner.py          # all
    python3 test_security_scanner.py -v       # with names

Nothing touches the network: http_call is replaced by World, a fake of the Workato API (recipe list with code and
updated_after, recipe get / versions / update / stop / start, members, the data table schema), the data tables API
(query with $and / $eq, insert, update, delete) and Slack (users.lookupByEmail, chat.postMessage, chat.update,
response_url). legacy/old_security_checks.py (the old scanner's step 6) checks that the rules did not change.
"""

import copy
import json
import os
import re
import sys
import types
import unittest
from urllib import parse as urllib_parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import security_scanner as ss  # noqa: E402

sys.modules.setdefault("requests", types.ModuleType("requests"))
sys.path.insert(0, os.path.join(HERE, "legacy"))
import old_security_checks as old  # noqa: E402

MONDAY = "2026-12-07T08:30:00+00:00"          # 14:00 IST, Monday 7 Dec 2026
NEXT_MONDAY = "2026-12-14T08:30:00+00:00"
COLUMNS = ["record_type", "record_id", "snapshot_date", "env", "kind", "part", "parts", "payload", "taken_at"]
PILL = "#{_dp('{\"pill_type\":\"output\",\"provider\":\"x\",\"line\":\"a1\",\"path\":[\"access_token\"]}')}"


def step(number, provider="rest", name="make_request", inp=None, mask=False, block=None):
    s = {"number": number, "keyword": "action", "provider": provider, "name": name, "input": inp or {}}
    if mask:
        s["mask_data"] = True
    if block:
        s["block"] = block
    return s


def code_of(*steps):
    return {"number": 0, "keyword": "trigger", "provider": "clock", "name": "scheduled_event", "input": {},
            "block": list(steps)}


def recipe(rid, name, code, updated="2026-12-01T00:00:00Z", running=False, author="dev@coursera.org", version=1):
    return {"id": rid, "name": name, "code": json.dumps(code), "updated_at": updated, "running": running,
            "version_no": version, "version_author_name": "Dev Person", "version_author_email": author}


LEAKY = code_of(step(1, inp={"headers": {"Authorization": PILL}}),                    # unmasked: Authorization
                step(2, inp={"api_key": "AbCdEf1234567890XyZ"}),                     # hardcoded api_key
                step(3, inp={"next_page_token": PILL.replace("access_token", "next_page_token")}),   # ignored
                step(4, inp={"client_secret": PILL}, mask=True))                     # masked: fine
CLEAN = code_of(step(1, inp={"body": "hello"}))


class World:
    def __init__(self):
        self.recipes = {}
        self.versions = {}
        self.members = [{"email": "dev@coursera.org", "last_activity_log": {"created_at": "2026-12-01T00:00:00Z"}},
                        {"email": "old@coursera.org", "last_activity_log": {"created_at": "2025-01-01T00:00:00Z"}}]
        self.rows = []
        self.slack_users = {"dev@coursera.org": "U1", "old@coursera.org": "U2", "me@coursera.org": "U9"}
        self.posts, self.updates, self.privates, self.puts = [], [], [], []
        self.list_queries = []
        self.started, self.stopped = [], []
        self.fail_list_page = None
        self.next = 1

    def add(self, rec):
        self.recipes[rec["id"]] = rec

    def __call__(self, method, url, headers, payload=None, timeout=20):
        parts = urllib_parse.urlsplit(url)
        path, query = parts.path, urllib_parse.parse_qs(parts.query)
        if parts.netloc == "hooks.slack.com":
            self.privates.append(payload)
            return {}, None, 200
        if parts.netloc == "slack.com":
            return self.slack(path.rsplit("/", 1)[-1], query, payload)
        if parts.netloc == "data-tables.workato.com":
            return self.table(method, path, payload)
        if path.startswith("/api/data_tables/"):
            return {"data": {"schema": [{"name": c} for c in COLUMNS]}}, None, 200
        if path == "/api/members":
            n, size = int(query["page[number]"][0]), int(query["page[size]"][0])
            return {"data": self.members[(n - 1) * size: n * size]}, None, 200
        if path == "/api/recipes":
            since = (query.get("updated_after") or [""])[0]
            self.list_queries.append((int(query["page"][0]), since))
            if self.fail_list_page == int(query["page"][0]):
                return None, "www.workato.com 500: boom", 500
            items = sorted(self.recipes.values(), key=lambda r: -r["id"])
            if since:
                items = [r for r in items if r["updated_at"] > since]
            page, per = int(query["page"][0]), int(query["per_page"][0])
            return {"items": copy.deepcopy(items[(page - 1) * per: page * per])}, None, 200
        m = re.match(r"^/api/recipes/(\d+)(/stop|/start)?$", path)
        if m:
            rid, tail = int(m.group(1)), m.group(2)
            rec = self.recipes.get(rid)
            if rec is None:
                return None, "www.workato.com 404: not found", 404
            if tail == "/stop":
                rec["running"] = False
                self.stopped.append(rid)
                return {"success": True}, None, 200
            if tail == "/start":
                rec["running"] = True
                self.started.append(rid)
                return {"success": True}, None, 200
            if method == "PUT":
                if rec["running"]:
                    return None, "www.workato.com 400: recipe is running", 400
                rec["code"] = payload["recipe"]["code"]
                rec["updated_at"] = "2026-12-08T00:00:00Z"
                self.puts.append(rid)
                return {"success": True}, None, 200
            if "version_no" in query:
                v = self.versions.get(rid, {}).get(int(query["version_no"][0]))
                if v is None:
                    return None, "www.workato.com 404: no version", 404
                return dict(v), None, 200
            return copy.deepcopy(rec), None, 200
        return None, "unexpected " + url, 404

    # data tables
    def match(self, row, where):
        if "$and" in where:
            return all(self.match(row, w) for w in where["$and"])
        return all(row.get(k) == cond["$eq"] for k, cond in where.items())

    def table(self, method, path, payload):
        if path.endswith("/query"):
            rows = [r for r in self.rows if self.match(r, payload["where"])]
            start = int(payload.get("continuation_token") or 0)
            page = rows[start: start + payload["limit"]]
            more = start + payload["limit"] < len(rows)
            return {"data": [{"document": {k: v for k, v in r.items() if k != "$record_id"},
                              "$record_id": r["$record_id"]} for r in page],
                    "continuation_token": str(start + payload["limit"]) if more else None}, None, 200
        if path.endswith("/records") and method == "POST":
            row = dict(payload["document"], **{"$record_id": "r{}".format(self.next)})
            self.next += 1
            self.rows.append(row)
            return {"data": row}, None, 200
        m = re.search(r"/records/([^/]+)$", path)
        if m:
            rid = urllib_parse.unquote(m.group(1))
            if method == "PUT":
                for r in self.rows:
                    if r["$record_id"] == rid:
                        r.update(payload["document"])
                return {}, None, 200
            if method == "DELETE":
                self.rows = [r for r in self.rows if r["$record_id"] != rid]
                return {}, None, 200
        return None, "unexpected table call", 404

    def findings(self):
        return {r["record_id"]: json.loads(r["payload"]) for r in self.rows if r["kind"] == ss.FINDING}

    def state(self):
        rows = [r for r in self.rows if r["kind"] == ss.SCAN]
        return json.loads(rows[0]["payload"]) if rows else {}

    # slack
    def slack(self, method, query, payload):
        if method == "users.lookupByEmail":
            uid = self.slack_users.get(query["email"][0])
            return ({"ok": True, "user": {"id": uid}} if uid else {"ok": False, "error": "users_not_found"}), None, 200
        if method == "chat.postMessage":
            self.posts.append(payload)
            return {"ok": True, "channel": payload["channel"] if payload["channel"][0] in "CD" else "D" +
                    payload["channel"], "ts": "1700.{:04d}".format(len(self.posts))}, None, 200
        if method == "chat.update":
            self.updates.append(payload)
            return {"ok": True}, None, 200
        return {"ok": False, "error": "unknown_method"}, None, 200


def run(world, now=MONDAY, **inputs):
    ss.http_call = world
    base = {"workato_api_token": "t", "slack_bot_token": "xoxb", "now": now}
    base.update(inputs)
    return ss.main(base)


def card_text(post):
    return json.dumps(post.get("attachments") or post.get("blocks"))


class Checks(unittest.TestCase):
    def test_finds_hardcoded_and_unmasked_one_finding_per_step(self):
        found = ss.check_recipe({"code": json.dumps(LEAKY)}, ss.ignore_set(""))
        by = {f["step"]: f for f in found}
        self.assertEqual(sorted(by), ["1", "2"])
        self.assertEqual(by["1"]["unmasked"], ["Authorization", "access_token"])   # the header and the pill
        self.assertEqual(by["1"]["severity"], "High")
        self.assertEqual(by["2"]["hardcoded"], ["api_key"])
        self.assertEqual(by["2"]["unmasked"], [])          # reported once, as hardcoded
        self.assertEqual(by["2"]["severity"], "Critical")
        self.assertEqual(by["2"]["ui_step"], 3)

    def test_ignore_fields_are_exact_names(self):
        code = code_of(step(1, inp={"issue_key": PILL.replace("access_token", "issue_key"), "x": PILL}))
        found = ss.check_recipe({"code": json.dumps(code)}, ss.ignore_set("issue_key"))
        self.assertEqual(found[0]["unmasked"], ["access_token"])

    def test_same_rules_as_the_old_scanner(self):
        samples = [LEAKY, CLEAN, code_of(step(1, inp={"form_body": [{"param": "client_secret", "value": "Zz9" * 8}],
                                                      "consumerKey": PILL, "primary_key": PILL}),
                                        step(2, provider="py_eval", inp={"code_input": json.dumps(
                                            {"schema": [{"name": "workato_api_token"}]})}))]
        for code in samples:
            cleaned_new, cleaned_old = ss._clean(copy.deepcopy(code)), old._clean(copy.deepcopy(code))
            self.assertEqual(cleaned_new, cleaned_old)
            ign = {old._normalize_field(n) for n in old.DEFAULT_IGNORE_FIELDS}
            o1 = old.check_hardcoded_secrets(cleaned_old, ignore=ign)
            n1 = ss.check_hardcoded_secrets(cleaned_new, ignore=ign)
            self.assertEqual([f["hardcoded_fields"] for f in o1["findings"]],
                             [f["hardcoded_fields"] for f in n1["findings"]])
            pairs = {(f["path"], x) for f in o1["findings"] for x in f["hardcoded_fields"]}
            o2 = old.check_unmasked_sensitive_data(cleaned_old, exclude=pairs, ignore=ign)
            n2 = ss.check_unmasked_sensitive_data(cleaned_new, exclude=pairs, ignore=ign)
            self.assertEqual([(f["step_number"], f["sensitive_fields"]) for f in o2["findings"]],
                             [(f["step_number"], f["sensitive_fields"]) for f in n2["findings"]])

    def test_mask_steps_matches_code_numbers(self):
        code = copy.deepcopy(LEAKY)
        masked, already, found = ss.mask_steps(code, ["1", "4", "9"])
        self.assertEqual((masked, already, sorted(found)), (["1"], ["4"], ["1", "4"]))
        self.assertTrue(code["block"][0]["mask_data"])


class TheRun(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.w.add(recipe(101, "Leaky One", LEAKY))
        self.w.add(recipe(102, "Clean One", CLEAN))
        self.w.add(recipe(103, "Old Owner", code_of(step(1, inp={"password": PILL})), author="old@coursera.org"))

    def test_first_run_scans_everything_sends_cards_and_saves(self):
        out = run(self.w)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["scan_type"], "full")
        self.assertEqual(out["scanned_count"], 3)
        self.assertTrue(out["scan_complete"])
        self.assertEqual(out["new_count"], 3)
        self.assertEqual(out["messages_sent"], 2)
        f = self.w.findings()
        self.assertEqual(sorted(f), ["security_finding:dev:101:1", "security_finding:dev:101:2",
                                     "security_finding:dev:103:1"])
        self.assertTrue(all(p["status"] == "open" and p["last_sent"] for p in f.values()))
        by_channel = {p["channel"]: p for p in self.w.posts}
        self.assertIn("U1", by_channel)                                  # active owner: a DM
        self.assertIn("C05TZV0TD36", by_channel)                         # inactive owner: fallback channel
        self.assertIn("has not used Workato", card_text(by_channel["C05TZV0TD36"]))
        leaky = card_text(by_channel["U1"])
        self.assertIn("security_scanner_mask", leaky)
        self.assertIn("Mask steps 2 and 3", leaky)
        header = by_channel["U1"]["attachments"][0]["blocks"][0]["text"]["text"]
        self.assertEqual(header, ":shield: Hardcoded secret in recipe · Leaky One")
        self.assertIn("#DC2626", json.dumps(by_channel["U1"]))           # critical: red bar
        self.assertEqual(self.w.state()["last_scan_at"], MONDAY)
        self.assertIsNone(self.w.state()["pending"])

    def test_next_run_reads_only_changed_recipes_and_reminds(self):
        run(self.w)
        self.w.posts.clear()
        self.w.list_queries.clear()
        out = run(self.w, now=NEXT_MONDAY)
        self.assertEqual(out["scan_type"], "changed")
        self.assertEqual(self.w.list_queries[0][1], MONDAY)
        self.assertEqual(out["scanned_count"], 0)
        self.assertEqual(out["reminders_sent"], 2)
        self.assertIn("Reminder: ", json.dumps(self.w.posts[0]))

    def test_no_reminder_inside_remind_days(self):
        run(self.w)
        self.w.posts.clear()
        out = run(self.w, now="2026-12-09T08:30:00+00:00")
        self.assertEqual(out["reminders_sent"], 0)
        self.assertEqual(self.w.posts, [])

    def test_fixed_recipe_closes_its_findings(self):
        run(self.w)
        self.w.recipes[103]["code"] = json.dumps(code_of(step(1, inp={"password": PILL}, mask=True)))
        self.w.recipes[103]["updated_at"] = "2026-12-10T00:00:00Z"
        out = run(self.w, now=NEXT_MONDAY)
        self.assertEqual(out["fixed_count"], 1)
        self.assertEqual(self.w.findings()["security_finding:dev:103:1"]["status"], "fixed")

    def test_false_positive_stays_quiet(self):
        run(self.w)
        row = next(r for r in self.w.rows if r.get("record_id") == "security_finding:dev:103:1")
        p = json.loads(row["payload"])
        p["status"] = "false_positive"
        row["payload"] = json.dumps(p)
        self.w.recipes[103]["updated_at"] = "2026-12-10T00:00:00Z"
        self.w.posts.clear()
        out = run(self.w, now=NEXT_MONDAY)
        self.assertEqual(out["new_count"], 0)
        self.assertFalse(any("Old Owner" in json.dumps(p) for p in self.w.posts))
        self.assertEqual(self.w.findings()["security_finding:dev:103:1"]["status"], "false_positive")

    def test_dry_run_writes_and_sends_nothing(self):
        out = run(self.w, dry_run="yes")
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(out["flagged"]), 2)
        self.assertEqual(self.w.rows, [])
        self.assertEqual(self.w.posts, [])

    def test_time_short_saves_where_to_carry_on(self):
        for i in range(200, 260):
            self.w.add(recipe(i, "R{}".format(i), CLEAN))
        self.w.fail_list_page = 3
        out = run(self.w, page_size="5", parallel="2")
        self.assertFalse(out["scan_complete"])
        self.assertEqual(self.w.state()["pending"]["page"], 3)
        self.assertNotIn("last_scan_at", self.w.state())
        self.w.fail_list_page = None
        self.w.list_queries.clear()
        out = run(self.w, page_size="5", parallel="2")
        self.assertEqual(out["scan_type"], "continued")
        self.assertEqual(self.w.list_queries[0][0], 3)
        self.assertTrue(out["scan_complete"])
        self.assertEqual(self.w.state()["last_scan_at"], MONDAY)

    def test_parallel_full_scan_reads_every_page_once(self):
        for i in range(200, 290):
            self.w.add(recipe(i, "R{}".format(i), CLEAN))
        out = run(self.w, page_size="10", parallel="8")
        self.assertEqual(out["scanned_count"], 93)
        pages = sorted(p for p, _ in self.w.list_queries)
        self.assertEqual(pages[:10], list(range(1, 11)))

    def test_only_these_recipes_leaves_the_state_alone(self):
        out = run(self.w, recipe_ids="101")
        self.assertEqual(out["scan_type"], "ids")
        self.assertEqual(out["scanned_count"], 1)
        self.assertEqual(self.w.state(), {})

    def test_test_send_to_and_ignore_list(self):
        out = run(self.w, test_send_to="me@coursera.org", recipe_ignore_list="103")
        self.assertEqual(out["messages_sent"], 1)
        self.assertEqual(self.w.posts[0]["channel"], "U9")
        self.assertIn("Test", card_text(self.w.posts[0]))

    def test_test_recipe_ids_send_every_time_and_leave_the_owner_untold(self):
        run(self.w)                                         # the real cards went out
        self.w.posts.clear()
        state = self.w.state()
        out = run(self.w, now="2026-12-08T08:30:00+00:00", test_recipe_ids="101, 102", test_send_to="me@coursera.org",
                  recipe_ignore_list="101")
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["test_run"])
        self.assertEqual(out["scan_type"], "ids")
        self.assertEqual([p["channel"] for p in self.w.posts], ["U9"])      # sent again, though no reminder is due
        self.assertIn("Test", card_text(self.w.posts[0]))
        self.assertIn("102", " ".join(out["warnings"]))                     # the clean one: nothing to report
        self.assertIn(":shield: Reminder: hardcoded secret in recipe", card_text(self.w.posts[0]))   # sent before
        self.assertEqual(self.w.state(), state)
        f = self.w.findings()["security_finding:dev:101:1"]
        self.assertEqual(f["last_sent"], MONDAY)                            # unchanged by the test
        self.assertEqual(f["test_sent"]["c"], "DU9")                       # the DM channel Slack answered with

    def test_test_recipe_ids_on_a_fresh_recipe_keep_the_real_card_for_the_owner(self):
        out = run(self.w, test_recipe_ids="103")
        self.assertEqual(out["messages_sent"], 1)
        self.w.posts.clear()
        out = run(self.w)                                   # the weekly run still tells the owner, as a first card
        self.assertEqual(out["messages_sent"], 2)
        self.assertNotIn("Reminder: ", json.dumps(self.w.posts))

    def test_owner_slack_map_is_used_first(self):
        run(self.w, owner_slack_map='{"dev@coursera.org": "UMAPPED"}')
        self.assertIn("UMAPPED", [p["channel"] for p in self.w.posts])

    def test_owner_from_first_coursera_version(self):
        self.w.recipes[101].update(version_no=2, version_author_email="federated-x@workato.localhost")
        self.w.versions[101] = {1: {"version_author_name": "Dev Person", "version_author_email": "dev@coursera.org"}}
        out = run(self.w)
        self.assertEqual(next(e for e in out["flagged"] if e["recipe_id"] == "101")["owner_email"], "dev@coursera.org")

    def test_max_messages_waits_for_next_run(self):
        out = run(self.w, max_messages="1")
        self.assertEqual(out["messages_sent"], 1)
        self.assertEqual(out["messages_waiting"], 1)
        self.w.posts.clear()
        out = run(self.w, now="2026-12-08T08:30:00+00:00", max_messages="5")
        self.assertEqual(out["messages_sent"], 1)           # the one that waited: still its first card
        self.assertEqual(out["reminders_sent"], 0)

    def test_no_table_no_scan(self):
        def broken(method, url, headers, payload=None, timeout=20):
            if "/api/data_tables/" in url:
                return None, "www.workato.com 403: forbidden", 403
            return self.w(method, url, headers, payload, timeout)
        ss.http_call = broken
        out = ss.main({"workato_api_token": "t", "slack_bot_token": "x", "now": MONDAY})
        self.assertFalse(out["ok"])
        self.assertIn("records table", out["error"])


class TheClick(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.w.add(recipe(101, "Leaky One", LEAKY, running=True))
        run(self.w)
        self.post = next(p for p in self.w.posts if "Leaky" in json.dumps(p))

    def click(self, action_id, wrap=True, **extra):
        blocks = self.post["attachments"][0]["blocks"]
        btn = next(e for b in blocks if b["type"] == "actions" for e in b["elements"] if e.get("action_id") == action_id)
        event = {"type": "block_actions", "user": {"id": "U7", "name": "kim"}, "channel": {"id": "D1"},
                 "message": {"ts": "1700.0001", "attachments": self.post["attachments"]},
                 "response_url": "https://hooks.slack.com/actions/x", "actions": [btn]}
        payload = json.dumps({"block_actions:button": event}) if wrap else event
        return run(self.w, payload=payload, **extra)

    def test_mask_masks_stops_and_starts_and_keeps_hardcoded_open(self):
        out = self.click("security_scanner_mask")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["mode"], "click")
        self.assertEqual(out["result"], "masked")
        code = json.loads(self.w.recipes[101]["code"])
        self.assertTrue(code["block"][0]["mask_data"] and code["block"][1]["mask_data"])
        self.assertEqual((self.w.stopped, self.w.started), ([101], [101]))
        f = self.w.findings()
        self.assertEqual(f["security_finding:dev:101:1"]["status"], "masked")
        self.assertEqual(f["security_finding:dev:101:2"]["status"], "open")      # the secret is still in the recipe
        upd = json.dumps(self.w.updates[-1])
        self.assertIn("Masked by <@U7>", upd)
        self.assertIn("rotate", upd)
        self.assertNotIn("security_scanner_mask", upd)                           # buttons gone

    def test_mine_and_false_positive(self):
        out = self.click("security_scanner_mine")
        self.assertEqual(out["result"], "owner_fixing")
        self.assertEqual(self.w.findings()["security_finding:dev:101:1"]["status"], "owner_fixing")
        self.assertIn("Being fixed", json.dumps(self.w.updates[-1]))
        out = self.click("security_scanner_fp", wrap=False)
        self.assertEqual(out["result"], "false_positive")
        self.assertTrue(all(p["status"] == "false_positive" for p in self.w.findings().values()))
        self.assertEqual(self.w.puts, [])

    def test_owner_fixing_is_still_reminded(self):
        self.click("security_scanner_mine")
        self.w.posts.clear()
        out = run(self.w, now=NEXT_MONDAY)
        self.assertEqual(out["reminders_sent"], 1)

    def test_mask_failure_is_answered_privately(self):
        self.w.recipes.pop(101)
        out = self.click("security_scanner_mask")
        self.assertEqual(out["result"], "mask failed")
        self.assertIn("couldn't mask", self.w.privates[-1]["text"])

    def test_other_buttons_are_ignored(self):
        out = run(self.w, payload=json.dumps({"actions": [{"action_id": "something_else"}]}))
        self.assertEqual(out["result"], "ignored")


class Schemas(unittest.TestCase):
    def test_schema_files_are_current(self):
        for fname, data in (("security_scanner_input_schema.json", ss.input_schema()),
                            ("security_scanner_output_schema.json", ss.output_schema())):
            with open(os.path.join(HERE, fname)) as fh:
                self.assertEqual(json.load(fh), data, fname + " is stale: run python3 security_scanner.py "
                                                              "--write-schemas")


class TestLastUpdater(unittest.TestCase):
    """user, 2026-12-10: the card also names the last updater (newest @coursera.org version) when it is not the owner."""

    def ctx(self, versions, show=True):
        calls = []

        def get(ctx, method, path, query=None, *a, **k):
            calls.append(query)
            body = versions.get(query.get("version_no", max(versions)))
            return (body, None, 200) if body else (None, "not found", 404)

        ctx = type("C", (), {"cfg": {"show_last_updater": show, "owner_email_domain": "coursera.org"}})()
        return ctx, get, calls

    def who(self, authors, owner="a@coursera.org", show=True):
        versions = {v: {"version_no": max(authors), "version_author_name": "n%d" % v, "version_author_email": e}
                    for v, e in authors.items() if e}
        ctx, get, calls = self.ctx(versions, show)
        rec = dict(versions[max(versions)], id=1)
        real, ss.workato = ss.workato, get
        try:
            return ss.other_updater(ctx, rec, owner), len(calls)
        finally:
            ss.workato = real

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
