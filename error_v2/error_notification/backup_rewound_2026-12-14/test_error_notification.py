"""
Tests for error_notification.py. Run them before and after any change:

    python3 test_error_notification.py            # all of them
    python3 test_error_notification.py -v         # with the name of each

Nothing here touches the network: http_json is replaced by a fake that answers like the
data table, the Workato API and Azure, and records every call. Standard library only.

THE GROUPS
    TestClassify       error messages from the error log table land in the right category
    TestParse          error_details facts and batch numbers; the failed-records table
    TestHistory        same-type history, trend, the current job left out, other recipes, newest rows first, the row cap
    TestOldRecipe      parity with Notify Via Email - Callable v2: route, Status, flags, master job id
    TestReprocess      Azure's reprocess decision, the guards, and the repeat_jobs call
    TestRender         sections, escaping, size guard, the old look pinned to a golden file
    TestHeader         team logo, solid priority badge, pills at the top; hero_layout=classic keeps the old header
    TestTechnicalDetails  grouped blocks, the id links (recipe, child job, parent job)
    TestHover          hover effects on every section; hover_effects switches them
    TestErrorBanner    the red 'Error alert' strip on top, error_banner switches it
    TestDeveloper      show_developer: owner (first company author) and last updater (newest), found through the versions
    TestCompactDetails the short technical details box (details_layout = compact, the default)
    TestSectionNames   hiding sub-sections, unknown names, every name in the hints
    TestDeferred       frequency / error_limit: logged, never emailed, and nothing done that only an email needs
    TestTableReading   which column of a failed-records table is the error text, which hold ids
    TestExtraRules     the extra rules for messages the main rules missed (rate limit wording, ambiguous match, ...)
    TestAutoRetry      Azure decides, auto_reprocess (yes by default) reruns; what nobody retries is emailed
    TestAzureFailure   a failing Azure call is captured (ai_error) and the email is built from the playbook
    TestFailingNode    which box of 'Where it broke' fails: REST / HTTP and unnamed apps are read from the evidence
    TestJobCard        the job & recipe card has the titled, underlined blocks of the technical details
    TestKeyValueRows   the label | value rows: the label column fits its labels
    TestLogRow         the step upserts the error log row (key: Master Job ID) before the email is built
    TestNeverFails     bad inputs still give an email
    TestCardWidth      the email card widens with the columns of the records table
    TestErrorFirst     the new look's defaults: the error as a card first (ids tagged, facts inside), recipe in grey, pills later,
                       only Coursera blue / light blue / grey (hero_layout pills + palette severity = the 2.0 look)
    TestAiSwitch       ai = on / off: off never calls Azure, shows no AI text and makes no AI retry decision
    TestCalm           look = calm: failure headline, real error code, counts, retry, owner and the job button
                       first; history, AI guess, records, details below; three colour families, no emoji / pills / hover
    TestSummary        run_mode = summary: the waiting rows grouped like the old SCH, one violet email per recipient, rows
                       marked Notified; frequency / limit defaults, Failed Again, dry run, its own colours
    TestRepeat         run_mode = repeat: flagged rows rerun through repeat_jobs (one call per recipe), Reprocessed + count
    TestRunMode        blank / alert is the error alert as before; unknown modes and aliases
    TestJira           the Jira ticket: on by default (a false switch hides it); allowed = the Slack button's fields in alert_json; auto = jira_create for a
                       notified error only; priority map, labels, wiki markup escaped, emails masked, a failure never costs the email
    TestSchemas        the schema files match what main() reads and returns
    TestRealExport     the exported data table (skipped when the CSV isn't there)
    TestGlanceTop      2026-12-14: one quiet line of facts under the logo (priority, impact, auto retry, type, seen), one line
    TestFlowLine       Source > Workato > Target as small chips on one line; flow_layout = boxes keeps the big boxes
    TestHistoryChartOnly  the history is a chart and one line; show_sections history.summary/.recent/.common bring parts back
    TestSectionOrderNew   buttons under the error (job button filled), technical details last; section_order = old
    TestMildPalette    palette = mild (default): colour by meaning, toned down; blue and severity one input away
    TestTrimRepeats    a count the error card or facts line shows gets no tile and no summary line (Slack keeps every tile)
"""

import copy
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import html as htmllib  # noqa: E402
from types import SimpleNamespace  # noqa: E402
import error_notification as en  # noqa: E402

with open(os.path.join(HERE, "testdata", "sample_input.json"), encoding="utf-8") as handle:
    SAMPLE = json.load(handle)

NOW = "2026-11-19T09:11:00-08:00"
RECIPE_ID = "70000001"
JOB = "j-TestJob1-abcdef-CD"


# The defaults before 2026-12-07 (AI write-up on, every section, recipe line under the error card). The fixtures pin them,
# as they pin the 2.0 look; TestAiAndSectionDefaults covers today's defaults. The 2026-12-14 switches are pinned to their old
# values too (pills after the records, the three flow boxes, buttons at the end, every tile); TestGlanceTop and the classes
# after it cover the new ones.
OLD_DEFAULTS = {"ai": "on", "show_sections": "all", "recipe_line": "top", "details_layout": "columns",
                "glance": "below", "flow_layout": "boxes", "section_order": "old", "trim_repeats": "no"}


def sample(**extra):
    """The UOL batch error in the 2.0 `new` look: pills header, severity colours. TestErrorFirst covers the 2.1 defaults
    (error-first header, blue palette), TestCalm the calm look."""
    data = copy.deepcopy(SAMPLE)
    data.update(look="new", hero_layout="pills", palette="severity", **OLD_DEFAULTS)
    data.update(extra)
    return data


def simple(**extra):
    """A one-line error, no batch: the common case."""
    data = {"subject": "Failure in Lead Sync", "recipe_name": "Lead Sync - RealTime",
            "job_url": "https://app.workato.com/recipes/{}/job/{}".format(RECIPE_ID, JOB),
            "error_details": "Salesforce connection is broken. Please refresh", "priority": "High",
            "sourceSystem": "WES Backend Service", "targetSystem": "SFDC Enterprise",
            "ErroredApp": "salesforce", "ErroredAction": "upsert_sobject", "stepNumber": "12",
            "env": "prod", "now": NOW, "look": "new", "hero_layout": "pills", "palette": "severity"}
    data.update(OLD_DEFAULTS)
    data.update(extra)
    return data


def row(days_ago=1, message="Salesforce connection is broken. Please refresh", recipe_id=RECIPE_ID,
        recipe="Lead Sync - RealTime", status="Notified", job="j-old", master="", count=0, target="SFDC Enterprise",
        hour=2):
    day = 19 - days_ago
    month = 11
    while day < 1:
        day += 31
        month -= 1
    stamp = "2026-{:02d}-{:02d}".format(month, day)
    return {"Date": stamp, "Error TimeStamp": "{} {:02d}:05:00.000".format(stamp, hour), "Recipe Name": recipe,
            "Recipie Id": recipe_id, "Error Message": message, "Status": status, "Job Id": job,
            "Master Job ID": master or job, "Job URL": "https://app.workato.com/recipes/{}/job/{}".format(recipe_id, job),
            "Reprocess Count": str(count), "Target System": target}


class FakeHttp(object):
    """Answers like the data table, the Workato API and Azure, and records each call."""

    def __init__(self, rows=None, azure=None, job=None, recipe=None, jobs=None, repeat=None, fail=(), stored=None):
        self.rows = rows or []
        self.stored = dict(stored or {})        # record id -> {column: value}: the rows the error log already has
        self.writes = []                        # (method, record id, document) of every create and update
        self.azure = azure
        self.job = job if job is not None else {"status": "pending", "master_job_id": JOB, "is_repeat": False,
                                                "started_at": "2026-11-19T09:10:00-08:00", "lines": []}
        self.recipe = recipe if recipe is not None else {"name": "x", "running": True, "version_no": 7,
                                                         "updated_at": "2026-10-01T00:00:00Z",
                                                         "job_succeeded_count": 990, "job_failed_count": 10}
        self.jobs = jobs if jobs is not None else {"items": [{"status": "succeeded"}] * 9 + [{"status": "failed"}]}
        self.repeat = repeat if repeat is not None else {
            "results": [{"requested_job_id": JOB, "status": "enqueued", "job": {"id": "j-NewRun-1"}}],
            "summary": {"total_requested": 1, "total_enqueued": 1, "total_failed": 0}}
        self.fail = set(fail)
        self.calls = []

    def __call__(self, method, url, headers, payload=None, timeout=12):
        self.calls.append((method, url, payload, dict(headers or {})))
        for key in self.fail:
            if key in url:
                return None, "{} 500: boom".format(key)
        if "data-tables" in url:
            if method == "POST" and url.endswith("/records"):
                rid = "rec-{}".format(len(self.stored) + 1)
                self.stored[rid] = dict(payload["document"])
                self.writes.append(("POST", rid, dict(payload["document"])))
                return {"data": {"record_id": rid, "created_at": "x", "updated_at": "x", "document": []}}, None
            if method == "PUT" and "/records/" in url:
                rid = url.rsplit("/", 1)[1]
                self.stored.setdefault(rid, {}).update(payload["document"])
                self.writes.append(("PUT", rid, dict(payload["document"])))
                return {"data": {"record_id": rid, "document": []}}, None
            where = (payload or {}).get("where") or {}
            if "Master Job ID" in where:                          # the lookup before an upsert: arrays, like the real API
                master = where["Master Job ID"]["$eq"]
                hits = [(rid, doc) for rid, doc in self.stored.items() if doc.get("Master Job ID") == master]
                names = sorted({k for _, doc in hits for k in doc})
                return {"schema": [[{"name": "$record_id"}, {"name": "$created_at"}, {"name": "$updated_at"}],
                                   [{"name": n} for n in names]],
                        "data": [[[rid, "x", "x"], [doc.get(n) for n in names]] for rid, doc in hits],
                        "count": len(hits), "limit": 1}, None
            return {"data": list(self.rows)}, None
        if "api.openai.com/v1/responses" in url:
            if self.azure is None:
                return None, "azure down"
            return responses_body(json.dumps(self.azure)), None
        if url.endswith("/repeat_jobs"):
            return self.repeat, None
        if "/jobs/" in url:
            return self.job, None
        if url.endswith("/jobs"):
            return self.jobs, None
        if "/recipes/" in url:
            return self.recipe, None
        return None, "unexpected url " + url

    def urls(self, part):
        return [c for c in self.calls if part in c[1]]


def responses_body(text):
    """An OpenAI Responses API answer carrying this text."""
    return {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


def history_queries(fake):
    """The queries for this recipe's history (not the cross-recipe one, the master job lookup or a write)."""
    return [c for c in fake.urls("data-tables") if c[2] and "$and" in (c[2].get("where") or {})]


class OrderRefusingHttp(FakeHttp):
    """A data table API that answers 422 to a query that has an `order`."""

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if "data-tables" in url and payload and "order" in payload:
            self.calls.append((method, url, payload, dict(headers or {})))
            return None, "data-tables.workato.com 422: order is not supported"
        return FakeHttp.__call__(self, method, url, headers, payload, timeout)


class BadAzureHttp(FakeHttp):
    """Azure answers, but not with what was asked for."""

    def __init__(self, answer, **kw):
        FakeHttp.__init__(self, **kw)
        self.answer = answer

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if "api.openai.com/v1/responses" in url:
            self.calls.append((method, url, payload, dict(headers or {})))
            return self.answer, None
        return FakeHttp.__call__(self, method, url, headers, payload, timeout)


class BusyOnceHttp(FakeHttp):
    """A data table API that answers 429 to the first create, then works."""
    busy = True

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if method == "POST" and url.endswith("/records") and self.busy:
            self.busy = False
            self.calls.append((method, url, payload, dict(headers or {})))
            return None, "data-tables.workato.com 429: slow down"
        return FakeHttp.__call__(self, method, url, headers, payload, timeout)


class EndlessHttp(FakeHttp):
    """A table with more rows than the step reads: every page comes with a continuation token."""

    def __call__(self, method, url, headers, payload=None, timeout=12):
        body, err = FakeHttp.__call__(self, method, url, headers, payload, timeout)
        if "data-tables" in url and body is not None:
            body = dict(body, continuation_token="more")
        return body, err


AZURE_YES = {"headline": "Salesforce sign-in failed for Lead Sync", "functional_summary": "Leads did not sync.",
             "technical_summary": "`INVALID_SESSION_ID` from Salesforce.", "likely_causes": ["Token expired"],
             "next_steps": ["Reconnect", "Rerun"], "confidence": "high", "reprocessable": "yes",
             "reprocess_reason": "The connection was refreshed; a re-run should work."}


class Patched(unittest.TestCase):
    """Swap http_json for a fake for one test."""

    def run_main(self, data, fake=None, **extra):
        fake = fake or FakeHttp()
        original = en.http_json
        en.http_json = fake
        try:
            out = en.main(dict(data, **extra))
        finally:
            en.http_json = original
        return out, fake


# ------------------------------------------------------------------------------------


class TestClassify(unittest.TestCase):
    CASES = [
        ('[{"message":"cannot reference converted lead","errorCode":"CANNOT_UPDATE_CONVERTED_LEAD","fields":[]}]', "converted_lead"),
        ("404 Not Found", "not_found"),
        ("Invalid value for the resource or sub-resource field 'salesRep'. Provide a valid value.", "invalid_reference"),
        ("Unable to create/update fields: Audience_Type__c. Please check the security settings", "field_access"),
        ("Timeout: code execution exceeded 90 seconds", "timeout"),
        ("Job failed with timeout error", "timeout"),
        ("Internal error", "server_error"),
        ("Async callable jobs limit exceeded", "rate_limit"),
        ("Salesforce connection is broken. Please refresh", "auth"),
        ("Can't call a stopped recipe (id: 12345678)", "stopped_recipe"),
        ('[{"message":"invalid cross reference id","errorCode":"INVALID_CROSS_REFERENCE_KEY"}]', "invalid_reference"),
        ("Either 'Channel name/DM' or 'Reply channel' must be present", "missing_input"),
        ("No activity within 300 seconds", "timeout"),
        ("Error calculating input for field 'condition': (missing field value) greater than 0", "formula"),
        ("429 Too Many Requests: Access key API calls limit exceeded", "rate_limit"),
        ("Incorrect format for double", "validation"),
        ("Database bridge error: Error while receiving response from Thrift server.", "server_error"),
        ("403 Forbidden", "permission"),
        ('401 Unauthorized: {"error_description":"access_denied"}', "auth"),
        ("recipe_creation_payload is not valid JSON", "validation"),
        ("Concurrent request limit exceeded. Request blocked.", "rate_limit"),
        ("DUPLICATE_VALUE:Duplicate external id specified: x: Application_Primary_Key__c --", "duplicate"),
        ("Recipe retrieved <b> 5 </b> invoices from Netsuite, however, it failed to synchronize <a>2</a>", "partial_batch"),
        ("No Content Management Record Found in Salesforce For SFDC CMO Id: a0k", "not_found"),
        ("UNABLE_TO_LOCK_ROW: unable to obtain exclusive access to this record", "record_lock"),
        # seen in the error log, and not matched by the rules above (EXTRA_RULES)
        ("You have exceeded your limit of 12000 requests per three seconds. Please contact your account executive to "
         "increase your limit. If you do not have their info, you may contact Braze directly at https://www.braze.com/contact/.",
         "rate_limit"),
        ("431 Request Header Fields Too Large", "bad_request"),
        ("More than 1 record matched the given criteria and could not be updated. Make sure the condition matches exactly one record", "multi_match"),
        ("APP_SUBMIT - Failed due to Data validation error. Please verify the attachment for more information", "validation"),
        ('"UpSkill Digital" is not a valid Salesforce ID', "invalid_reference"),
        ("<p>Error Occred while processing <b>Account</b> records from EDS to <b>Salesforce Services</b> </p>", "partial_batch"),
        ('Input data too big; fields: "Production_Notes_Log__c"', "validation"),
        ("Error while accessing a resource. Please enter value(s) for: Company Name.", "missing_input"),
        ("", "unknown"),
    ]

    def test_messages_from_the_error_log(self):
        rules = en.category_rules({})
        for message, expected in self.CASES:
            self.assertEqual(en.classify(message, rules), expected, message)

    def test_total_records_number_is_not_an_http_code(self):
        rules = en.category_rules({})
        self.assertEqual(en.classify("<p>Done</p><p>Total Records : 400</p><p>Records Failed: 4</p>", rules),
                         "partial_batch")

    def test_config_rules_come_first(self):
        rules = en.category_rules({"category_rules": [{"key": "bing", "label": "Bing report", "patterns": ["bing ads"]}]})
        self.assertEqual(en.classify("Bing Ads Report file not created. 404 Not Found", rules), "bing")

    def test_fingerprint_ignores_ids_and_numbers(self):
        a = en.fingerprint_text("Record a0kPJ00000QcBWXYA3 failed at 2026-11-19T02:02:00Z for 35909 rows j-AbC123-xyz")
        b = en.fingerprint_text("Record a0kPJ00000ZZZZZYA3 failed at 2026-11-18T05:00:00Z for 12 rows j-ZZZ999-abc")
        self.assertEqual(a, b)

    def test_stop_step_with_no_known_pattern(self):
        out = en.main(simple(error_details="Business rule says no", ErroredApp="misc_dsl", ErroredAction="stop",
                             ai="no", ai_reprocess="no", history="no"))
        self.assertEqual(out["error_category"], "stop_job")


class TestParse(unittest.TestCase):
    def test_uol_message(self):
        details = en.parse_details(SAMPLE["error_details"])
        self.assertTrue(details["headline"].startswith("Error Occred while processing UOL Application records"))
        self.assertEqual(details["metrics"], {"total": 35909, "failed": 4})
        self.assertIn(("SFDC Job Id", "750VN000018VrEFYA0"), details["facts"])
        key = dict(details["facts"])["The Processed File Key"]
        self.assertTrue(key.endswith(".csv"), key)
        self.assertEqual(details["processing"]["object"], "UOL Application")
        self.assertEqual(details["processing"]["target"], "Salesforce Services")

    def test_netsuite_sentence(self):
        details = en.parse_details('Recipe retrieved <b> 12 </b> invoices from Netsuite, however, it failed to '
                                   'synchronize <a style="color:#ff0000">3</a> of them.')
        self.assertEqual(details["metrics"]["total"], 12)
        self.assertEqual(details["metrics"]["failed"], 3)

    def test_one_line_message_has_no_facts(self):
        details = en.parse_details("Timeout: code execution exceeded 90 seconds")
        self.assertEqual(details["facts"], [])
        self.assertEqual(details["headline"], "Timeout: code execution exceeded 90 seconds")

    def test_records_and_duplicates(self):
        cols, rows = en.read_records(SAMPLE)
        rec = en.analyze_records(cols, rows, en.category_rules({}))
        self.assertEqual(rec["count"], 4)
        self.assertEqual(rec["err_col"], 3)
        self.assertEqual(rec["codes"]["DUPLICATE_VALUE"], 4)
        self.assertEqual(len(rec["duplicates"][1]), 2)
        self.assertEqual(rec["dup_rows"], 4)

    def test_rows_without_value1_are_skipped_like_the_template(self):
        cols, rows = en.read_records({"column1Name": "Id", "dataArray": [{"value1": ""}, {"value1": "a"}, "junk"]})
        self.assertEqual(len(rows), 1)

    def test_batch_numbers_reach_the_outputs(self):
        out = en.main(sample(ai="no", ai_reprocess="no"))
        self.assertEqual((out["records_total"], out["records_failed"], out["success_rate"]), (35909, 4, "99.99%"))
        self.assertEqual(out["error_category"], "duplicate")
        self.assertTrue(out["is_batch"])


class TestHistory(Patched):
    def test_same_type_trend_and_current_job_left_out(self):
        rows = [row(1), row(2), row(3), row(0, job=JOB),                     # the current job: left out
                row(20, message="Timeout: code execution exceeded 90 seconds"),
                row(200)]                                                    # outside 90 days
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), FakeHttp(rows=rows))
        self.assertTrue(out["history_used"])
        self.assertEqual(out["history_total"], 4)
        self.assertEqual(out["history_same_type"], 3)
        self.assertEqual(out["history_7d"], 4)
        self.assertEqual(out["history_trend"], "rising")
        self.assertTrue(out["is_recurring"])
        self.assertIn("4×</b> in the last 7 days counting this one", out["html"])

    def test_first_occurrence(self):
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), FakeHttp(rows=[]))
        self.assertEqual(out["history_trend"], "new")
        self.assertFalse(out["is_recurring"])
        self.assertIn("This is the first one", out["html"])

    def test_other_recipes_with_the_same_systemic_error(self):
        rows = [row(1), row(1, recipe="Account Sync", recipe_id="2"), row(2, recipe="Contact Sync", recipe_id="3"),
                row(1, recipe="Other target", recipe_id="4", target="NetSuite",   # same kind, other system
                    message='401 Unauthorized: {"error":"invalid_client"}')]
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), FakeHttp(rows=rows))
        self.assertEqual(out["other_recipes_affected"], 2)
        self.assertTrue(any("other recipe" in s for s in out["signals"]))

    def test_history_rows_json_needs_no_token(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history_rows_json=json.dumps([row(1), row(2)])))
        self.assertEqual(out["history_same_type"], 2)

    def test_the_query_filters_on_recipe_and_date(self):
        _, fake = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"))
        where = fake.urls("data-tables")[0][2]["where"]
        self.assertEqual(where["$and"][0], {"Recipie Id": {"$eq": RECIPE_ID}})
        self.assertEqual(where["$and"][1], {"Date": {"$gte": "2026-08-22"}})

    def test_the_query_asks_for_the_newest_rows_first(self):
        _, fake = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"))
        self.assertEqual(fake.urls("data-tables")[0][2]["order"], {"by": "$created_at", "direction": "desc"})

    def test_an_order_the_table_refuses_is_dropped_and_the_history_still_reads(self):
        rows = [row(1), row(2), row(3)]
        out, fake = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), OrderRefusingHttp(rows=rows))
        calls = history_queries(fake)
        self.assertEqual(len(calls), 2)
        self.assertIn("order", calls[0][2])
        self.assertNotIn("order", calls[1][2])
        self.assertEqual(out["history_same_type"], 3)
        self.assertFalse([w for w in out["warnings"] if "history" in w])

    def test_a_list_cut_by_the_row_cap_says_so(self):
        rows = [row(1 + i % 5) for i in range(200)]
        out, fake = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), EndlessHttp(rows=rows))
        history = history_queries(fake)
        self.assertEqual(len(history), 12)                                   # 12 pages of 200 = the 2,400-row cap
        self.assertTrue([w for w in out["warnings"] if w.startswith("history:") and "repeat counts can be low" in w],
                        out["warnings"])

    def test_a_list_that_fits_gives_no_cap_warning(self):
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), FakeHttp(rows=[row(1), row(2)]))
        self.assertFalse([w for w in out["warnings"] if "repeat counts" in w])

    def test_array_of_arrays_response(self):
        body = {"schema": [[{"name": "Date"}, {"name": "Recipie Id"}, {"name": "Error Message"}]],
                "data": [[["2026-11-18", RECIPE_ID, "Salesforce connection is broken"]]]}
        rows = en.decode_rows(body)
        self.assertEqual(rows, [{"Date": "2026-11-18", "Recipie Id": RECIPE_ID,
                                 "Error Message": "Salesforce connection is broken"}])

    def test_history_failure_is_only_a_warning(self):
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), FakeHttp(fail=["data-tables"]))
        self.assertTrue(out["ok"])
        self.assertFalse(out["history_used"])
        self.assertTrue(any("history lookup failed" in w for w in out["warnings"]))


class TestOldRecipe(Patched):
    """Notify Via Email - Callable v2, step by step."""

    def test_plain_error_is_emailed_and_logged_as_notified(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no"))
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))
        r = out["table_row"]
        self.assertEqual((r["status"], r["reprocess_count"], r["reprocess_flag"]), ("Notified", 0, False))
        self.assertEqual(r["master_job_id"], JOB)
        self.assertEqual(r["recipe_id"], RECIPE_ID)
        self.assertEqual(r["date"], "2026-11-19")

    def test_frequency_or_error_limit_only_logs(self):
        for extra in ({"frequency": 6}, {"error_limit": "20"}):
            out = en.main(simple(ai="no", ai_reprocess="no", history="no", **extra))
            self.assertEqual((out["action"], out["send_email"]), ("log_only", False), extra)
            self.assertEqual(out["table_row"]["status"], "Created")

    def test_the_callers_reprocess_input_is_ignored(self):
        for value in (True, False, "true", "false", "no", ""):
            out = en.main(simple(ai="no", ai_reprocess="no", history="no", reprocess=value))
            self.assertEqual((out["action"], out["send_email"]), ("notify", True), value)
            self.assertEqual(out["reprocess_source"], "rules", value)                    # no Azure: the error's own words decide
            self.assertFalse(out["reprocessable"], value)                                # and this one (a broken connection) needs a fix
            self.assertFalse(out["table_row"]["reprocess_flag"], value)

    def test_repeated_run_is_failed_again(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", is_Repeated=True, reprocess=True))
        r = out["table_row"]
        self.assertEqual(r["status"], "Failed Again")
        self.assertIsNone(r["reprocess_count"])
        self.assertFalse(r["reprocess_flag"])

    def test_child_job_url_is_failed_again_with_the_master_from_the_url(self):
        url = "https://app.workato.com/recipes/{}/job/j-Master-1?child_job_id=j-Child-2".format(RECIPE_ID)
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", job_url=url))
        self.assertEqual(out["table_row"]["status"], "Failed Again")
        self.assertEqual(out["master_job_id"], "j-Master-1")
        self.assertEqual(out["table_row"]["job_id"], "j-Child-2")

    def test_master_job_id_order(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", calling_master_job_id="j-Given"))
        self.assertEqual(out["master_job_id"], "j-Given")
        fake = FakeHttp(job={"master_job_id": "j-FromApi", "lines": []})
        out, _ = self.run_main(simple(ai="no", ai_reprocess="no", history="no", workato_api_token="t"), fake)
        self.assertEqual(out["master_job_id"], "j-FromApi")

    def test_trigger_context_wins_over_the_url(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", calling_recipe_id="555", calling_job_id="j-Ctx"))
        self.assertEqual((out["table_row"]["recipe_id"], out["table_row"]["job_id"]), ("555", "j-Ctx"))

    def test_file_link_expiry(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", error_file_url="https://f.example/x", error_file_path="/Error_Files/2026_11/x.csv",
                             error_file_expires_in=604800))
        r = out["table_row"]
        now = int(en.parse_dt(NOW, en.get_tz("America/Los_Angeles")).timestamp())
        self.assertEqual(r["sharable_link_expires_on"], now + 604800)
        self.assertEqual(r["error_file_path"], "/Error_Files/2026_11/x.csv")
        columns = json.loads(out["table_row_json"])
        self.assertEqual(set(columns), {c for _, c in en.TABLE_ROW_KEYS})

    def test_recipient_falls_back_to_alert_email(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", alert_email="alerts@example.com"))
        self.assertEqual(out["to_email"], "alerts@example.com")

    def test_subject_is_the_old_formula_by_default(self):
        for priority, emoji in (("Critical", "🚨"), ("high", "❗"), ("Medium", "⚠️"), ("", "⚠️")):
            out = en.main(simple(ai="no", ai_reprocess="no", history="no", priority=priority))
            self.assertEqual(out["subject"], "{} Prod | Failure in Lead Sync".format(emoji), priority)
        old = en.main(simple(look="old", priority="CRITICAL"))
        self.assertEqual(old["subject"], "🚨 Prod | Failure in Lead Sync")

    def test_custom_subject(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history_rows_json=json.dumps([row(1)]),
                             subject_format="[{ENV}] {category}: {recipe}{recurring}"))
        self.assertEqual(out["subject"], "[PROD] Authentication / connection: Lead Sync - RealTime · 🔁 2× in 7d")


class TestReprocess(Patched):
    def test_azure_yes_and_auto_reprocess_repeats_the_master_job(self):
        fake = FakeHttp(azure=AZURE_YES)
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes"), fake)
        calls = fake.urls("/repeat_jobs")
        self.assertEqual(len(calls), 1)
        method, url, payload, headers = calls[0]
        self.assertEqual((method, url), ("POST", "https://www.workato.com/api/recipes/{}/repeat_jobs".format(RECIPE_ID)))
        self.assertEqual(payload, {"job_ids": [JOB]})
        self.assertEqual(headers["Authorization"], "Bearer t")
        self.assertTrue(out["reprocess_enqueued"])
        self.assertEqual(out["reprocess_job_id"], "j-NewRun-1")
        self.assertEqual((out["action"], out["send_email"]), ("log_only", False))
        self.assertEqual((out["table_row"]["status"], out["table_row"]["reprocess_count"]), ("Reprocessed", 1))
        self.assertIn("Auto-retry queued", out["html"])

    def test_azure_decides_by_default_and_the_step_reruns_what_azure_says_yes_to(self):
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", detail="full"), FakeHttp(azure=AZURE_YES))
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (True, "ai"))
        self.assertEqual((out["action"], out["send_email"]), ("log_only", False))        # retried: logged, not emailed
        self.assertTrue(out["reprocess_enqueued"])
        self.assertEqual((out["table_row"]["status"], out["table_row"]["reprocess_flag"]), ("Reprocessed", True))
        self.assertEqual(len(fake.urls("/repeat_jobs")), 1)

    def test_azure_saying_no_means_no_retry_and_an_email(self):
        no = dict(AZURE_YES, reprocessable="no", reprocess_reason="A re-run would fail the same way.")
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k"), FakeHttp(azure=no))
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (False, "ai"))
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))
        self.assertEqual((out["table_row"]["status"], out["table_row"]["reprocess_flag"]), ("Notified", False))
        self.assertEqual(fake.urls("/repeat_jobs"), [])

    def test_a_blank_reprocess_is_not_an_answer(self):
        for value in (None, "", "  "):
            out, _ = self.run_main(simple(workato_api_token="t", azure_api_key="k", reprocess_check="yes", reprocess=value),
                                   FakeHttp(azure=AZURE_YES))
            self.assertEqual((out["reprocessable"], out["reprocess_source"]), (True, "ai"), value)

    def test_azure_is_asked_for_the_decision_unless_auto_reprocess_is_off(self):
        data = dict(workato_api_token="t", azure_api_key="k", sections="error", history="no", job_context="no")
        _, fake = self.run_main(simple(**data), FakeHttp(azure=AZURE_YES))
        self.assertEqual(len(fake.urls("openai")), 1)                          # the decision, even with no story in the email
        _, fake = self.run_main(simple(auto_reprocess="no", **data), FakeHttp(azure=AZURE_YES))
        self.assertEqual(len(fake.urls("openai")), 0)                          # switched off: nothing to decide
        _, fake = self.run_main(simple(reprocess=False, **data), FakeHttp(azure=AZURE_YES))
        self.assertEqual(len(fake.urls("openai")), 1)                          # the caller's input changes nothing

    def test_no_repeat_and_no_decision_when_auto_reprocess_is_off(self):
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="no"),
                                  FakeHttp(azure=AZURE_YES))
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (False, "off"))
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))
        self.assertFalse(out["table_row"]["reprocess_flag"])

    def test_low_confidence_blocks_the_repeat(self):
        azure = dict(AZURE_YES, confidence="low")
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes"),
                                  FakeHttp(azure=azure))
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertIn("confidence", out["reprocess_error"])

    def test_a_repeat_is_never_repeated_again(self):
        for extra, job in (({"is_Repeated": True}, None),
                           ({}, {"master_job_id": JOB, "is_repeat": True, "lines": []})):
            fake = FakeHttp(azure=AZURE_YES, job=job)
            _, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes", **extra), fake)
            self.assertEqual(fake.urls("/repeat_jobs"), [], extra)

    def test_prior_repeats_in_the_log_block_the_repeat(self):
        rows = [row(0, job="j-Other", master=JOB, count=1, status="Reprocessed")]
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes"),
                                  FakeHttp(azure=AZURE_YES, rows=rows))
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertIn("already repeated", out["reprocess_error"])

    def test_a_failed_repeat_sends_the_email(self):
        fake = FakeHttp(azure=AZURE_YES, fail=["/repeat_jobs"])
        out, _ = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes"), fake)
        self.assertTrue(out["reprocess_attempted"])
        self.assertFalse(out["reprocess_enqueued"])
        self.assertTrue(out["send_email"])
        self.assertEqual(out["table_row"]["status"], "Notified")
        self.assertIn("Auto-retry failed", out["html"])

    def test_workato_refusing_the_repeat(self):
        refused = {"results": [{"requested_job_id": JOB, "status": "failed", "error": "Job is outside retention"}],
                   "summary": {"total_requested": 1, "total_enqueued": 0, "total_failed": 1}}
        out, _ = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes"),
                               FakeHttp(azure=AZURE_YES, repeat=refused))
        self.assertFalse(out["reprocess_enqueued"])
        self.assertIn("retention", out["reprocess_error"])

    def test_both_policy_needs_the_rules_to_agree(self):
        out, _ = self.run_main(sample(workato_api_token="t", azure_api_key="k", reprocess_policy="both", reprocess_check="yes"),
                               FakeHttp(azure=AZURE_YES))
        self.assertFalse(out["reprocessable"])          # duplicates aren't temporary
        self.assertEqual(out["reprocess_source"], "ai+rules")

    def test_azure_giving_no_answer_means_no_retry_and_an_email(self):
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k",
                                         error_details="Timeout: code execution exceeded 90 seconds"), FakeHttp(azure=None))
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (False, "none"))
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertTrue(any("not retried" in w for w in out["warnings"]))

    def test_the_rules_alone_can_be_chosen(self):
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", reprocess_policy="rules",
                                         error_details="Timeout: code execution exceeded 90 seconds"), FakeHttp(azure=None))
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (True, "rules"))
        self.assertTrue(out["reprocess_enqueued"])

    def test_azure_gets_redacted_facts(self):
        data = sample(workato_api_token="t", azure_api_key="k", file_content="id,email\n240697817,someone@example.com")
        _, fake = self.run_main(data, FakeHttp(azure=AZURE_YES))
        sent = fake.urls("api.openai.com/v1/responses")[0][2]["input"]
        self.assertNotIn("someone@example.com", sent)
        self.assertNotIn("240697817", sent)
        self.assertNotIn("100000001", sent)
        self.assertIn("reprocess_context", sent)

    def test_ai_text_is_escaped(self):
        azure = dict(AZURE_YES, functional_summary="<script>alert(1)</script> leads")
        out, _ = self.run_main(simple(azure_api_key="k"), FakeHttp(azure=azure))
        self.assertNotIn("<script>alert", out["html"])
        self.assertIn("&lt;script&gt;", out["html"])
        self.assertIn("<code", out["html"])                # `INVALID_SESSION_ID` became code


class TestRender(Patched):
    def test_new_look_sections(self):
        out = en.main(sample(ai="on", ai_reprocess="no"))                       # standard is the default level
        self.assertEqual(out["look_used"], "new")
        self.assertEqual(out["sections_rendered"], ["hero", "error", "records", "story", "signals", "actions"])
        self.assertNotIn("FAILED HERE", out["html"])
        self.assertIn("×2", out["html"])
        full = en.main(sample(ai="on", ai_reprocess="no", detail="full"))
        self.assertEqual(full["sections_rendered"],
                         ["hero", "error", "records", "flow", "kpis", "story", "signals", "details", "actions"])
        self.assertIn("FAILED HERE", full["html"])

    def test_detail_levels_and_adding_or_hiding_sections(self):
        brief = en.main(sample(ai="on", ai_reprocess="no", detail="brief"))
        self.assertEqual(brief["sections_rendered"], ["hero", "error", "records", "actions"])
        more = en.main(sample(ai="on", ai_reprocess="no", detail="brief", show_sections="kpis, details"))
        self.assertEqual(more["sections_rendered"], ["hero", "error", "records", "kpis", "details", "actions"])
        less = en.main(sample(ai="on", ai_reprocess="no", hide_sections="signals,story"))
        self.assertEqual(less["sections_rendered"], ["hero", "error", "records", "actions"])
        picked = en.main(sample(ai="on", ai_reprocess="no", detail="full", sections="actions,error,hero"))      # sections replaces the level
        self.assertEqual(picked["sections_rendered"], ["actions", "error", "hero"])
        odd = en.main(sample(ai="on", ai_reprocess="no", detail="huge"))
        self.assertEqual(odd["sections_rendered"], ["hero", "error", "records", "story", "signals", "actions"])
        self.assertTrue(any("detail 'huge'" in w for w in odd["warnings"]))

    def test_the_email_never_names_the_vendor(self):
        data = sample(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes", detail="full", reprocess_policy="both")
        out, _ = self.run_main(data, FakeHttp(azure=AZURE_YES, rows=[row(1), row(2)]))
        self.assertNotIn("azure", out["html"].lower())
        self.assertNotIn("azure", out["text_body"].lower())
        self.assertIn("AI", out["html"])

    def test_a_fact_is_said_once(self):
        rows = [row(1), row(2), row(3)]
        std, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", hero_layout="classic"), FakeHttp(rows=rows))
        self.assertIn("in the last 7 days counting this one", std["html"])                          # classic: history says it
        self.assertEqual(std["html"].count("in 7 days"), 0)                                         # no pill, no tile, no signal
        self.assertNotIn("Seen before", std["html"])
        new, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no"), FakeHttp(rows=rows))         # new header: pills at the top
        self.assertIn("× in 7 days", new["html"])
        self.assertNotIn("Seen before", new["html"])
        brief, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", detail="brief", hero_layout="classic"), FakeHttp(rows=rows))
        self.assertIn("in 7 days", brief["html"])                                                   # no history section: the pill says it
        full = en.main(sample(ai="no", ai_reprocess="no", detail="full", hero_layout="classic"))
        self.assertEqual(full["html"].count("99.99%"), 1)                                           # the tile, not the pill and signal too

    def test_history_and_job_sit_on_a_light_panel(self):
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", detail="full"), FakeHttp(rows=[row(1)]))
        html = out["html"]
        panel = "background:#F8FAFC;border:1px solid #E2E8F0;border-radius:12px;padding:14px 16px"
        for title in ("Failure history", "Workato job &amp; recipe"):
            at = html.index(title)
            self.assertIn(panel, html[at:at + 1500], title)

    def test_the_email_opens_on_the_error_and_the_table_follows_it(self):
        html = en.main(sample(ai="no", ai_reprocess="no", detail="full"))["html"]
        error, table = html.index("Error message"), html.index("Failed records")
        self.assertNotIn("Hi Team,", html)
        self.assertNotIn("We caught an error", html)
        self.assertLess(html.index("Production"), error)
        self.assertLess(error, table)
        self.assertLess(table, html.index("Records processed"))
        self.assertLess(table, html.index("Where it broke"))

    def test_the_intro_is_opt_in_and_a_custom_message_still_shows(self):
        with_intro = en.main(sample(ai="no", ai_reprocess="no", show_intro="yes"))["html"]
        self.assertLess(with_intro.index("Hi Team,"), with_intro.index("Error message"))
        self.assertIn("We caught an error in the", with_intro)
        custom = en.main(sample(ai="no", ai_reprocess="no", mail_msg="Planned maintenance tonight."))["html"]
        self.assertIn("Planned maintenance tonight.", custom)
        self.assertNotIn("Hi Team,", custom)
        body = en.main(sample(ai="no", ai_reprocess="no"))["html"].split("<body", 1)[1]
        self.assertEqual(body.count("Salesforce - AWS S3 UOL Application files Process - Function"), 1)   # the recipe name once

    def test_the_old_order_is_one_input_away(self):
        out = en.main(sample(ai="on", ai_reprocess="no", sections="hero,kpis,flow,story,signals,error,records,history,job,details,actions"))
        self.assertEqual(out["sections_rendered"],
                         ["hero", "kpis", "flow", "story", "signals", "error", "records", "details", "actions"])

    def test_order_and_hiding(self):
        out = en.main(sample(ai="no", ai_reprocess="no", sections="error, records, hero, nonsense", hide_sections="records"))
        self.assertEqual(out["sections_rendered"], ["error", "hero"])
        self.assertTrue(any("nonsense" in w for w in out["warnings"]))

    def test_unsafe_error_html_is_cleaned(self):
        evil = ('<p onclick="x()">Bad <b>thing</b></p><script>alert(1)</script><a href="javascript:x()">a</a>'
                '<a href="https://ok.example/">b</a><style>body{display:none}</style>')
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", error_details=evil, recipe_name="<img src=x onerror=y>"))
        for bad in ("<script", "onclick", "javascript:", "display:none}", "<img src=x"):
            self.assertNotIn(bad, out["html"], bad)
        self.assertIn('href="https://ok.example/"', out["html"])

    def test_big_tables_are_cut_to_stay_under_the_limit(self):
        many = [{"value1": "id-{}".format(i), "value2": "x" * 60, "value3": "DUPLICATE_VALUE: " + "y" * 300}
                for i in range(400)]
        out = en.main(sample(ai="no", ai_reprocess="no", dataArray=many, max_table_rows=400, html_limit_kb=100))
        self.assertLessEqual(out["html_bytes"], 100 * 1024)
        self.assertTrue(any("cut to" in w for w in out["warnings"]))

    def test_mobile_classes(self):
        html = en.main(sample(ai="on", ai_reprocess="no"))["html"]
        for cls in ('class="px"', 'class="stack"', 'class="rc"', 'class="outer"', "@media only screen"):
            self.assertIn(cls, html)

    def test_job_section_from_the_api(self):
        job = {"status": "failed", "master_job_id": JOB, "started_at": "2026-11-19T09:10:00-08:00",
               "lines": [{"recipe_line_number": 3, "adapter_name": "salesforce", "adapter_operation": "search_sobjects",
                          "line_stat": {"total": 0.24}},
                         {"recipe_line_number": 8, "adapter_name": "misc", "adapter_operation": "catch",
                          "output": {"error": {"type": "Stop processing", "message": "No record", "line_number": 8,
                                               "retry_count": 0, "error_at": "2026-11-19T09:10:30-08:00"}}}]}
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", show_sections="job"), FakeHttp(job=job))
        self.assertIn("job", out["sections_rendered"])
        self.assertIn("Stop processing", out["html"])
        self.assertIn("Ran for", out["html"])
        self.assertEqual((out["recent_jobs_checked"], out["recent_jobs_failed"]), (10, 1))
        self.assertEqual(out["recipe_running"], "yes")

    def test_old_look_is_pinned(self):
        out = en.main(sample(look="old"))
        self.assertEqual(out["look_used"], "old")
        golden = os.path.join(HERE, "testdata", "golden_old.html")
        if os.environ.get("UPDATE_GOLDEN"):
            with open(golden, "w", encoding="utf-8") as handle:
                handle.write(out["html"])
        with open(golden, encoding="utf-8") as handle:
            self.assertEqual(out["html"], handle.read())

    def test_old_look_keeps_the_old_colours_and_titleized_headers(self):
        html = en.main(sample(look="old", priority="Critical", env="dev"))["html"]
        self.assertIn("background-color: #ff5c33", html)
        self.assertIn("background-color: #D1FAE5", html)
        self.assertEqual(en.titleize("application_primary_id"), "Application Primary")
        self.assertEqual(en.titleize("Error Message"), "Error Message")


class TestHeader(Patched):
    TEAM = "https://example.com/team-logo.png"

    def hero(self, **extra):
        html = en.main(sample(ai="no", ai_reprocess="no", **extra))["html"]
        return html.split("<body", 1)[1]

    # ---- the retry verdict: a small pill next to the priority (green = will be retried, red = will not, blue = flagged)
    def retry(self, fake=None, **extra):
        out, _ = self.run_main(simple(**extra), fake or FakeHttp())
        return out

    def retry_ctx(self, **extra):
        inp = simple(**extra)
        cfg, _ = en.settings(inp)
        return en.build_context(inp, cfg, en.current_time(cfg, en.get_tz(cfg["timezone"])))

    def test_without_an_azure_answer_the_pill_says_it_will_not_auto_retry(self):
        out = self.retry(ai="no", ai_reprocess="no")
        self.assertIn("⛔ Will not auto retry</span>", out["html"])
        self.assertIn("The error points to authentication / access", out["html"])    # in the pill's hover text: the keywords that matched
        self.assertIn("Retry: Will not auto retry", out["text_body"])
        self.assertNotIn("Reprocess from the calling recipe", out["html"])         # the caller's input plays no part

    def test_the_pill_colours(self):
        ctx = self.retry_ctx()
        self.assertIn("background:" + en.BAD_SOFT, en.retry_pill(ctx))                     # will not: red
        self.assertIn("color:" + en.BAD, en.retry_pill(ctx))
        ctx.repeat["enqueued"] = True
        self.assertIn("♻️ Will be auto retried", en.retry_pill(ctx))
        self.assertIn("background:" + en.GOOD_SOFT, en.retry_pill(ctx))                    # will: green

    def test_auto_reprocess_off_says_so(self):
        out = self.retry(ai="no", ai_reprocess="no", auto_reprocess="no")
        self.assertIn("⛔ Will not auto retry</span>", out["html"])
        self.assertIn("Auto retry is switched off (auto_reprocess = no)", out["html"])

    def test_a_queued_retry_says_it_will_be_retried(self):
        out = self.retry(FakeHttp(azure=AZURE_YES), workato_api_token="t", azure_api_key="k", reprocess_check="yes",
                         auto_reprocess="yes")
        self.assertTrue(out["reprocess_enqueued"])
        self.assertIn("♻️ Will be auto retried</span>", out["html"])
        self.assertIn("A retry was queued automatically (job j-NewRun-1)", out["html"])

    def test_a_failed_auto_retry_says_so(self):
        out = self.retry(FakeHttp(azure=AZURE_YES, fail=["/repeat_jobs"]), workato_api_token="t", azure_api_key="k",
                         reprocess_check="yes", auto_reprocess="yes")
        self.assertIn("❌ Auto retry failed</span>", out["html"])
        self.assertIn("It needs a person", out["html"])

    def test_a_run_that_is_already_a_retry_is_not_retried_again(self):
        out = self.retry(ai="no", ai_reprocess="no", is_Repeated=True)
        self.assertIn("🔁 Retry failed again</span>", out["html"])
        self.assertIn("will not be retried again", out["html"])

    def test_an_auto_retry_the_guards_stopped_says_why(self):
        out = self.retry(FakeHttp(azure=AZURE_YES), workato_api_token="t", azure_api_key="k", reprocess_check="yes",
                         auto_reprocess="yes", max_auto_repeats=0)
        self.assertIn("⛔ Will not auto retry</span>", out["html"])                 # the pill is short ...
        self.assertIn("max_auto_repeats is 0.", out["html"])                        # ... the reason is in its hover text

    def test_a_no_from_azure_says_it_needs_a_fix(self):
        out = self.retry(FakeHttp(azure=dict(AZURE_YES, reprocessable="no", reprocess_reason="A re-run would fail the same way.")), workato_api_token="t", azure_api_key="k")
        self.assertIn("Will not auto retry</span>", out["html"])
        self.assertIn("Needs a fix. A re-run would fail the same way.", out["html"])

    def test_the_pill_sits_right_after_the_priority_pill_before_the_category(self):
        html = self.retry(ai="no", ai_reprocess="no", priority="High")["html"].split("<body", 1)[1]
        priority, retry, category = html.index("High priority"), html.index("Will not auto retry"), html.index("🔑 Authentication")
        self.assertLess(priority, retry)
        self.assertLess(retry, category)

    def test_the_technical_details_have_a_retry_row(self):
        html = en.main(sample(ai="no", ai_reprocess="no", detail="full"))["html"]
        self.assertIn(">Retry<", html)
        self.assertIn("Will not auto retry", html)
        self.assertNotIn("Reprocess input", html)

    def test_the_classic_header_keeps_its_old_retry_pill(self):
        html = self.retry(FakeHttp(azure=AZURE_YES), workato_api_token="t", azure_api_key="k", reprocess_check="yes",
                          auto_reprocess="yes", hero_layout="classic", hide_sections="signals")["html"]
        self.assertIn("Retry queued", html)
        self.assertNotIn("Will be auto retried", html)

    def test_the_time_pill_has_no_weekday_so_the_row_of_pills_fits_on_one_line(self):
        html = en.main(simple(ai="no", ai_reprocess="no"))["html"]
        self.assertIn(">19 Nov · 9:11 AM PST</span>", html)
        self.assertNotIn(">Thu 19 Nov", html)

    def test_pill_when_is_the_shortest_label(self):
        when = en.datetime(2026, 11, 19, 23, 42, tzinfo=en.timezone(en.timedelta(hours=-8), "PST"))
        self.assertEqual(en.pill_when(when), "19 Nov · 11:42 PM PST")
        self.assertEqual(en.short_when(when), "Thu 19 Nov · 11:42 PM PST")        # the footer and tiles keep the weekday

    def test_pills_are_tight_enough_for_five_to_share_a_row(self):
        self.assertIn("padding:4px 8px", en.pill("x", "#000000", "#FFFFFF"))
        self.assertIn("margin:0 4px 6px 0", en.pill("x", "#000000", "#FFFFFF"))

    def test_team_logo_follows_the_coursera_logo(self):
        html = self.hero(logo_url="https://example.com/c.png", team_logo_url=self.TEAM, team_name="IIS")
        self.assertLess(html.index("https://example.com/c.png"), html.index(self.TEAM))
        self.assertLess(html.index(self.TEAM), html.index("High priority"))     # in the header, not only the footer
        self.assertIn('alt="IIS"', html)

    def test_no_team_logo_means_no_divider_or_extra_image(self):
        html = self.hero(logo_url="https://example.com/c.png")
        self.assertNotIn("width:1px;height:26px", html)

    def test_priority_is_a_soft_pill_with_a_coloured_dot_not_a_dark_block(self):
        html = self.hero(priority="High")
        at = html.index("High priority")
        before = html[max(0, at - 520):at]
        sev = en.SEVERITY["HIGH"]
        self.assertIn("background:" + sev["soft"], before)
        self.assertIn("color:" + sev["color"], before)                     # the dot
        self.assertNotIn("background:" + sev["ink"], before)
        self.assertNotIn("color:#FFFFFF", before)
        self.assertNotIn(sev["emoji"], before)

    def test_the_facts_sit_beside_the_priority_and_category_even_with_their_sections_in_the_email(self):
        rows = [row(1), row(2)]
        out, _ = self.run_main(sample(workato_api_token="t", ai="no", ai_reprocess="no", detail="full", priority="High", reprocess_check="yes"),
                               FakeHttp(rows=rows))
        html = out["html"].split("<body", 1)[1]
        top = html[:html.index("Salesforce - AWS S3 UOL Application files Process - Function")]
        for fact in ("High priority", "Duplicate record", "in 90 days", "99.99% succeeded", "Will not auto retry", " PST"):
            self.assertIn(fact, top, fact)

    def test_pills_come_before_the_recipe_name(self):
        html = self.hero(priority="High")
        recipe = html.index("Salesforce - AWS S3 UOL Application files Process - Function")
        self.assertLess(html.index("High priority"), html.index(">19 Nov · 9:11 AM PST</span>"))      # the time pill
        self.assertLess(html.index(">19 Nov · 9:11 AM PST</span>"), recipe)

    def test_classic_header_is_the_previous_one(self):
        html = self.hero(priority="High", hero_layout="classic", team_logo_url=self.TEAM)
        self.assertIn("High priority · Recipe error alert", html)
        recipe = html.index("Salesforce - AWS S3 UOL Application files Process - Function")
        self.assertLess(recipe, html.index(">19 Nov · 9:11 AM PST</span>"))
        self.assertNotIn("width:1px;height:26px", html)

    def test_a_bad_layout_falls_back_to_new_with_a_warning(self):
        out = en.main(sample(ai="no", ai_reprocess="no", hero_layout="fancy"))
        self.assertTrue(any("hero_layout" in w for w in out["warnings"]))
        self.assertNotIn("High priority · Recipe error alert", out["html"])


class TestTechnicalDetails(Patched):
    CHILD = "https://app.workato.com/recipes/70000001/job/j-Master-1?child_job_id=j-Child-2"

    def details(self, **extra):
        """Just the technical details section of an email that has only that section."""
        html = self.run_main(simple(ai="no", ai_reprocess="no", history="no", sections="details", **extra))[0]["html"]
        return html[html.index("Technical details"):html.index("Automated alert")]

    def test_parent_child_and_recipe_ids_are_links(self):
        det = self.details(job_url=self.CHILD, calling_job_id="j-Child-2", calling_recipe_id=RECIPE_ID)
        self.assertIn('href="https://app.workato.com/recipes/70000001/job/j-Master-1"', det)      # parent (master)
        self.assertIn('href="{}"'.format(self.CHILD), det)                                         # the failing child job
        self.assertIn('href="https://app.workato.com/recipes/70000001"', det)                      # the recipe
        self.assertIn(">Parent job</td>", det)
        self.assertIn(">Child job</td>", det)

    def test_same_job_and_master_is_shown_once(self):
        det = self.details()
        self.assertNotIn("Parent job", det)
        self.assertNotIn("Child job", det)
        self.assertEqual(det.count('href="https://app.workato.com/recipes/70000001/job/{}"'.format(JOB)), 1)

    def test_two_short_blocks_not_one_tall_list(self):
        det = self.details()
        self.assertEqual(det.count('class="stack dcol"'), 2)       # side by side, stacked on a phone
        for title in (">Failure<", ">Workato<", ">Handling<"):
            self.assertIn(title.replace(">", "").replace("<", ""), det)
        self.assertNotIn("width:150px", det)

    def test_systems_are_skipped_when_where_it_broke_shows_them(self):
        full = en.main(simple(ai="no", ai_reprocess="no", history="no", detail="full"))["html"]
        det = full[full.index("Technical details"):full.index("Automated alert")]
        self.assertNotIn(">Source</td>", det)
        self.assertNotIn(">Target</td>", det)
        hidden = en.main(simple(ai="no", ai_reprocess="no", history="no", detail="full", hide_sections="flow"))["html"]
        det = hidden[hidden.index("Technical details"):hidden.index("Automated alert")]
        self.assertIn(">Source</td>", det)
        self.assertIn("WES Backend Service", det)

    def test_a_queued_retry_links_to_the_new_job(self):
        out, _ = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_reprocess="yes", reprocess_check="yes", sections="details"),
                               FakeHttp(azure=AZURE_YES))
        html = out["html"]
        det = html[html.index("Technical details"):html.index("Automated alert")]
        self.assertIn("Queued as", det)
        self.assertIn('href="https://app.workato.com/recipes/70000001/job/{}?child_job_id=j-NewRun-1"'.format(JOB), det)

    def test_values_are_escaped(self):
        det = self.details(file_name="<b>x</b>.csv", ErroredAction="<i>stop</i>")
        self.assertNotIn("<b>x</b>.csv", det)
        self.assertNotIn("<i>stop</i>", det)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;.csv", det)


class TestDeferred(Patched):
    """frequency / error_limit: the error is logged and nothing is emailed; the daily summary recipe decides when to email."""

    def run_deferred(self, fake=None, **extra):
        return self.run_main(simple(workato_api_token="t", azure_api_key="k", **extra),
                             fake or FakeHttp(azure=AZURE_YES))

    def test_logged_not_emailed(self):
        for extra in ({"frequency": 7}, {"error_limit": 20}, {"frequency": 7, "error_limit": 20}, {"frequency": 0}):
            out, _ = self.run_deferred(**extra)
            row = out["table_row"]
            self.assertEqual((out["action"], out["send_email"]), ("log_only", False), extra)
            self.assertEqual(row["status"], "Reprocessed", extra)        # Azure said yes and the retry was queued
            self.assertEqual((row["frequency"], row["error_limit"]),
                             (extra.get("frequency"), extra.get("error_limit")), extra)
            self.assertTrue(row["reprocess_flag"], extra)
        out, _ = self.run_deferred(frequency=7, auto_reprocess="no")      # no retry: just Created
        self.assertEqual((out["action"], out["send_email"], out["table_row"]["status"]), ("log_only", False, "Created"))

    def test_the_optional_email_switches_never_override_a_deferral(self):
        out, _ = self.run_deferred(frequency=7, email_when_reprocessable="yes")
        self.assertEqual((out["send_email"], out["table_row"]["status"]), (False, "Reprocessed"))
        out, _ = self.run_deferred(FakeHttp(azure=AZURE_YES, fail=["/repeat_jobs"]), frequency=7)
        self.assertTrue(out["reprocess_attempted"])
        self.assertFalse(out["reprocess_enqueued"])
        self.assertEqual((out["send_email"], out["table_row"]["status"]), (False, "Created"))

    def test_a_deferred_call_does_only_what_the_row_needs(self):
        out, fake = self.run_deferred(frequency=7)
        urls = [c[1] for c in fake.calls]
        # the job (master job id, is it a repeat), Azure (the decision), this master job's history (the retry guard), the
        # retry, and the row itself (a lookup by master job + the write): nothing the email needs
        self.assertEqual(len(urls), 6, urls)
        self.assertEqual(len(history_queries(fake)), 1)
        self.assertEqual(len(fake.urls("api.openai.com/v1/responses")), 1)
        self.assertEqual(len(fake.urls("/repeat_jobs")), 1)
        self.assertEqual([c for c in fake.urls("data-tables") if c[2] and "$and" not in (c[2].get("where") or {})
                          and "Master Job ID" not in (c[2].get("where") or {}) and "document" not in c[2]], [])   # no cross-recipe view
        self.assertEqual((out["row_action"], out["row_logged"]), ("inserted", True))
        self.assertEqual((out["html"], out["look_used"], out["sections_rendered"]), ("", "log_only", []))
        self.assertTrue(out["subject"])
        self.assertEqual(out["master_job_id"], JOB)

    def test_always_render_builds_the_email_anyway(self):
        out, fake = self.run_deferred(frequency=7, always_render="yes", detail="full")
        self.assertGreater(len(fake.calls), 2)
        self.assertIn("Technical details", out["html"])
        self.assertEqual((out["action"], out["send_email"]), ("log_only", False))

    def test_the_repeat_guard_still_reads_the_log(self):
        rows = [row(0, job="j-Other", master=JOB, count=1, status="Reprocessed")]
        out, fake = self.run_deferred(FakeHttp(azure=AZURE_YES, rows=rows), frequency=7, auto_reprocess="yes", reprocess_check="yes")
        self.assertTrue(fake.urls("data-tables"))
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertIn("already repeated", out["reprocess_error"])

    def test_the_details_say_when_it_would_notify(self):
        out, _ = self.run_deferred(frequency=7, error_limit=20, always_render="yes", sections="details")
        html = out["html"]
        self.assertIn("every 7 days or over 20 errors", html[html.index("Technical details"):html.index("Automated alert")])

    def test_a_crash_still_only_logs_a_deferred_call(self):
        original = en.build_email
        en.build_email = lambda *args: 1 / 0
        try:
            out, _ = self.run_deferred(frequency=7, always_render="yes", auto_reprocess="no")
        finally:
            en.build_email = original
        self.assertEqual((out["action"], out["send_email"], out["table_row"]["status"]), ("log_only", False, "Created"))
        self.assertIn("ZeroDivisionError", out["error"])


class TestTableReading(unittest.TestCase):
    """Which column of a failed-records table is the error text, and which columns hold ids."""

    def analyse(self, names, values):
        cols = [{"i": i + 1, "name": n, "width": None} for i, n in enumerate(names)]
        rows = [{i + 1: {"value": v, "url": "", "bold": "", "color": ""} for i, v in enumerate(vals)} for vals in values]
        return en.analyze_records(cols, rows, en.category_rules({}))

    def test_a_message_column_beats_an_error_date(self):
        rec = self.analyse(["Error Date ", "Error Message", "Job Details"],
                           [["2026-11-19 02:02:09", "404 Not Found", "view job"]] * 3)
        self.assertEqual(rec["err_col"], 2)
        self.assertEqual(rec["categories"]["not_found"], 3)

    def test_longer_text_wins_between_two_error_columns(self):
        rec = self.analyse(["Recipe", "Errors", "Most common error", "Last seen"],
                           [["A sync", "12", "Timeout: code execution exceeded 90 seconds", "2026-07-30"]] * 2)
        self.assertEqual(rec["err_col"], 3)

    def test_only_id_like_columns_are_checked_for_repeats(self):
        rec = self.analyse(["Error Date", "Error Message", "Job Details"],
                           [["2026-11-19 02:0%d" % i, "Internal error", "view job"] for i in range(4)])
        self.assertEqual(rec["duplicates"], {})                  # the message and 'view job' repeat, but they are not ids
        rec = self.analyse(["Application Id", "Error Message"],
                           [["240697817_X", "Duplicate"]] * 2 + [["240709969_X", "Duplicate"]])
        self.assertEqual(len(rec["duplicates"][1]), 1)

    def test_a_column_of_id_looking_values_counts_even_without_an_id_name(self):
        rec = self.analyse(["Record", "Reason"], [["a0kPJ00000QcBWXYA3", "Duplicate"]] * 2 + [["a0kPJ00000ZZZZZYA3", "x"]])
        self.assertIn(1, rec["id_cols"])


class DevFake(FakeHttp):
    """Version 1 was written by a contractor, version 2 by the developer, version 3 by a later editor."""
    AUTHORS = {1: ("Contractor", "c@agency.com"), 2: ("Dev One", "dev.one@coursera.org"), 3: ("Later Editor", "ed@coursera.org")}

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if "exclude_code=yes" in url:
            self.calls.append((method, url, payload, dict(headers or {})))
            version = int(url.split("version_no=")[1]) if "version_no=" in url else 3
            name, email = self.AUTHORS[version]
            return {"version_no": 3, "version_author_name": name, "version_author_email": email}, None
        return FakeHttp.__call__(self, method, url, headers, payload, timeout)


class TestDeveloper(Patched):
    def details(self, fake=None, **extra):
        data = simple(workato_api_token="t", ai="no", ai_reprocess="no", history="no", sections="details", **extra)
        out, fake = self.run_main(data, fake or DevFake())
        html = out["html"]
        return out, fake, html[html.index("Technical details"):html.index("Automated alert")]

    def test_off_by_default_and_no_calls(self):
        out, fake, det = self.details()
        self.assertEqual(fake.urls("exclude_code"), [])
        self.assertNotIn(">Owner</td>", det)
        self.assertNotIn(">Last updated by</td>", det)
        self.assertEqual((out["developer_name"], out["last_updater_name"]), ("", ""))

    def test_the_owner_is_the_first_company_author_and_the_updater_the_newest(self):
        out, fake, det = self.details(show_developer="yes")
        self.assertEqual(len(fake.urls("exclude_code")), 3)                # latest, version 1 (contractor), version 2
        self.assertLess(det.index(">Owner</td>"), det.index("Dev One"))
        self.assertLess(det.index(">Last updated by</td>"), det.index("Later Editor"))
        self.assertIn('href="mailto:dev.one@coursera.org"', det)
        self.assertIn('href="mailto:ed@coursera.org"', det)
        self.assertNotIn("Contractor", det)
        self.assertEqual((out["developer_name"], out["developer_email"]), ("Dev One", "dev.one@coursera.org"))
        self.assertEqual((out["last_updater_name"], out["last_updater_email"]), ("Later Editor", "ed@coursera.org"))
        self.assertEqual(json.loads(out["alert_json"])["last_updater"], "Later Editor")

    def test_the_updater_is_found_counting_down_from_the_current_version(self):
        class Contractors(DevFake):
            AUTHORS = {1: ("Dev One", "dev.one@coursera.org"), 2: ("Mid", "mid@coursera.org"), 3: ("C", "c@agency.com")}
        out, fake, det = self.details(Contractors(), show_developer="yes")
        self.assertEqual((out["developer_name"], out["last_updater_name"]), ("Dev One", "Mid"))
        self.assertEqual(len(fake.urls("exclude_code")), 3)                # latest, version 1, version 2

    def test_one_person_is_both(self):
        class Alone(DevFake):
            AUTHORS = {v: ("Dev One", "dev.one@coursera.org") for v in (1, 2, 3)}
        out, _, det = self.details(Alone(), show_developer="yes")
        self.assertEqual((out["developer_name"], out["last_updater_name"]), ("Dev One", "Dev One"))
        self.assertIn(">Last updated by</td>", det)

    def test_the_updater_can_be_switched_off(self):
        out, fake, det = self.details(show_developer="yes", config_json=json.dumps({"show_last_updater": "no"}))
        self.assertIn(">Owner</td>", det)
        self.assertNotIn(">Last updated by</td>", det)
        self.assertEqual(out["last_updater_name"], "")

    def test_the_calm_look_names_both(self):
        data = simple(workato_api_token="t", ai="no", ai_reprocess="no", history="no", show_developer="yes", look="calm")
        out, _ = self.run_main(data, DevFake())
        self.assertIn("Recipe owner", out["html"])
        self.assertIn("Last updated by", out["html"])
        self.assertIn("Later Editor", out["html"])

    def test_no_token_or_no_company_author_is_only_a_warning(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", sections="details", show_developer="yes"))
        self.assertTrue(out["ok"])
        self.assertTrue(any("developer skipped" in w for w in out["warnings"]))

        class Nobody(DevFake):
            AUTHORS = {1: ("A", "a@agency.com"), 2: ("B", "b@agency.com"), 3: ("C", "c@agency.com")}
        out, _, det = self.details(Nobody(), show_developer="yes")
        self.assertNotIn(">Owner</td>", det)
        self.assertNotIn(">Last updated by</td>", det)
        self.assertTrue(any("no version of the recipe" in w for w in out["warnings"]))

    def test_not_looked_up_when_technical_details_are_not_in_the_email(self):
        data = simple(workato_api_token="t", ai="no", ai_reprocess="no", history="no", show_developer="yes", detail="brief")
        _, fake = self.run_main(data, DevFake())
        self.assertEqual(fake.urls("exclude_code"), [])


class TestCompactDetails(Patched):
    def details(self, **extra):
        data = simple(**dict({"workato_api_token": "t", "ai": "no", "ai_reprocess": "no", "history": "no",
                              "show_developer": "yes", "details_layout": "", "retry_count": "3", "sections": "details"}, **extra))
        out, _ = self.run_main(data, DevFake())
        html = out["html"]
        return out, html[html.index("Technical details"):html.index("Automated alert")]

    def test_no_group_headings_and_the_retries_sit_with_the_time(self):
        _, det = self.details()
        for heading in (">Failure<", ">Workato<", ">Handling<", ">Systems<", ">Retries</td>"):
            self.assertNotIn(heading, det)
        self.assertIn("3 retries", det)
        for label in ("Failed at", "Recipe", "Job", "Owner", "Last updated by", "Retry"):
            self.assertIn(">{}</td>".format(label), det)
        self.assertLess(det.index(">Job</td>"), det.index(">Owner</td>"))

    def test_the_retry_reason_has_the_whole_width(self):
        _, det = self.details()
        self.assertGreater(det.index(">Retry</td>"), det.index(">Last updated by</td>"))    # after both columns

    def test_columns_is_the_old_box_and_hidden_groups_stay_hidden(self):
        _, det = self.details(details_layout="old")
        self.assertIn(">Retries</td>", det)
        _, det = self.details(hide_sections="details.workato")
        self.assertNotIn(">Recipe</td>", det)
        self.assertIn(">Failed at</td>", det)

    def test_a_bad_value_falls_back_with_a_warning(self):
        out, det = self.details(details_layout="tiny")
        self.assertTrue(any("not compact or columns" in w for w in out["warnings"]))
        self.assertIn("3 retries", det)


class TestSectionNames(Patched):
    def test_sub_sections_can_be_hidden(self):
        rows = [row(1), row(2)]
        out, _ = self.run_main(simple(workato_api_token="t", ai="on", ai_reprocess="no", show_sections="all,job,details"), FakeHttp(rows=rows))
        html = out["html"]
        self.assertIn("Recent similar failures", html)
        self.assertIn("Likely cause", html)
        out, _ = self.run_main(simple(workato_api_token="t", ai="on", ai_reprocess="no", show_sections="all,job,details",
                                      hide_sections="history.recent, story.causes, job.recent, details.handling"),
                               FakeHttp(rows=rows))
        html = out["html"]
        for gone in ("Recent similar failures", "Likely cause", "Last 10 jobs", ">Logged as</td>"):
            self.assertNotIn(gone, html)
        self.assertIn("Most common errors in this recipe", html)             # the other parts stay
        self.assertIn("Next steps", html)

    def test_unknown_names_are_reported(self):
        out = en.main(simple(ai="no", ai_reprocess="no", history="no", hide_sections="history.nonsense,bogus"))
        self.assertTrue(any("unknown names in hide_sections" in w for w in out["warnings"]))

    def test_the_hints_list_every_name(self):
        with open(os.path.join(HERE, "error_notification_input_schema.json"), encoding="utf-8") as handle:
            hints = {f["name"]: f.get("hint", "") for f in json.load(handle)}
        for field in ("sections", "show_sections", "hide_sections"):
            for name, _ in en.SECTION_HELP:
                self.assertIn(name, hints[field], (field, name))
        for sub in en.SUBSECTIONS:
            self.assertIn(sub, hints["hide_sections"], sub)
        for level in en.DETAIL_PRESETS:
            self.assertIn(level, hints["detail"])
        self.assertEqual({n for n, _ in en.SECTION_HELP}, set(en.DEFAULT_SECTIONS))


class TestButtons(Patched):
    def test_buttons_are_light_and_carry_their_own_border(self):
        out = en.main(sample(ai="no", ai_reprocess="no", error_file_url="https://example.com/f.csv", workato_api_token="t"))
        html = out["html"]
        row = html[html.index("View job details"):html.index("Automated alert")]
        for label in ("View job details", "Open recipe", "Error file"):
            self.assertIn(label, html)
        self.assertNotIn("background:#0056D2", row)                  # no solid brand-blue button
        self.assertNotIn("color:#FFFFFF", row)
        start = html.rindex("<a ", 0, html.index("View job details"))
        self.assertIn("background:#EEF4FF;border:1px solid #D4E1FB;border-radius:8px", html[start:start + 400])
        self.assertNotIn("display:inline-table", html)               # no table cell around a button: it showed a square outline


class TestReference(Patched):
    def test_the_reference_is_in_the_footer_and_the_details_not_the_header(self):
        out = en.main(sample(ai="no", ai_reprocess="no", detail="full"))
        html = out["html"].split("<body", 1)[1]
        ref = "#" + out["error_signature"]
        self.assertEqual(html.count(ref), 2)                                  # the Reference row and the footer line
        self.assertGreater(html.index(ref), html.index("Salesforce - AWS S3 UOL Application files Process - Function"))
        for layout in ("new", "classic"):
            top = en.main(sample(ai="no", ai_reprocess="no", hero_layout=layout))["html"].split("Error message", 1)[0]
            self.assertNotIn(ref, top, layout)


class TestErrorBanner(Patched):
    def body(self, **extra):
        return en.main(sample(ai="no", ai_reprocess="no", **extra))["html"].split("<body", 1)[1]

    def test_a_red_error_alert_strip_is_on_top_by_default(self):
        for layout in ("new", "classic"):
            html = self.body(hero_layout=layout)
            self.assertIn("Error alert", html, layout)
            self.assertIn("&#10005;", html, layout)                           # the cross
            self.assertLess(html.index("Error alert"), html.index("coursera"), layout)       # above the logos
            self.assertLess(html.index("Error alert"), html.index("Error message"), layout)

    def test_the_cross_and_error_alert_stay_red_in_the_blue_palette(self):
        for extra in ({"hero_layout": "error"}, {"hero_layout": "error", "hide_sections": "hero"}):
            html = self.body(palette="blue", **extra)
            self.assertIn("border-radius:11px;background:#DC2626", html, extra)
            self.assertIn('color:#DC2626">Error alert</span>', html, extra)
            self.assertEqual(html.count("#DC2626"), 2, extra)                  # nothing else turns red
            self.assertNotIn("__BANNER", html, extra)

    def test_it_can_be_switched_off(self):
        for layout in ("new", "classic"):
            html = self.body(error_banner="no", hero_layout=layout)
            self.assertNotIn("Error alert", html, layout)
            self.assertNotIn("&#10005;", html, layout)

    def test_it_stays_when_the_header_section_is_hidden_and_never_in_the_old_look(self):
        self.assertIn("Error alert", self.body(hide_sections="hero"))
        self.assertNotIn("Error alert", self.body(hide_sections="hero", error_banner="no"))
        self.assertNotIn("&#10005;", en.main(sample(look="old"))["html"])


class TestHover(Patched):
    def html(self, **extra):
        data = sample(workato_api_token="t", ai="on", ai_reprocess="no", detail="full", show_sections="all,job,details,kpis,flow", **extra)
        rows = [row(1, message="Duplicate external id", recipe_id="70000001"), row(2, message="Duplicate external id", recipe_id="70000001")]
        return self.run_main(data, FakeHttp(rows=rows))[0]["html"]

    def test_every_section_has_a_hover_class_and_the_rules_are_in_the_email(self):
        html = self.html()
        body = html.split("<body", 1)[1]
        for cls in ("hv-err", "hv-banner", "hv-pill", "hv-lift", "hv-trow", "hv-row", "hv-card", "hv-cell", "hv-bar",
                    "hv-link", "hv-btn"):
            self.assertIn(cls, body, cls)
        style = html.split("<style>", 1)[1].split("</style>", 1)[0]
        plain_rules = style.split("@media (hover:hover)")[0]          # before any media block
        for rule in (".hv-err:hover", ".hv-card:hover", ".hv-lift:hover", ".hv-trow:hover", ".hv-trow:hover td",
                     ".hv-btn:hover", ".hv-bar:hover", ".hv-banner:hover"):
            self.assertIn(rule, plain_rules, rule)                       # the effects do not depend on a media query
        for rule in ("@media (hover:hover)", "prefers-reduced-motion", "translateY"):
            self.assertIn(rule, style, rule)
        self.assertNotIn(":hover,", style)                               # one selector per rule

    def test_the_error_box_has_no_coloured_left_edge(self):
        html = self.html()
        box = html[html.index('class="hv-err"'):]
        box = box[:box.index(">")]
        self.assertNotIn("border-left", box)

    def test_every_hover_changes_a_colour_or_an_opacity_not_only_a_shadow(self):
        # Gmail showed the tinted rows and cells but not the shadow-only effects (the header and the error box), so each
        # hover class has to change a background, an opacity or a text decoration; the shadow is only extra.
        style = self.html().split("<style>", 1)[1].split("</style>", 1)[0]
        plain_rules = style.split("@media (hover:hover)")[0]
        seen = set()
        for selector, body in re.findall(r"(\.hv-[a-z]+:hover[^{]*)\{([^}]*)\}", plain_rules):
            if selector.endswith("td:first-child"):
                continue                                   # the blue bar on a row: the row itself is tinted too
            seen.add(selector.split(":")[0])
            self.assertTrue(re.search(r"background|opacity|text-decoration", body), selector)
        for cls in (".hv-err", ".hv-card", ".hv-lift", ".hv-cell", ".hv-row", ".hv-trow", ".hv-pill", ".hv-btn",
                    ".hv-bar", ".hv-link", ".hv-banner"):
            self.assertIn(cls, seen, cls)

    def test_the_error_box_hovers_in_its_own_severity_colour(self):
        html = self.html(priority="Critical")
        self.assertNotIn("__", html.split("<style>", 1)[1].split("</style>", 1)[0])    # no placeholder is left
        crit = re.search(r"\.hv-err:hover\{background:(#[0-9A-F]{6})", html).group(1)
        low = re.search(r"\.hv-err:hover\{background:(#[0-9A-F]{6})", self.html(priority="Low")).group(1)
        self.assertNotEqual(crit, low)                     # the tint follows the severity
        self.assertNotEqual(crit, en.SEVERITY["CRITICAL"]["soft"])       # and is deeper than the resting colour

    def test_the_big_white_header_area_does_not_react_only_its_pills_do(self):
        html = self.html()
        self.assertNotIn("hv-hero", html)
        style = html.split("<style>", 1)[1].split("</style>", 1)[0]
        header = html[html.index("coursera"):]
        header = header[:header.index('<tr><td class="px" style="padding:10px 32px')]   # up to the intro row
        pills = re.findall(r'class="hv-pill( hvp-[0-9A-F]{6}-[0-9A-F]{6})?"', header)
        self.assertGreaterEqual(len(pills), 4)             # priority, category, records / repeats, time ...
        self.assertTrue(all(pills))                        # every pill carries its own hover colour

    def test_each_pill_turns_a_deeper_shade_of_its_own_colour(self):
        html = self.html(priority="High")
        style = html.split("<style>", 1)[1].split("</style>", 1)[0]
        plain_rules = style.split("@media (hover:hover)")[0]
        used = set(re.findall(r"hvp-([0-9A-F]{6})-([0-9A-F]{6})", html.split("<body", 1)[1]))
        self.assertGreaterEqual(len(used), 3)              # several colours of pill in one email
        for bg, fg in used:
            rule = re.search(r"\.hvp-%s-%s:hover\{background:(#[0-9A-F]{6})!important;border-color:(#[0-9A-F]{6})" % (bg, fg), plain_rules)
            self.assertTrue(rule, (bg, fg))
            self.assertNotEqual(rule.group(1), "#" + bg)   # the colour really changes
            self.assertEqual(rule.group(1), en.mix_color("#" + bg, "#" + fg, 0.14))     # towards its own text colour
        # the soft priority pill stays orange-ish for High, it does not become the blue row colour
        sev = en.SEVERITY["HIGH"]
        got = re.search(r"\.hvp-%s-%s:hover\{background:(#[0-9A-F]{6})" % (sev["soft"][1:].upper(), sev["ink"][1:].upper()), plain_rules).group(1)
        self.assertGreater(int(got[1:3], 16), int(got[5:7], 16))          # more red than blue

    def test_a_pill_with_a_colour_name_still_gets_a_hover(self):
        pill = en.pill("x", "red", "pink")
        self.assertIn('class="hv-pill"', pill)
        self.assertEqual(en.pill_hover_css(pill), "")
        self.assertIn(".hv-pill:hover{background:#EEF4FF", en.hover_css({"hover_row_color": "#EEF4FF"}, en.SEVERITY["HIGH"]))

    def test_mixing_colours(self):
        self.assertEqual(en.mix_color("#FFFFFF", "#000000", 0.5), "#808080")
        self.assertEqual(en.mix_color("#fff", "#000", 0), "#FFFFFF")
        self.assertEqual(en.mix_color("red", "#000000", 0.5), "red")       # a colour name can't be blended

    def test_the_row_colour_can_match_the_health_check_mail(self):
        blue = self.html()
        self.assertIn(".hv-trow:hover{background:#EEF4FF!important}", blue)
        green = self.html(hover_row_color="#ddffdd")
        self.assertIn(".hv-trow:hover{background:#ddffdd!important}", green)
        self.assertIn(".hv-trow:hover td{background-color:#ddffdd!important}", green)
        self.assertNotIn("#EEF4FF!important", green)
        self.assertIn("#EEF4FF!important", self.html(hover_row_color="not a colour!"))      # a bad value falls back

    def test_no_external_stylesheet(self):
        self.assertNotIn("<link", self.html())
        self.assertNotIn("w3.css", self.html())

    def test_it_can_be_switched_off(self):
        html = self.html(hover_effects="no")
        self.assertNotIn(":hover", html)
        self.assertIn("@media only screen and (max-width:640px)", html)       # the phone rules stay

    def test_the_old_look_has_no_hover_rules(self):
        self.assertNotIn(".hv-card:hover", en.main(sample(look="old"))["html"])


class TestExtraRules(unittest.TestCase):
    def test_every_extra_rule_has_a_label_through_its_category(self):
        rules = en.category_rules({})
        for key, _, _, _ in en.EXTRA_RULES:
            label, icon = en.category_info(key, rules)
            self.assertTrue(label and icon, key)
            self.assertNotEqual(label, en.UNKNOWN[1], key)

    def test_the_rate_limit_of_the_screenshot_is_not_unclassified_and_the_playbook_knows_the_new_kind(self):
        out = en.main({"to_email_address": "a@example.com", "subject": "x", "recipe_name": "Sync", "priority": "Medium",
                       "job_url": "https://app.workato.com/recipes/1/job/j-X", "sourceSystem": "SFDC_Services",
                       "targetSystem": "Braze", "ai": "no", "now": NOW,
                       "error_details": "You have exceeded your limit of 12000 requests per three seconds."})
        self.assertEqual((out["error_category"], out["error_category_label"]), ("rate_limit", "Rate / concurrency limit"))
        self.assertNotIn("Unclassified", out["html"])
        multi = en.main({"to_email_address": "a@example.com", "subject": "x", "recipe_name": "Sync", "priority": "Medium",
                         "job_url": "https://app.workato.com/recipes/1/job/j-X", "targetSystem": "Salesforce", "ai": "no",
                         "now": NOW, "error_details": "More than 1 record matched the given criteria and could not be updated."})
        self.assertEqual(multi["error_category"], "multi_match")
        self.assertIn("more than one record", multi["functional_summary"].lower())     # its own playbook text, not the generic one

    def test_the_categories_themselves_are_untouched(self):
        self.assertEqual([k for k, _, _, _ in en.CATEGORIES][:3], ["duplicate", "converted_lead", "record_lock"])


class TestFailingNode(Patched):
    """Which box of 'Where it broke' is marked failed: a REST / HTTP step is a call to a third-party system, not Workato."""
    RATE = ("You have exceeded your limit of 12000 requests per three seconds. Please contact your account executive "
            "to increase your limit. If you do not have their info, you may contact Braze directly.")

    def node(self, **extra):
        inp = {"to_email_address": "a@example.com", "subject": "x", "recipe_name": "Marketing-SalesforceService To Braze User Sync",
               "job_url": "https://app.workato.com/recipes/43345417/job/j-X-CD", "priority": "Medium",
               "sourceSystem": "SFDC_Services", "targetSystem": "Braze", "error_details": self.RATE}
        inp.update(extra)
        cfg, _ = en.settings(inp)
        ctx = en.build_context(inp, cfg, en.current_time(cfg, en.get_tz(cfg["timezone"])))
        return en.failing_node(ctx)

    def test_no_errored_app_but_the_error_names_the_target(self):
        self.assertEqual(self.node(), "target")                              # the Braze rate limit of the screenshot

    def test_a_rest_step_is_the_target_not_workato(self):
        for app in ("rest", "REST", "http", "HTTP client", "rest_api"):
            self.assertEqual(self.node(ErroredApp=app, ErroredAction="make_request_v2", stepNumber="7"), "target", app)

    def test_a_rest_step_with_no_name_in_the_error_still_points_at_the_target(self):
        self.assertEqual(self.node(ErroredApp="rest", error_details="429 Too Many Requests"), "target")
        self.assertEqual(self.node(ErroredApp="rest", error_details="Something odd happened"), "target")

    def test_a_rest_step_whose_error_only_names_the_source_is_the_source(self):
        self.assertEqual(self.node(ErroredApp="rest", error_details="Salesforce answered 401 Unauthorized"), "source")
        self.assertEqual(self.node(ErroredApp="rest", error_details="SFDC session expired"), "source")

    def test_both_named_means_the_target(self):
        self.assertEqual(self.node(ErroredApp="rest", error_details="Failed to sync Salesforce leads to Braze"), "target")

    def test_a_named_connector_is_still_matched_to_its_system(self):
        self.assertEqual(self.node(ErroredApp="braze"), "target")
        self.assertEqual(self.node(ErroredApp="salesforce", error_details="boom"), "source")

    def test_workato_own_apps_stay_workato_even_if_the_text_names_a_system(self):
        self.assertEqual(self.node(ErroredApp="python"), "workato")
        self.assertEqual(self.node(ErroredApp="workato_variable"), "workato")

    def test_a_formula_error_without_an_app_is_workato_even_if_it_names_the_target(self):
        self.assertEqual(self.node(error_details="undefined method 'id' for nil: Braze field mapping"), "workato")
        self.assertEqual(self.node(error_details="Braze external id must be present"), "workato")

    def test_a_remote_kind_of_error_with_no_name_points_at_the_target(self):
        self.assertEqual(self.node(error_details="rate limit exceeded"), "target")
        self.assertEqual(self.node(error_details="401 Unauthorized"), "target")

    def test_nothing_to_go_on_stays_workato(self):
        self.assertEqual(self.node(error_details="Something odd happened"), "workato")
        self.assertEqual(self.node(error_details="Something odd happened", targetSystem=""), "workato")

    def test_the_step_title_can_name_the_system(self):
        inp = {"error_details": "boom", "ErroredApp": "rest", "sourceSystem": "SFDC_Services", "targetSystem": "Braze",
               "recipe_name": "x", "job_url": "https://app.workato.com/recipes/1/job/j-X"}
        cfg, _ = en.settings(inp)
        ctx = en.build_context(inp, cfg, en.current_time(cfg, en.get_tz(cfg["timezone"])))
        ctx.recipe_info = {"step": {"title": "Get leads from Salesforce", "comment": ""}}
        self.assertEqual(en.failing_node(ctx), "source")

    def test_system_in_text(self):
        self.assertTrue(en.system_in_text("SFDC_Services", "Salesforce says no"))
        self.assertTrue(en.system_in_text("SFDC_Services", "the SFDC org"))
        self.assertTrue(en.system_in_text("SalesforceService", "Salesforce says no"))
        self.assertTrue(en.system_in_text("NS", "NetSuite is down"))
        self.assertFalse(en.system_in_text("SFDC_Services", "some services failed"))      # 'Services' alone says nothing
        self.assertFalse(en.system_in_text("Braze", "Brazen behaviour"))                  # whole words only
        self.assertTrue(en.system_in_text("Braze", "Braze's API said no"))
        self.assertTrue(en.system_in_text("Braze", "SalesforceService and Braze"))
        self.assertFalse(en.system_in_text("", "anything"))

    def test_the_failed_here_tag_lands_in_the_target_box(self):
        out = en.main({"to_email_address": "a@example.com", "subject": "x", "recipe_name": "Sync", "priority": "Medium",
                       "job_url": "https://app.workato.com/recipes/1/job/j-X", "sourceSystem": "SFDC_Services",
                       "targetSystem": "Braze", "error_details": self.RATE, "ai": "no", "detail": "full", "now": NOW,
                       "look": "new", "hero_layout": "pills", "palette": "severity", "flow_layout": "boxes"})
        html = out["html"]
        self.assertEqual(html.count("FAILED HERE"), 1)
        self.assertGreater(html.index("FAILED HERE"), html.index(">Target<"))      # after the Target label, in its box


class TestAutoRetry(Patched):
    """auto_reprocess (yes by default) is the one switch: only Azure decides which errors a re-run would fix, and the step
    reruns those. What nobody is retrying goes to a person by email."""
    RATE = "You have exceeded your limit of 12000 requests per three seconds."            # a retryable kind
    AUTH = "Salesforce connection is broken. Please refresh"                              # not a retryable kind

    def go(self, message=None, fake=None, **extra):
        data = simple(workato_api_token="t", ai="no", ai_reprocess="no", reprocess_policy="rules", error_details=message or self.RATE)
        data.update(extra)
        return self.run_main(data, fake or FakeHttp())

    def test_it_decides_and_reruns_by_default(self):
        out, fake = self.go()
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (True, "rules"))
        self.assertTrue(out["reprocess_enqueued"])
        self.assertEqual((out["action"], out["send_email"], out["table_row"]["status"]), ("log_only", False, "Reprocessed"))
        self.assertEqual(len(fake.urls("/repeat_jobs")), 1)

    def test_a_not_retryable_error_is_left_to_a_person(self):
        out, fake = self.go(message=self.AUTH)
        self.assertEqual((out["reprocessable"], out["send_email"], out["action"]), (False, True, "notify"))
        self.assertEqual(fake.urls("/repeat_jobs"), [])

    def test_a_retry_a_guard_stopped_is_emailed_not_dropped(self):
        out, fake = self.go(max_auto_repeats=0)
        self.assertTrue(out["reprocessable"])
        self.assertFalse(out["reprocess_enqueued"])
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))
        self.assertEqual(fake.urls("/repeat_jobs"), [])

    def test_a_retry_that_failed_again_is_emailed_and_not_retried_again(self):
        out, fake = self.go(is_Repeated=True)
        self.assertEqual((out["action"], out["send_email"], out["table_row"]["status"]), ("notify", True, "Failed Again"))
        self.assertIn("Retry failed again", out["html"])
        self.assertEqual(fake.urls("/repeat_jobs"), [])

    def test_a_failed_repeat_call_is_still_emailed(self):
        out, _ = self.go(fake=FakeHttp(fail=["/repeat_jobs"]))
        self.assertTrue(out["reprocess_attempted"])
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))

    def test_auto_reprocess_no_stops_everything(self):
        out, fake = self.go(auto_reprocess="no")
        self.assertEqual((out["reprocessable"], out["reprocess_source"], out["action"], out["send_email"]),
                         (False, "off", "notify", True))
        self.assertEqual(fake.urls("/repeat_jobs"), [])

    def test_a_job_is_repeated_at_most_max_auto_repeats_times(self):
        rows = [row(1, master=JOB, status="Reprocessed", count=1)]          # this master job was already reprocessed once
        out, fake = self.go(fake=FakeHttp(rows=rows))
        self.assertFalse(out["reprocess_enqueued"])
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))

    def test_a_deferred_call_is_still_only_logged(self):
        out, _ = self.go(is_Repeated=True, frequency=7)
        self.assertEqual((out["action"], out["send_email"]), ("log_only", False))

    def test_the_callers_reprocess_input_changes_nothing(self):
        for value in (True, False, "false", ""):
            out, fake = self.go(reprocess=value)
            self.assertTrue(out["reprocess_enqueued"], value)
            self.assertEqual(len(fake.urls("/repeat_jobs")), 1, value)


class TestAzureFailure(Patched):
    """A failing Azure call never stops the email: it is captured, and the alert is built from the playbook."""
    RATE = "Concurrent request limit exceeded. Request blocked."

    def run_azure(self, fake, **extra):
        data = simple(workato_api_token="t", azure_api_key="k", ai="yes")
        data.update(extra)
        return self.run_main(data, fake)

    def assert_email_went_out(self, out):
        self.assertTrue(out["ok"])
        self.assertEqual((out["send_email"], out["action"], out["look_used"]), (True, "notify", "new"))
        self.assertIn("Lead Sync - RealTime", out["html"])
        self.assertEqual(out["explanation_source"], "playbook")
        self.assertTrue(out["ai_error"].startswith("openai"), out["ai_error"])
        self.assertIn(out["ai_error"], out["warnings"])
        self.assertIn("AI analysis unavailable", out["html"])               # the story section says so, quietly
        self.assertFalse([w for w in out["warnings"] if "building the email failed" in w])

    def test_azure_down(self):
        out, _ = self.run_azure(FakeHttp(azure=None))
        self.assert_email_went_out(out)

    def test_azure_answering_with_an_http_error(self):
        out, _ = self.run_azure(FakeHttp(fail=["openai"]))
        self.assert_email_went_out(out)
        self.assertIn("500", out["ai_error"])

    def test_azure_answering_with_something_that_is_not_json(self):
        out, _ = self.run_azure(BadAzureHttp(responses_body("sorry, I cannot help with that")))
        self.assert_email_went_out(out)
        self.assertIn("not JSON", out["ai_error"])

    def test_azure_answering_with_an_unexpected_shape(self):
        out, _ = self.run_azure(BadAzureHttp({"unexpected": True}))
        self.assert_email_went_out(out)
        self.assertIn("unexpected response shape", out["ai_error"])

    def test_an_exception_while_building_the_request_is_captured_too(self):
        original = en.ai_facts

        def boom(ctx):
            raise ValueError("boom")
        en.ai_facts = boom
        try:
            out, _ = self.run_azure(FakeHttp(azure=AZURE_YES))
        finally:
            en.ai_facts = original
        self.assert_email_went_out(out)
        self.assertIn("ValueError: boom", out["ai_error"])

    def test_the_data_table_row_is_still_logged(self):
        out, fake = self.run_azure(FakeHttp(azure=None))
        self.assertEqual((out["row_action"], len(fake.writes)), ("inserted", 1))

    def test_the_reprocess_decision_is_no_and_the_error_is_emailed(self):
        out, fake = self.run_azure(FakeHttp(azure=None), error_details=self.RATE)
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (False, "none"))
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertTrue([w for w in out["warnings"] if "not retried" in w])

    def test_a_working_azure_leaves_no_trace(self):
        out, _ = self.run_azure(FakeHttp(azure=AZURE_YES))
        self.assertEqual((out["ai_error"], out["explanation_source"]), ("", "ai"))
        self.assertNotIn("AI analysis unavailable", out["html"])

    def test_no_key_is_not_a_failure(self):
        out = en.main(simple(ai="yes"))
        self.assertEqual(out["ai_error"], "")
        self.assertNotIn("AI analysis unavailable", out["html"])


class TestJobCard(Patched):
    """'Workato job & recipe' has the look of the technical details: titled blocks with a line under the title, two columns."""

    def job_section(self):
        fake = FakeHttp(jobs={"items": [{"status": "succeeded"}] * 4},
                        job={"status": "succeeded", "master_job_id": JOB, "is_repeat": False, "started_at": "2026-11-19T09:10:00-08:00",
                             "completed_at": "2026-11-19T09:10:01-08:00", "lines": [{"recipe_line_number": 1, "adapter_name": "http",
                                                                                        "adapter_operation": "x", "line_stat": {"total": 0.2}}]})
        out, _ = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", detail="full", show_editor="yes", log_row="no"), fake)
        html = out["html"]
        return html[html.index("Workato job &amp; recipe"):html.index("Technical details")], html

    def test_job_and_recipe_are_titled_blocks_with_a_line_under_the_title(self):
        section, _ = self.job_section()
        for title in ("Job", "Recipe"):
            at = section.index(">{}</div>".format(title))
            self.assertIn("text-transform:uppercase", section[at - 260:at])
            self.assertIn("border-bottom:1px solid " + en.LINE, section[at - 260:at])
        self.assertEqual(section.count("border-bottom:1px solid " + en.LINE), 3)        # Job, Recipe and "Last N jobs"
        self.assertIn('class="stack dcol"', section)                                    # the same two columns as the details

    def test_the_key_column_is_still_only_as_wide_as_its_keys(self):
        section, _ = self.job_section()
        self.assertIn('width="1%"', section)
        self.assertIn("white-space:nowrap", section)
        self.assertNotIn('width="36%"', section)

    def test_the_technical_details_keep_their_own_block_style(self):
        _, html = self.job_section()
        details = html[html.index("Technical details"):]
        self.assertIn('width="36%"', details)
        self.assertIn("border-bottom:1px solid " + en.LINE, details)


class TestKeyValueRows(unittest.TestCase):
    def test_the_label_column_is_only_as_wide_as_its_labels(self):
        html = en.kv_rows([("Started", "Fri 20 Nov"), ("Slowest step", "Line 3")])
        self.assertEqual(html.count('width="1%"'), 2)
        self.assertEqual(html.count("white-space:nowrap"), 2)
        self.assertNotIn("width:110px", html)
        self.assertIn("padding:6px 10px 6px 0", html)                       # the whole gap between a label and its value

    def test_a_very_long_label_keeps_a_fixed_column_that_wraps(self):
        html = en.kv_rows([("A label that is far too long to sit on one line", "x")], label_width=150)
        self.assertIn('width="150"', html)
        self.assertNotIn("white-space:nowrap", html)

    def test_empty_values_are_left_out(self):
        self.assertEqual(en.kv_rows([("A", ""), ("B", None)]), "")
        self.assertEqual(en.kv_rows([("A", ""), ("B", "x")]).count("<tr"), 1)


class TestRunHealth(Patched):
    """The recipes catch their errors with an error handler, so Workato calls every job succeeded. The error log (job ids)
    says which recent runs really hit an error; the tiles, the signal and the job card use that."""

    def items(self, n=10, started=None, **status):
        out = [{"id": JOB, "status": "pending"}] + [{"id": "j-r{}".format(i), "status": status.get("api", "succeeded")} for i in range(1, n)]
        for item in out:
            if started:
                item["started_at"] = started
        return {"items": out}

    def run_full(self, rows=None, jobs=None, **extra):
        fake = FakeHttp(rows=rows or [], jobs=jobs if jobs is not None else self.items())
        return self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", detail="full", log_row="no", **extra), fake)[0]

    def test_a_job_with_a_logged_error_is_marked_although_workato_says_succeeded(self):
        out = self.run_full([row(2, job="j-r2"), row(4, job="j-r5")])
        self.assertEqual((out["recent_jobs_checked"], out["recent_jobs_failed"]), (10, 3))      # j-r2, j-r5 and this run
        self.assertIn("Runs with errors", out["html"])
        self.assertIn(">3/10<", out["html"])
        self.assertIn("an error was logged for this run", out["html"])                          # the square's hover text
        self.assertIn("3 with an error · 7 clean", out["html"])

    def test_the_original_job_of_a_retry_counts_too(self):
        out = self.run_full([row(2, job="j-retry", master="j-r3")])
        self.assertEqual(out["recent_jobs_failed"], 2)                                          # j-r3 (the master) and this run

    def test_a_clean_recipe_says_only_this_run_failed(self):
        out = self.run_full([])
        self.assertIn(">1/10<", out["html"])
        self.assertIn("only this one", out["html"])
        self.assertTrue(any("Otherwise healthy: 9 of the last 10 runs ran clean" in sig for sig in out["signals"]), out["signals"])

    def test_many_runs_with_errors_is_a_warning_signal(self):
        out = self.run_full([row(d, job="j-r{}".format(d)) for d in range(1, 5)])
        self.assertEqual(out["recent_jobs_failed"], 5)
        self.assertTrue(any("5 of the last 10 runs" in sig and "error handler" in sig for sig in out["signals"]), out["signals"])
        self.assertFalse(any("Otherwise healthy" in sig for sig in out["signals"]))

    def test_no_job_ids_means_nothing_is_marked_and_there_is_no_tile(self):
        out = self.run_full([row(2, job="j-r2")], jobs={"items": [{"status": "succeeded"}] * 9 + [{"status": "failed"}]})
        self.assertEqual((out["recent_jobs_checked"], out["recent_jobs_failed"]), (10, 1))      # Workato's own status
        self.assertNotIn("Runs with errors", out["html"])
        self.assertIn("counts handled errors as successes", out["html"])                        # said on the job card
        self.assertFalse(any("Otherwise healthy" in sig for sig in out["signals"]))

    def test_without_the_error_log_there_is_no_tile(self):
        out = self.run_full([row(2, job="j-r2")], history="no")
        self.assertNotIn("Runs with errors", out["html"])

    def test_jobs_older_than_the_log_window_are_not_judged(self):
        old = {"items": [{"id": JOB, "status": "pending"}, {"id": "j-r1", "status": "succeeded"},
                         {"id": "j-old", "status": "succeeded", "started_at": "2026-05-01T10:00:00-08:00"}]}
        out = self.run_full([row(2, job="j-r1")], jobs=old)
        self.assertIn(">2/2<", out["html"])                                                      # j-old is left out of both numbers
        self.assertIn("older than the 90 days of the error log", out["html"])

    def test_workato_failed_jobs_still_count(self):
        out = self.run_full([], jobs=self.items(api="failed"))
        self.assertEqual(out["recent_jobs_failed"], 10)
        self.assertIn("failed in Workato", out["html"])

    def test_retries_is_always_shown_even_when_zero(self):
        out = self.run_full([], retry_count="0")
        self.assertIn("Retries", out["html"])
        at = out["html"].index(">Retries<")
        self.assertIn(">0<", out["html"][at:at + 400])
        self.assertIn("before this alert", out["html"][at:at + 500])

    def test_retries_come_from_the_job_when_the_caller_did_not_pass_them(self):
        job = {"status": "pending", "master_job_id": JOB, "is_repeat": False, "started_at": "2026-11-19T09:10:00-08:00",
               "lines": [{"recipe_line_number": 12, "adapter_name": "salesforce", "adapter_operation": "upsert_sobject",
                          "output": {"error": {"type": "RequestError", "message": "boom", "retry_count": 4}}}]}
        fake = FakeHttp(job=job, jobs=self.items())
        out = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", detail="full", log_row="no"), fake)[0]
        at = out["html"].index(">Retries<")
        self.assertIn(">4<", out["html"][at:at + 400])

    def test_failed_at_is_left_out_while_where_it_broke_shows_it_and_back_when_it_does_not(self):
        with_flow = self.run_full([])
        self.assertNotIn(">Failed at<", with_flow["html"].split("Technical details")[0])        # the details still list it
        no_flow = self.run_full([], hide_sections="flow")
        self.assertIn(">Failed at<", no_flow["html"].split("Technical details")[0])

    def test_retry_success_is_how_often_a_retry_held(self):
        rows = [row(d, job="j-a{}".format(d), status="Reprocessed") for d in (2, 3, 4)] + [row(5, job="j-b", status="Failed Again")]
        out = self.run_full(rows)
        self.assertIn(">Retry success<", out["html"])
        self.assertIn(">75%<", out["html"])
        self.assertIn("3 of 4 retried", out["html"])

    def test_no_retry_history_means_no_retry_success_tile(self):
        self.assertNotIn("Retry success", self.run_full([row(2, job="j-r2")])["html"])

    def test_the_job_card_says_why_a_succeeded_job_had_an_error(self):
        fake = FakeHttp(job={"status": "succeeded", "master_job_id": JOB, "is_repeat": False,
                             "started_at": "2026-11-19T09:10:00-08:00", "lines": []}, jobs=self.items())
        html = self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", detail="full", log_row="no"), fake)[0]["html"]
        self.assertIn("the error handler caught the error, so Workato counts it a success", html)

    def test_four_tiles_at_most_and_the_run_health_ones_win_over_the_rest(self):
        rows = [row(d, job="j-r{}".format(d)) for d in range(2, 5)]
        out = self.run_main(sample(workato_api_token="t", ai="no", ai_reprocess="no", detail="full", hide_sections="history", log_row="no", retry_count="1"),
                            FakeHttp(rows=rows, jobs=self.items()))[0]
        labels = re.findall(r"text-transform:uppercase;color:[^>]*>([A-Za-z ]+)</div><div style=\"margin-top:1px\">", out["html"])
        self.assertLessEqual(len(labels), en.TILE_LIMIT)
        self.assertIn("Retries", labels)
        self.assertIn("Runs with errors", labels)


class TestLogRow(Patched):
    """The step writes the error log row itself: an upsert keyed on Master Job ID, like the old recipe's two upserts."""

    def call(self, fake=None, **extra):
        return self.run_main(simple(workato_api_token="t", ai="no", ai_reprocess="no", **extra), fake or FakeHttp())

    def lookups(self, fake):
        return [c for c in fake.urls("data-tables") if c[2] and "Master Job ID" in (c[2].get("where") or {})]

    def test_a_new_error_is_inserted(self):
        out, fake = self.call()
        self.assertEqual((out["row_logged"], out["row_action"], out["row_record_id"], out["row_error"]),
                         (True, "inserted", "rec-1", ""))
        method, _, doc = fake.writes[0]
        self.assertEqual(method, "POST")
        self.assertEqual((doc["Master Job ID"], doc["Job Id"], doc["Recipie Id"], doc["Status"], doc["Date"]),
                         (JOB, JOB, RECIPE_ID, "Notified", "2026-11-19"))
        self.assertEqual((doc["Reprocess_Flag"], doc["Reprocess Count"], doc["Recipe Name"]),
                         (False, 0, "Lead Sync - RealTime"))
        post = [c for c in fake.urls("data-tables") if c[0] == "POST" and c[1].endswith("/records")][0]
        self.assertEqual(post[2], {"document": doc})                       # the body is {"document": {...}}
        self.assertEqual(post[3]["Authorization"], "Bearer t")

    def test_only_columns_that_have_a_value_are_written(self):
        _, fake = self.call()
        doc = fake.writes[0][2]
        self.assertNotIn("Frequency", doc)                                  # no frequency, no error limit, no file
        self.assertNotIn("Error Limit", doc)
        self.assertNotIn("Error File Path", doc)
        self.assertLessEqual(set(doc), {column for _, column in en.TABLE_ROW_KEYS})

    def test_the_lookup_is_by_master_job_id(self):
        _, fake = self.call()
        found = self.lookups(fake)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][2]["where"], {"Master Job ID": {"$eq": JOB}})
        self.assertEqual(found[0][2]["limit"], 1)

    def test_a_deferred_call_is_logged_as_created_although_no_email_is_built(self):
        out, fake = self.call(frequency=7)
        self.assertEqual((out["html"], out["send_email"], out["row_action"]), ("", False, "inserted"))
        doc = fake.writes[0][2]
        self.assertEqual((doc["Status"], doc["Frequency"]), ("Created", 7))

    def test_a_job_that_fails_again_updates_its_row_and_keeps_its_count(self):
        stored = {"rec-9": {"Master Job ID": JOB, "Status": "Notified", "Reprocess Count": 1, "Job Id": "j-old"}}
        out, fake = self.call(FakeHttp(stored=stored), is_Repeated=True)
        method, rid, doc = fake.writes[0]
        self.assertEqual((method, rid), ("PUT", "rec-9"))
        self.assertEqual((out["row_action"], out["row_record_id"]), ("updated", "rec-9"))
        self.assertEqual(doc["Status"], "Failed Again")
        self.assertNotIn("Reprocess Count", doc)                            # skip: the stored count stays
        self.assertEqual(fake.stored["rec-9"]["Reprocess Count"], 1)
        put = [c for c in fake.urls("data-tables") if c[0] == "PUT"][0]
        self.assertTrue(put[1].endswith("/records/rec-9"), put[1])
        self.assertEqual(len(fake.stored), 1)                               # no second row

    def test_a_new_master_job_adds_a_row_next_to_the_others(self):
        stored = {"rec-9": {"Master Job ID": "j-another-job", "Status": "Notified"}}
        out, fake = self.call(FakeHttp(stored=stored))
        self.assertEqual(out["row_action"], "inserted")
        self.assertEqual(len(fake.stored), 2)

    def test_a_failed_write_never_stops_the_email(self):
        out, fake = self.call(FakeHttp(fail=["/records"]))
        self.assertEqual((out["row_logged"], out["row_action"]), (False, "failed"))
        self.assertIn("boom", out["row_error"])
        self.assertTrue([w for w in out["warnings"] if w.startswith("row not logged")])
        self.assertTrue(out["ok"])
        self.assertIn("Lead Sync - RealTime", out["html"])
        posts = [c for c in fake.urls("data-tables") if c[0] == "POST" and c[1].endswith("/records")]
        self.assertEqual(len(posts), 1)                                     # a 500 on a create is not repeated: no double rows

    def test_a_busy_table_is_asked_once_more(self):
        out, fake = self.call(BusyOnceHttp())
        self.assertEqual(out["row_action"], "inserted")
        posts = [c for c in fake.urls("data-tables") if c[0] == "POST" and c[1].endswith("/records")]
        self.assertEqual(len(posts), 2)
        self.assertEqual(len(fake.writes), 1)

    def test_log_row_no_writes_nothing(self):
        out, fake = self.call(log_row="no")
        self.assertEqual((fake.writes, self.lookups(fake)), ([], []))
        self.assertEqual((out["row_logged"], out["row_action"], out["row_error"]), (False, "", ""))
        self.assertTrue(out["table_row"])                                   # the row is still returned

    def test_nothing_is_written_without_a_token(self):
        out = en.main(simple(ai="no", ai_reprocess="no"))
        self.assertEqual(out["row_action"], "")
        self.assertIn("row not logged: no workato_api_token", out["warnings"])

    def test_a_test_run_with_history_rows_json_writes_nothing(self):
        out, fake = self.call(history_rows_json=json.dumps([row(1)]))
        self.assertEqual((fake.writes, out["row_action"]), ([], ""))
        self.assertTrue([w for w in out["warnings"] if "test run" in w])

    def test_the_row_is_written_before_the_email_is_built(self):
        fake = FakeHttp()
        seen = []
        original = en.render_new

        def spy(ctx, max_rows):
            seen.append(len(fake.writes))
            return original(ctx, max_rows)
        en.render_new = spy
        try:
            self.call(fake)
        finally:
            en.render_new = original
        self.assertEqual(seen, [1])

    def test_a_crash_while_building_the_email_still_leaves_one_logged_row(self):
        fake = FakeHttp()
        original = en.render_new

        def boom(ctx, max_rows):
            raise RuntimeError("render broke")
        en.render_new = boom
        try:
            out, _ = self.call(fake)
        finally:
            en.render_new = original
        self.assertEqual(out["look_used"], "old")                           # the fallback email
        self.assertEqual((out["row_action"], len(fake.writes)), ("inserted", 1))   # logged once, not twice

    def test_configured_column_names_are_used(self):
        _, fake = self.call(config_json=json.dumps({"table_columns": {"recipe_id": "Recipe ID"}}))
        doc = fake.writes[0][2]
        self.assertEqual(doc["Recipe ID"], RECIPE_ID)
        self.assertNotIn("Recipie Id", doc)

    def test_decode_records_reads_the_arrays_of_a_query_and_the_object_of_a_write(self):
        query = {"schema": [[{"name": "$record_id"}, {"name": "$created_at"}], [{"name": "Status"}, {"name": "Job Id"}]],
                 "data": [[["abc-1", "t"], ["Created", "j-1"]]]}
        self.assertEqual(en.decode_records(query), [("abc-1", {"Status": "Created", "Job Id": "j-1"})])
        write = {"data": {"record_id": "abc-2", "document": [{"field_name": "Status", "value": "Notified"}]}}
        self.assertEqual(en.decode_records(write), [("abc-2", {"Status": "Notified"})])
        self.assertEqual(en.decode_records({"data": []}), [])
        self.assertEqual(en.decode_records(None), [])

    def test_the_schemas_know_the_switch_and_the_outputs(self):
        def names(file):
            with open(os.path.join(HERE, file), encoding="utf-8") as handle:
                return {f["name"] for f in json.load(handle)}
        inputs, outputs = names("error_notification_input_schema.json"), names("error_notification_output_schema.json")
        self.assertIn("log_row", inputs)
        self.assertLessEqual({"row_logged", "row_action", "row_record_id", "row_error"}, outputs)


class TestNeverFails(unittest.TestCase):
    def test_bad_inputs_still_give_an_email(self):
        for bad in ({}, None, {"dataArray": "not json", "column1Width": "wide", "priority": 7, "error_details": {"a": 1}},
                    {"config_json": "{not json", "look": "fancy", "timezone": "Mars/Base", "now": "yesterday"},
                    {"error_details": "x" * 50000, "max_error_chars": 200}):
            out = en.main(bad)
            self.assertTrue(out["ok"], bad)
            self.assertTrue(out["html"].strip(), bad)
            self.assertTrue(out["send_email"], bad)

    def test_a_crash_falls_back_to_the_old_look(self):
        original = en.render_new
        en.render_new = lambda ctx, rows: 1 / 0
        try:
            out = en.main(sample())
        finally:
            en.render_new = original
        self.assertEqual(out["look_used"], "old")
        self.assertIn("ZeroDivisionError", out["error"])
        self.assertTrue(out["table_row"])

    def test_pacific_time_without_zoneinfo(self):
        tz = en.PACIFIC
        summer = en.parse_dt("2026-07-01T12:00:00Z", tz)
        winter = en.parse_dt("2026-11-19T17:11:00Z", tz)
        self.assertEqual((summer.hour, summer.tzname()), (5, "PDT"))
        self.assertEqual((winter.hour, winter.tzname()), (9, "PST"))


class TestCardWidth(Patched):
    def html(self, **extra):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", **extra), FakeHttp())
        return out["html"]

    def five(self):
        return dict(column1Name="A", column2Name="B", column3Name="C", column4Name="D", column5Name="E",
                    dataArray=[{"value1": "1", "value2": "2", "value3": "3", "value4": "4", "value5": "5"}])

    def test_three_columns_keep_the_usual_width(self):
        self.assertIn("max-width:800px", self.html())

    def test_more_columns_widen_the_card(self):
        self.assertIn("max-width:1040px", self.html(**self.five()))
        four = self.five()
        for k in ("column5Name",):
            four.pop(k)
        self.assertIn("max-width:920px", self.html(**four))

    def test_an_explicit_width_wins(self):
        self.assertIn("max-width:700px", self.html(max_width=700, **self.five()))
        self.assertIn("max-width:480px", self.html(max_width=300))          # never narrower than 480

    def test_no_table_no_extra_width(self):
        self.assertIn("max-width:800px", self.html(dataArray=[], column4Name="D", column5Name="E"))

    def test_the_columns_keep_a_minimum_width_and_the_table_scrolls(self):
        html = self.html(**self.five())
        self.assertIn("overflow-x:auto", html)
        self.assertRegex(html, r"min-width:(90|150|220)px")
        data = sample(ai="no", ai_reprocess="no")
        out, _ = self.run_main(data, FakeHttp())
        self.assertIn("min-width:150px", out["html"])                       # an id column
        self.assertIn("min-width:220px", out["html"])                       # the error text column


class TestAlertJson(Patched):
    """alert_json: the facts the error_slack step turns into a Slack message. Plain data; never in the way of the email."""

    def test_it_is_plain_json_with_what_the_slack_step_reads(self):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no"))
        facts = json.loads(out["alert_json"])
        self.assertEqual((facts["recipe_name"], facts["sev"]["label"], facts["failing"]), (SAMPLE["recipe_name"], "High", "target"))
        self.assertEqual(len(facts["rows"]), 4)
        self.assertEqual(facts["retry"]["head"], "Will not auto retry")
        self.assertNotIn("<", facts["headline"])

    def test_reprocess_via_slack_is_true_unless_set_false(self):
        # user, 2026-12-01: "reprocess via slack ... true by default, making it false wont show the reprocess button"
        for given, expected in ((None, True), ("", True), (True, True), ("true", True), (False, False), ("false", False), ("no", False)):
            data = sample(ai="no", ai_reprocess="no")
            if given is not None:
                data["reprocess_via_slack"] = given
            out, _ = self.run_main(data)
            self.assertIs(json.loads(out["alert_json"])["reprocess_via_slack"], expected, given)
        self.assertIn("reprocess_via_slack", en.INPUT_NAMES)

    def test_a_deferred_call_only_says_it_was_deferred(self):
        # user, 2026-12-02: "if frequency and threshold is set, no Slack alert". An empty alert_json made the Slack step post its
        # bare fallback alert, so a deferred call hands on a marker that only says it was deferred (no alert, no Jira).
        for extra in ({"frequency": 7}, {"error_limit": 50}, {"frequency": 2, "error_limit": 50}):
            out, _ = self.run_main(sample(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="true", jira_ticket_via_slack="true", **extra))
            facts = json.loads(out["alert_json"])
            self.assertEqual((facts["deferred"], facts["send_email"], out["look_used"], out["html"]), (True, False, "log_only", ""), extra)
            self.assertNotIn("jira", facts)
            self.assertEqual((out["jira_button"], out["jira_create"], out["jira_summary"]), (False, False, ""), extra)

    def test_a_failure_building_it_never_touches_the_email(self):
        original = en.alert_facts
        en.alert_facts = lambda ctx: 1 / 0
        try:
            out, _ = self.run_main(sample(ai="no", ai_reprocess="no"))
        finally:
            en.alert_facts = original
        self.assertTrue(out["ok"] and out["html"])
        self.assertEqual(out["alert_json"], "")
        self.assertTrue(any("alert_json not built" in w for w in out["warnings"]))

    def test_the_email_is_the_same_as_before(self):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no"))
        self.assertIn("max-width:800px", out["html"])


PULSE_ERROR = ("Error Occurred while processing Customer Pulse Records from EDS to Salesforce Enterprise Org "
               "Total Processed Records : 10332 Records Failed: 57")


class TestCalm(Patched):
    """look = calm, the default since 2.1.0 (two reviews of the 27 Nov 2026 Customer Pulse alert): the failure as the
    headline, the real error, one line of counts, retry / owner / next step and the job button first; the rest below; three
    colour families on light surfaces; no emoji, pills, banners or hover effects."""
    HEADLINE = "57 Customer Pulse records failed to sync to SFDC Enterprise"

    def pulse(self, **extra):
        with open(os.path.join(HERE, "testdata", "customer_pulse_input.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        data.update(ai="on", ai_reprocess="no", look="calm")    # no key: the playbook write-up
        data.update(extra)
        return data

    def history(self, *days):
        return json.dumps([row(d, message=PULSE_ERROR, recipe_id="72781561", recipe="Salesforce - EDS to SFDC Customer "
                               "Pulse Data - Function", job="j-old{}".format(d)) for d in days])

    def test_new_is_the_default_and_calm_is_one_input_away(self):
        data = dict(SAMPLE, ai="no", ai_reprocess="no")                                   # no look given
        self.assertEqual(en.main(data)["look_used"], "new")
        for look, used in (("new", "new"), ("detailed", "new"), ("old", "old"), ("calm", "calm"), ("CALM", "calm")):
            self.assertEqual(en.main(dict(data, look=look))["look_used"], used, look)
        odd = en.main(dict(data, look="fancy"))
        self.assertEqual(odd["look_used"], "new")
        self.assertTrue(any("not new, calm or old" in w for w in odd["warnings"]))

    def test_the_failure_is_the_headline_and_the_recipe_sits_under_it(self):
        out = en.main(self.pulse())
        html = out["html"]
        self.assertIn(">{}</h1>".format(self.HEADLINE), html)
        self.assertLess(html.index("</h1>"), html.index("Salesforce - EDS to SFDC Customer Pulse Data - Function"))
        self.assertIn("The run completed with record errors: 57 of 9,894 records did not reach SFDC Enterprise.", html)
        self.assertEqual(out["subject"], "[PROD][Action required] " + self.HEADLINE)
        self.assertTrue(out["preheader"].startswith("57 of 9,894 records failed · DUPLICATE_VALUE · will not retry"))

    def test_the_counts_are_said_once_with_attempted_and_no_success_badge(self):
        html = en.main(self.pulse())["html"]
        self.assertIn("9,894 attempted · 9,837 succeeded · ", html)
        self.assertEqual(html.count("9,837"), 1)
        self.assertNotIn("99.42", html)
        self.assertEqual(html.count("PRODUCTION"), 1)

    def test_the_real_error_comes_from_the_error_file_with_its_scope_and_meaning(self):
        html = en.main(self.pulse())["html"]
        self.assertIn("DUPLICATE_VALUE", html)
        self.assertIn("2× in the error file", html)
        self.assertIn("REQUIRED_FIELD_MISSING", html)
        self.assertIn(en.CODE_MEANINGS["DUPLICATE_VALUE"], html)
        self.assertIn("duplicate value found: Enterprise_Contract_ID__c duplicates value on record with id: "
                      "a0Xxx0000000001AAA</span>", html)                                # no code repeated, no ':--'
        # the recipe's own wrapper message is not the highlight any more: it sits in the technical details
        self.assertGreater(html.index("Error Occurred while processing"), html.index("Technical details"))

    def test_a_value_column_in_the_error_file_is_not_an_error_code(self):
        html = en.main(self.pulse(file_content="Id,Stage__c\n1,CLOSED_WON\n2,NOT_STARTED\n"))["html"]
        self.assertNotIn("CLOSED_WON", html)
        self.assertIn("This message does not say why. Each record's own error is in the failed records.", html)
        self.assertLess(html.index("Error Occurred while processing"), html.index("View failed job"))

    def test_codes_from_the_failed_rows_say_their_scope_and_the_table_comes_later(self):
        html = en.main(sample(look="calm", ai="on", ai_reprocess="no"))["html"]
        self.assertIn("4 UOL Application records failed to sync to SFDC Services", html)
        self.assertIn("4 of the failed records", html)
        self.assertIn("Common causes of duplicate record", html)          # the rows' own kind of error
        self.assertGreater(html.index("Failed records (4)"), html.index("View failed job"))
        self.assertIn("(×2)", html)

    def test_the_first_screen_comes_first_and_the_rest_below(self):
        out = en.main(self.pulse(history_rows_json=self.history(1, 2, 3)))
        html = out["html"]
        order = ["</h1>", ">Error</div>", " attempted", "Auto retry", "Next step:", "View failed job", "Failed records</a>",
                 "History:", "Common causes", "Technical details", "error_v2 " + en.VERSION]
        positions = [html.index(x) for x in order]
        self.assertEqual(positions, sorted(positions), order)
        self.assertEqual(out["sections_rendered"], ["hero", "error", "actions", "history", "story", "details"])

    def test_history_is_one_sentence_with_its_scope(self):
        html = en.main(self.pulse(history_rows_json=self.history(1, 2, 3, 40), now=NOW))["html"]    # row() counts back from 19 Nov
        self.assertIn("This recipe logged this kind of error 4 times in the last 7 days and 5 times in the last 90 days, "
                      "both counting this one. First logged on 10 Oct.", html)
        first = en.main(self.pulse(history_rows_json="[]"))["html"]
        self.assertIn("First time this kind of error has been logged for this recipe in the last 90 days.", first)

    def test_three_colour_families_on_light_surfaces(self):
        for data in (self.pulse(), sample(look="calm", ai="no", ai_reprocess="no"), simple(look="calm", ai="no", ai_reprocess="no")):
            html = en.main(data)["html"]
            colours = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}\b", html)}
            self.assertLessEqual(colours, {c.upper() for c in en.CALM_COLORS}, data.get("recipe_name"))

    def test_no_emoji_pills_banner_hover_or_confidence_label(self):
        out, _ = self.run_main(self.pulse(workato_api_token="t", azure_api_key="k", ai="yes"),
                               FakeHttp(azure=dict(AZURE_YES, reprocessable="no")))
        html = out["html"]
        self.assertIsNone(re.search("[\U0001F300-\U0001FAFF☀-➿]", html))
        for gone in ("hv-", ":hover", "box-shadow", "999px", "Error alert", "FAILED HERE", "confidence", "high", "Azure"):
            self.assertNotIn(gone, html, gone)

    def test_the_ai_cause_is_labelled_as_a_guess_and_comes_after_the_facts(self):
        ai = dict(AZURE_YES, reprocessable="no", likely_causes=["Duplicate external IDs in the source", "Something else"],
                  next_steps=["Check the error file", "Check Salesforce", "Fix the source", "A fourth step"])
        out, _ = self.run_main(self.pulse(workato_api_token="t", azure_api_key="k", ai="yes", ai_reprocess="yes"), FakeHttp(azure=ai))
        html = out["html"]
        self.assertIn("Suggested cause · from AI, not verified", html)
        self.assertIn("Duplicate external IDs in the source", html)
        self.assertNotIn("Something else", html)                           # one suggested cause, not a list of maybes
        self.assertNotIn("A fourth step", html)                            # three checks at most
        self.assertGreater(html.index("Suggested cause"), html.index("View failed job"))
        self.assertIn("a re-run would not fix it (AI)", html)
        self.assertIn("Suggested cause · from AI, not verified:", out["text_body"])

    def test_owner_impact_and_name_only_when_someone_said_so(self):
        plain_html = en.main(self.pulse())["html"]
        self.assertNotIn(">Owner<", plain_html)
        self.assertNotIn(">Impact<", plain_html)
        given = en.main(self.pulse(owner="IT Integration Solutions", respond_within="1 business day",
                                   business_impact="Renewal dashboards miss these contracts."))
        self.assertIn("IT Integration Solutions · respond within 1 business day", given["html"])
        self.assertIn("Renewal dashboards miss these contracts.", given["html"])
        self.assertIn("owner: IT Integration Solutions", given["preheader"])
        config = json.dumps({"recipes": {"72781561": {"owner": "Data team", "impact": "Dashboards"}}})
        by_id = en.main(self.pulse(config_json=config))["html"]
        self.assertIn("Data team", by_id)
        self.assertIn("Dashboards", by_id)
        self.assertNotIn("Abhinav", by_id)

    def test_a_single_error_names_the_step_once_and_its_file_is_an_error_file(self):
        out = en.main(simple(look="calm", ai="no", ai_reprocess="no", error_file_url="https://f.example/x.csv"))
        html = out["html"]
        self.assertIn(">Lead Sync - RealTime failed: authentication / connection</h1>", html)
        self.assertEqual(html.count("Line 12 · Salesforce › upsert_sobject"), 1)
        self.assertIn(">Error file</a>", html)
        self.assertNotIn(">Failed records</a>", html)
        self.assertIn("Salesforce connection is broken. Please refresh", html)
        self.assertIn("Next step:</b> Reconnect", html)

    def test_retry_states_have_their_own_subject(self):
        queued, _ = self.run_main(simple(look="calm", workato_api_token="t", azure_api_key="k", ai="yes",
                                         email_when_reprocessable="yes", always_render="yes"),
                                  FakeHttp(azure=AZURE_YES))
        if queued["html"]:
            self.assertIn("[Retrying]", queued["subject"])
        again = en.main(simple(look="calm", ai="no", ai_reprocess="no", is_Repeated=True))
        self.assertIn("[Retry failed]", again["subject"])
        self.assertIn("Will not retry again", again["html"])

    def test_a_custom_subject_format_still_wins(self):
        out = en.main(self.pulse(subject_format="{ENV} | {state} | {headline} | {owner}", owner="Data team"))
        self.assertEqual(out["subject"], "PROD | Action required | {} | Data team".format(self.HEADLINE))
        blank_env = en.main(self.pulse(env=""))
        self.assertTrue(blank_env["subject"].startswith("[Action required] 57 Customer"), blank_env["subject"])

    def test_the_slack_step_gets_the_same_subject_as_before(self):
        calm = json.loads(en.main(self.pulse())["alert_json"])
        new = json.loads(en.main(self.pulse(look="new", hero_layout="pills", palette="severity"))["alert_json"])
        self.assertEqual(calm["subject"], new["subject"])
        self.assertEqual(calm["headline"], new["headline"])

    def test_parts_can_be_hidden(self):
        out = en.main(self.pulse(hide_sections="story, details, history"))
        self.assertEqual(out["sections_rendered"], ["hero", "error", "actions"])
        self.assertNotIn("Technical details", out["html"])
        self.assertIn(self.HEADLINE, out["html"])

    def test_workato_status_only_once_the_job_has_ended(self):
        running, _ = self.run_main(self.pulse(workato_api_token="t"), FakeHttp())          # the fake job is pending
        self.assertNotIn("Workato status", running["html"])
        done, _ = self.run_main(self.pulse(workato_api_token="t"), FakeHttp(job={
            "status": "succeeded", "master_job_id": "j-AcT89tC8-ckGTMf-CD", "is_repeat": False, "lines": []}))
        self.assertIn("the recipe&#x27;s error handler caught the error", done["html"])

    def test_the_text_body_follows_the_same_order(self):
        text = en.main(self.pulse(history_rows_json=self.history(1)))["text_body"]
        lines = text.splitlines()
        self.assertEqual(lines[0], "PRODUCTION · Partial batch failure · Critical priority")
        self.assertEqual(lines[1], self.HEADLINE)
        order = ["Error: DUPLICATE_VALUE", "Records: 9,894 attempted", "Auto retry:", "Next step:", "View failed job: https",
                 "History:", "Technical details"]
        positions = [text.index(x) for x in order]
        self.assertEqual(positions, sorted(positions))

    def test_a_crash_in_the_calm_look_still_sends_the_old_one(self):
        original = en.render_calm
        en.render_calm = lambda ctx, rows: 1 / 0
        try:
            out = en.main(self.pulse())
        finally:
            en.render_calm = original
        self.assertEqual(out["look_used"], "old")
        self.assertTrue(out["ok"] and out["html"])

    def test_the_card_is_640_and_widens_for_a_wide_table(self):
        self.assertIn("max-width:640px", en.main(self.pulse())["html"])
        five = sample(look="calm", ai="no", ai_reprocess="no", column4Name="A", column5Name="B",
                      dataArray=[dict(r, value4="x", value5="y") for r in SAMPLE["dataArray"]])
        self.assertIn("max-width:880px", en.main(five)["html"])


# The 2.1 layout as it was until 2026-12-14 (pills after the records, blue palette, flow boxes, buttons last, every tile).
LAYOUT_2_1 = {"palette": "blue", "glance": "below", "flow_layout": "boxes", "section_order": "old", "trim_repeats": "no"}


class TestErrorFirst(Patched):
    """The new look's 2.1 defaults (user, 2026-11-28): the main error is the title, larger, with its codes above it; the
    recipe name under it in quieter grey; the pills later ("At a glance", after the error and the failed records); only
    Coursera blue, light blue and grey (palette = blue). hero_layout = pills and palette = severity bring back 2.0.
    Since 2026-12-14 these are switches (LAYOUT_2_1); TestGlanceTop and the classes after it cover today's defaults."""

    def data(self, **extra):
        data = copy.deepcopy(SAMPLE)
        data.update(ai="no", ai_reprocess="no", **LAYOUT_2_1)
        data.update(extra)
        return data

    def test_the_main_error_is_a_card_first_and_the_recipe_is_quiet_context_under_it(self):
        html = en.main(self.data())["html"]
        title = "Error Occred while processing UOL Application records from S3 Bucket to Salesforce Services"
        match = re.search(r'<div class="emsg" style="font:600 17px[^"]*">([^<]*)</div>', html)
        self.assertEqual(match.group(1), title)
        card = html.index("Error message</span>")                                     # the "!" badge and its label
        self.assertLess(card, match.start())
        self.assertIn("border-left:5px solid #0056D2", html)                          # the thick bar down the left
        recipe = html.index("Recipe: " + SAMPLE["recipe_name"])
        self.assertGreater(recipe, match.start())
        self.assertIn("color:#64748B;word-break:break-word\">Recipe: ", html)          # grey, smaller (14px)
        self.assertLess(html.index("DUPLICATE_VALUE"), match.start())                 # the code sits above the message

    def test_ids_and_codes_in_the_message_are_tagged(self):
        error = "No record found for SFDC CMO Id: a0kPJ00000QcBWXYA3 & job j-AcT89tC8-ckGTMf-CD (FIELD_INTEGRITY_EXCEPTION)"
        html = en.main(simple(look="", hero_layout="", palette="", ai="no", ai_reprocess="no", error_details=error))["html"]
        for token in ("a0kPJ00000QcBWXYA3", "j-AcT89tC8-ckGTMf-CD", "FIELD_INTEGRITY_EXCEPTION"):
            self.assertRegex(html, r'white-space:nowrap">' + re.escape(token) + "</span>", token)
        self.assertNotRegex(html, r'white-space:nowrap">Content</span>')

    def test_a_long_message_is_cut_at_a_word(self):
        self.assertEqual(en.clip_words("Strategy in Fintech (2 hours maximum)", 33), "Strategy in Fintech (2 hours…")
        self.assertEqual(en.clip_words("short", 33), "short")

    def test_the_pills_come_after_the_error_and_the_failed_records(self):
        out = en.main(self.data())
        html = out["html"]
        self.assertEqual(out["sections_rendered"][:3], ["hero", "records", "status"])
        for pill_text in ("High priority", "Will not auto retry", "Duplicate record", "% succeeded"):
            self.assertGreater(html.index(pill_text), html.index("Application Primary Id"), pill_text)   # after the table
        self.assertIn("At a glance", html)
        self.assertLess(html.index("At a glance"), html.index('class="hv-btn"'))

    def test_the_facts_sit_in_the_same_card_and_the_message_is_said_once(self):
        html = en.main(self.data())["html"]
        self.assertEqual(html.count("Error Occred while processing UOL Application records"), 1)
        self.assertNotIn("Error details", html)                                       # no second box
        card_end = html.index("</td></tr></table>", html.index("Error message</span>"))
        for fact in ("35,909", "750VN000018VrEFYA0", "Records Failed"):
            self.assertLess(html.index(fact), card_end, fact)

    def test_a_one_line_error_needs_no_box_and_a_long_one_is_shown_whole_below(self):
        short = en.main(simple(look="", hero_layout="", palette="", ai="no", ai_reprocess="no"))
        self.assertIn(">Salesforce connection is broken. Please refresh</div>", short["html"])
        self.assertNotIn("error", short["sections_rendered"])
        long_error = "Upstream said no. " * 40
        out = en.main(simple(look="", hero_layout="", palette="", ai="no", ai_reprocess="no", error_details=long_error))
        self.assertIn("Full error message", out["html"])
        self.assertIn("error", out["sections_rendered"])
        title = re.search(r'<div class="emsg"[^>]*>([^<]*)</div>', out["html"]).group(1)
        self.assertLessEqual(len(title), en.MAIN_ERROR_CHARS)
        self.assertTrue(title.endswith("…") and title[:-1].split()[-1] in ("Upstream", "said", "no."), title[-20:])

    def test_only_coursera_blue_light_blue_and_grey(self):
        for data in (self.data(), self.data(priority="Critical", env="dev"), simple(look="", hero_layout="", palette="blue", ai="no", ai_reprocess="no"),
                     self.data(is_Repeated=True, priority="Low")):
            html = en.main(data)["html"]
            self.assertEqual(html.count("#DC2626"), 2)             # the banner's cross and "Error alert" stay red
            for colour in set(re.findall(r"#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])", html.replace("#DC2626", ""))):
                r, g, b = (int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
                hue, _, sat = en.colorsys.rgb_to_hls(r, g, b)
                self.assertTrue(sat < 0.12 or 190 <= hue * 360 <= 250, (colour, data.get("priority")))

    def test_severity_and_pills_bring_back_the_2_0_look(self):
        html = en.main(self.data(palette="severity", hero_layout="pills"))["html"]
        self.assertIn("#EA580C", html)                                            # High = orange, as in 2.0
        title = ">{}</div>".format(SAMPLE["recipe_name"])                          # the recipe name as the title
        self.assertLess(html.index("High priority"), html.index(title))
        self.assertNotIn("At a glance", html)
        self.assertIn("#EA580C", en.main(self.data(palette="severity"))["html"])  # the palette alone
        old_name = en.main(self.data(hero_layout="new"))["html"]                  # 2.0 called the pills header "new"
        self.assertLess(old_name.index("High priority"), old_name.index(title))

    def test_bad_values_fall_back_with_a_warning(self):
        out = en.main(self.data(hero_layout="sideways", palette="rainbow"))
        self.assertTrue(any("not error, pills or classic" in w for w in out["warnings"]))
        self.assertTrue(any("not mild, blue or severity" in w for w in out["warnings"]))
        self.assertIn('class="emsg" style="font:600 17px', out["html"])

    def test_the_reference_is_not_taken_for_a_colour(self):
        self.assertEqual(en.blue_palette("ref #e30fd65b and #DC2626"), "ref #e30fd65b and #0056D2")
        self.assertEqual(en.blue_shade("#15803D"), "#475569")                    # green text -> slate
        self.assertEqual(en.blue_shade("#FEF2F2"), "#EEF4FF")                    # pale red -> light blue
        self.assertEqual(en.blue_shade("#334155"), "#334155")                    # slate stays

    def test_the_slack_step_gets_the_same_facts(self):
        new = json.loads(en.main(self.data())["alert_json"])
        old = json.loads(en.main(self.data(palette="severity", hero_layout="pills"))["alert_json"])
        self.assertEqual(new, old)


class TestAiSwitch(Patched):
    """Two switches (user, 2026-12-07). ai (blank = off): Azure writes the story (what happened, plain words, under the hood,
    causes, next steps). ai_reprocess (blank = on): Azure answers only "would a re-run help?" with a short prompt. Both off:
    Azure is never called and the error's own words decide the re-run (RETRY_SIGNALS). With ai off every AI section goes from
    the email and from Slack (alert_json carries no write-up); the re-run reason stays."""

    def test_both_off_means_no_azure_call_and_no_ai_text(self):
        for off in ("off", "no", "false", "OFF"):
            out, fake = self.run_main(sample(workato_api_token="t", azure_api_key="k", ai=off, ai_reprocess=off, hero_layout="",
                                             palette=""), FakeHttp(azure=AZURE_YES))
            self.assertFalse([c for c in fake.calls if "openai" in c[1]], off)
            self.assertEqual((out["reprocessable"], out["reprocess_attempted"]), (False, False))
            self.assertEqual(out["reprocess_source"], "rules")                      # the error's own words decide (RETRY_SIGNALS)
            self.assertIn("duplicate record", out["reprocess_reason"])                 # this sample is a duplicate-key error: needs a fix
            self.assertNotIn("AI-assisted", out["html"])
            self.assertNotIn("Azure", out["html"])
            self.assertNotIn("What happened", out["html"])                            # the story section is the AI's: gone
            self.assertNotIn("In plain words", out["text_body"])
            self.assertTrue(out["send_email"])

    def test_blank_means_only_the_re_run_question_goes_to_azure(self):
        data = sample(workato_api_token="t", azure_api_key="k", hero_layout="", palette="")
        for key in OLD_DEFAULTS:
            data.pop(key)
        out, fake = self.run_main(data, FakeHttp(azure=AZURE_YES))
        calls = [c for c in fake.calls if "openai" in c[1]]
        self.assertEqual(len(calls), 1)
        payload = calls[0][2]
        self.assertEqual(payload["max_output_tokens"], en.AI_REPROCESS_MAX_TOKENS + en.OPENAI_REASONING_ROOM)        # the short answer, not the full story
        self.assertNotIn("functional_summary", payload["instructions"])
        self.assertNotIn("playbook_hints", payload["input"])
        self.assertEqual(out["reprocess_source"], "ai")
        self.assertEqual(out["explanation_source"], "playbook")
        self.assertNotIn("AI-assisted", out["html"])
        self.assertNotIn("What happened", out["html"])
        story = json.loads(out["alert_json"])["story"]
        self.assertEqual((story["source"], story["functional"], story["steps"]), ("off", "", []))   # Slack: no write-up, no thumbs

    def test_ai_on_is_one_full_call_that_also_answers_the_re_run(self):
        for on in ("on", "yes"):
            out, fake = self.run_main(sample(workato_api_token="t", azure_api_key="k", ai=on), FakeHttp(azure=AZURE_YES))
            self.assertEqual(len([c for c in fake.calls if "openai" in c[1]]), 1, on)
            self.assertEqual((out["explanation_source"], out["reprocess_source"]), ("ai", "ai"), on)

    def test_ai_on_and_the_re_run_check_off_lets_the_rules_decide(self):
        out, fake = self.run_main(sample(workato_api_token="t", azure_api_key="k", ai="on", ai_reprocess="off"), FakeHttp(azure=AZURE_YES))
        self.assertEqual(out["explanation_source"], "ai")
        self.assertEqual(out["reprocess_source"], "rules")

    def test_a_bad_short_answer_never_blocks_the_alert(self):
        data = sample(workato_api_token="t", azure_api_key="k", ai="off", ai_reprocess="on")
        out, _ = self.run_main(data, FakeHttp(azure={"reprocessable": "maybe"}))
        self.assertTrue(out["html"].strip().startswith("<"))
        self.assertEqual(out["reprocess_source"], "none")
        self.assertIn("neither yes nor no", out["ai_error"])

    def test_on_without_a_key_says_so(self):
        out = en.main(sample(ai="on", ai_reprocess="on"))
        self.assertEqual(out["reprocess_reason"], "Azure is not set up (no key), so nothing is retried automatically.")

    def test_the_switches_are_near_the_top_of_the_inputs(self):
        names = list(en.INPUT_NAMES)
        self.assertEqual(names[names.index("azure_api_key") + 1: names.index("azure_api_key") + 3], ["ai", "ai_reprocess"])

    def test_off_still_gives_the_alert_without_the_write_up(self):
        """user, 2026-12-02: no Azure is still a well-formatted alert; 2026-12-07: with ai off the write-up itself goes."""
        data = sample(workato_api_token="t", azure_api_key="k", ai="off", ai_reprocess="off", allowed_jira_ticket_creation="true")
        out, fake = self.run_main(data, FakeHttp(azure=AZURE_YES))
        self.assertFalse([c for c in fake.calls if "openai" in c[1]])
        facts = json.loads(out["alert_json"])
        self.assertEqual(facts["story"]["source"], "off")
        self.assertFalse(facts["story"]["functional"] or facts["story"]["technical"] or facts["story"]["steps"])
        self.assertTrue(facts["headline"].strip())
        self.assertTrue(facts["jira"]["summary"].strip() and facts["jira"]["description"].strip())   # the Jira ticket needs no AI
        self.assertTrue(out["jira_button"])
        self.assertTrue(out["html"].strip().startswith("<"))

    def test_the_recipe_trigger_has_the_switches(self):
        with open(os.path.join(HERE, "..", "error_alert_recipe_input_schema.json"), encoding="utf-8") as handle:
            trigger = {f["name"]: f for f in json.load(handle)}
        for name in ("ai", "ai_reprocess"):
            self.assertEqual(trigger[name]["control_type"], "text", name)          # text, not a pick list (called from recipes)
            self.assertTrue(trigger[name]["optional"])
            self.assertIn(name, en.INPUT_NAMES)
        bare = {}
        self.assertFalse(en.settings(bare)[0]["ai"])                                   # blank = off
        self.assertTrue(en.settings(bare)[0]["ai_reprocess"])                          # blank = on
        for value in ("on", "off"):
            self.assertEqual(en.settings({"ai": value})[0]["ai"], value == "on")
            self.assertEqual(en.settings({"ai_reprocess": value})[0]["ai_reprocess"], value == "on")


class TestAiAndSectionDefaults(Patched):
    """Today's defaults (user, 2026-12-07): the Workato job & recipe, signals worth knowing and what happened are hidden until
    show_sections names them (all = every one); the failed records come right after the error card and the recipe line after them."""

    def bare(self, **extra):
        data = copy.deepcopy(SAMPLE)
        data.update(extra)
        return data

    def test_the_three_sections_are_hidden_by_default(self):
        for detail in ("full", "standard", ""):
            out = en.main(self.bare(detail=detail))
            for name in ("job", "signals", "story"):
                self.assertNotIn(name, out["sections_rendered"], (detail, name))
            self.assertNotIn("Signals worth knowing", out["html"])
            self.assertNotIn("Workato job &amp; recipe", out["html"])

    def test_show_sections_brings_them_back(self):
        out, _ = self.run_main(self.bare(workato_api_token="t", detail="full", show_sections="job,signals"),
                               FakeHttp(rows=[row(1), row(2)]))
        self.assertIn("signals", out["sections_rendered"])
        self.assertIn("job", out["sections_rendered"])
        out = en.main(self.bare(detail="full", ai="on", show_sections="all"))
        self.assertIn("story", out["sections_rendered"])
        self.assertNotIn("story", en.main(self.bare(detail="brief", ai="on", show_sections="all"))["sections_rendered"])

    def test_story_needs_ai(self):
        out = en.main(self.bare(show_sections="story"))
        self.assertNotIn("story", out["sections_rendered"])
        self.assertTrue(any("ai is off" in w for w in out["warnings"]))

    def test_slack_gets_no_signals_or_job_when_they_are_hidden(self):
        out, _ = self.run_main(self.bare(workato_api_token="t"), FakeHttp(rows=[row(1), row(2)]))
        facts = json.loads(out["alert_json"])
        self.assertEqual(facts["signals"], [])
        self.assertIsNone(facts["job"])
        self.assertEqual(facts["last_jobs"], [])

    def test_the_records_come_before_the_recipe_line(self):
        html = en.main(self.bare())["html"]
        body = html.split("<body", 1)[1]
        self.assertLess(body.index("hv-err"), body.index("Failed records"))
        self.assertLess(body.index("Failed records"), body.index("Recipe: "))
        self.assertEqual(body.count("Recipe: "), 1)
        top = en.main(self.bare(recipe_line="top"))["html"].split("<body", 1)[1]           # the old place, one input away
        self.assertLess(top.index("Recipe: "), top.index("Failed records"))


class TestInfoLevelAndNotifyVia(Patched):
    """user, 2026-12-07: a fifth priority, Info (below Low); notify_via = both (default) | email | slack."""

    def test_info_is_its_own_level(self):
        for raw in ("Info", "info", "FYI", "P5", "informational"):
            self.assertEqual(en.normalize_priority(raw), "INFO", raw)
        self.assertEqual(en.normalize_priority("Low"), "LOW")
        out = en.main(simple(priority="Info"))
        self.assertEqual(json.loads(out["alert_json"])["sev"]["label"], "Info")
        self.assertEqual(en.PRIORITY_ORDER[0], "INFO")
        self.assertEqual(en.JIRA_PRIORITIES["INFO"], "Low (P3)")

    def test_escalation_from_info_goes_to_low_and_stops_at_critical(self):
        rows = [row(d) for d in range(1, 7)]
        out, _ = self.run_main(simple(workato_api_token="t", priority="Info", auto_escalate="yes"), FakeHttp(rows=rows))
        self.assertEqual(json.loads(out["alert_json"])["sev"]["label"], "Low")
        out, _ = self.run_main(simple(workato_api_token="t", priority="Critical", auto_escalate="yes"), FakeHttp(rows=rows))
        self.assertEqual(json.loads(out["alert_json"])["sev"]["label"], "Critical")

    def test_both_is_the_default(self):
        out = en.main(simple(slack_channel_id="C1"))
        self.assertTrue(out["html"].startswith("<"))
        self.assertEqual(out["email_skipped"], "")
        self.assertEqual(json.loads(out["alert_json"])["notify_via"], "both")

    def test_slack_only_leaves_the_email_out(self):
        for value in ("slack", "Slack only", "SLACK"):
            out = en.main(simple(slack_channel_id="C1,C2", notify_via=value))
            self.assertEqual(out["html"], "", value)                        # the recipe's IF on html skips the email
            self.assertIn("Slack only", out["email_skipped"])
            facts = json.loads(out["alert_json"])
            self.assertEqual(facts["notify_via"], "slack")
            self.assertTrue(facts["send_email"])                             # still notified: Slack posts it

    def test_slack_only_without_a_channel_still_emails(self):
        out = en.main(simple(notify_via="slack"))
        self.assertTrue(out["html"].startswith("<"))
        self.assertTrue(any("never dropped" in w for w in out["warnings"]))

    def test_email_only_tells_slack_to_stay_quiet(self):
        out = en.main(simple(slack_channel_id="C1", notify_via="email"))
        self.assertTrue(out["html"].startswith("<"))
        self.assertEqual(json.loads(out["alert_json"])["notify_via"], "email")

    def test_an_unknown_value_is_both(self):
        out = en.main(simple(slack_channel_id="C1", notify_via="pigeon"))
        self.assertTrue(out["html"].startswith("<"))
        self.assertTrue(any("notify_via 'pigeon'" in w for w in out["warnings"]))

    def test_the_jira_people_list_reads_every_channel(self):
        self.assertEqual(en.jira_user_list('{"C2": "U9"}', "C1,C2"), "U9")


class TestRetryKeywords(Patched):
    """The retry decision when the AI is off (user, 2026-12-02): the error is matched against RETRY_SIGNALS (timeout, rate limit,
    concurrency / locks, server and network errors ... against duplicates, validation, access, missing data ...) and the caller's
    own retry_keywords."""

    def decide(self, message, **extra):
        out = en.main(simple(ai="off", ai_reprocess="off", history="no", error_details=message, **extra))
        return out["reprocessable"], out["reprocess_reason"], out

    RETRY = (
        "Read timed out. (read timeout=60)", "Net::ReadTimeout with #<TCPSocket:(closed)>", "ETIMEDOUT connecting to host",
        "Gateway Timeout", "429 Too Many Requests: rate limit exceeded", "HTTP 429", "ThrottlingException: Rate exceeded",
        "S3 SlowDown: Please reduce your request rate", "REQUEST_LIMIT_EXCEEDED: ConcurrentPerOrgLongTxn Limit exceeded",
        "UNABLE_TO_LOCK_ROW: unable to obtain exclusive access to this record", "Concurrent request limit exceeded",
        "too many concurrent requests", "deadlock detected", "ORA-00060: deadlock detected while waiting for resource",
        "could not serialize access due to concurrent update", "Lock wait timeout exceeded; try restarting transaction",
        "503 Service Unavailable", "502 Bad Gateway", "HTTP 504", "status code: 500 Internal Server Error", "Internal Server Error",
        "The server is overloaded, try again later", "Service temporarily unavailable", "We are down for maintenance",
        "UNKNOWN_EXCEPTION: An unexpected error occurred. Please include this ErrorId if you contact support",
        "Connection reset by peer", "ECONNRESET", "Remote end closed connection without response", "Broken pipe",
        "Temporary failure in name resolution", "getaddrinfo ENOTFOUND api.example.com", "Failed to open TCP connection to host:443",
        "SSL: UNEXPECTED_EOF_WHILE_READING", "too many connections", "Snowflake warehouse COMPUTE_WH is suspended and resuming",
        "Statement reached its statement or warehouse timeout", "Batch is not yet complete", "Resource temporarily unavailable",
        "The on-prem agent is not connected", "Server hung up")
    FIX = (
        "DUPLICATE_VALUE: duplicate value found", "FIELD_CUSTOM_VALIDATION_EXCEPTION: Phone is invalid",
        "REQUIRED_FIELD_MISSING: Required fields are missing: [LastName]", "INVALID_FIELD: No such column 'Foo__c' on sObject",
        "INVALID_CROSS_REFERENCE_KEY: invalid cross reference id", "STRING_TOO_LONG: Name: data value too large",
        "401 Unauthorized", "invalid_grant: expired access/refresh token", "403 Forbidden", "INSUFFICIENT_ACCESS_OR_READONLY",
        "404 Not Found", "Recipe is stopped, cannot call a stopped recipe", "undefined method `[]' for nil:NilClass",
        "KeyError: 'email'", "json.decoder.JSONDecodeError: Expecting value", "SSL: CERTIFICATE_VERIFY_FAILED",
        "REQUEST_LIMIT_EXCEEDED: TotalRequests Limit exceeded.", "STORAGE_LIMIT_EXCEEDED", "Payload too large (413)",
        "The job exceeded the maximum job runtime", "ENTITY_IS_LOCKED: this record is locked", "400 Bad Request",
        "Error: 503 records failed to load",                 # a count, not the status code
        "Error Occurred while processing records from S3 Bucket to Salesforce Total Records : 35909 Records Failed: 4",   # no keyword at all
        "Something odd happened")

    def test_temporary_errors_are_worth_a_re_run(self):
        for message in self.RETRY:
            yes, reason, out = self.decide(message)
            self.assertTrue(yes, (message, reason))
            self.assertEqual(out["reprocess_source"], "rules", message)
            self.assertNotIn("Azure", reason)

    def test_errors_that_need_a_fix_are_not_retried(self):
        for message in self.FIX:
            yes, reason, _ = self.decide(message)
            self.assertFalse(yes, (message, reason))

    def test_the_reason_names_what_matched(self):
        yes, reason, _ = self.decide("Read timed out. (read timeout=60)")
        self.assertIn('timeout ("Read timed out")', reason)
        self.assertIn("usually temporary", reason)
        yes, reason, _ = self.decide("DUPLICATE_VALUE: duplicate value found")
        self.assertIn('duplicate record ("DUPLICATE_VALUE")', reason)
        self.assertIn("fail the same way", reason)
        yes, reason, _ = self.decide("Something odd happened")
        self.assertIn("didn't match a known temporary cause", reason)

    def test_a_fix_outweighs_a_hint_of_a_temporary_cause(self):
        for message in ("Timeout while validating field Phone: invalid phone", "Request timed out after 30 seconds; INVALID_CROSS_REFERENCE_KEY",
                        "503 Service Unavailable then DUPLICATE_VALUE on the retry"):
            self.assertFalse(self.decide(message)[0], message)

    def test_a_weak_hint_alone_is_not_enough(self):
        yes, reason, out = self.decide("The server said no")                    # only the word "server"
        self.assertTrue(yes)
        self.assertEqual(out["reprocess_confidence"], "low")
        self.assertIn("general wording", reason)
        self.assertFalse(en.main(simple(ai="off", ai_reprocess="off", history="no", error_details="The server said no", workato_api_token="t",
                                        reprocess_min_confidence="medium"))["reprocess_enqueued"])    # low is below the floor: no auto retry

    def test_the_confidence_follows_the_strongest_and_the_number_of_kinds(self):
        self.assertEqual(self.decide("Read timed out")[2]["reprocess_confidence"], "high")
        self.assertEqual(self.decide("Unexpected error from server")[2]["reprocess_confidence"], "medium")
        self.assertEqual(self.decide("Read timed out; 503 Service Unavailable; ECONNRESET")[2]["reprocess_confidence"], "high")

    def test_the_callers_own_keywords_win(self):
        data = dict(error_details="Vendor says ZZ-BUSY-77 for this batch", history="no", ai="off", ai_reprocess="off")
        self.assertFalse(en.main(simple(**data))["reprocessable"])
        for words in ("zz-busy", "other, ZZ-BUSY-77", "x;y\nzz-busy-77", "  zz-busy  ,, "):
            out = en.main(simple(retry_keywords=words, **data))
            self.assertTrue(out["reprocessable"], words)
            self.assertEqual(out["reprocess_confidence"], "high")
            self.assertIn('your retry keyword ("', out["reprocess_reason"])
        out = en.main(simple(retry_keywords="zz-busy", **dict(data, error_details="ZZ-BUSY-77 and DUPLICATE_VALUE")))
        self.assertTrue(out["reprocessable"])                                  # the caller knows their systems: it wins over a built-in fix
        self.assertFalse(en.main(simple(retry_keywords="nothing here", **data))["reprocessable"])
        self.assertEqual(en.parse_keywords("a, b ;c\n\n A ,"), ["a", "b", "c"])
        self.assertEqual(en.parse_keywords(None), [])
        out = en.main(simple(config_json=json.dumps({"retry_keywords": "zz-busy"}), **data))   # config_json works too
        self.assertTrue(out["reprocessable"])

    def test_the_recipe_hands_ai_and_the_keywords_in_config_json(self):
        """The error recipe (44908641) passes run_mode, the Jira switches, ai and retry_keywords to this step as one config_json,
        every value as text, blank when the caller gave nothing (a Ruby to_json, so any quote or line break is safe)."""
        blank = json.dumps({"run_mode": "", "summary_to": "", "dry_run": "", "allowed_jira_ticket_creation": "",
                            "auto_create_jira_ticket": "", "jira_ticket_via_slack": "", "ai": "", "retry_keywords": ""})
        def bare(**kw):                                  # without the old defaults the fixture pins (a direct input beats config_json)
            data = simple(**kw)
            for key in OLD_DEFAULTS:
                data.pop(key)
            return data
        out, fake = self.run_main(bare(workato_api_token="t", azure_api_key="k", config_json=blank), FakeHttp(azure=AZURE_YES))
        calls = [c for c in fake.calls if "openai" in c[1]]
        self.assertEqual(len(calls), 1)                                              # blank: only the re-run question (user, 2026-12-07)
        self.assertIn("re-run", calls[0][2]["instructions"])
        self.assertEqual(out["reprocess_source"], "ai")
        self.assertEqual(out["explanation_source"], "playbook")
        off = json.dumps({"run_mode": "", "ai": "off", "ai_reprocess": "off", "retry_keywords": 'say "later", ZZ-BUSY\nline two'})
        out, fake = self.run_main(bare(workato_api_token="t", azure_api_key="k", config_json=off, error_details="the vendor says ZZ-BUSY"),
                                  FakeHttp(azure=AZURE_YES))
        self.assertFalse([c for c in fake.calls if "openai" in c[1]])                # ai = off from config_json: Azure is never called
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (True, "rules"))
        self.assertEqual(en.parse_keywords('say "later", ZZ-BUSY\nline two'), ['say "later"', "ZZ-BUSY", "line two"])

    def test_the_keywords_are_found_in_the_failed_records_too(self):
        def records(message):
            return [{"value1": "A-%d" % n, "value2": "P-%d" % n, "value3": message} for n in (1, 2, 3)]
        base = dict(ai="off", ai_reprocess="off", history="no", error_details="Error Occurred while processing records. Total Records : 3 Records Failed: 3",
                    column1Name="Application Id", column2Name="Application Primary Id", column3Name="Error Message")
        yes = en.main(simple(dataArray=records("UNABLE_TO_LOCK_ROW: unable to obtain exclusive access to this record"), **base))
        self.assertTrue(yes["reprocessable"])
        self.assertIn("concurrency / lock", yes["reprocess_reason"])
        no = en.main(simple(dataArray=records("DUPLICATE_VALUE: duplicate value found"), **base))
        self.assertFalse(no["reprocessable"])
        self.assertFalse(en.main(simple(dataArray=records("fine"), **base))["reprocessable"])        # nothing to match

    def test_the_same_error_again_and_again_is_trusted_less(self):
        rows = [log_row(i, days_ago=0, message="Read timed out", job="j-old-%d" % i) for i in range(1, 7)]
        out = en.main(simple(ai="off", ai_reprocess="off", error_details="Read timed out", history_rows_json=json.dumps(rows)))
        self.assertTrue(out["reprocessable"])
        self.assertEqual(out["reprocess_confidence"], "medium")                  # high, one level down
        self.assertIn("times in 7 days", out["reprocess_reason"])

    def test_with_ai_off_a_temporary_error_is_re_run_by_the_step(self):
        out, fake = self.run_main(simple(workato_api_token="t", ai="off", ai_reprocess="off", error_details="503 Service Unavailable", history="no"),
                                  FakeHttp(azure=AZURE_YES))
        self.assertFalse([c for c in fake.calls if "openai" in c[1]])
        self.assertEqual(len(fake.urls("/repeat_jobs")), 1)
        self.assertTrue(out["reprocess_enqueued"])
        self.assertEqual((out["action"], out["send_email"]), ("log_only", False))
        self.assertEqual(out["reprocess_source"], "rules")

    def test_with_ai_off_a_fix_it_error_is_emailed_and_not_re_run(self):
        out, fake = self.run_main(simple(workato_api_token="t", ai="off", ai_reprocess="off", error_details="DUPLICATE_VALUE: duplicate value found", history="no"),
                                  FakeHttp(azure=AZURE_YES))
        self.assertEqual(fake.urls("/repeat_jobs"), [])
        self.assertEqual((out["action"], out["send_email"]), ("notify", True))

    def test_with_ai_on_azure_still_decides(self):
        no = dict(AZURE_YES, reprocessable="no", reprocess_reason="A re-run would fail the same way.")
        out, _ = self.run_main(simple(workato_api_token="t", azure_api_key="k", error_details="503 Service Unavailable", history="no"),
                               FakeHttp(azure=no))
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (False, "ai"))          # the keywords play no part

    def test_the_policy_rules_uses_the_same_keywords_with_ai_on(self):
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", reprocess_policy="rules", history="no",
                                         error_details="429 Too Many Requests"), FakeHttp(azure=AZURE_YES))
        self.assertEqual((out["reprocessable"], out["reprocess_source"]), (True, "rules"))

    def test_a_repeat_is_never_re_run_again(self):
        out = en.main(simple(workato_api_token="t", ai="off", ai_reprocess="off", error_details="503 Service Unavailable", history="no", is_Repeated=True))
        self.assertTrue(out["reprocessable"])
        self.assertFalse(out["reprocess_enqueued"])                              # already a repeat: the existing guard holds

    def test_every_pattern_compiles_and_the_catalogue_is_deep(self):
        total = 0
        for key, verdict, weight, label, patterns in en.RETRY_SIGNALS:
            self.assertIn(verdict, ("retry", "fix"))
            self.assertIn(weight, (1, 2, 3))
            for pattern in patterns:
                re.compile(pattern, re.I)
                total += 1
        self.assertGreater(total, 600)
        for word in ("timeout", "concurren", "server", "rate limit", "deadlock", "unavailable", "throttl", "connection reset", "lock"):
            self.assertTrue(any(word in p.lower() for _, v, _, _, ps in en.RETRY_SIGNALS if v == "retry" for p in ps), word)

    def test_a_long_error_is_searched_quickly(self):
        import time
        text = ("Total Records : 35909 " + "x" * 40 + " connection ") * 150
        began = time.time()
        en.main(simple(ai="off", ai_reprocess="off", history="no", error_details=text))
        self.assertLess(time.time() - began, 3)


def log_row(rid, days_ago=0, recipe="Lead Sync - RealTime", recipe_id=RECIPE_ID, status="Created", frequency=7,
            limit=None, email="team@example.com", target_obj="Lead", flag=False, count=0, job=None, hour=2,
            message="Object:Lead Total Records: 2630 Failed Records: 14"):
    """One error log record as the data table query returns it (with its $record_id)."""
    stamp = (en.parse_date("2026-11-19") - en.timedelta(days=days_ago)).isoformat()
    job = job or "j-{}".format(rid)
    return {"$record_id": rid, "Date": stamp, "Error TimeStamp": "{}T{:02d}:05:00-08:00".format(stamp, hour),
            "Recipe Name": recipe, "Recipie Id": recipe_id, "Error Message": message, "Status": status,
            "Frequency": frequency, "Error Limit": limit, "Email": email, "Source System": "EDS", "Source Object": "EDS Table",
            "Target System": "SFDC Enterprise", "Target Object": target_obj, "Job Id": job, "Master Job ID": job,
            "Job URL": "https://app.workato.com/recipes/{}/job/{}".format(recipe_id, job), "Reprocess_Flag": flag,
            "Reprocess Count": count}


def scheduled(mode, **extra):
    data = {"run_mode": mode, "to_email_address": "fallback@example.com", "subject": "Scheduled", "recipe_name": "SCH",
            "job_url": "https://app.workato.com/recipes/60797826/job/j-sch", "error_details": "scheduled run",
            "workato_api_token": "t", "env": "prod", "now": NOW}
    data.update(extra)
    return data


def slack_row(rid, channel="C0AAA", jira="yes", **kw):
    row = log_row(rid, **kw)
    row.update({"Alert Slack Channel": channel, "Alert Jira Allowed": jira})
    return row


class NoAlertColumnsHttp(FakeHttp):
    """A table that does not have the two Slack columns yet: it refuses any query or write that names them."""

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if "data-tables" in url and "Alert Slack Channel" in json.dumps(payload):
            self.calls.append((method, url, payload, dict(headers or {})))
            return None, "data-tables.workato.com 422: unknown column"
        return FakeHttp.__call__(self, method, url, headers, payload, timeout)


class TestSummarySlack(Patched):
    """user, 2026-12-02: the summary also goes to each recipe's own Slack channel, one message and CSV per recipe."""

    FILE = "https://file-storage.workato.com/sharing/files/abc"

    def go(self, rows, fake=None, files=None, **extra):
        asked, original = [], en.http_text

        def reader(url, timeout=8, limit=0):
            asked.append(url)
            return (files or {}).get(url, ""), None
        en.http_text = reader
        try:
            out, fake = self.run_main(scheduled("summary", **extra), fake or FakeHttp(rows=rows))
        finally:
            en.http_text = original
        return out, fake, asked

    def test_one_item_per_recipe_and_channel_with_all_errors_in_the_csv(self):
        rows = [slack_row("r1", days_ago=8), slack_row("r2", days_ago=3),
                slack_row("r3", days_ago=9, recipe="Other", recipe_id="555", channel="C0BBB", jira="no"),
                log_row("r4", days_ago=9, recipe="No Slack", recipe_id="777")]
        out, _, _ = self.go(rows)
        items = out["slack_summaries"]
        self.assertEqual([(i["recipe_name"], i["channel"], i["errors"], i["jira_button"]) for i in items],
                         [("Lead Sync - RealTime", "C0AAA", 2, True), ("Other", "C0BBB", 1, False)])
        self.assertEqual(items[0]["csv"].count("\r\n"), 3)                 # the header and the two errors
        self.assertTrue(items[0]["file_name"].endswith(".csv"))
        facts = json.loads(items[0]["alert_json"])
        self.assertEqual((facts["kind"], facts["count"], len(facts["table"])), ("summary", 2, 2))
        self.assertTrue(facts["master"].startswith("summary-"))
        self.assertIn("2 errors", facts["jira"]["summary"])
        self.assertIsNone(json.loads(items[1]["alert_json"])["jira"])
        self.assertIn("2 messages for Slack", out["run_note"])

    def test_error_files_are_copied_into_the_csv_only_from_workato(self):
        rows = [slack_row("r1", days_ago=8), slack_row("r2", days_ago=8)]
        rows[0]["Error File Sharable URL"] = self.FILE
        rows[1]["Error File Sharable URL"] = "https://example.com/x"
        out, _, asked = self.go(rows, files={self.FILE: "=HYPERLINK failed record 42"})
        self.assertEqual(asked, [self.FILE])
        self.assertIn("'=HYPERLINK failed record 42", out["slack_summaries"][0]["csv"])
        _, _, asked = self.go(rows, summary_fetch_files="no")
        self.assertEqual(asked, [])

    def test_summary_slack_no_and_not_due_give_nothing(self):
        self.assertEqual(self.go([slack_row("r1", days_ago=8)], summary_slack="no")[0]["slack_summaries"], [])
        self.assertEqual(self.go([slack_row("r1", days_ago=1)])[0]["slack_summaries"], [])

    def test_a_table_without_the_columns_still_sends_the_email(self):
        out, _, _ = self.go([], fake=NoAlertColumnsHttp(rows=[log_row("r1", days_ago=8)]))
        self.assertEqual((out["ok"], len(out["emails"]), out["slack_summaries"]), (True, 1, []))

    def alert_run(self, fake=None, **extra):
        data = scheduled("alert", frequency="2", error_limit="50", **extra)
        data.pop("now")
        return self.run_main(data, fake)

    def test_an_alert_with_a_channel_stores_it_with_the_jira_switch(self):
        out, fake = self.alert_run(slack_channel_id="C0AAA", allowed_jira_ticket_creation="true")
        document = [w for w in fake.writes if w[0] == "POST"][0][2]
        self.assertEqual((document["Alert Slack Channel"], document["Alert Jira Allowed"]), ("C0AAA", "yes"), out["warnings"])
        _, fake = self.alert_run(config_json=json.dumps({"slack_channel_id": "C0AAA"}))
        self.assertEqual([w for w in fake.writes if w[0] == "POST"][0][2]["Alert Jira Allowed"], "yes")   # blank = on (2026-12-09)
        _, fake = self.alert_run(slack_channel_id="C0AAA", allowed_jira_ticket_creation="false")
        self.assertEqual([w for w in fake.writes if w[0] == "POST"][0][2]["Alert Jira Allowed"], "no")
        _, fake = self.alert_run()
        self.assertNotIn("Alert Slack Channel", [w for w in fake.writes if w[0] == "POST"][0][2])

    def test_the_extra_jira_people_are_stored_and_reach_the_summary(self):
        _, fake = self.alert_run(slack_channel_id="C0AAA", allowed_jira_user_ids="u1, U2")
        self.assertEqual([w for w in fake.writes if w[0] == "POST"][0][2]["Alert Jira Users"], "U1,U2")
        _, fake = self.alert_run(config_json=json.dumps({"slack_channel_id": "C0AAA",
                                                         "allowed_jira_user_ids": '{"C0AAA": "U3", "C0ZZZ": "U4"}'}))
        self.assertEqual([w for w in fake.writes if w[0] == "POST"][0][2]["Alert Jira Users"], "U3")
        row = slack_row("r1", days_ago=8)
        row["Alert Jira Users"] = "U1,U2"
        facts = json.loads(self.go([row])[0]["slack_summaries"][0]["alert_json"])
        self.assertEqual(facts["allowed_jira_user_ids"], "U1,U2")

    def test_a_table_without_only_the_newest_column_keeps_the_channel(self):
        class NoUsersColumn(FakeHttp):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                if "data-tables" in url and "Alert Jira Users" in json.dumps(payload):
                    self.calls.append((method, url, payload, dict(headers or {})))
                    return None, "data-tables.workato.com 400: FIELD_NOT_FOUND"
                return FakeHttp.__call__(self, method, url, headers, payload, timeout)
        out, fake = self.alert_run(NoUsersColumn(), slack_channel_id="C0AAA")
        self.assertEqual([w for w in fake.writes if w[0] == "POST"][0][2]["Alert Slack Channel"], "C0AAA", out["warnings"])
        out, _, _ = self.go([], fake=NoUsersColumn(rows=[slack_row("r1", days_ago=8)]))
        self.assertEqual(len(out["slack_summaries"]), 1)

    def test_the_row_is_still_logged_when_the_columns_are_missing(self):
        out, fake = self.alert_run(NoAlertColumnsHttp(), slack_channel_id="C0AAA")
        self.assertTrue(out["row_logged"], out["row_error"])
        self.assertTrue([w for w in out["warnings"] if "Alert Slack Channel" in w])


class RepeatFake(FakeHttp):
    """repeat_jobs answers per job id; the ids in `refuse` are refused."""

    def __init__(self, refuse=(), **kw):
        FakeHttp.__init__(self, **kw)
        self.refuse = set(refuse)

    def __call__(self, method, url, headers, payload=None, timeout=12):
        if url.endswith("/repeat_jobs"):
            self.calls.append((method, url, payload, dict(headers or {})))
            ids = payload["job_ids"]
            results = [{"requested_job_id": j, "status": "failed", "error": "job is too old"} if j in self.refuse else
                       {"requested_job_id": j, "status": "enqueued", "job": {"id": "new-" + j}} for j in ids]
            ok = len([j for j in ids if j not in self.refuse])
            return {"results": results, "summary": {"total_requested": len(ids), "total_enqueued": ok}}, None
        return FakeHttp.__call__(self, method, url, headers, payload, timeout)


class TestSummary(Patched):
    """run_mode = summary: the daily summary of the errors that were logged but never emailed (the old SCH + Func)."""

    def go(self, rows, **extra):
        return self.run_main(scheduled("summary", **extra), FakeHttp(rows=rows))

    def puts(self, fake):
        return [w for w in fake.writes if w[0] == "PUT"]

    def test_a_group_older_than_its_frequency_is_emailed_once_and_marked_notified(self):
        rows = [log_row("r1", days_ago=8), log_row("r2", days_ago=3)]
        out, fake = self.go(rows)
        self.assertTrue(out["ok"], out["error"])
        self.assertEqual((out["run_mode"], out["action"], out["send_email"], out["html"]), ("summary", "summary", False, ""))
        self.assertEqual(len(out["emails"]), 1)
        email = out["emails"][0]
        self.assertEqual((email["to_email"], email["errors"], email["recipes"]), ("team@example.com", 2, 1))
        self.assertEqual(email["subject"], "Prod | Error summary · 2 errors in 1 recipe")
        self.assertIn("Lead Sync - RealTime", email["html"])
        self.assertIn("7-day summary · oldest 8 days old", email["html"])
        self.assertIn("Lead · 14 of 2,630 records failed", email["html"])
        self.assertEqual(sorted(rid for _, rid, _ in self.puts(fake)), ["r1", "r2"])
        self.assertTrue(all(doc == {"Status": "Notified"} for _, _, doc in self.puts(fake)))
        self.assertEqual((out["rows_marked"], out["rows_mark_failed"], out["summary_due"]), (2, 0, 1))
        self.assertFalse([w for w in fake.writes if w[0] == "POST"])            # no error row of its own
        self.assertFalse(fake.urls("api.openai.com/v1/responses"))
        self.assertIn("1 email to team@example.com", out["run_note"])

    def test_the_query_asks_for_the_waiting_statuses(self):
        _, fake = self.go([])
        query = fake.urls("/query")[0]
        self.assertEqual(query[2]["where"], {"Status": {"$in": ["Created", "Failed Again"]}})
        self.assertEqual(query[3]["Authorization"], "Bearer t")
        _, fake = self.go([], summary_statuses="Created")
        self.assertEqual(fake.urls("/query")[0][2]["where"], {"Status": {"$in": ["Created"]}})

    def test_a_young_small_group_is_not_due(self):
        out, fake = self.go([log_row("r1", days_ago=2), log_row("r2", days_ago=1)])
        self.assertEqual((out["emails"], out["summary_groups"], out["summary_due"]), ([], 1, 0))
        self.assertFalse(fake.writes)
        self.assertIn("none due yet", out["run_note"])

    def test_more_errors_than_the_limit_is_due_at_once_but_equal_is_not(self):
        out, _ = self.go([log_row("r{}".format(i), limit=20) for i in range(21)])
        self.assertEqual(len(out["emails"]), 1)
        self.assertIn("Over the limit · 21 of 20", out["emails"][0]["html"])
        out, _ = self.go([log_row("r{}".format(i), limit=20) for i in range(20)])
        self.assertEqual(out["emails"], [])

    def test_blank_frequency_and_limit_are_7_days_and_20(self):
        out, _ = self.go([log_row("r1", days_ago=8, frequency=None)])
        self.assertEqual(len(out["emails"]), 1)
        out, _ = self.go([log_row("r1", days_ago=6, frequency=None)])
        self.assertEqual(out["emails"], [])
        out, _ = self.go([log_row("r{}".format(i), frequency=None) for i in range(21)])
        self.assertEqual(len(out["emails"]), 1)
        out, _ = self.go([log_row("r1", days_ago=3, frequency=2)], summary_default_frequency=30)
        self.assertEqual(len(out["emails"]), 1)                                 # a row's own frequency wins

    def test_one_email_per_recipient_with_all_of_its_recipes(self):
        rows = [log_row("a1", days_ago=9), log_row("b1", days_ago=9, recipe="Contact Sync", recipe_id="70000002"),
                log_row("c1", days_ago=9, recipe="Billing Sync", email="other@example.com")]
        out, _ = self.go(rows)
        self.assertEqual([(e["to_email"], e["recipes"]) for e in out["emails"]],
                         [("other@example.com", 1), ("team@example.com", 2)])
        team = out["emails"][1]["html"]
        self.assertIn("Lead Sync - RealTime", team)
        self.assertIn("Contact Sync", team)
        self.assertNotIn("Billing Sync", team)
        out, _ = self.go(rows, summary_to="all@example.com")
        self.assertEqual([(e["to_email"], e["recipes"]) for e in out["emails"]], [("all@example.com", 3)])

    def test_a_row_without_an_email_goes_to_the_callers_address(self):
        out, _ = self.go([log_row("r1", days_ago=9, email="")])
        self.assertEqual(out["emails"][0]["to_email"], "fallback@example.com")

    def test_one_recipe_with_several_objects_is_one_card(self):
        rows = [log_row("r1", days_ago=9), log_row("r2", days_ago=9, target_obj="Contact"),
                log_row("r3", days_ago=9, target_obj="Contact")]
        out, _ = self.go(rows)
        email = out["emails"][0]
        self.assertEqual((email["recipes"], out["summary_due"]), (1, 2))
        self.assertEqual(email["html"].count("Open recipe"), 1)

    def test_no_source_or_object_line_under_the_recipe_unless_asked(self):
        rows = [log_row("r1", days_ago=9), log_row("r2", days_ago=9, target_obj="Contact")]
        html = self.go(rows)[0]["emails"][0]["html"]
        for noise in ("EDS Table", "SFDC Enterprise", "Contact", " › "):
            self.assertNotIn(noise, html)
        html = self.go(rows, summary_show_systems=True)[0]["emails"][0]["html"]
        self.assertEqual(html.count("EDS → SFDC Enterprise"), 1)               # systems only, once per recipe
        self.assertNotIn("EDS Table", html)
        self.assertNotIn("Contact", html)

    def test_a_system_named_twice_is_named_once(self):
        row = dict(log_row("r1", days_ago=9), **{"Source System": "OpenAI ChatGPT", "Target System": "OpenAI ChatGPT"})
        html = self.go([row], summary_show_systems=True)[0]["emails"][0]["html"]
        self.assertIn(">OpenAI ChatGPT<", html)
        self.assertNotIn("OpenAI ChatGPT → OpenAI ChatGPT", html)

    def test_no_empty_bar_chart_when_every_error_is_older_than_two_weeks(self):
        html = self.go([log_row("r1", days_ago=20), log_row("r2", days_ago=30)])[0]["emails"][0]["html"]
        self.assertNotIn("errors a day", html)
        html = self.go([log_row("r1", days_ago=9)])[0]["emails"][0]["html"]
        self.assertIn("errors a day, last 14 days", html)

    def test_failed_again_waits_only_when_its_call_was_deferred(self):
        rows = [log_row("r1", days_ago=9, status="Failed Again"),
                log_row("r2", days_ago=9, status="Failed Again", frequency=None, recipe="Emailed Already"),
                log_row("r3", days_ago=9, status="Notified", recipe="Old News"),
                log_row("r4", days_ago=9, status="Reprocessed", recipe="Rerun Already")]
        out, fake = self.go(rows)
        html = out["emails"][0]["html"]
        self.assertIn("1 failed again after a retry", html)
        for name in ("Emailed Already", "Old News", "Rerun Already"):
            self.assertNotIn(name, html)
        self.assertEqual([rid for _, rid, _ in self.puts(fake)], ["r1"])

    def test_dry_run_builds_the_email_and_changes_nothing(self):
        out, fake = self.go([log_row("r1", days_ago=9)], dry_run=True)
        self.assertEqual(len(out["emails"]), 1)
        self.assertFalse(fake.writes)
        self.assertIn("nothing marked", out["run_note"])
        out, fake = self.go([log_row("r1", days_ago=9)], summary_mark_notified=False)
        self.assertEqual((len(out["emails"]), fake.writes), (1, []))

    def test_send_all_sends_what_is_not_due_yet(self):
        out, _ = self.go([log_row("r1", days_ago=1)], summary_send_all=True)
        self.assertEqual(len(out["emails"]), 1)
        self.assertIn("Sent on request", out["emails"][0]["html"])

    def test_groups_not_due_yet_are_listed_and_not_marked(self):
        rows = [log_row("r1", days_ago=9), log_row("p1", days_ago=1, recipe="Young Recipe")]
        out, fake = self.go(rows)
        html = out["emails"][0]["html"]
        self.assertIn("Still collecting", html)
        self.assertIn("Young Recipe", html)
        self.assertEqual([rid for _, rid, _ in self.puts(fake)], ["r1"])
        out, _ = self.go(rows, summary_show_pending=False)
        self.assertNotIn("Still collecting", out["emails"][0]["html"])

    def test_its_own_colours_not_the_alerts(self):
        out, _ = self.go([log_row("r1", days_ago=9)])
        html = out["emails"][0]["html"]
        self.assertIn(en.S_PRIMARY, html)
        self.assertIn(en.S_DEEP, html)
        for alert_colour in ("#0056D2", "#DC2626", "#EEF1F4"):
            self.assertNotIn(alert_colour, html)
        self.assertLess(len(html.encode("utf-8")), 100 * 1024)

    def test_a_row_that_cannot_be_marked_is_reported(self):
        fake = FakeHttp(rows=[log_row("r1", days_ago=9), log_row("r2", days_ago=9)], fail=["/records/r2"])
        out, _ = self.run_main(scheduled("summary"), fake)
        self.assertEqual((out["rows_marked"], out["rows_mark_failed"]), (1, 1))
        self.assertTrue([w for w in out["warnings"] if "not marked Notified" in w])
        self.assertTrue(out["ok"])

    def test_a_table_that_cannot_be_read_fails_the_run_cleanly(self):
        out, _ = self.run_main(scheduled("summary"), FakeHttp(fail=["/query"]))
        self.assertFalse(out["ok"])
        self.assertIn("boom", out["error"])
        self.assertEqual(out["emails"], [])
        out, _ = self.run_main(scheduled("summary", workato_api_token=""), FakeHttp())
        self.assertFalse(out["ok"])
        self.assertIn("workato_api_token", out["error"])

    def test_given_rows_make_a_preview_without_writes(self):
        rows = [dict(log_row("r1", days_ago=9))]
        out, fake = self.run_main(scheduled("summary", history_rows_json=json.dumps(rows)), FakeHttp())
        self.assertEqual(len(out["emails"]), 1)
        self.assertFalse(fake.calls)

    def test_the_text_body_says_the_same(self):
        out, _ = self.go([log_row("r1", days_ago=9)])
        text = out["emails"][0]["text_body"]
        self.assertIn("1 error in 1 recipe", text)
        self.assertIn("Lead Sync - RealTime: 1 error · 7-day summary", text)
        self.assertIn("Recipe: https://app.workato.com/recipes/{}".format(RECIPE_ID), text)


class TestRepeat(Patched):
    """run_mode = repeat: the rerun sweep of 'Failure Jobs Repeater - SCH'."""

    def go(self, rows, refuse=(), **extra):
        return self.run_main(scheduled("repeat", **extra), RepeatFake(rows=rows, refuse=refuse))

    def flagged(self, rid, **kw):
        kw.setdefault("flag", True)
        kw.setdefault("frequency", None)
        return log_row(rid, **kw)

    def test_flagged_jobs_are_rerun_and_marked_reprocessed(self):
        out, fake = self.go([self.flagged("r1"), self.flagged("r2", days_ago=1, count=1)])
        self.assertTrue(out["ok"], out["error"])
        calls = fake.urls("/repeat_jobs")
        self.assertEqual(len(calls), 1)                                          # one call per recipe
        self.assertTrue(calls[0][1].endswith("/recipes/{}/repeat_jobs".format(RECIPE_ID)))
        self.assertEqual(calls[0][2], {"job_ids": ["j-r2", "j-r1"]})             # oldest first
        docs = {rid: doc for _, rid, doc in fake.writes}
        self.assertEqual(docs["r1"], {"Status": "Reprocessed", "Reprocess Count": 1})
        self.assertEqual(docs["r2"], {"Status": "Reprocessed", "Reprocess Count": 2})
        self.assertEqual((out["repeat_checked"], out["repeat_enqueued"], out["repeat_failed"]), (2, 2, 0))
        self.assertEqual(out["repeat_results"][0]["new_job_id"], "new-j-r2")
        self.assertEqual((out["emails"], out["html"], out["send_email"]), ([], "", False))
        self.assertIn("2 jobs rerun in 1 recipe", out["run_note"])

    def test_the_query_is_flagged_rows_of_the_last_days(self):
        _, fake = self.go([])
        where = fake.urls("/query")[0][2]["where"]
        self.assertEqual(where, {"$and": [{"Reprocess_Flag": {"$eq": True}}, {"Date": {"$gte": "2026-11-17"}}]})

    def test_rows_that_must_not_be_rerun_are_left_alone(self):
        rows = [self.flagged("max", count=3), self.flagged("done", status="Reprocessed"),
                self.flagged("mailed", status="Notified"), self.flagged("noflag", flag=False),
                self.flagged("nocount", count=None), self.flagged("old", days_ago=5),
                self.flagged("norecipe", recipe_id="")]
        out, fake = self.go(rows)
        self.assertFalse(fake.urls("/repeat_jobs"))
        self.assertFalse(fake.writes)
        self.assertEqual(out["repeat_checked"], 0)
        self.assertIn("no job is waiting", out["run_note"])

    def test_a_refused_rerun_uses_a_try_and_keeps_its_status(self):
        out, fake = self.go([self.flagged("r1"), self.flagged("r2")], refuse=["j-r2"])
        docs = {rid: doc for _, rid, doc in fake.writes}
        self.assertEqual(docs["r2"], {"Reprocess Count": 1})
        self.assertEqual(docs["r1"]["Status"], "Reprocessed")
        self.assertEqual((out["repeat_enqueued"], out["repeat_failed"]), (1, 1))
        self.assertTrue([w for w in out["warnings"] if "job is too old" in w])

    def test_one_call_per_recipe(self):
        out, fake = self.go([self.flagged("r1"), self.flagged("r2", recipe="Other", recipe_id="70000002")])
        self.assertEqual(sorted(c[1].rsplit("/", 2)[1] for c in fake.urls("/repeat_jobs")), [RECIPE_ID, "70000002"])

    def test_at_most_repeat_limit_a_run(self):
        out, fake = self.go([self.flagged("r{:02d}".format(i)) for i in range(12)])
        self.assertEqual(len(fake.urls("/repeat_jobs")[0][2]["job_ids"]), 10)
        self.assertEqual((out["repeat_checked"], out["repeat_enqueued"]), (12, 10))
        self.assertTrue([w for w in out["warnings"] if "repeat_limit" in w])

    def test_dry_run_reruns_nothing(self):
        out, fake = self.go([self.flagged("r1")], dry_run=True)
        self.assertFalse(fake.urls("/repeat_jobs"))
        self.assertFalse(fake.writes)
        self.assertEqual(out["repeat_results"][0]["error"], "dry run: not rerun")
        self.assertIn("dry run", out["run_note"])

    def test_the_whole_answer_is_read_when_results_have_no_ids(self):
        fake = FakeHttp(repeat={"summary": {"total_requested": 2, "total_enqueued": 2}})
        original = en.http_json
        en.http_json = fake
        try:
            cfg, _ = en.settings({"workato_api_token": "t"})
            got = en.repeat_jobs_call(cfg, RECIPE_ID, ["a", "b"], en.time.time() + 20)
        finally:
            en.http_json = original
        self.assertTrue(got["a"]["enqueued"] and got["b"]["enqueued"])


class TestRunMode(Patched):
    def test_blank_and_alert_are_the_error_alert(self):
        out, _ = self.run_main(simple(ai="no", ai_reprocess="no"))
        self.assertEqual((out["run_mode"], out["emails"], out["look_used"]), ("alert", [], "new"))
        alert, _ = self.run_main(simple(ai="no", ai_reprocess="no", run_mode="alert"))
        self.assertEqual(alert["html"], out["html"])

    def test_an_unknown_mode_is_an_alert_with_a_warning(self):
        out, _ = self.run_main(simple(ai="no", ai_reprocess="no", run_mode="weekly"))
        self.assertEqual(out["run_mode"], "alert")
        self.assertTrue([w for w in out["warnings"] if "run_mode 'weekly'" in w])

    def test_aliases(self):
        cfg, _ = en.settings({"run_mode": "Digest"})
        self.assertEqual(cfg["run_mode"], "summary")
        cfg, _ = en.settings({"run_mode": "rerun"})
        self.assertEqual(cfg["run_mode"], "repeat")


class TestJira(Patched):
    """user, 2026-12-02: allowed_jira_ticket_creation (the Slack button), auto_create_jira_ticket (a ticket for every notified
    error, no button), jira_ticket_via_slack (the button only). The fields come from the alert's own analysis."""

    def facts(self, out):
        return json.loads(out["alert_json"])

    def test_on_by_default(self):
        # user, 2026-12-09: "Jira ticket should be there by default": blank switches = the button shows; a false hides it
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no"))
        self.assertEqual((out["jira_create"], out["jira_button"]), (False, True))
        self.assertTrue(out["jira_summary"].strip() and out["jira_description"].strip())
        facts = self.facts(out)
        self.assertEqual((facts["jira_button"], facts["jira_auto"], facts["jira_via_slack"]), (True, False, True))
        self.assertTrue(facts["jira"])
        for switch in ("allowed_jira_ticket_creation", "jira_ticket_via_slack"):
            for value in ("false", "no", False):
                out, _ = self.run_main(sample(ai="no", ai_reprocess="no", **{switch: value}))
                self.assertEqual((out["jira_button"], out["jira_create"]), (False, False), (switch, value))
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="false"))
        self.assertEqual((out["jira_summary"], out["jira_description"]), ("", ""))           # not allowed: no ticket fields at all
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", config_json=json.dumps({"allowed_jira_ticket_creation": "false"})))
        self.assertFalse(out["jira_button"])                                                 # also inside config_json
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="", jira_ticket_via_slack=""))
        self.assertTrue(out["jira_button"])                                                  # the live recipe passes blanks

    def test_allowed_gives_the_button_and_the_fields(self):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="true"))
        self.assertEqual([w for w in out["warnings"] if "jira" in w.lower()], [])
        self.assertEqual((out["jira_create"], out["jira_button"]), (False, True))
        self.assertTrue(out["jira_summary"].startswith("[PROD] Salesforce - AWS S3 UOL Application files Process - Function: 4 of 35,909"))
        self.assertLessEqual(len(out["jira_summary"]), 250)
        self.assertNotIn("\n", out["jira_summary"])
        self.assertEqual(out["jira_priority"], "High (P1)")                          # the alert's priority, in Jira's words
        self.assertEqual(out["jira_labels"], "workato-error,duplicate")
        d = out["jira_description"]
        for needle in ("h3. What happened", "h3. Impact", "h3. Error", "{noformat}", "Records Failed: 4",
                       "Error codes in the failed records: DUPLICATE_VALUE ×4", "h3. Likely cause", "From the playbook",
                       "h3. Next steps", "# Check the source", "h3. Details",
                       "* *Recipe:* [Salesforce - AWS S3 UOL Application files Process - Function|https://app.workato.com/recipes/70000001]",
                       "* *Job:* [j-TestJob1-abcdef-CD|", "* *Records:* 35,909 processed · 4 failed", "* *Reference:* #"):
            self.assertIn(needle, d, needle)
        self.assertNotIn("auto_create_jira_ticket", d)                                # only an automatic ticket says so
        self.assertIn("Why it matters: 4 of 35,909 UOL Application records didn't reach SFDC Services", out["jira_business_value"])
        self.assertIn("When it is fixed: UOL Application data from Amazon S3 reaches SFDC Services again.", out["jira_business_value"])
        self.assertIn("Will not auto retry", out["jira_impact"])
        facts = self.facts(out)
        self.assertEqual((facts["jira_button"], facts["jira_auto"]), (True, False))
        self.assertEqual(facts["jira"]["summary"], out["jira_summary"])
        self.assertLess(len(facts["jira"]["description_short"]), len(facts["jira"]["description"]))
        self.assertIn("h3. Details", facts["jira"]["description_short"])

    def test_no_failed_record_rows_go_in(self):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="true"))
        data = sample()
        values = [r["value1"] for r in data["dataArray"] if r.get("value1")]
        for value in values:
            self.assertNotIn(value, out["jira_description"])
            self.assertNotIn(value, out["jira_business_value"])

    def test_via_slack_off_takes_only_the_button_away(self):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="true", jira_ticket_via_slack="false"))
        self.assertEqual((out["jira_button"], out["jira_create"]), (False, False))
        self.assertTrue(out["jira_summary"])
        self.assertIs(self.facts(out)["jira_via_slack"], False)

    def test_via_slack_true_alone_gives_the_button(self):
        # user, 2026-12-02: a call with only "Jira ticket via Slack = true" expected the button
        for value in ("true", "yes", True):
            out, _ = self.run_main(sample(ai="no", ai_reprocess="no", jira_ticket_via_slack=value))
            self.assertEqual((out["jira_button"], out["jira_create"]), (True, False), value)
            self.assertTrue(out["jira_summary"])
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", config_json=json.dumps({"jira_ticket_via_slack": "true"})))
        self.assertTrue(out["jira_button"])                                         # the recipe passes it inside config_json
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", config_json=json.dumps({"jira_ticket_via_slack": "true",
                                                                       "allowed_jira_ticket_creation": ""})))
        self.assertTrue(out["jira_button"])                                         # a blank switch is not a "no"
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", jira_ticket_via_slack="true", allowed_jira_ticket_creation="false"))
        self.assertEqual((out["jira_button"], out["jira_summary"]), (False, ""))   # "not allowed" wins
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", config_json=json.dumps({"jira_ticket_via_slack": "", "allowed_jira_ticket_creation": ""})))
        self.assertEqual(out["jira_button"], True)                                 # both blank: the button shows (2026-12-09)

    def test_auto_creates_for_a_notified_error_without_a_button(self):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", auto_create_jira_ticket="true"))
        self.assertEqual((out["send_email"], out["jira_create"], out["jira_button"]), (True, True, False))
        self.assertTrue(out["jira_description"].endswith(en.JIRA_AUTO_FOOTER))
        facts = self.facts(out)
        self.assertEqual((facts["jira_auto"], facts["jira_button"]), (True, False))
        self.assertNotIn("auto_create_jira_ticket", facts["jira"]["description"])   # the button's copy has no auto footer
        both, _ = self.run_main(sample(ai="no", ai_reprocess="no", auto_create_jira_ticket="yes", allowed_jira_ticket_creation="yes"))
        self.assertEqual((both["jira_create"], both["jira_button"]), (True, False))  # auto wins: never a ticket twice

    def test_auto_never_for_a_deferred_call(self):
        out, _ = self.run_main(sample(ai="no", ai_reprocess="no", auto_create_jira_ticket="true", frequency="7"))
        self.assertEqual((out["send_email"], out["look_used"], out["jira_create"], out["jira_summary"]), (False, "log_only", False, ""))

    def test_auto_never_for_an_error_being_retried(self):
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", auto_create_jira_ticket="true"),
                                  FakeHttp(azure=AZURE_YES))
        self.assertTrue(out["reprocess_enqueued"])
        self.assertEqual((out["send_email"], out["jira_create"]), (False, False))
        self.assertTrue(out["jira_summary"])                                         # worked out, just not created

    def test_the_ai_story_is_used_when_azure_answered(self):
        answer = dict(AZURE_YES, reprocessable="no", reprocess_reason="Reconnect first.")
        out, fake = self.run_main(simple(workato_api_token="t", azure_api_key="k", allowed_jira_ticket_creation="true"),
                                  FakeHttp(azure=answer))
        self.assertEqual(out["explanation_source"], "ai")
        self.assertEqual(len(fake.urls("api.openai.com/v1/responses")), 1)                       # no second AI call for the ticket
        self.assertTrue(out["jira_summary"].startswith("[PROD] Lead Sync - RealTime: Salesforce sign-in failed for Lead Sync"))
        self.assertIn("*Salesforce sign-in failed for Lead Sync.*\nLeads did not sync.", out["jira_description"])
        self.assertIn("From the AI analysis of this alert: check it before acting.", out["jira_description"])
        self.assertIn("* Token expired", out["jira_description"])
        self.assertIn("# Reconnect", out["jira_description"])
        self.assertIn("Salesforce sign-in failed for Lead Sync. Leads did not sync.", out["jira_business_value"])

    def test_priorities_and_their_override(self):
        for given, want in (("Critical", "Highest (P0)"), ("High", "High (P1)"), ("Medium", "Medium (P2)"), ("Low", "Low (P3)"),
                            ("", "Medium (P2)")):
            out, _ = self.run_main(simple(ai="no", ai_reprocess="no", priority=given, allowed_jira_ticket_creation="true"))
            self.assertEqual(out["jira_priority"], want, given)
        out, _ = self.run_main(simple(ai="no", ai_reprocess="no", priority="Critical", allowed_jira_ticket_creation="true",
                                      config_json=json.dumps({"jira_priorities": {"critical": "High (P1)"}})))
        self.assertEqual(out["jira_priority"], "High (P1)")

    def test_labels_input(self):
        out, _ = self.run_main(simple(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="true", jira_labels="integration, on call"))
        self.assertEqual(out["jira_labels"], "integration,on-call,auth")

    def test_wiki_markup_is_escaped_and_emails_masked(self):
        out, _ = self.run_main(simple(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="true", recipe_name="[FIN] Pay | sync",
                                      error_details="No user for jane.doe@example.com in {org} [x]"))
        d, b = out["jira_description"], out["jira_business_value"]
        self.assertNotIn("jane.doe@example.com", d + b + out["jira_summary"] + out["jira_impact"])
        self.assertIn("•••@example.com", d)
        self.assertIn("{noformat}\nNo user for •••@example.com in {org} [x]\n{noformat}", d)   # as it is, inside noformat
        self.assertIn("* *Recipe:* [FIN Pay sync|https://app.workato.com/recipes/70000001]", d)   # a link label cannot hold [ ] |
        self.assertNotIn("[[FIN]", d)
        self.assertIn("\\[FIN\\] Pay \\| sync", d)                                  # the recipe name in prose: escaped

    def test_a_failing_draft_never_costs_the_email(self):
        original = en.jira_draft
        en.jira_draft = lambda ctx: 1 / 0
        try:
            out, _ = self.run_main(sample(ai="no", ai_reprocess="no", allowed_jira_ticket_creation="true"))
        finally:
            en.jira_draft = original
        self.assertTrue(out["html"])
        self.assertEqual((out["jira_button"], out["jira_summary"]), (False, ""))
        self.assertTrue(any(w.startswith("Jira ticket fields not built: ZeroDivisionError") for w in out["warnings"]))
        self.assertIsNone(self.facts(out)["jira"])


class TestSchemas(unittest.TestCase):
    def load(self, name):
        with open(os.path.join(HERE, name), encoding="utf-8") as handle:
            return json.load(handle)

    def test_input_schema_is_what_main_reads(self):
        names = [f["name"] for f in self.load("error_notification_input_schema.json")]
        self.assertEqual(names, list(en.INPUT_NAMES))

    def test_the_old_parameters_are_unchanged(self):
        old = self.load("email_input_schema.json")
        new = self.load("error_notification_input_schema.json")[: len(old)]
        self.assertEqual(old, new)

    def test_output_schema_is_what_main_returns(self):
        names = [f["name"] for f in self.load("error_notification_output_schema.json")]
        out = en.main(sample(ai="no", ai_reprocess="no"))
        self.assertEqual(names, [k for k, _ in en.OUTPUT_DEFAULTS])
        self.assertEqual(set(out), set(names))
        row = next(f for f in self.load("error_notification_output_schema.json") if f["name"] == "table_row")
        self.assertEqual([p["name"] for p in row["properties"]], [k for k, _ in en.TABLE_ROW_KEYS])


CSV = os.path.join(os.path.dirname(HERE), "data_table_error_notification_tbl.csv")   # the shared export is one folder up


@unittest.skipUnless(os.path.exists(CSV), "the data table export isn't here")
class TestRealExport(unittest.TestCase):
    def test_most_errors_get_a_category(self):
        rows = en.load_history_csv(CSV)
        rules = en.category_rules({})
        messages = [r["Error Message"] for r in rows if r["Error Message"].strip()]
        unknown = sum(1 for m in messages if en.classify(m, rules) == "unknown")
        self.assertLess(unknown / float(len(messages)), 0.15, unknown)

    def test_every_row_reads(self):
        rows = en.load_history_csv(CSV)
        cfg, _ = en.settings({})
        ctx = en.build_context({}, cfg, en.parse_dt(NOW, en.get_tz("America/Los_Angeles")))
        self.assertEqual(len(en.normalize_history(rows, ctx)), len(rows))


class TestTriggerParameters(unittest.TestCase):
    """The error recipe's trigger (error_v2/error_alert_recipe_input_schema.json, the live trigger of 44908641) lets a caller steer the email.
    Each new field rides to this step: five become step inputs (the live recipe keeps today's value when the caller leaves them blank), the
    others travel in config_json under the setting's own name. Every old field stays (2026-12-01: dropping fields made the user angry)."""

    OLD = ["to_email_address", "subject", "allowed_user_ids", "allowed_jira_user_ids", "mail_msg", "job_url", "recipe_name", "error_details",
           "priority", "sourceSystem", "targetSystem", "sourceObject", "targetObject", "ErroredApp", "ErroredAction", "stepNumber", "retry_count",
           "file_name", "file_content", "column1Name", "column1Width", "column2Name", "column2Width", "column3Name", "column3Width",
           "column4Name", "column4Width", "column5Name", "column5Width", "frequency", "error_limit", "dataArray", "sch_run", "reprocess",
           "calling_master_job_id", "is_Repeated", "ai", "retry_keywords", "ai_instructions", "auto_escalate", "run_mode", "summary_to",
           "dry_run", "slack_channel_id", "slack_features", "slack_buttons", "reprocess_via_slack", "allowed_jira_ticket_creation",
           "auto_create_jira_ticket", "jira_ticket_via_slack", "slack_mention", "slack_thread_ts", "slack_trigger_payload"]
    # trigger field -> the setting of this step it becomes
    NEW = {"email_detail": "detail", "email_sections": "sections", "email_show_sections": "show_sections",
           "email_hide_sections": "hide_sections", "email_look": "look", "email_subject_format": "subject_format",
           "email_max_table_rows": "max_table_rows", "email_show_developer": "show_developer", "email_show_editor": "show_editor",
           "email_history": "history", "escalate_after": "escalate_after", "runbook_url": "runbook_url",
           "integration_name": "integration_name", "owner": "owner", "respond_within": "respond_within",
           "business_impact": "business_impact", "ai_reprocess": "ai_reprocess",
           "notify_via": "notify_via"}                                                  # notify_via: user, 2026-12-07     # ai_reprocess: user, 2026-12-07

    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(HERE), "error_alert_recipe_input_schema.json")
        with open(path, encoding="utf-8") as handle:
            cls.fields = json.load(handle)
        cls.by = {f["name"]: f for f in cls.fields}

    def test_every_old_field_is_still_there(self):
        self.assertEqual([n for n in self.OLD if n not in self.by], [])

    def test_the_new_fields_are_optional_text_with_a_hint(self):
        for name in self.NEW:
            f = self.by[name]
            self.assertEqual((f["control_type"], f["type"], f["optional"]), ("text", "string", True), name)
            self.assertTrue(f["hint"].strip(), name)

    def test_each_new_field_becomes_a_real_setting_of_this_step(self):
        names = {spec[0] for spec in en.SETTINGS}
        for trigger, setting in self.NEW.items():
            self.assertIn(setting, names, trigger)

    def test_no_name_is_listed_twice_and_nothing_else_was_added(self):
        listed = [f["name"] for f in self.fields]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(sorted(set(listed) - set(self.OLD)), sorted(self.NEW))

    def test_the_section_names_in_the_hints_are_the_real_ones(self):
        for name in ("email_sections", "email_show_sections", "email_hide_sections"):
            for section in [n for n, _ in en.SECTION_HELP]:
                self.assertIn(section, self.by[name]["hint"], (name, section))

    def test_settings_arrive_through_config_json_and_blank_means_the_default(self):
        cfg = en.settings({"config_json": json.dumps({"sections": "hero,error", "hide_sections": "history", "history": "no", "escalate_after": "7",
                                                       "owner": "Team A"}), "detail": "brief"})
        cfg = cfg[0] if isinstance(cfg, tuple) else cfg
        self.assertEqual((cfg["sections"], cfg["hide_sections"], cfg["history"], cfg["escalate_after"], cfg["owner"], cfg["detail"]),
                         ("hero,error", "history", False, 7, "Team A", "brief"))
        blank = en.settings({"config_json": json.dumps({k: "" for k in self.NEW.values()})})
        blank = blank[0] if isinstance(blank, tuple) else blank
        self.assertEqual((blank["history"], blank["escalate_after"], blank["sections"]), (True, 5, ""))


class TestOpenAIResponses(unittest.TestCase):
    """openai_responses: the one model call, on OpenAI's Responses API (the inputs keep their azure_* names)."""

    class Http(object):
        def __init__(self, *answers):
            self.answers = list(answers)
            self.calls = []

        def __call__(self, method, url, headers, payload=None, timeout=12):
            self.calls.append((method, url, payload, dict(headers or {}), timeout))
            return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def cfg(self, **kw):
        base = {"azure_api_key": "sk-test", "azure_url": en.OPENAI_URL, "ai_temperature": 0.2, "ai_max_tokens": 900}
        base.update(kw)
        return base

    def ask(self, http, cfg=None, user='{"a": 1}', max_tokens=900, seconds=60):
        import time
        return en.openai_responses(cfg if cfg is not None else self.cfg(), "SYS", user, max_tokens, time.time() + seconds, http=http)

    OK = (responses_body('{"ok": 1}'), None)

    def test_default_url_and_alias(self):
        self.assertEqual(en.OPENAI_URL, "https://api.openai.com/v1/responses")
        self.assertEqual(en.AZURE_URL, en.OPENAI_URL)
        self.assertEqual([s[2] for s in en.SETTINGS if s[0] == "azure_url"], [en.OPENAI_URL])

    def test_bearer_key_headers_and_payload_shape(self):
        http = self.Http(self.OK)
        self.assertEqual(self.ask(http), ('{"ok": 1}', ""))
        method, url, payload, headers, _ = http.calls[0]
        self.assertEqual((method, url), ("POST", "https://api.openai.com/v1/responses"))
        self.assertEqual(headers, {"Authorization": "Bearer sk-test", "Content-Type": "application/json"})
        self.assertEqual(payload, {"model": "gpt-5.4-mini", "instructions": "SYS", "input": '{"a": 1}\n\nReturn JSON only.',
                                   "store": False, "max_output_tokens": 1400, "reasoning": {"effort": "low"},
                                   "text": {"format": {"type": "json_object"}}})
        self.assertNotIn("temperature", payload)

    def test_the_word_json_is_not_added_twice(self):
        http = self.Http(self.OK)
        self.ask(http, user="answer in JSON please")
        self.assertEqual(http.calls[0][2]["input"], "answer in JSON please")

    def test_a_pasted_bearer_prefix_is_stripped(self):
        http = self.Http(self.OK)
        self.ask(http, self.cfg(azure_api_key="Bearer sk-test"))
        self.assertEqual(http.calls[0][3]["Authorization"], "Bearer sk-test")

    def test_a_warm_temperature_has_no_reasoning_and_keeps_the_temperature(self):
        http = self.Http(self.OK)
        self.ask(http, self.cfg(ai_temperature=0.7), max_tokens=900)
        payload = http.calls[0][2]
        self.assertEqual((payload["reasoning"], payload["temperature"], payload["max_output_tokens"]),
                         ({"effort": "none"}, 0.7, 900))
        http = self.Http(self.OK)
        self.ask(http, self.cfg(ai_temperature=0.7), max_tokens=5)
        self.assertEqual(http.calls[0][2]["max_output_tokens"], 16)

    def test_the_exact_limit_is_0_3(self):
        for temperature, effort in ((0.0, "low"), (0.3, "low"), (0.31, "none")):
            http = self.Http(self.OK)
            self.ask(http, self.cfg(ai_temperature=temperature))
            self.assertEqual(http.calls[0][2]["reasoning"]["effort"], effort, temperature)

    def test_the_old_azure_url_is_ignored(self):
        for old in ("https://cour-servicenow-1.openai.azure.com/openai/deployments/gpt-4o/chat/completions?api-version=2024-10-21",
                    "HTTPS://X.OPENAI.AZURE.COM/x", ""):
            http = self.Http(self.OK)
            self.ask(http, self.cfg(azure_url=old))
            self.assertEqual(http.calls[0][1], en.OPENAI_URL)

    def test_another_url_is_kept(self):
        http = self.Http(self.OK)
        self.ask(http, self.cfg(azure_url="https://proxy.example.com/v1/responses"))
        self.assertEqual(http.calls[0][1], "https://proxy.example.com/v1/responses")

    def test_text_is_joined_across_items_and_parts(self):
        body = {"output": [{"type": "reasoning", "summary": []},
                           {"type": "message", "content": [{"type": "output_text", "text": '{"a":'},
                                                           {"type": "refusal", "refusal": "x"},
                                                           {"type": "output_text", "text": ' 1}'}]},
                           {"type": "message", "content": [{"type": "output_text", "text": "!"}]}]}
        self.assertEqual(self.ask(self.Http((body, None))), ('{"a": 1}!', ""))

    def test_output_text_is_accepted(self):
        self.assertEqual(self.ask(self.Http(({"output_text": '{"b": 2}'}, None))), ('{"b": 2}', ""))

    def test_incomplete_with_no_text_is_an_error(self):
        body = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                "output": [{"type": "reasoning", "summary": []}]}
        text, err = self.ask(self.Http((body, None)))
        self.assertIsNone(text)
        self.assertTrue(err.startswith("openai: no text in the response"), err)
        self.assertIn("max_output_tokens", err)

    def test_unexpected_shapes_and_an_error_object(self):
        self.assertEqual(self.ask(self.Http(({"unexpected": True}, None))), (None, "openai: unexpected response shape"))
        self.assertEqual(self.ask(self.Http((["x"], None))), (None, "openai: unexpected response shape"))
        text, err = self.ask(self.Http(({"error": {"message": "nope"}}, None)))
        self.assertEqual(text, None)
        self.assertTrue(err.startswith("openai: ") and "nope" in err, err)

    def test_a_400_is_retried_once_in_the_plain_shape(self):
        http = self.Http(("x", "api.openai.com 400: unsupported parameter"), self.OK)
        cfg = self.cfg(ai_temperature=0.7)
        self.assertEqual(self.ask(http, cfg), ('{"ok": 1}', ""))
        self.assertEqual(len(http.calls), 2)
        first, second = http.calls[0][2], http.calls[1][2]
        self.assertEqual((first["reasoning"], first["temperature"]), ({"effort": "none"}, 0.7))
        self.assertEqual(second["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", second)
        self.assertEqual(second["max_output_tokens"], 1400)

    def test_the_plain_shape_is_remembered_for_later_calls(self):
        http = self.Http(("x", "api.openai.com 400: no"), self.OK)
        cfg = self.cfg(ai_temperature=0.7)
        self.ask(http, cfg)
        self.ask(http, cfg)
        self.assertEqual(len(http.calls), 3)
        self.assertNotIn("temperature", http.calls[2][2])

    def test_a_400_in_the_plain_shape_is_not_retried_again(self):
        http = self.Http((None, "api.openai.com 400: bad"))
        text, err = self.ask(http)
        self.assertEqual(len(http.calls), 2)                     # one retry, never more
        self.assertTrue(err.startswith("openai: api.openai.com 400"), err)
        http = self.Http((None, "api.openai.com 400: bad"))
        cfg = self.cfg(openai_plain=True)
        self.ask(http, cfg)
        self.assertEqual(len(http.calls), 1)

    def test_other_errors_are_not_retried(self):
        for err in ("api.openai.com 401: bad key", "api.openai.com 429: slow down", "api.openai.com 500: oops",
                    "api.openai.com: TimeoutError: timed out"):
            http = self.Http((None, err))
            self.assertEqual(self.ask(http), (None, "openai: " + err))
            self.assertEqual(len(http.calls), 1, err)

    def test_no_retry_when_less_than_three_seconds_remain(self):
        http = self.Http((None, "api.openai.com 400: no"), self.OK)
        text, err = self.ask(http, seconds=2)
        self.assertEqual(len(http.calls), 1)
        self.assertTrue(err.startswith("openai: api.openai.com 400"), err)
        self.assertEqual(http.calls[0][4], 3)                    # the timeout never drops under 3 seconds

    def test_the_timeout_is_capped_at_30_seconds(self):
        http = self.Http(self.OK)
        self.ask(http, seconds=600)
        self.assertEqual(http.calls[0][4], 30)


class TestOpenAIThroughMain(Patched):
    """The same call through main(): the request the recipe's inputs produce."""

    def test_defaults_send_the_responses_request(self):
        out, fake = self.run_main(sample(workato_api_token="t", azure_api_key="k", ai="yes"), FakeHttp(azure=AZURE_YES))
        calls = fake.urls("api.openai.com/v1/responses")
        self.assertEqual(len(calls), 1)
        method, url, payload, headers = calls[0]
        self.assertEqual(headers["Authorization"], "Bearer k")
        self.assertEqual(payload["max_output_tokens"], 900 + en.OPENAI_REASONING_ROOM)
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", payload)
        self.assertNotIn("messages", payload)
        self.assertEqual(out["explanation_source"], "ai")

    def test_the_old_azure_url_in_a_recipe_still_reaches_openai(self):
        old = "https://cour-servicenow-1.openai.azure.com/openai/deployments/gpt-4o/chat/completions?api-version=2024-10-21"
        out, fake = self.run_main(sample(workato_api_token="t", azure_api_key="k", ai="yes", azure_url=old), FakeHttp(azure=AZURE_YES))
        self.assertEqual(len(fake.urls("api.openai.com/v1/responses")), 1)
        self.assertEqual(out["explanation_source"], "ai")

    def test_a_400_is_retried_in_the_plain_shape_and_the_story_still_arrives(self):
        class Refusing400(FakeHttp):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                if "api.openai.com" in url and "temperature" in payload:
                    self.calls.append((method, url, payload, dict(headers or {})))
                    return None, "api.openai.com 400: unsupported parameter: temperature"
                return FakeHttp.__call__(self, method, url, headers, payload, timeout)
        out, fake = self.run_main(sample(workato_api_token="t", azure_api_key="k", ai="yes", ai_temperature="0.8"),
                                  Refusing400(azure=AZURE_YES))
        calls = fake.urls("api.openai.com/v1/responses")
        self.assertEqual(len(calls), 2)
        self.assertIn("temperature", calls[0][2])
        self.assertNotIn("temperature", calls[1][2])
        self.assertEqual((out["explanation_source"], out["ai_error"]), ("ai", ""))

    def test_a_401_is_captured_and_not_retried(self):
        class Refusing401(FakeHttp):
            def __call__(self, method, url, headers, payload=None, timeout=12):
                if "api.openai.com" in url:
                    self.calls.append((method, url, payload, dict(headers or {})))
                    return None, "api.openai.com 401: bad key"
                return FakeHttp.__call__(self, method, url, headers, payload, timeout)
        out, fake = self.run_main(sample(workato_api_token="t", azure_api_key="k", ai="yes"), Refusing401())
        self.assertEqual(len(fake.urls("api.openai.com")), 1)
        self.assertTrue(out["ai_error"].startswith("openai: api.openai.com 401"), out["ai_error"])
        self.assertTrue(out["ok"])



# ------------------------------------------------------------------- 2026-12-14 layout
#
# user, 2026-12-14 (after an outside review of the 13 Dec Customer Pulse alert): the facts at the top on one quiet line, mild
# colours, the flow boxes shortened to one line, the history as a chart only (the rest behind show_sections), the buttons
# under the error, technical details last, no number said twice. "Make it generic ... don't make it only for this error":
# every test below runs on more than one kind of error.

with open(os.path.join(HERE, "testdata", "customer_pulse_input.json"), encoding="utf-8") as handle:
    PULSE = json.load(handle)

PLAIN_401 = {"to_email_address": "a@example.com", "subject": "NetSuite invoice sync stopped", "recipe_name": "NetSuite - Invoice to EDS",
             "job_url": "https://app.workato.com/recipes/{}/job/{}".format(RECIPE_ID, JOB), "priority": "High",
             "error_details": "Request failed: 401 Unauthorized. The access token is invalid or has expired.",
             "sourceSystem": "NetSuite", "targetSystem": "EDS", "sourceObject": "Invoice", "targetObject": "invoices_raw",
             "ErroredApp": "netsuite", "ErroredAction": "search_records", "stepNumber": "4", "env": "prod", "now": NOW}


def today(base, **extra):
    """An input with today's defaults: nothing pinned but AI off and detail full (what the live recipe asks for)."""
    data = copy.deepcopy(base)
    data.pop("_note", None)
    data.update(ai="no", ai_reprocess="no", detail="full")
    data.update(extra)
    return data


def strip_of(html):
    match = re.search(r'<table class="glance".*?</table>', html, re.S)
    return match.group(0) if match else ""


def cells_of(html):
    strip = strip_of(html)
    labels = re.findall(r'text-transform:uppercase;color:#[0-9A-F]{6};white-space:nowrap">([^<]+)</div>', strip)
    values = [htmllib.unescape(re.sub(r"<[^>]+>|&nbsp;|&#9679;", "", v)).strip()
              for v in re.findall(r'<div class="gval"[^>]*>(.*?)</div>', strip, re.S)]
    return dict(zip(labels, values))


def strip_today(base, **extra):
    return today(base, glance_style="strip", **extra)


class TestGlanceTop(Patched):
    """glance = top with glance_style = strip: one strip of facts under the logo, before the error card, cells on one line.
    (The default glance_style is pills: TestGlancePills.)"""

    def test_the_strip_opens_the_email_before_the_error(self):
        for base in (SAMPLE, PULSE, PLAIN_401):
            out = en.main(strip_today(base))
            html = out["html"]
            strip = strip_of(html)
            self.assertTrue(strip, base["recipe_name"])
            self.assertLess(html.index('class="glance"'), html.index('class="emsg"'))           # before the error card
            self.assertEqual(strip.count("<tr>"), 1)                                            # one line of cells
            self.assertNotIn("At a glance", html)                                               # no second copy lower down
            self.assertNotIn("priority</b>", html)                                              # no bold priority pill
            self.assertEqual(out["sections_rendered"][:2], ["hero", "status"])
            cells = cells_of(html)
            self.assertEqual(list(cells)[:1], ["Priority"])
            self.assertIn("Auto retry", cells)
            self.assertIn("Error type", cells)

    def test_the_cells_follow_the_data_of_any_error(self):
        pulse = cells_of(en.main(strip_today(PULSE))["html"])
        self.assertEqual(pulse["Priority"], "Critical")
        self.assertEqual(pulse["Impact"], "Partial · 0.6% failed")             # 57 of 9,894
        self.assertEqual(pulse["Auto retry"], "No")
        uol = cells_of(en.main(strip_today(SAMPLE))["html"])
        self.assertEqual(uol["Impact"], "Partial · <0.1% failed")              # 4 of 35,909
        plain = cells_of(en.main(strip_today(PLAIN_401))["html"])
        self.assertNotIn("Impact", plain)                                       # no counts in the error: no impact cell
        self.assertNotIn("Seen", plain)                                         # no history read: no recurrence cell
        self.assertEqual(plain["Priority"], "High")

    def test_the_time_moves_to_the_top_right(self):
        html = en.main(strip_today(PLAIN_401))["html"]
        self.assertNotIn(">When<", strip_of(html))
        self.assertLess(html.index("19 Nov · 9:11 AM"), html.index('class="glance"'))

    def test_seen_comes_from_the_error_log(self):
        rows = [row(1), row(2), row(3)]
        out, _ = self.run_main(strip_today(PLAIN_401, workato_api_token="t", error_details=rows[0]["Error Message"],
                                     recipe_name="Lead Sync - RealTime"), FakeHttp(rows=rows))
        self.assertEqual(cells_of(out["html"]).get("Seen"), "4× in 7 days")

    def test_below_keeps_the_pills_after_the_records(self):
        out = en.main(strip_today(SAMPLE, glance="below"))
        self.assertFalse(strip_of(out["html"]))
        self.assertIn("At a glance", out["html"])
        self.assertIn("High priority", out["html"])
        self.assertLess(out["sections_rendered"].index("records"), out["sections_rendered"].index("status"))

    def test_without_the_header_the_strip_has_the_time(self):
        out = en.main(strip_today(SAMPLE, hide_sections="hero"))
        self.assertIn("When", cells_of(out["html"]))
        self.assertIn("status", out["sections_rendered"])

    def test_bad_values_fall_back(self):
        out = en.main(strip_today(SAMPLE, glance="sideways", flow_layout="zigzag", section_order="random"))
        for name in ("glance", "flow_layout", "section_order"):
            self.assertTrue(any(w.startswith(name + " '") for w in out["warnings"]), name)
        self.assertTrue(strip_of(out["html"]))

    def test_impact_tiers(self):
        def ctx(total, failed, rows=0):
            return SimpleNamespace(total=total, failed=failed, rate=None if not total else 100.0 * (total - failed) / total,
                                   rec={"count": rows})
        self.assertEqual(en.glance_impact(ctx(100, 100))[:2], ("All records failed", "red"))
        self.assertEqual(en.glance_impact(ctx(100, 60))[:2], ("Major · 60% failed", "red"))
        self.assertEqual(en.glance_impact(ctx(7824, 49))[:2], ("Partial · 0.6% failed", "amber"))
        self.assertIn("49 of 7,824 records failed", en.glance_impact(ctx(7824, 49))[2])
        self.assertIsNone(en.glance_impact(ctx(100, 0)))
        self.assertIsNone(en.glance_impact(ctx(None, None)))
        self.assertEqual(en.glance_impact(ctx(None, None, rows=3))[0], "3 records failed")
        self.assertEqual([en.failed_share(f, t) for f, t in ((1, 5000), (3, 100), (125, 1000))], ["<0.1%", "3%", "12%"])

    def test_the_strip_keeps_to_one_line(self):
        ctx = SimpleNamespace(cfg={"max_width": 0}, cols=[], rows=[], sections=[])
        grey = en.GLANCE_TONES["grey"]
        few = [("Priority", "High", grey, ""), ("Error type", "Duplicate record", grey, "")]
        cells, style, one_line = en.glance_fit(ctx, few)
        self.assertEqual((cells, style, one_line), (few, en.GLANCE_STYLES[0], True))
        many = few + [("Impact", "Partial · <0.1% failed", grey, ""), ("Auto retry", "No", grey, ""),
                      ("Seen", "First in 90 days", grey, ""), ("Also in", "1 other recipe", grey, "")]
        cells, style, one_line = en.glance_fit(ctx, many)
        self.assertTrue(one_line)
        self.assertEqual(style, en.GLANCE_STYLES[1])                             # six cells: the tighter style
        crowded = many + [("Error type", "Authentication / connection and more words", grey, "")]
        cells, style, one_line = en.glance_fit(ctx, crowded)
        self.assertNotIn("Also in", [c[0] for c in cells])                       # gave way ...
        self.assertIn("also logged it", dict((c[0], c[3]) for c in cells)["Seen"])   # ... into the hover of Seen
        html = en.main(strip_today(SAMPLE))["html"]
        self.assertIn("white-space:nowrap\">", strip_of(html).replace('white-space:nowrap">Priority', ""))


class TestGlancePills(unittest.TestCase):
    """glance_style = pills (default; user, 2026-12-14: "just use old format, but make those a bit small"): the 2.1 pills,
    smaller and lighter, at the top, one line, no time pill (the time is top right)."""

    def test_the_old_pills_small_at_the_top(self):
        for base in (SAMPLE, PULSE, PLAIN_401):
            out = en.main(today(base))
            html = out["html"]
            self.assertIn('<div class="glance"', html)
            glance = html[html.index('<div class="glance"'):html.index('class="emsg"')]
            self.assertIn("priority", glance)
            self.assertIn("auto retr", glance)                                     # "Will not auto retry" and the like
            self.assertIn("font:500 11px/1.5", glance)                             # smaller and lighter than 600 12px
            self.assertNotIn("font:600 12px", glance)
            self.assertNotIn("<b>", glance)
            self.assertNotIn("9:11 AM PST</span></div>", glance)                   # no time pill
            self.assertNotIn("At a glance", html)
            self.assertEqual(out["sections_rendered"][:2], ["hero", "status"])

    def test_strip_is_one_input_away(self):
        html = en.main(today(SAMPLE, glance_style="strip"))["html"]
        self.assertIn('<table class="glance"', html)

    def test_pills_stay_on_one_line(self):
        """user, 2026-12-14: "5-6 boxes in a row, nothing should come to a new line": one table row, one pill a cell."""
        for base in (SAMPLE, PULSE, PLAIN_401):
            html = en.main(today(base))["html"]
            start = html.index('<div class="glance"')
            glance = html[start:html.index("</table></div>", start)]
            self.assertEqual(glance.count("<tr>"), 1)
            self.assertGreaterEqual(glance.count('class="gpill"'), 3)
            self.assertIn(".gpill{display:inline-block", html)                     # a phone may still wrap them

    def test_pills_that_do_not_fit_give_way_from_the_end(self):
        html = en.main(today(PULSE, max_width="480"))["html"]
        glance = html[html.index('<div class="glance"'):html.index('class="emsg"')]
        self.assertEqual(glance.count('class="gpill"'), en.GLANCE_PILLS_KEEP)      # priority, retry, kind of error
        self.assertIn("priority", glance)
        wide = en.main(today(PULSE))["html"]
        self.assertGreater(wide[wide.index('<div class="glance"'):wide.index('class="emsg"')].count('class="gpill"'), 3)


class TestBlueAccent(unittest.TestCase):
    """accent = blue (default; user, 2026-12-14: "blue accent was good, keep that accent"): under the mild palette the
    accents are Coursera blue; outputs and Slack keep the priority's own colour."""

    def test_accents_are_blue_and_outputs_keep_the_priority_colour(self):
        out = en.main(today(PULSE))
        self.assertIn("border-left:5px solid #0056D2", out["html"])
        self.assertEqual(out["severity_color"], "#DC2626")
        self.assertEqual(out["html"].count("#DC2626") + out["html"].count(en.mild_shade("#DC2626")), 2)   # banner cross + label

    def test_severity_accent_brings_the_priority_colour_back(self):
        html = en.main(today(PULSE, accent="severity"))["html"]
        self.assertNotIn("border-left:5px solid #0056D2", html)


class TestFlowLine(Patched):
    """flow_layout = line (default): Source > Workato > Target as small chips on one line; boxes = the three big boxes."""

    def test_one_thin_line_with_the_failing_hop_marked(self):
        for base, failed in ((PULSE, "SFDC Enterprise"), (PLAIN_401, "NetSuite")):
            html = en.main(today(base))["html"]
            self.assertNotIn("FAILED HERE", html)
            self.assertNotIn('class="flowcell', html)
            self.assertEqual(html.count('title="Failed here:'), 1, base["recipe_name"])
            chip = html[html.index('title="Failed here:'):]
            self.assertIn("&#10006;", chip[:900])
            self.assertIn(">{}</span>".format(failed), chip[:900])
            self.assertIn("Where it broke", html)

    def test_long_names_are_cut_with_the_whole_name_on_hover(self):
        html = en.main(today(PULSE))["html"]
        self.assertIn("salesforce_customer_pulse_e…", html)
        self.assertIn("salesforce_customer_pulse_export", html)                # in the chip's hover text

    def test_a_missing_side_is_left_out(self):
        data = today(PLAIN_401)
        data.pop("sourceSystem"), data.pop("sourceObject")
        html = en.main(data)["html"]
        line = html[html.index("Where it broke"):html.index("Where it broke") + 3000]
        self.assertEqual(line.count("&#8594;"), 1)                              # Workato -> EDS only

    def test_boxes_bring_back_the_big_boxes(self):
        html = en.main(today(PULSE, flow_layout="boxes"))["html"]
        self.assertIn("FAILED HERE", html)
        self.assertIn('class="flowcell', html)

    def test_flow_is_low(self):
        """user, 2026-12-14: "reduce the size of source, target and workato box, lessen the height"."""
        line = en.main(today(PULSE))["html"]
        self.assertIn("margin:2px 0;padding:0 7px;", line)
        boxes = en.main(today(PULSE, flow_layout="boxes"))["html"]
        self.assertIn("padding:5px 8px;text-align:center", boxes)
        self.assertNotIn("padding:12px 10px;text-align:center", boxes)


class TestHistoryChartOnly(Patched):
    """The failure history shows its chart and one short line; show_sections brings the other parts back."""

    ROWS = [row(1), row(2), row(3, status="Reprocessed"), row(9)]

    def history(self, **extra):
        out, _ = self.run_main(today(PLAIN_401, workato_api_token="t", recipe_name="Lead Sync - RealTime",
                                     error_details=self.ROWS[0]["Error Message"], **extra), FakeHttp(rows=self.ROWS))
        return out["html"]

    def test_the_chart_and_one_line_by_default(self):
        html = self.history()
        self.assertIn("Failure history", html)
        self.assertIn('class="hv-bar"', html)                                    # the chart
        self.assertIn("<b>4 failures</b> in the last 90 days", html)
        self.assertNotIn("Recent similar failures", html)
        self.assertNotIn("Most common errors", html)
        self.assertNotIn("in the last 7 days counting this one", html)          # the long summary

    def test_show_sections_brings_each_part_back(self):
        recent = self.history(show_sections="history.recent")
        self.assertIn("Recent similar failures", recent)
        self.assertIn("job ↗", recent)
        self.assertNotIn("Most common errors", recent)
        self.assertIn("Most common errors", self.history(show_sections="history.common"))
        self.assertIn("counting this one", self.history(show_sections="history.summary"))
        every = self.history(show_sections="all")
        for text in ("Recent similar failures", "Most common errors", "counting this one"):
            self.assertIn(text, every)

    def test_a_part_also_brings_its_section(self):
        html = self.history(detail="brief", show_sections="history.recent")
        self.assertIn("Recent similar failures", html)

    def test_hide_sections_still_hides(self):
        html = self.history(hide_sections="history.chart")
        self.assertNotIn('class="hv-bar"', html)
        self.assertIn("in the last 90 days", html)

    def test_the_mild_chart_has_light_days_and_a_full_today(self):
        html = self.history()
        bars = re.findall(r'<td height="\d+" bgcolor="(#[0-9A-F]{6})"', html)
        self.assertGreater(len(set(bars)), 1)


class TestSectionOrderNew(unittest.TestCase):
    """section_order = new (default): buttons right under the error, technical details last."""

    def test_buttons_after_the_error_and_details_last(self):
        for base in (SAMPLE, PULSE, PLAIN_401):
            out = en.main(today(base))
            order = out["sections_rendered"]
            self.assertEqual(order[-1], "details", order)
            self.assertLess(order.index("actions"), order.index("flow"))
            if "records" in order:
                self.assertLess(order.index("actions"), order.index("records"))
            self.assertIn("hv-btn hv-solid", out["html"])                              # the job button is the filled one
            self.assertLess(out["html"].index("View job details"), out["html"].index("Technical details"))

    def test_old_keeps_the_old_order(self):
        out = en.main(today(SAMPLE, section_order="old"))
        self.assertEqual(out["sections_rendered"][-1], "actions")
        self.assertNotIn("hv-solid\"", out["html"])
        self.assertNotIn("hv-btn hv-solid", out["html"])

    def test_an_explicit_list_keeps_its_own_order(self):
        out = en.main(today(SAMPLE, sections="hero,details,records,actions"))
        self.assertEqual([n for n in out["sections_rendered"] if n != "status"], ["hero", "details", "records", "actions"])


class TestMildPalette(unittest.TestCase):
    """palette = mild (default): colours by meaning, toned down. blue and severity stay as they were."""

    def test_strong_colours_are_toned_down_and_blues_greys_and_tints_kept(self):
        for strong in ("#DC2626", "#EA580C", "#D97706", "#16A34A", "#B91C1C"):
            mild = en.mild_shade(strong)
            h1, l1, s1 = en.colorsys.rgb_to_hls(*(int(strong[i:i + 2], 16) / 255.0 for i in (1, 3, 5)))
            h2, l2, s2 = en.colorsys.rgb_to_hls(*(int(mild[i:i + 2], 16) / 255.0 for i in (1, 3, 5)))
            self.assertLess(s2, s1 * 0.75, strong)
            self.assertAlmostEqual(h1 * 360, h2 * 360, delta=3)
            self.assertAlmostEqual(l1, l2, delta=0.02)
        for kept in ("#0056D2", "#2563EB", "#64748B", "#FFFFFF", "#FEF2F2", "#0F172A"):
            self.assertEqual(en.mild_shade(kept), kept)
        self.assertEqual(en.mild_palette("ref #e30fd65b"), "ref #e30fd65b")

    def test_the_default_email_has_colour_but_nothing_loud(self):
        for base in (SAMPLE, PULSE, PLAIN_401):
            html = en.main(today(base))["html"]
            loud, warm = [], 0
            for colour in set(re.findall(r"#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])", html)):
                h, l, s = en.colorsys.rgb_to_hls(*(int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5)))
                if s >= 0.12 and not 190 <= h * 360 <= 250 and l < 0.94:
                    warm += 1
                    if s > 0.70:
                        loud.append(colour)
            self.assertFalse(loud, base["recipe_name"])
            self.assertGreater(warm, 3)                                               # not all blue any more

    def test_the_other_palettes_are_one_input_away(self):
        self.assertIn("#EA580C", en.main(today(SAMPLE, palette="severity"))["html"])
        blue = en.main(today(SAMPLE, palette="blue"))["html"]
        self.assertNotIn("#EA580C", blue)
        self.assertEqual(en.settings({"palette": "soft"})[0]["palette"], "mild")
        self.assertEqual(en.settings({})[0]["palette"], "mild")


class TestTrimRepeats(unittest.TestCase):
    """trim_repeats (default yes): a number the email already shows is not shown again (the tiles, the summary line)."""

    def test_counts_said_by_the_error_card_are_not_tiles(self):
        out = en.main(today(PULSE, retry_count="2"))
        html = out["html"]
        for label in ("Records processed", "Success rate", ">Failed<"):
            self.assertNotIn(label, html)
        self.assertIn("Retries", html)                                            # a new fact keeps its tile
        body = html.split("</div>", 1)[1]                                         # after the hidden inbox preview line
        self.assertNotIn("records failed to reach", body)                         # the summary line repeated the counts
        tiles = [t["label"] for t in json.loads(out["alert_json"])["tiles"]]
        self.assertIn("Records processed", tiles)                                 # Slack still gets every tile

    def test_no_brings_them_back(self):
        html = en.main(today(PULSE, retry_count="2", trim_repeats="no"))["html"]
        for label in ("Records processed", "Success rate", "records failed to reach"):
            self.assertIn(label, html)

    def test_a_number_not_shown_elsewhere_keeps_its_tile(self):
        html = en.main(today(PULSE, retry_count="2", hide_sections="status"))["html"]
        self.assertIn("Success rate", html)                                       # no glance line: the tile says it

if __name__ == "__main__":
    unittest.main()
