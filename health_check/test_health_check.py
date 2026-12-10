"""
Tests for health_check.py. Run them before and after any change:

    python3 test_health_check.py            # all of them
    python3 test_health_check.py -v         # with the name of each
    python3 -m unittest test_health_check.TestDayOnDay    # one group

Nothing here touches the network: http_call is replaced by World, a fake Workato that answers like the real APIs
(shapes checked against production on 2026-12-04): /api/recipes ({items}, 100 a page), /api/agentic/genies and
/api/agentic/skills ({data}, 50 a page, skills carry provider_id and genies[]), /api/connections (a bare list),
/api/users/me, /api/recipes/:id/jobs, the data tables API (positional rows, 200 a page, continuation tokens,
$and / $eq / $gte / $lte / $lt filters, records created and deleted), lookup table rows, and the Usage API (refused
with missing_privilege, or answering). Standard library only.

THE GROUPS
    TestSettings     inputs over config_json over defaults, old input names, clamps, choices, sections
    TestHelpers      percent change the old report's way, dates, spike rule, per-day deltas, old lookup tables
    TestFetch        paging, a failed page, a workspace that cannot be read
    TestStore        parts, same-day replace, reassembly, a missing part, pruning, missing columns
    TestDayOnDay     two runs a day apart: today / yesterday / usual, failed jobs, new, deleted, stopped, month
    TestAnomalies    recipe and environment spikes and drops, dev use, failures, stops, connections, genies, credits
    TestUsage        refused (warning, report still built), answered (pool, projection, types, weeks, assets)
    TestLegacy       first run with only the old lookup tables, and the old step's yesterday_* inputs
    TestRender       every section, escaping, the size guard and html_full, detail levels
    TestNeverFails   bad inputs give ok = false with an html, never an exception
    TestSchemas      the schema files match SETTINGS and OUTPUT_DEFAULTS; text inputs, no pick lists
"""

import copy
import json
import os
import re
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from urllib import parse as urllib_parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import health_check as hc  # noqa: E402

TABLE = "tbl-snapshots"
FIELDS = {name: "f-" + name for name in hc.STORE_COLUMNS + (hc.RECORD_TYPE_COLUMN,)}
DAY1 = "2026-12-03T00:30:00+00:00"     # 06:00 IST on 3 Dec
DAY2 = "2026-12-04T00:30:00+00:00"     # 06:00 IST on 4 Dec


def recipe(rid, name, tasks, ok=0, fail=0, running=True, created="2025-01-01T00:00:00Z",
           updated="2025-06-01T00:00:00Z", last_run="2026-12-03T00:00:00Z", version=3, stop_cause=None,
           stopped_at=None, project_id=1):
    return {"id": rid, "name": name, "lifetime_task_count": tasks, "job_succeeded_count": ok,
            "job_failed_count": fail, "running": running, "created_at": created, "updated_at": updated,
            "last_run_at": last_run, "version_no": version, "version_author_name": "Dev Person",
            "version_author_email": "dev.person@coursera.org",
            "version_comment": "a fix", "stop_cause": stop_cause, "stopped_at": stopped_at, "project_id": project_id,
            "folder_id": 9, "trigger_application": "clock"}


class World:
    """A fake Workato. env_data[env] holds what each workspace's API returns; tables are shared."""

    def __init__(self):
        self.env_data = {"prod": self.workspace("prod"), "dev": self.workspace("dev")}
        self.tokens = {"tok-prod": "prod", "tok-dev": "dev"}
        self.rows = []                    # snapshot table rows: {"$record_id", name: value}
        self.next_id = 1
        self.calls = []
        self.usage = "denied"             # denied | ok
        self.usage_data = None
        self.lookups = {}                 # table id -> rows ({"data": {...}})
        self.columns = list(hc.STORE_COLUMNS) + [hc.RECORD_TYPE_COLUMN]
        self.fail_paths = set()
        self.page_size_seen = []

    @staticmethod
    def workspace(env):
        return {"me": {"plan_id": "cbp_v0_workato_one", "current_billing_period_start": "2026-04-01T00:00:00-07:00",
                       "current_billing_period_end": "2027-04-01T00:00:00-07:00", "environment_name": env},
                "recipes": [], "genies": [], "skills": [], "connections": [], "projects": [{"id": 1, "name": "P1"}],
                "jobs": {}, "folders": {}}

    # -- the http fake
    def __call__(self, method, url, headers, payload=None, timeout=20):
        self.calls.append((method, url, copy.deepcopy(payload)))
        token = headers.get("Authorization", "").replace("Bearer ", "")
        env = self.tokens.get(token)
        parts = urllib_parse.urlsplit(url)
        path, query = parts.path, urllib_parse.parse_qs(parts.query)
        for bad in self.fail_paths:
            if bad in path:
                return None, "{} 500: boom".format(path), 500
        if env is None:
            return None, "{} 401: Unauthorized".format(path), 401
        data = self.env_data[env]
        if parts.netloc == "data-tables.workato.com":
            return self.table(method, path, payload)
        if path == "/api/users/me":
            return data["me"], None, 200
        if path == "/api/recipes":
            return self.paged(data["recipes"], query, "items")
        m = re.match(r"^/api/recipes/(\d+)$", path)
        if m:                                     # one recipe, one version: versions[rid][version_no] overrides
            rid = int(m.group(1))
            rec = next((r for r in data["recipes"] if r["id"] == rid), None)
            if rec is None:
                return None, path + " 404: not found", 404
            version = int(query.get("version_no", [rec["version_no"]])[0])
            override = data.get("versions", {}).get(rid, {})
            if override and version not in override:
                return None, path + " 404: not found", 404
            return dict(rec, version_no=version, **override.get(version, {})), None, 200
        if re.match(r"^/api/recipes/\d+/jobs$", path):
            rid = int(path.split("/")[3])
            return {"items": data["jobs"].get(rid, []), "job_count": 1}, None, 200
        if path == "/api/agentic/genies":
            return self.paged(data["genies"], query, "data")
        if path == "/api/agentic/skills":
            return self.paged(data["skills"], query, "data")
        if path == "/api/connections":
            return data["connections"], None, 200
        m = re.match(r"^/api/agentic/genies/([\w-]+)/conversations$", path)
        if m:
            items = data.get("conversations", {}).get(m.group(1))
            if items is None:
                return None, path + " 404: not found", 404
            start, per = int(query.get("cursor", ["0"])[0]), int(query.get("per_page", ["50"])[0])
            page = items[start:start + per]
            return {"data": page, "next_cursor": str(start + per) if start + per < len(items) else None}, None, 200
        if path == "/api/folders":
            parent = query.get("parent_id", [""])[0]
            return data.get("folders", {}).get(parent, []), None, 200
        if path == "/api/projects":
            page = int(query.get("page", ["1"])[0])
            return (data["projects"] if page == 1 else []), None, 200
        if path.startswith("/api/data_tables/"):
            return {"data": {"id": TABLE, "schema": [{"name": c, "field_id": FIELDS[c]} for c in self.columns]}}, \
                None, 200
        m = re.match(r"^/api/lookup_tables/(\w+)/rows$", path)
        if m:
            rows = self.lookups.get(m.group(1))
            if rows is None:
                return None, path + " 404: not found", 404
            if method == "POST":
                rows.append({"data": dict(payload["data"])})
                return {"id": len(rows), "data": payload["data"]}, None, 200
            page, per = int(query.get("page", ["1"])[0]), int(query.get("per_page", ["1000"])[0])
            return rows[(page - 1) * per: page * per], None, 200
        if path.startswith("/api/v2/usage/"):
            if self.usage == "denied":
                return None, path + ' 401: {"message":"Unauthorized","reason":"missing_privilege"}', 401
            return self.usage_answer(path.split("/")[-1], payload)
        return None, path + " 404: no route", 404

    def paged(self, items, query, key):
        page, per = int(query.get("page", ["1"])[0]), int(query.get("per_page", ["100"])[0])
        self.page_size_seen.append(per)
        return {key: items[(page - 1) * per: page * per], "page": page, "per_page": per}, None, 200

    def usage_answer(self, kind, payload):
        u = self.usage_data
        if kind == "billing_periods":
            return {"data": [u["period"]]}, None, 200
        if kind == "total":
            return {"data": [u["total"]]}, None, 200
        rows = u["daily"] if payload.get("group_by") == "ENVIRONMENT" else u["assets"]
        start = int(payload.get("cursor") or 0)
        limit = payload.get("limit", 100)
        nxt = start + limit if start + limit < len(rows) else None
        return {"data": rows[start:start + limit], "pagination": {"limit": limit,
                                                                  "next_cursor": str(nxt) if nxt else None}}, None, 200

    # -- the data table
    def match(self, row, where):
        if not where:
            return True
        if "$and" in where:
            return all(self.match(row, w) for w in where["$and"])
        (col, cond), = where.items()
        (op, val), = cond.items()
        have = row.get(col)
        have = have[:10] if col == "snapshot_date" and isinstance(have, str) else have
        return {"$eq": have == val, "$gte": have is not None and have >= val, "$lte": have is not None and have <= val,
                "$lt": have is not None and have < val}[op]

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
            back = {v: k for k, v in FIELDS.items()}
            row = {back[k[1:]]: v for k, v in payload["document"].items()}
            row["$record_id"] = "r{}".format(self.next_id)
            self.next_id += 1
            self.rows.append(row)
            return {"data": {"document": row}}, None, 200
        if method == "DELETE":
            rid = path.rsplit("/", 1)[-1]
            self.rows = [r for r in self.rows if r["$record_id"] != rid]
            return {}, None, 200
        return None, path + " 404", 404

    def kinds(self, kind, env=None):
        return [r for r in self.rows if r["kind"] == kind and (env is None or r["env"] == env)]


def base_world():
    w = World()
    p = w.env_data["prod"]
    p["recipes"] = [recipe(1, "Braze User Sync", 85_000_000, ok=9000, fail=10),
                    recipe(2, "Steady Sync", 500_000, ok=500, fail=0),
                    recipe(3, "Flaky Sync", 10_000, ok=100, fail=5),
                    recipe(4, "Old Stopped", 1000, running=False),
                    recipe(5, "Skill: Get account", 100, ok=10)]
    p["genies"] = [{"id": "gin-A", "name": "Support Genie", "state": "started", "skills_count": 1,
                    "ai_model": "gpt-4.1", "knowledge_bases_count": 0, "updated_at": "2026-11-01T00:00:00Z"}]
    p["skills"] = [{"id": "skl-1", "name": "Support Genie · Get account", "provider_id": 5, "provider_type": "Recipe",
                    "genies": [{"id": "gin-A", "name": "Support Genie"}], "running": True}]
    p["connections"] = [{"id": 11, "name": "Salesforce", "application": "salesforce",
                         "authorization_status": "success"}]
    d = w.env_data["dev"]
    d["recipes"] = [recipe(101, "Dev Loop", 4000, ok=40), recipe(102, "Dev Idle", 50, ok=5)]
    return w


def run(w, now, **extra):
    hc.http_call = w
    inp = {"workato_prod_api_token": "tok-prod", "workato_dev_api_token": "tok-dev", "snapshot_table_id": TABLE,
           "now": now, "dev_anomalies": "yes", "dev_genies": "yes"}
    inp.update(extra)
    return hc.main(inp)


def bump(w, env, rid, tasks=0, ok=0, fail=0, **fields):
    for r in w.env_data[env]["recipes"]:
        if r["id"] == rid:
            r["lifetime_task_count"] += tasks
            r["job_succeeded_count"] += ok
            r["job_failed_count"] += fail
            r.update(fields)
            return r
    raise KeyError(rid)


def snapshot_row(env, day, kind, payload, taken=None):
    text = json.dumps(payload)
    return {"snapshot_date": day, "env": env, "kind": kind, "part": 1, "parts": 1, "payload": text,
            "taken_at": taken or day + "T00:30:00+00:00"}


def seed_days(w, env, series_by_id, end_day, extra_ids=None):
    """Snapshots for len(series) days ending end_day: each recipe's lifetime count grows by its series."""
    days = len(next(iter(series_by_id.values())))
    totals = {rid: 1_000_000 for rid in series_by_id}
    rows = []
    for i in range(days):
        day = end_day - timedelta(days=days - 1 - i)
        r = {}
        for rid, series in series_by_id.items():
            totals[rid] += series[i]
            r[str(rid)] = [totals[rid], 100 * (i + 1), 0, 1, 1, "Recipe {}".format(rid)]
        for rid, row in (extra_ids or {}).items():
            r[str(rid)] = row
        rows.append(snapshot_row(env, day.isoformat(), "recipes", {"v": 1, "taken_at": day.isoformat() + "T00:30:00Z",
                                                                  "r": r}))
    for row in rows:
        row["$record_id"] = "s{}".format(w.next_id)
        w.next_id += 1
        w.rows.append(row)
    return totals


class Base(unittest.TestCase):
    def setUp(self):
        self.real_http = hc.http_call

    def tearDown(self):
        hc.http_call = self.real_http


# ------------------------------------------------------------------------------------------------

class TestSettings(Base):
    def test_defaults(self):
        cfg, warnings = hc.settings({})
        self.assertEqual(cfg["timezone"], "Asia/Kolkata")
        self.assertEqual(cfg["env_list"], ["prod", "dev"])
        self.assertEqual(cfg["min_tasks"], 200)
        self.assertEqual(cfg["trend_days"], 120)
        self.assertEqual(warnings, [])

    def test_old_input_names(self):
        cfg, _ = hc.settings({"devToken": "d", "prodToken": "p", "yesterday_prod_lifetime_task_count": "100"})
        self.assertEqual(cfg["workato_dev_api_token"], "d")
        self.assertEqual(cfg["workato_prod_api_token"], "p")
        self.assertEqual(cfg["legacy_yesterday"]["prod"], 100)

    def test_config_json_and_inputs(self):
        cfg, _ = hc.settings({"config_json": '{"min_tasks": 500, "title": "X"}', "title": "Y"})
        self.assertEqual(cfg["min_tasks"], 500)
        self.assertEqual(cfg["title"], "Y")

    def test_bad_config_and_choices(self):
        cfg, warnings = hc.settings({"config_json": "[1]", "detail": "huge", "store_env": "Production",
                                     "trend_days": "9999"})
        self.assertEqual(cfg["detail"], "full")
        self.assertEqual(cfg["store_env"], "prod")
        self.assertEqual(cfg["trend_days"], 370)
        self.assertEqual(len(warnings), 2)

    def test_envs_free_text(self):
        cfg, _ = hc.settings({"envs": "Production; nonsense"})
        self.assertEqual(cfg["env_list"], ["prod"])

    def test_sections(self):
        cfg, _ = hc.settings({"detail": "brief", "show_sections": "genies", "hide_sections": "trend"})
        order = hc.resolve_sections(cfg, [])
        self.assertIn("genies", order)
        self.assertNotIn("trend", order)
        warnings = []
        cfg, _ = hc.settings({"sections": "credits,hero,nope"})
        self.assertEqual(hc.resolve_sections(cfg, warnings), ["credits", "hero"])
        self.assertTrue(warnings)


class TestHelpers(Base):
    def test_change_pct_old_rules(self):
        self.assertEqual(hc.change_pct(816, 117), 597.4)
        self.assertEqual(hc.change_pct(550, 0), 100.0)
        self.assertEqual(hc.change_pct(0, 0), 0.0)
        self.assertEqual(hc.fmt_change(-7.7), "-7.7%↓")

    def test_parse_dt(self):
        a = hc.parse_dt("2026-12-03T05:01:19.709-08:00")
        self.assertEqual(a.astimezone(timezone.utc).hour, 13)
        self.assertEqual(hc.parse_dt("2026-08-26T00:00:00Z").tzinfo, timezone.utc)
        self.assertIsNone(hc.parse_dt("not a date"))

    def test_spike_rule(self):
        steady = [1000, 1100, 950, 1050, 1000, 980, 1020]
        self.assertTrue(hc.spike(5000, 1000, steady, 3, 1000, 3.5))
        self.assertFalse(hc.spike(2500, 1000, steady, 3, 1000, 3.5))
        self.assertFalse(hc.spike(900, 100, [100] * 7, 3, 1000, 3.5))     # under the minimum
        self.assertFalse(hc.spike(5000, None, [], 3, 1000, 3.5))          # no baseline

    def test_per_day_deltas_with_gap(self):
        snaps = {date(2026, 12, 1): {"r": {"1": [100, 0, 0, 1, 1, "a"]}},
                 date(2026, 12, 3): {"r": {"1": [300, 0, 0, 1, 1, "a"]}}}
        self.assertEqual(hc.per_day_deltas(snaps), {"1": [(date(2026, 12, 3), 100.0)]})

    def test_usage_daily_takes_the_largest_total_of_each_date(self):
        rows = [{"date": "2026-06-24", "dev_lifetime_task_count": 4099398, "prod_lifetime_task_count": 148803913},
                {"date": "2026-06-25", "dev_lifetime_task_count": 4099424, "prod_lifetime_task_count": 148806309},
                {"date": "2026-06-25", "dev_lifetime_task_count": 4099455, "prod_lifetime_task_count": 148806866}]
        out = hc.usage_daily(rows)
        self.assertEqual(out["prod"][date(2026, 6, 25)], 148806866 - 148803913)
        self.assertEqual(out["dev"][date(2026, 6, 25)], 57)

    def test_recorded_zero_beats_a_lifetime_delta(self):
        rows = [{"date": "2026-12-01", "dev_lifetime_task_count": 0},
                {"date": "2026-12-02", "dev_lifetime_task_count": 50, "dev_daily_task_usage": 0},
                {"date": "2026-12-03", "dev_lifetime_task_count": 76}]
        self.assertEqual(hc.usage_daily(rows)["dev"], {date(2026, 12, 2): 0, date(2026, 12, 3): 26})

    def test_bad_connections(self):
        cons = [{"id": 1, "authorization_status": "exception"},
                {"id": 2, "authorization_status": "success", "connection_lost_at": "2026-09-29T00:00:00Z",
                 "authorized_at": "2026-06-03T00:00:00Z"},
                {"id": 3, "authorization_status": "success", "connection_lost_at": "2026-01-01T00:00:00Z",
                 "authorized_at": "2026-06-03T00:00:00Z"},
                {"id": 4, "authorization_status": None}]
        self.assertEqual([c["id"] for c in hc.bad_connections(cons)], [1, 2])

    def test_scrub(self):
        text = hc.scrub("Bearer abc123 failed for a.b@c.com, api_key=zz9 password: pw1", True)
        for secret in ("abc123", "a.b@c.com", "zz9", "pw1"):
            self.assertNotIn(secret, text)
        self.assertEqual(hc.scrub("token expired", True), "token expired")


class TestFetch(Base):
    def test_pages_until_short_page(self):
        w = base_world()
        w.env_data["prod"]["recipes"] = [recipe(i, "R{}".format(i), i) for i in range(1, 251)]
        out = run(w, DAY1, envs="prod", save_snapshot="no")
        self.assertTrue(out["ok"])
        self.assertEqual(out["prod_recipe_count"], 250)
        recipe_calls = [c for c in w.calls if "/api/recipes?" in c[1]]
        self.assertLessEqual(len(recipe_calls), 4 + 1)

    def test_failed_page_warns(self):
        w = base_world()
        w.env_data["prod"]["recipes"] = [recipe(i, "R{}".format(i), i) for i in range(1, 251)]
        real = w.paged

        def flaky(items, query, key):
            if key == "items" and query.get("page") == ["2"]:
                return None, "/api/recipes 500: boom", 500
            return real(items, query, key)
        w.paged = flaky
        out = run(w, DAY1, envs="prod", save_snapshot="no")
        self.assertTrue(out["ok"])
        self.assertFalse(out["data_complete"])
        self.assertTrue(any("page 2 failed" in x for x in out["warnings"]))

    def test_unreadable_workspace_is_left_out(self):
        w = base_world()
        w.tokens["tok-dev"] = None
        out = run(w, DAY1, save_snapshot="no")
        self.assertTrue(out["ok"])
        self.assertTrue(any("dev: the recipes could not be read" in x for x in out["warnings"]))
        self.assertEqual(out["dev_recipe_count"], 0)


class TestStore(Base):
    def test_parts_replace_and_reassemble(self):
        w = base_world()
        w.env_data["prod"]["recipes"] = [recipe(i, "A long recipe name number {}".format(i), i * 10)
                                         for i in range(1, 500)]
        out = run(w, DAY1, payload_chars="5000")
        self.assertTrue(out["snapshot_saved"])
        prod_parts = w.kinds("recipes", "prod")
        self.assertGreater(len(prod_parts), 1)
        self.assertTrue(all(len(r["payload"]) <= 5000 for r in prod_parts))
        # a second run on the same day replaces, not adds
        out = run(w, DAY1.replace("00:30", "03:30"), payload_chars="5000")
        self.assertEqual(len(w.kinds("recipes", "prod")), len(prod_parts))
        ctx = hc.Ctx(hc.settings({})[0], timezone.utc, hc.parse_dt(DAY2))
        store = hc.Store(ctx, hc.Api(ctx, "dev", "tok-dev"), TABLE)
        self.assertTrue(store.open())
        snaps = store.snapshots("recipes", date(2026, 12, 1))
        self.assertEqual(len(snaps[("prod", date(2026, 12, 3))]["r"]), 499)

    def test_missing_part_is_skipped(self):
        w = base_world()
        w.env_data["prod"]["recipes"] = [recipe(i, "Recipe name {}".format(i), i) for i in range(1, 500)]
        run(w, DAY1, payload_chars="5000")
        victim = [r for r in w.kinds("recipes", "prod") if r["part"] == 2][0]
        w.rows.remove(victim)
        out = run(w, DAY2)
        self.assertTrue(any("missing parts" in x for x in out["warnings"]))
        self.assertIsNone(out["prod_tasks_today"])

    def test_prune_keeps_totals(self):
        w = base_world()
        w.rows.append(dict(snapshot_row("prod", "2026-01-01", "recipes", {"r": {}}), **{"$record_id": "old1"}))
        w.rows.append(dict(snapshot_row("prod", "2026-01-01", "totals", {"tasks_day": 5}), **{"$record_id": "old2"}))
        run(w, DAY1, keep_days="120")
        ids = {r["$record_id"] for r in w.rows}
        self.assertNotIn("old1", ids)
        self.assertIn("old2", ids)

    def test_missing_columns_turn_history_off(self):
        w = base_world()
        w.columns = ["snapshot_date", "env"]
        out = run(w, DAY1)
        self.assertTrue(out["ok"])
        self.assertFalse(out["snapshot_saved"])
        self.assertTrue(any("has no column" in x for x in out["warnings"]))

    def test_read_only_run_writes_nothing(self):
        w = base_world()
        run(w, DAY1, save_snapshot="no")
        self.assertEqual(w.rows, [])
        self.assertFalse([c for c in w.calls if c[0] in ("DELETE",) or c[1].endswith("/records")])


class TestDayOnDay(Base):
    def two_days(self, change):
        w = base_world()
        run(w, DAY1)
        change(w)
        return w, run(w, DAY2)

    def test_today_and_failed(self):
        def change(w):
            bump(w, "prod", 1, tasks=82138, ok=9000, fail=3)
            bump(w, "prod", 2, tasks=600, ok=600)
            bump(w, "dev", 101, tasks=612, ok=6)
        w, out = self.two_days(change)
        self.assertEqual(out["prod_tasks_today"], 82738)
        self.assertEqual(out["dev_tasks_today"], 612)
        self.assertEqual(out["prod_failed_jobs_today"], 3)
        top = {r["id"]: r for r in out["top_recipes"]}
        self.assertEqual(top["1"]["tasks_today"], 82138)
        self.assertIn("Task usage today", out["html"])
        self.assertIn("82,138", out["html"])

    def test_new_deleted_stopped_started(self):
        def change(w):
            w.env_data["prod"]["recipes"].append(recipe(6, "Brand New", 50, ok=5, created="2026-12-03T12:00:00Z"))
            w.env_data["prod"]["recipes"] = [r for r in w.env_data["prod"]["recipes"] if r["id"] != 3]
            bump(w, "prod", 2, running=False)
            bump(w, "prod", 4, running=True)
        w, out = self.two_days(change)
        kinds = [a["kind"] for a in out["anomalies"]]
        self.assertIn("stopped", kinds)
        self.assertIn("deleted", kinds)
        self.assertIn("Brand New", out["html"])
        self.assertIn("Started", out["html"])

    def test_yesterday_and_usual_from_history(self):
        w = base_world()
        end = date(2026, 12, 3)
        seed_days(w, "prod", {1: [80000] * 7, 2: [600] * 7}, end)
        for r in w.env_data["prod"]["recipes"]:
            if r["id"] == 1:
                r["lifetime_task_count"] = 1_000_000 + 80000 * 7 + 82000
            if r["id"] == 2:
                r["lifetime_task_count"] = 1_000_000 + 600 * 7 + 600
        out = run(w, DAY2, envs="prod")
        top = {r["id"]: r for r in out["top_recipes"]}
        self.assertEqual(top["1"]["tasks_today"], 82000)
        self.assertEqual(top["1"]["tasks_yesterday"], 80000)
        self.assertEqual(top["1"]["tasks_usual"], 80000)
        self.assertEqual(top["1"]["change_pct"], 2.5)

    def test_month_to_date(self):
        w = base_world()
        w.rows.append(dict(snapshot_row("prod", "2026-12-01", "recipes",
                                        {"taken_at": "2026-12-01T00:30:00Z",
                                         "r": {"1": [84_900_000, 0, 0, 1, 1, "Braze"]}}), **{"$record_id": "m1"}))
        out = run(w, DAY2, envs="prod")
        self.assertIn("Top 10 recipes by tasks this month", out["html_full"])
        self.assertIn("100,000", out["html_full"])


class TestAnomalies(Base):
    def kinds(self, out):
        return [a["kind"] for a in out["anomalies"]]

    def history_world(self, today_add, series=None, env="prod", rid=2):
        w = base_world()
        series = series or [1000, 1100, 950, 1050, 1000, 980, 1020]
        seed_days(w, env, {rid: series}, date(2026, 12, 3))
        for r in w.env_data[env]["recipes"]:
            if r["id"] == rid:
                r["lifetime_task_count"] = 1_000_000 + sum(series) + today_add
        return w

    def test_recipe_spike_flagged_and_steady_not(self):
        out = run(self.history_world(9000), DAY2, envs="prod")
        self.assertIn("recipe_spike", self.kinds(out))
        out = run(self.history_world(1100), DAY2, envs="prod")
        self.assertNotIn("recipe_spike", self.kinds(out))

    def test_environment_spike_and_drop(self):
        w = base_world()
        for i in range(7):
            day = (date(2026, 12, 3) - timedelta(days=i)).isoformat()
            w.rows.append(dict(snapshot_row("prod", day, "totals", {"tasks_day": 100000}), **{"$record_id": "t%d" % i}))
        seed_days(w, "prod", {1: [100000] * 2}, date(2026, 12, 3))
        bump(w, "prod", 1, tasks=0)
        for r in w.env_data["prod"]["recipes"]:
            if r["id"] == 1:
                r["lifetime_task_count"] = 1_000_000 + 200000 + 300000
        out = run(w, DAY2, envs="prod")
        self.assertIn("env_spike", self.kinds(out))
        for r in w.env_data["prod"]["recipes"]:
            if r["id"] == 1:
                r["lifetime_task_count"] = 1_000_000 + 200000 + 10000
        w.rows = [r for r in w.rows if not (r["snapshot_date"] == "2026-12-04")]
        out = run(w, DAY2, envs="prod")
        self.assertIn("env_drop", self.kinds(out))

    def test_dev_anomalies_and_genies_are_off_by_default(self):
        w = base_world()
        w.env_data["dev"]["genies"] = [{"id": "gin-D", "name": "Dev Genie", "state": "started", "skills_count": 1,
                                        "ai_model": "gpt-4.1", "knowledge_bases_count": 0,
                                        "updated_at": "2026-11-01T00:00:00Z"}]
        run(w, DAY1)
        bump(w, "dev", 101, tasks=7000, ok=70)
        w.env_data["dev"]["connections"] = [{"id": 21, "name": "Dev Broken", "application": "github",
                                             "authorization_status": "exception"}]
        on = run(w, DAY2)
        self.assertIn("dev_heavy", self.kinds(on))
        self.assertIn("Dev Genie", on["html_full"])
        off = run(w, DAY2, dev_anomalies="no", dev_genies="no")
        self.assertTrue(off["ok"])
        self.assertFalse([a for a in off["anomalies"] if a["env"] == "dev"])
        self.assertNotIn("Dev Genie", off["html_full"])
        self.assertNotIn("Dev Broken", off["html_full"])
        self.assertFalse([g for g in off["genies"] if g["env"] == "dev"])

    def test_environment_anomalies_have_no_heading_band(self):
        w = base_world()
        w.env_data["prod"]["connections"][0]["authorization_status"] = "exception"
        out = run(w, DAY1)
        self.assertIn("Connection not authorized: Salesforce", out["html_full"])
        self.assertNotIn("Anomalies to review", out["html_full"])             # the Production banner already says it

    def test_dev_heavy(self):
        w = base_world()
        run(w, DAY1)
        bump(w, "dev", 101, tasks=7000, ok=70)
        out = run(w, DAY2)
        self.assertIn("dev_heavy", self.kinds(out))
        dev = [a for a in out["anomalies"] if a["kind"] == "dev_heavy"][0]
        self.assertIn("Dev Loop", dev["detail"])

    def test_failures_new_vs_chronic(self):
        w = base_world()
        run(w, DAY1)
        bump(w, "prod", 3, ok=10, fail=40)
        w.env_data["prod"]["jobs"][3] = [{"id": "j1", "status": "failed", "started_at": "2026-12-03T10:00:00Z",
                                          "error": "INVALID_FIELD on Account for ops@coursera.org"}]
        out = run(w, DAY2)
        fails = [a for a in out["anomalies"] if a["kind"] == "failures"]
        self.assertTrue(fails)
        self.assertIn("INVALID_FIELD", fails[0]["detail"])
        self.assertNotIn("ops@coursera.org", out["html"])

    def test_quota_stop_is_critical(self):
        w = base_world()
        run(w, DAY1)
        bump(w, "prod", 2, running=False, stop_cause="txn_quota_limit", stopped_at="2026-12-03T20:00:00Z")
        out = run(w, DAY2)
        crit = [a for a in out["anomalies"] if a["kind"] == "stopped_error"]
        self.assertEqual(crit[0]["severity"], "critical")
        self.assertNotIn("stopped", self.kinds(out))

    def test_connections_new_vs_known(self):
        w = base_world()
        w.env_data["prod"]["connections"].append({"id": 12, "name": "Old FTP", "application": "ftps",
                                                  "authorization_status": "failed", "authorization_error": "timeout"})
        out = run(w, DAY1)
        self.assertEqual([a["severity"] for a in out["anomalies"] if a["kind"] == "connection"], ["warning"])
        w.env_data["prod"]["connections"].append({"id": 13, "name": "NetSuite", "application": "netsuite",
                                                  "authorization_status": "failed"})
        out = run(w, DAY2)
        sev = {a["title"]: a["severity"] for a in out["anomalies"] if a["kind"].startswith("connection")}
        self.assertEqual(sev["Connection not authorized: NetSuite (netsuite)"], "critical")
        self.assertIn("connection_known", self.kinds(out))

    def test_genie_calls_and_stop(self):
        w = base_world()
        w.rows.append(dict(snapshot_row("prod", "2026-12-02", "genies",
                                        {"g": {"gin-A": ["started", 1, 5, 5, "Support Genie"]}}), **{"$record_id": "g1"}))
        run(w, DAY1)
        bump(w, "prod", 5, tasks=200, ok=100)
        w.env_data["prod"]["genies"][0]["state"] = "stopped"
        out = run(w, DAY2)
        self.assertIn("genie_spike", self.kinds(out))
        self.assertIn("genie_stopped", self.kinds(out))
        self.assertEqual(out["genies"][0]["calls_today"], 100)

    def test_ignore_recipes(self):
        out = run(self.history_world(9000), DAY2, envs="prod", config_json='{"ignore_recipes": ["Recipe 2", '
                                                                          '"Steady"]}')
        self.assertNotIn("recipe_spike", self.kinds(out))


def usage_world(used="36492181", limit=55_000_000):
    w = base_world()
    w.usage = "ok"
    daily, assets = [], []
    start = date(2026, 9, 1)
    for i in range((date(2026, 12, 4) - start).days):
        day = start + timedelta(days=i)
        frm = "{}T00:00:00Z".format(day.isoformat())
        daily.append({"environment_id": "1", "interval": {"from": frm},
                      "metrics": {"tasks": {"credits": "98000", "quantity": 98000},
                                  "agent_actions": {"credits": "1000", "quantity": 1000},
                                  "events_processed": {"credits": "100", "quantity": 100}}})
    for i in range(8):
        day = date(2026, 11, 26) + timedelta(days=i)
        frm = "{}T00:00:00Z".format(day.isoformat())
        assets.append({"asset": {"type": "recipe", "id": "1"}, "interval": {"from": frm}, "credits": "80000",
                       "metrics": {"tasks": {"credits": "80000", "quantity": 80000}}})
        assets.append({"asset": {"type": "genie", "id": "gin-A"}, "interval": {"from": frm},
                       "credits": "900" if i == 7 else "100", "metrics": {"agent_actions": {"credits": "100"}}})
    w.usage_data = {
        "period": {"id": "accp-1", "is_current": True, "starts_at": "2026-04-01T07:00:00Z",
                   "ends_at": "2027-04-01T07:00:00Z", "plan_name": "Workato ONE", "credit_limit": limit},
        "total": {"credits": used, "metrics_metered": {"tasks": {"credits": "36000000", "quantity": 36000000},
                                                       "agent_actions": {"credits": "386200", "quantity": 386200},
                                                       "events_processed": {"credits": "6300", "quantity": 6300},
                                                       "api_calls": {"credits": "3000", "quantity": 3000}},
                  "metrics_prepaid": {}},
        "daily": daily, "assets": assets}
    return w


class TestUsage(Base):
    def test_refused_still_builds(self):
        out = run(base_world(), DAY1)
        self.assertTrue(out["ok"])
        self.assertFalse(out["credits_available"])
        self.assertTrue(any("no usage privilege" in x for x in out["warnings"]))
        for html in (out["html"], out["html_full"]):
            self.assertNotIn("credit", html.lower())
        self.assertNotIn("credits", out["sections_rendered"])

    def test_dev_token_tried_when_prod_refused(self):
        w = usage_world()
        real = w.usage_answer

        def only_dev(kind, payload):
            return real(kind, payload)
        w.usage_answer = only_dev
        out = run(w, DAY1, usage_env="dev")
        self.assertTrue(out["credits_available"])

    def test_pool_projection_and_types(self):
        out = run(usage_world(), DAY2)
        self.assertTrue(out["credits_available"])
        self.assertEqual(out["credits_purchased"], 55_000_000)
        self.assertEqual(out["credits_used"], 36_492_181)
        self.assertAlmostEqual(out["credits_used_pct"], 66.3, places=1)
        self.assertEqual(out["credits_yesterday"], 99100)
        self.assertGreater(out["credits_projected"], out["credits_used"])
        html = out["html_full"]
        for word in ("Genie actions", "Events", "API calls", "Workato ONE", "Credit usage per week"):
            self.assertIn(word, html)

    def test_pace_alert(self):
        out = run(usage_world(used="50000000"), DAY2)
        pace = [a for a in out["anomalies"] if a["kind"] == "credit_pace"]
        self.assertEqual(pace[0]["severity"], "critical")

    def test_assets_named_and_genie_credits(self):
        out = run(usage_world(), DAY2)
        self.assertIn("Top credit consumers", out["html_full"])
        self.assertIn("Braze User Sync", out["html_full"])
        genie = out["genies"][0]
        self.assertEqual(genie["credits_yesterday"], 900.0)
        self.assertIn("genie_credits", [a["kind"] for a in out["anomalies"]])

    def test_cursor_followed(self):
        w = usage_world()
        out = run(w, DAY2, usage_max_pages="5")
        usage_calls = [c for c in w.calls if c[1].endswith("metrics_metered")]
        self.assertGreaterEqual(len(usage_calls), 2)
        self.assertTrue(out["ok"])


class TestHistory(Base):
    def test_120_day_dev_chart_from_usage_rows_keeps_gaps(self):
        w = base_world()
        today = date(2026, 12, 4)
        for i in range(120):
            day = today - timedelta(days=119 - i)
            if i != 5 and day < today:
                value = 0 if i == 0 else (264713 if i == 30 else 420)
                w.rows.append(dict(snapshot_row("all", day.isoformat(), "daily_task_usage",
                                                {"date": day.isoformat(), "dev_daily_task_usage": value}),
                                   **{"$record_id": "u{}".format(i)}))
        out = run(w, DAY2, envs="dev", sections="trend", save_snapshot="no")
        html = out["html"]
        self.assertIn("118 of 120 days recorded", html)                  # 12 Aug skipped, today not saved yet
        self.assertIn("log scale", html)
        self.assertIn('title="2026-08-07: 0"', html)
        self.assertIn('title="2026-08-12: no record"', html)
        self.assertEqual(html.count(' title="20'), 120)           # one cell, one hover title, per day
        self.assertFalse([c for c in w.calls if "/lookup_tables/" in c[1]])     # no lookup table is read

    def test_old_step_inputs(self):
        w = base_world()
        hc.http_call = w
        out = hc.main({"prodToken": "tok-prod", "devToken": "tok-dev", "now": DAY2, "use_legacy": "no",
                       "yesterday_prod_lifetime_task_count": str(85_511_100 - 1000)})
        self.assertTrue(out["ok"], out["error"])
        self.assertEqual(out["prod_daily_task_usage"], 1000)
        for key in ("report_date", "dev_lifetime_task_count", "prod_lifetime_task_count", "dev_recipe_count",
                    "prod_recipe_count", "dev_daily_task_usage", "prod_daily_task_usage"):
            self.assertIn(key, out)


class TestRecords(Base):
    """The shared records table: every row labelled with record_type, the day's usage row."""

    def usage_rows(self, w):
        return sorted((r for r in w.rows if r["kind"] == "daily_task_usage"), key=lambda r: r["snapshot_date"])

    def test_every_row_has_a_unique_record_id(self):
        w = base_world()
        w.columns.append("record_id")
        hc_fields = dict(FIELDS, record_id="f-record_id")
        old = dict(FIELDS)
        FIELDS.update(hc_fields)
        try:
            run(w, DAY1, payload_chars="1000")
            run(w, DAY1, payload_chars="1000")                     # a re-run replaces, so keys stay unique
        finally:
            FIELDS.clear()
            FIELDS.update(old)
        keys = [r["record_id"] for r in w.rows]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("daily_task_usage:all:2026-12-03:1", keys)
        self.assertTrue(any(k.startswith("recipe_task_snapshot:prod:2026-12-03:") for k in keys))

    def test_every_row_has_a_record_type(self):
        w = base_world()
        run(w, DAY1)
        types = {(r["kind"], r["record_type"]) for r in w.rows}
        self.assertEqual(types, {("recipes", "recipe_task_snapshot"), ("genies", "genie_snapshot"),
                                 ("totals", "env_health_totals"), ("daily_task_usage", "daily_task_usage")})

    def test_day_usage_row_replaces_itself(self):
        w = base_world()
        run(w, DAY1)
        out = run(w, DAY1)
        rows = self.usage_rows(w)
        self.assertEqual(len(rows), 1)
        self.assertTrue(out["daily_usage_saved"])
        payload = json.loads(rows[0]["payload"])
        self.assertEqual(rows[0]["env"], "all")
        self.assertEqual(payload["date"], out["report_date"])
        self.assertEqual(payload["prod_lifetime_task_count"], out["prod_lifetime_task_count"])
        self.assertEqual(payload["dev_recipe_count"], out["dev_recipe_count"])
        self.assertFalse([c for c in w.calls if "/lookup_tables/" in c[1]])     # no lookup table at all
        run(w, DAY1, daily_usage_record="no")
        self.assertEqual(len(self.usage_rows(w)), 1)                       # off: the earlier row is left as it was

    def test_long_payloads_are_split_under_the_long_text_limit(self):
        w = base_world()
        w.env_data["prod"]["recipes"] += [recipe(500 + i, "Recipe número {} with a long name".format(i), i)
                                          for i in range(400)]
        run(w, DAY1)
        rows = [r for r in w.rows if r["kind"] == "recipes" and r["env"] == "prod"]
        self.assertGreater(len(rows), 1)
        self.assertTrue(all(len(r["payload"]) <= 9500 for r in rows))
        self.assertTrue(all(len(r["payload"].encode("utf-8")) == len(r["payload"]) for r in rows))   # ASCII only
        out = run(w, DAY2)
        self.assertEqual(out["baseline_source"], "snapshot")               # read back whole
        cfg, warns = hc.settings({"payload_chars": "60000"})
        self.assertEqual(cfg["payload_chars"], 10000)                      # never over the column limit

    def test_a_table_without_record_type_still_works(self):
        w = base_world()
        w.columns = list(hc.STORE_COLUMNS)
        out = run(w, DAY1)
        self.assertTrue(out["snapshot_saved"])
        self.assertTrue(all("record_type" not in r for r in w.rows))


class TestLayout(Base):
    def test_production_first_then_development(self):
        w = usage_world()
        run(w, DAY1)
        bump(w, "prod", 1, tasks=82000, ok=100, fail=20)
        bump(w, "dev", 101, tasks=9000, fail=12)
        html = run(w, DAY2, html_limit_kb="0")["html_full"]
        banners = html.index("ENVIRONMENT")                 # the trend container above them names both too
        prod_at = html.index(">Production<", banners)
        dev_at = html.index(">Development<", prod_at)
        self.assertLess(prod_at, dev_at)
        self.assertGreater(html.index("Dev Loop"), dev_at)                   # dev recipes only after the dev bar
        between = html[prod_at:dev_at]
        self.assertIn("Braze User Sync", between)
        self.assertNotIn("Dev Loop", between)

    def test_empty_sections_and_retired_failure_section(self):
        out = run(base_world(), DAY1, sections="failures,errors,trend,changes,lifecycle,connections,tasks_dev,credits")
        self.assertEqual(out["sections_rendered"], [])
        self.assertNotIn(">Failed jobs", out["html_full"])
        self.assertFalse(any("unknown sections" in w for w in out["warnings"]))

    def test_task_comparison_links_name_and_uses_one_scale(self):
        w = base_world()
        run(w, "2026-12-02T00:30:00Z")
        bump(w, "prod", 1, tasks=100)
        run(w, DAY1)
        bump(w, "prod", 1, tasks=400, updated_at=DAY2)
        html = run(w, DAY2, sections="tasks_prod,changes")["html"]
        self.assertIn('href="https://app.workato.com/recipes/1">Braze User Sync</a>', html)
        self.assertNotIn(">Id<", html)
        self.assertIn("width:40px;height:3px", html)
        self.assertIn("width:10px;height:3px", html)
        self.assertIn('white-space:nowrap">2026-12-04 06:00</td>', html)
        self.assertIn(">v3<div", html)

    def test_300_day_chart(self):
        w = base_world()
        run(w, DAY1)
        out = run(w, DAY2, trend_days="300", html_limit_kb="0")
        self.assertTrue(out["ok"], out["error"])
        self.assertIn("last 300 days", out["html_full"])
        self.assertFalse([x for x in out["warnings"] if "could not be drawn" in x])


class TestDeclutter(Base):
    def declutter_world(self):
        """Prod and dev both have project P1 (root folder 90) with a folder 'Sync' (9); dev also has a project of its
        own."""
        w = base_world()
        for env in ("prod", "dev"):
            w.env_data[env]["projects"] = [{"id": 1, "name": "P1", "folder_id": 90}]
            w.env_data[env]["folders"] = {"90": [{"id": 9, "name": "Sync"}, {"id": 10, "name": "Archive"}]}
        w.env_data["dev"]["projects"].append({"id": 2, "name": "Sai Playground", "folder_id": 91})
        old = "2026-01-01T00:00:00Z"
        dev = w.env_data["dev"]["recipes"]
        dev.append(recipe(103, "Old Poc", 5, last_run=old, running=False))        # no twin, stopped, idle: listed
        dev.append(recipe(104, "Steady Sync", 5, last_run=old, running=False))    # twin in prod, same folder: fine
        moved = recipe(107, "Steady Sync", 5, last_run=old, running=False)
        moved["folder_id"] = 10                                                    # same name, other folder: listed
        dev.append(moved)
        playground = recipe(105, "Scratch One", 5, last_run=None, project_id=2, running=False)
        playground["folder_id"] = 91                                               # dev-only project: listed
        dev.append(playground)
        dev.append(recipe(106, "New Idle", 0, last_run=None, running=False, created="2026-12-03T00:00:00Z"))  # new
        # never listed: a running recipe (its Workato last-run date can be stale), one stopped last week, one edited
        # last week
        dev.append(recipe(108, "Button Click", 5, last_run=old, running=True))
        dev.append(recipe(109, "Stopped Last Week", 5, last_run=old, running=False, stopped_at="2026-11-30T00:00:00Z"))
        dev.append(recipe(110, "Edited Last Week", 5, last_run=old, running=False, updated="2026-11-30T00:00:00Z"))
        return w

    def test_lists_idle_dev_recipes_without_a_production_twin(self):
        w = self.declutter_world()
        out = run(w, DAY2, declutter_on="daily")
        names = sorted((x["project"], x["folder"], x["name"]) for x in out["declutter"])
        self.assertEqual(names, [("P1", "Archive", "Steady Sync"), ("P1", "Sync", "Old Poc"),
                                 ("Sai Playground", "", "Scratch One")])
        self.assertEqual(out["declutter_count"], 3)
        listed = {x["name"] for x in out["declutter"]}
        self.assertFalse(listed & {"Button Click", "Stopped Last Week", "Edited Last Week", "New Idle"})
        html = out["html_full"]
        self.assertIn("Declutter", html)
        self.assertIn("never ran", html)
        self.assertIn('href="https://app.workato.com/recipes?fid=90">P1</a>', html)        # project -> its root folder
        self.assertIn('href="https://app.workato.com/recipes?fid=9">Sync</a>', html)       # folder -> the folder
        self.assertLess(html.index("Declutter"), html.index("IT Integration Solutions"))    # at the very end
        self.assertGreater(html.index("Declutter"), html.index("Development</div>"))        # inside the dev part

    def test_recently_run_or_matching_recipes_are_not_listed(self):
        w = self.declutter_world()
        out = run(w, DAY2, declutter_on="daily", declutter_days="800")           # every dev recipe ran, or was created, inside 800 days
        self.assertEqual(out["declutter_count"], 0)
        self.assertNotIn("Declutter", out["html_full"])

    def test_can_be_turned_off(self):
        out = run(self.declutter_world(), DAY2, declutter_on="daily", declutter="no")
        self.assertEqual(out["declutter_count"], 0)
        self.assertNotIn("Declutter", out["html_full"])

    def test_only_on_the_chosen_weekday_and_no_api_calls_on_other_days(self):
        friday, monday = "2026-12-04", "2026-12-07"                  # DAY2 is the Friday
        w = self.declutter_world()
        out = run(w, DAY2, report_date=friday)                       # default declutter_on = monday
        self.assertEqual(out["declutter_count"], 0)
        self.assertNotIn("Declutter", out["html_full"])
        self.assertFalse([c for c in w.calls if c[1].startswith("https://www.workato.com/api/folders")])
        w = self.declutter_world()
        out = run(w, DAY2, report_date=monday)
        self.assertEqual(out["declutter_count"], 3)
        self.assertTrue([c for c in w.calls if "/api/folders" in c[1]])
        both = run(self.declutter_world(), DAY2, report_date=friday, declutter_on="mon, fri")
        self.assertEqual(both["declutter_count"], 3)
        self.assertEqual(run(self.declutter_world(), DAY2, report_date=friday,
                             declutter_on="Monday")["declutter_count"], 0)

    def test_owner_and_project_columns(self):
        w = self.declutter_world()
        w.env_data["dev"]["versions"] = {
            103: {1: {"version_author_name": "Asha Rao", "version_author_email": "asha@coursera.org"}},
            # contractor wrote version 1, version 2 is missing, version 3 (the newest) comes with the recipe list
            107: {1: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"}},
            105: {1: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"},
                  2: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"},
                  3: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"}},
        }
        w.env_data["dev"]["recipes"] = [dict(r, version_author_email="x@vendor.com")
                                        if r["id"] == 105 else r for r in w.env_data["dev"]["recipes"]]
        out = run(w, DAY2, declutter_on="daily")
        owners = {x["name"] + "/" + x["folder"]: (x["owner"], x["owner_email"]) for x in out["declutter"]}
        self.assertEqual(owners["Old Poc/Sync"], ("Asha Rao", "asha@coursera.org"))
        self.assertEqual(owners["Steady Sync/Archive"], ("Dev Person", "dev.person@coursera.org"))
        self.assertFalse([c for c in w.calls if "/api/recipes/107?" in c[1] and "version_no=3" in c[1]])
        self.assertEqual(owners["Scratch One/"], ("", ""))                       # never guessed
        html = out["html_full"]
        for head in (">Project</th>", ">Folder</th>", ">Recipe</th>", ">Owner</th>", ">Last run</th>"):
            self.assertIn(head, html)
        self.assertIn('>Asha Rao<br><span class="mut">updated by Dev Person</span></td>', html)   # a later editor
        self.assertIn(">Dev Person</td>", html)                                  # owner = updater: named once
        self.assertIn(">unknown</span>", html)
        self.assertEqual(html.count('href="https://app.workato.com/recipes?fid=90">P1</a>'), 1)   # once per project
        # owner_email_domain none = the author of version 1, whoever it is
        out = run(w, DAY2, declutter_on="daily", owner_email_domain="none")
        self.assertEqual({x["name"]: x["owner"] for x in out["declutter"]}["Scratch One"], "Vendor")

    def version_calls(self, w, rid=None):
        pat = r"/api/recipes/{}\?".format(rid if rid else r"\d+")
        return [c for c in w.calls if re.search(pat, c[1])]

    def owner_rows(self, w):
        return [r for r in w.rows if r["kind"] == "recipe_owners"]

    def test_owners_are_remembered_and_looked_up_once(self):
        w = self.declutter_world()
        w.env_data["dev"]["versions"] = {
            103: {1: {"version_author_name": "Asha Rao", "version_author_email": "asha@coursera.org"}},
            105: {1: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"},
                  2: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"}}}
        w.env_data["dev"]["recipes"] = [dict(r, version_author_email="x@vendor.com")
                                        if r["id"] == 105 else r for r in w.env_data["dev"]["recipes"]]
        first = run(w, DAY2, declutter_on="daily")
        self.assertGreater(first["declutter_owner_calls_made"], 0)
        rows = self.owner_rows(w)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["record_type"], "recipe_owner")
        cache = json.loads(rows[0]["payload"])["o"]
        self.assertEqual(cache["103"], ["Asha Rao", "asha@coursera.org", 1])
        self.assertEqual(cache["105"], ["", "", 3])                       # none up to v3: remembered as none
        # the next run (another day): everything from the cache, no version calls, still one row kept
        before = len(self.version_calls(w))
        again = run(w, "2026-12-05T00:30:00+00:00", declutter_on="daily")
        self.assertEqual(len(self.version_calls(w)), before)
        self.assertEqual(again["declutter_owner_calls_made"], 0)
        self.assertEqual(again["declutter_owners_cached"], 3)
        self.assertEqual({x["name"]: x["owner"] for x in again["declutter"]}["Old Poc"], "Asha Rao")
        self.assertEqual(len(self.owner_rows(w)), 1)

    def test_a_recipe_without_owner_is_looked_at_again_from_its_new_versions_only(self):
        w = self.declutter_world()
        w.env_data["dev"]["versions"] = {105: {
            1: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"},
            2: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"},
            4: {"version_author_name": "Cara", "version_author_email": "cara@coursera.org"}}}
        w.env_data["dev"]["recipes"] = [dict(r, version_author_email="x@vendor.com")
                                        if r["id"] == 105 else r for r in w.env_data["dev"]["recipes"]]
        run(w, DAY2, declutter_on="daily", show_last_updater="no")      # the owner walk alone
        for r in w.env_data["dev"]["recipes"]:
            if r["id"] == 105:
                r["version_no"], r["version_author_email"] = 5, "x@vendor.com"     # two new versions
        start = len(w.calls)
        out = run(w, "2026-12-05T00:30:00+00:00", declutter_on="daily", show_last_updater="no")
        asked = [c[1] for c in w.calls[start:] if "/api/recipes/105?" in c[1]]
        self.assertEqual(sorted(re.search(r"version_no=(\d+)", u).group(1) for u in asked), ["4"])   # not 1-3 again
        self.assertEqual({x["name"]: x["owner"] for x in out["declutter"]}["Scratch One"], "Cara")

    def test_new_recipes_only_and_cache_follows_the_domain(self):
        w = self.declutter_world()
        run(w, DAY2, declutter_on="daily")
        w.env_data["dev"]["recipes"].append(recipe(120, "Another Poc", 5, last_run="2026-01-01T00:00:00Z",
                                                   running=False))
        start = len(w.calls)
        run(w, "2026-12-05T00:30:00+00:00", declutter_on="daily")
        asked = {re.search(r"/api/recipes/(\d+)\?", c[1]).group(1) for c in w.calls[start:]
                 if re.search(r"/api/recipes/\d+\?", c[1])}
        self.assertEqual(asked, {"120"})                                   # only the new one
        start = len(w.calls)
        run(w, "2026-12-06T00:30:00+00:00", declutter_on="daily", owner_email_domain="none")
        self.assertGreater(len([c for c in w.calls[start:] if re.search(r"/api/recipes/\d+\?", c[1])]), 1)

    def test_cache_is_not_written_on_a_read_only_run_and_drops_deleted_recipes(self):
        w = self.declutter_world()
        run(w, DAY2, declutter_on="daily", save_snapshot="no")
        self.assertEqual(self.owner_rows(w), [])
        run(w, DAY2, declutter_on="daily")
        w.env_data["dev"]["recipes"] = [r for r in w.env_data["dev"]["recipes"] if r["id"] != 103]
        run(w, "2026-12-05T00:30:00+00:00", declutter_on="daily")
        cache = json.loads(self.owner_rows(w)[0]["payload"])["o"]
        self.assertNotIn("103", cache)

    def test_owner_found_past_version_30(self):
        w = self.declutter_world()
        for r in w.env_data["dev"]["recipes"]:
            if r["id"] == 103:
                r.update(version_no=40, version_author_email="x@vendor.com")
        over = {v: {"version_author_name": "Vendor", "version_author_email": "x@vendor.com"} for v in range(1, 41)}
        over[35] = {"version_author_name": "Real Owner", "version_author_email": "real@coursera.org"}
        w.env_data["dev"]["versions"] = {103: over}
        out = run(w, DAY2, declutter_on="daily")
        self.assertEqual({x["name"]: x["owner_email"] for x in out["declutter"]}["Old Poc"], "real@coursera.org")

    def test_owner_lookups_are_capped_and_can_be_turned_off(self):
        w = self.declutter_world()
        out = run(w, DAY2, declutter_on="daily", declutter_owner_calls="1")
        self.assertTrue(any("owner lookup limit" in x for x in out["warnings"]))
        self.assertEqual(sum(1 for x in out["declutter"] if x["owner"]), 1)
        w = self.declutter_world()
        out = run(w, DAY2, declutter_on="daily", declutter_owner="no")
        self.assertFalse([c for c in w.calls if re.search(r"/api/recipes/\d+\?", c[1])])
        self.assertNotIn(">Owner</th>", out["html_full"])
        self.assertIn(">Project</th>", out["html_full"])

    def test_folder_lookups_are_capped_and_fall_back_to_names(self):
        w = self.declutter_world()
        out = run(w, DAY2, declutter_on="daily", declutter_max_calls="0")
        self.assertTrue(any("folder lookup limit" in x for x in out["warnings"]))
        names = sorted(x["name"] for x in out["declutter"])
        self.assertEqual(names, ["Old Poc", "Scratch One"])    # folders unknown: 'Steady Sync' counts as a twin by name


class TestConversations(Base):
    def chats(self, hours_ago, test=False):
        from datetime import datetime as _dt
        now = _dt.fromisoformat(DAY2).timestamp()
        return {"id": "c-{}".format(hours_ago), "created_at": int((now - hours_ago * 3600) * 1000),
                "test_conversation": test, "topic": "x"}

    def world(self, items):
        w = base_world()
        w.env_data["prod"]["conversations"] = {"gin-A": items}
        return w

    def test_counts_the_last_24_hours_against_the_24_before_and_skips_tests(self):
        items = [self.chats(1), self.chats(5), self.chats(20), self.chats(2, test=True),      # 3 real in the last 24 h
                 self.chats(30), self.chats(47), self.chats(60), self.chats(90)]            # 2 before; the rest older
        out = run(self.world(items), DAY2)
        self.assertEqual(out["genie_conversations_24h"], 3)
        genie = [g for g in out["genies"] if g["id"] == "gin-A"][0]
        self.assertEqual(genie["conversations_24h"], 3)
        html = out["html_full"]
        self.assertIn("Genie conversations", html)
        self.assertIn("before 2", html)
        self.assertIn("chats 24h", html)
        banner = html.split("ENVIRONMENT")[1].split("</table></td></tr></table></td></tr>")[0]
        self.assertIn("Genie conversations", banner)
        self.assertNotIn("Genies started", banner)                          # the old card is gone from the banner

    def test_pages_are_capped_and_marked_with_a_plus(self):
        items = [self.chats(1 + i / 100.0) for i in range(120)]                             # 120 in the last 24 h
        out = run(self.world(items), DAY2, conversation_pages="1")
        self.assertEqual(out["genie_conversations_24h"], 50)
        self.assertIn("50+", out["html_full"])
        out = run(self.world(items), DAY2, conversation_pages="4")
        self.assertEqual(out["genie_conversations_24h"], 120)

    def test_off_and_unreadable_leave_the_report_whole(self):
        w = self.world([self.chats(1)])
        off = run(w, DAY2, genie_conversations="no")
        self.assertIsNone(off["genie_conversations_24h"])
        self.assertFalse([c for c in w.calls if "/conversations" in c[1]])
        w = base_world()                                            # the endpoint answers 404 for this genie
        out = run(w, DAY2)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["genie_conversations_24h"])
        self.assertTrue(any("conversations could not be read" in x for x in out["warnings"]))


class TestRender(Base):
    def test_every_section_renders(self):
        w = usage_world()
        run(w, DAY1)
        bump(w, "prod", 1, tasks=82000, ok=100, fail=20)
        bump(w, "prod", 2, running=False, updated_at=DAY2)
        bump(w, "dev", 101, tasks=400)
        w.env_data["prod"]["connections"][0]["authorization_status"] = "exception"
        w.env_data["dev"]["recipes"].append(recipe(150, "Old Poc", 10, last_run="2026-01-01T00:00:00Z", running=False))
        out = run(w, DAY2, html_limit_kb="0", show_sections="kpis", declutter_on="daily")
        self.assertEqual(set(out["sections_rendered"]), set(hc.DEFAULT_SECTIONS))
        self.assertFalse([x for x in out["warnings"] if "could not be drawn" in x])

    def test_banner_style_light_and_dark(self):
        w = base_world()
        run(w, DAY1)
        bump(w, "prod", 1, tasks=5000)
        light = run(w, DAY2)["html_full"]
        dark = run(w, DAY2, banner_style="dark")["html_full"]
        self.assertIn("linear-gradient(120deg,#F1F3F8,#DDE2EE)", light)    # light banners keep a gradient
        self.assertNotIn("#2F6BDB", light)                                  # and none of the dark colours
        self.assertIn("linear-gradient(120deg,#2F6BDB,#7A5AE0)", dark)
        self.assertNotIn("#F1F3F8", dark)
        cfg, warnings = hc.settings({"banner_style": "Purple"})
        self.assertEqual(cfg["banner_style"], "light")
        self.assertTrue(warnings)

    def test_escaping(self):
        w = base_world()
        w.env_data["prod"]["recipes"][0]["name"] = "<script>alert(1)</script>"
        run(w, DAY1)
        bump(w, "prod", 1, tasks=5000)
        out = run(w, DAY2)
        self.assertNotIn("<script>alert", out["html_full"])
        self.assertIn("&lt;script&gt;", out["html_full"])

    def test_size_guard(self):
        w = base_world()
        w.env_data["prod"]["recipes"] = [recipe(i, "Recipe with a long name number {}".format(i), 1000)
                                         for i in range(1, 400)]
        run(w, DAY1)
        for r in w.env_data["prod"]["recipes"]:
            r["lifetime_task_count"] += 500 + r["id"]
        out = run(w, DAY2, html_limit_kb="60", top_n="200")
        self.assertLessEqual(out["html_bytes"], 60 * 1024)
        self.assertGreater(len(out["html_full"]), len(out["html"]))
        self.assertTrue(any("shortened" in x for x in out["warnings"]))

    def test_brief(self):
        out = run(base_world(), DAY1, detail="brief")
        self.assertEqual(out["sections_rendered"], ["hero"])
        self.assertNotIn("Both environments", out["html_full"])             # the summary tiles are off by default

    def test_subject_and_slack(self):
        out = run(base_world(), DAY1, subject_format="{title} {date} {status}")
        self.assertEqual(out["subject"], "Workato Task & Recipes Insights 2026-12-03 all clear")
        self.assertIn("all clear", out["slack_text"])

    def test_skip_if_clear(self):
        out = run(base_world(), DAY1, skip_if_clear="yes")
        self.assertFalse(out["send_email"])


class TestNeverFails(Base):
    def test_no_tokens(self):
        out = hc.main({})
        self.assertFalse(out["ok"])
        self.assertIn("could not be built", out["html"])

    def test_garbage(self):
        hc.http_call = base_world()
        for inp in (None, [], {"workato_prod_api_token": "nope"}, {"workato_prod_api_token": "tok-prod",
                                                                   "now": "bad", "timezone": "Mars/Base"}):
            out = hc.main(inp)
            self.assertIn("ok", out)
            self.assertTrue(out["html"])

    def test_broken_section_is_contained(self):
        w = base_world()
        real = hc.BUILDERS["genies"]
        hc.BUILDERS["genies"] = lambda ctx, m, lim: 1 / 0
        try:
            out = run(w, DAY1)
        finally:
            hc.BUILDERS["genies"] = real
        self.assertTrue(out["ok"])
        self.assertTrue(any("section genies could not be drawn" in x for x in out["warnings"]))


class TestSchemas(Base):
    def test_files_match(self):
        with open(os.path.join(HERE, "health_check_input_schema.json")) as f:
            self.assertEqual(json.load(f), hc.input_schema())
        with open(os.path.join(HERE, "health_check_output_schema.json")) as f:
            self.assertEqual(json.load(f), hc.output_schema())

    def test_text_inputs_no_pick_lists(self):
        for field in hc.input_schema():
            self.assertNotEqual(field["control_type"], "select", field["name"])
            self.assertTrue(field["optional"])
            self.assertEqual(field["type"], "string")

    def test_outputs_cover_defaults(self):
        names = [f["name"] for f in hc.output_schema()]
        self.assertEqual(names, [n for n, _ in hc.OUTPUT_DEFAULTS])


if __name__ == "__main__":
    unittest.main()
