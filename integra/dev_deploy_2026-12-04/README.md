# Dev deploy of 2026-12-04 (Integra Python builder)

Dev only. Nothing here touched production.

| What | Dev id | Before | After |
|---|---|---|---|
| builder - LF (console function recipe) | 83173222 | v46 | v47: builder.py + inputs skill_builder=python, genie_creator=python, integra_retry=smart |
| Master Console - ORCHESTRATOR | 83099030 | v56 | v57: 'Assign task to genie' only runs when forge_next left a task |
| Integra genie instructions | gin-AbxXsEGp-NgP9gw-CD | 24,009 chars | 14,048 chars (integra.md) |

Run these with the dev token in the environment (WORKATO_API_TOKEN), from this folder:

- Verify:   `python3 -I verify_deploy.py`
- Roll back the console code: `python3 -I deploy_dev.py --rollback`   (puts backup/recipe_83173222.json back)
- Roll back the orchestrator: `python3 -I orchestrator_skip.py --rollback`
- Roll back Integra's text:   `python3 -I push_integra.py --rollback`

Turn the Python builders off without rolling back: set `skill_builder`, `genie_creator` and `integra_retry`
to blank in the Python step of builder - LF (blank = the old behaviour).

## Second push (same day): resumable, any connector, names

| What | Dev id | Before | After |
|---|---|---|---|
| builder - LF | 83173222 | v47 | v48: builds in resumable stages (a big connector takes several Python calls), works for any connector the MCP knows, new input `unique_names=old` |

- Verify:   `python3 -I verify_v2.py`
- Roll back to v47: `python3 -I deploy_v2.py --rollback`   (backup/recipe_83173222_v47.json); to the original v46: `python3 -I deploy_dev.py --rollback`
- `unique_names` (blank = off): `on` = a new skill or genie whose name is taken gets a number; `old` (the dev value) = an old one that is clearly idle
  (recipe not running and on no genie; genie stopped or inactive and not this setup's) is renamed `name (old)` and the new one keeps the name;
  anything unclear = the old one is left alone and the new one gets a number. The final message says what happened.
- Test things I make go in the dev folder `zz-test-delete-me` (36575764).

## Sixth push (2026-12-08): connections

| What | Dev id | Before | After |
|---|---|---|---|
| builder - LF | 83173222 | v52 | v53: a connection listed with `authorization_status` null (disconnected) is never chosen; `connections=auto` takes the most-used connected one and asks only on a tie (`ask` = the old always-ask); a project whose recipes sit in subfolders is read through the setup's recipe list |

- Roll back to v52: `python3 -I deploy_v6.py --rollback`   (backup/recipe_83173222_v52.json)
- Switch values unchanged (skill_builder, genie_creator, integra_retry, unique_names, plan_digest all blank).
- 2026-12-08, v54: `plan_digest=on` only (`python3 -I switches_off.py --digest`); skill_builder, genie_creator, integra_retry, unique_names stay blank. Back to all blank: `python3 -I switches_off.py --apply`.
- 2026-12-08, v55 (user chose): `python3 -I switches_off.py --build` = skill_builder=python, genie_creator=python, integra_retry=smart, plan_digest=on, unique_names blank. Reason: Integra's build tools change from run to run. Back to v54: `--digest`; all blank: `--apply`.

## Seventh push (2026-12-08): action tie, retry wording, connections per skill

| What | Dev id | Before | After |
|---|---|---|---|
| builder - LF | 83173222 | v55 | v56: a tie between read actions is settled by the read action the project's own recipes use for that app and object (project_read_actions); smart retry recognises the 55 real "tools missing" wordings (testdata/integra_errors_2026-12-08.json); connections only for the apps the skills read, and in auto mode after the skills are picked; connections line only in ask mode |

- Roll back to v55: `python3 -I deploy_v7.py --rollback`   (backup/recipe_83173222_v55.json)
- Live trial before the push: "Get quote from Salesforce" built by Python in 82 s, recipe 84238234 in test folder zz-test-delete-me (36608987, under 36577544): search_sobjects on SBQQ__Quote__c, Name = quote_number, Id = quote_id, connection 22605999.
- 2026-12-08, v57 (`deploy_v8.py`, rollback `--rollback` to v56): an input named after the record itself (`quote_name` on a Quote) matches the record's own field (Name). Live trial: recipe 84238303 built with quote_name/quote_id in 62 s (test folder 36608987).
- 2026-12-08, v58 (`deploy_v9.py`, rollback `--rollback` to v57): `skill_shape` (blank = simple: start, if an input was given, lookup, one return with found/message as formulas, else ask; the record's own ID added as an input when the plan has none; `old` = the 9 steps) and `part_cleanup` (blank = on: Confirm deletes the setup's forge_part rows; an add-skills run deletes its part rows and its own row). Live trial: recipe 84238426 (6 steps, quote_number + quote_id) in 36608987.
- 2026-12-08, v59 (`deploy_v10.py`, rollback `--rollback` to v58): `skill_test` (blank = on): every skill Python builds is run with test_recipe - a real record found in the newest jobs of the setup's recipes (same app and object, the one with the most returned fields filled), a made-up value on a non-ID input, and no input - and the card shows the result under the skill. parse_pills reads multi-line / untyped datapills (28 of 465 were missed). "Not built" leads with Python's reason when Integra had no tools. Live: recipe 84238616 built + tested, 13 of 13 fields returned, 9 filled for the sample quote.
- 2026-12-08, v60 (`deploy_v11.py`, rollback `--rollback` to v59): `skill_returns` (blank = record: found, message, `response` = the whole record as JSON via `ruby(... bindings.record.first.to_json ...)` on the records list; `fields` = per-field incl. every field the recipes select/set on the object; `old` = as before). The test accepts a record in `response` that the test tool cuts at 1,000 characters, and checks it holds the record asked for. An empty Integra plan answer says "Integra sent an empty answer". Live: recipe 84238879 built + tested in record mode.
- 2026-12-08, v61 (`deploy_v12.py`, rollback `--rollback` to v60): lost connections never used; `connections` auto = dropdown of working connections per app the chosen skills read (quiet = no dropdown unless a tie); builder refuses a 'lost' connection; action choice: titles naming something else -2, near tie -> plainest / not-custom; get-by-ID record JSON from top-level outputs (record_formula); sample search 60 jobs, case-insensitive field match; slow test runs polled. Live: account (84239174) built + tested with a real account; NetSuite customer (84239123) built on a working connection.
- 2026-12-08, v62 (`deploy_v13.py`, rollback `--rollback` to v61) + Integra text (`push_integra_v3.py`, rollback `--rollback` puts backup/integra_genie_v2_live.txt back): `skill_repair` (blank = on). Python's build failure -> Integra gets a text-only `fix_skill` task (error, connector read actions, action tried, its input fields and outputs, the project's read action and fields for the record; facts kept in part row f<index>) -> corrected plan entry (fixed_spec) -> Python builds and tests again; 3 rounds per skill, 2 answers per round; connection problems are not sent for repair. Card: "Integra is correcting its plan (round n)" / "(corrected plan, round n)".
- 2026-12-08, v63 (`deploy_v14.py`, rollback `--rollback` to v62): "Add skills" checks the genie still exists in Workato first (genie_gone: only a 404 counts) and stops on the manage card when it was deleted; "Genie not found" is a no-retry failure (genie_gone kind). Live case: AIRFORCE:C0CJDBLS9FG, genie gin-AcYD9mzw-FCeE4o-CD deleted in Workato.
- 2026-12-08, v64 (`deploy_v15.py`, rollback `--rollback` to v63): a blank Integra plan answer is retried in "Add skills" runs too (it was read as "Integra found no skill that this genie doesn't already have").
- 2026-12-08, v65 (`deploy_v16.py`, rollback `--rollback` to v64) + Integra text v4 (`push_integra_v4.py`, rollback puts backup/integra_genie_v3_live.txt back): the plan always has a fallback (python_plan from the recipe digest after 2 bad Integra plan answers: blank, error, unreadable, no skills); the user's cycle with every error passed on: previous_attempt_error on every Integra retry; fix_skill gets all_errors_so_far, connection_used and working_connections (connection_id may switch it); a failed test run goes into the repair cycle; the last hand-over to Integra build_skill carries previous_errors.
- 2026-12-08, v66 (`deploy_v17.py`, rollback `--rollback` to v65): loading_blocks replaces an existing "please wait" line instead of adding another; main() restores the clicked card (without the loading line) when the handler ignored the click as a duplicate and did not touch the card. Live: the KB card showed "Skipping the knowledge base..." three times (Slack delivered the click 3 more times within a minute).
- 2026-12-08, builder v67 (`deploy_v18.py`, rollback `--rollback` to v66): Airtable - a required setting the plan does not give comes from the project's recipes when they always use one value (base_id); nested input fields read (search_fields.fldX); an unmatched input uses the project's own search key on the record (project_filters, read steps only); "by ID" = the record's own ID; opaque object IDs take the record word from the skill name. Live: "Find program from Airtable" built (84240078) on search_records + base + SFDC Opportunity ID.
- 2026-12-08, Integra text v5 (`push_integra_v5.py`, rollback puts backup/integra_genie_v4_live.txt back): every reply carries job and status (a fix_skill answer was rejected by Workato's output check without them); fix_skill uses project_filters / project_settings.
- 2026-12-08, Responder - LF 83918693 v38 (`deploy_responder_v1.py`, rollback `--rollback` to v37): keep_answer (a request for everything keeps the whole answer through review; an answer with content that misses the review score is kept with ":warning: Not everything here could be checked"), length_note (on = every item when all are asked for; old = the earlier note), table_note (tables for item lists), attach_tables (a table over 40 rows also goes in the thread as a CSV via files.getUploadURLExternal / completeUploadExternal; needs the Slack app's files:write scope, otherwise a warning).
- 2026-12-09, Responder v39 (`deploy_responder_v2.py`, rollback to v38): thread_stick (blank = on): another genie's keyword mid-sentence in a follow-up no longer switches the thread's genie (live: 'eoi sync' in a Degrees thread went to the EOI genie).
