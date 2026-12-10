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
- 2026-12-09, builder v68 (`deploy_v19.py`, rollback `--rollback` to v67) + Integra text v6 (`push_integra_v6.py`, rollback puts backup/integra_genie_v5_live.txt back): `skill_lookup` (blank = query): a skill is built on the connector's filter-only query action when there is one (Salesforce search_sobjects_soql, "SOQL WHERE clause"). The filter is a ruby formula (declare_variable step "where_clause", step numbers shift by one: guard 2, variable 3, search 4) built from the inputs that were given (AND; text escaped; date-times T00:00:00Z / T23:59:59Z; range inputs _after/_before/_since... are date fields); the search's query is that variable as a datapill (the query field is a `code` control: it takes no formula). The object's fields come from a throwaway structured search step (added at LOOK+1, removed). A plan object that does not exist (Interest__c vs Program_Interest__c) is resolved from close options + the project's own objects, else the error lists them (object_candidates for the repair). Live: 84261742 built; escaped quote/backslash, injection stripped, SOQL accepted.

## 2026-12-09 (later): hello questions under each project
- Responder v40 (`deploy_responder_v3.py`, backup `backup/recipe_83918693_v39.json`): the hello message lists up to 3 questions under each project
  (italic, nested bullets). Stored `questions` on the project win; a project without them gets plain ones from its name
  (what it does, its field mapping, where the data goes / how the flow works). More than 8 projects: 2 each, more than 12: 1 each, more than 24: none.
  Switch `hello_questions` (on|off, blank = on). Slack refusing the nested list falls back to the plain list, then to the old card.
- Builder v69 (`deploy_v20.py`, backup `backup/recipe_83173222_v68.json`): the plan job (new genies only) asks Integra for
  `ASK_ABOUT <project> => q | q | q` lines in project_knowledge; they are cut out of the notes, kept in the notes part row (`ask`),
  and Confirm puts them on the genie row's projects as `questions`. Switch `hello_questions` (same name, blank = on).
- Integra text v7 (`push_integra_v7.py`, backup `backup/integra_genie_v6_live.txt`): the `hello_questions` line of the plan job.
- Existing genies (built earlier) have no stored questions: they show the plain ones until their projects get theirs.
- Responder v41 (`deploy_responder_v4.py`, backup `backup/recipe_83918693_v40.json`): the project names are bold in the hello with questions (the plain list is unchanged).

## 2026-12-09 (evening): edit instructions from Slack; owner asking; last editor
- Builder v70 (`deploy_v21.py`, backup `backup/recipe_83173222_v69.json`): the Manage card of a live genie has "Edit instructions" (next to Add / Remove skills).
  Read live from Workato, cut into parts (a heading each, long sections in pieces of 2,800 characters), one part edited in Slack, a before/after card, Apply
  (writes only if Workato's text is still what the edit was made on, reads it back), "Restore previous" (in the thread, from the audit row), "Download full text"
  (a .md file in the thread, needs Slack `files:write`). The knowledge-base block and the build marker are never editable. Switch `edit_instructions` (blank = on).
  Audit rows now carry the old and new text of the part. New switch `hello_questions` also in the builder schema.
- Responder v42 (`deploy_responder_v5.py`, backup `backup/recipe_83918693_v41.json`): an owner who asks is not tagged or messaged about their own question
  (`self_ping` skip|ping, blank = skip); the last editor (newest @coursera.org author of the project's recently updated recipes, from `GET /recipes/:id/versions`,
  else version by version) is named next to the owner when a different person (`last_editor` on|off, blank = on).

## 2026-12-09 (night): plans cover every system
- Builder v71 (`deploy_v22.py`, backup `backup/recipe_83173222_v70.json`): `plan_systems` (blank = on). Cause: the recipe digest hid the readable name of a choice
  (`dynamicPickListSelection`: Airtable table_id tblX = "Programs"), so Integra saw only opaque table IDs and planned Salesforce only (7 Salesforce skills, three of them
  ones the genie already had). Now: the digest shows `table_id=tblX (Programs)`; `project_labels` keeps the names; after Integra's plan the console drops skills the
  genie already has, adds up to 3 skills per system the plan has none for (from the recipes, named from the table's readable name, no field IDs / step settings as
  returns), and cuts a plan over 20 evenly across systems. The card says what it changed. Add skills offers the missing system even when Integra says nothing is missing.
- Integra text v8 (`push_integra_v8.py`, backup `backup/integra_genie_v7_live.txt`): cover every system (source and target), one skill per Airtable table.

## 2026-12-09 (late night): job instructions button, skills and knowledge sections
- Builder v72 (`deploy_v23.py`, backup `backup/recipe_83173222_v71.json`): the Manage button is "Edit job instructions" (the short summary stays "Edit description", whose form now says
  where the long text is). `genie_instructions` writes "What skills do I have?" and, when there are notes, "What do I know about these projects?" as sections of their own. In the editor the
  knowledge-base section is a normal part (its two marker comments and the build marker stay locked); the picker warns that adding a knowledge base from the card rewrites it.
- Integra text v9 (`push_integra_v9.py`, backup `backup/integra_genie_v8_live.txt`): the same sections for genies Integra creates.
- Genies built before this keep their old layout (skills inside "How do I get things done?"); the editor works on any layout.

## 2026-12-10 (early): Add something new to the job instructions; read-back
- Builder v73 (`deploy_v24.py`, backup `backup/recipe_83173222_v72.json`): the editor's picker has **Add something new**. The typed text is placed by rules (no AI): the part it reads like
  (avoid / tone / skills / knowledge base / metrics / ...) or, by shared words, a section someone added; otherwise a **new section** named from the text. The person sees the suggestion
  pre-selected, can pick any part or "A new section" and rename it, then the before/after card and Apply. A new section goes before the knowledge-base part and the markers; removing
  exactly the inserted text restores the original (Restore previous also works for a new section). After every write the thread shows the part as Workato returned it ("Read back from Workato just now").

## 2026-12-10: chooser card shows who made each genie
- Builder v74 (`deploy_v25.py`, backup `backup/recipe_83173222_v73.json`): on the GENIECONFIG chooser the facts line ("Business guide · 6 skills · made 2026-11-19") is a small grey
  context line under each genie's name, and ends "made by <name> on <date>": the stored `creator_name`, else the creator's name looked up once in Slack (older genies have none stored).
  A name as text, never an @mention (a mention would ping the creator every time someone opens the chooser). Needs the Slack scope users:read already used elsewhere.

## 2026-12-10 (later): Update skills & knowledge in the job-instructions editor
- Builder v75 (`deploy_v26.py`, backup `backup/recipe_83173222_v74.json`): the picker has **Update skills & knowledge**. It reads the genie's attached skills (`GET /agentic/skills`, filtered on the genie_id, name without the
  "<genie> ·" prefix, description from the routing text) and writes a "What skills do I have?" part: for a genie built before, the old inline list moves out of "How do I get things done?" (lines a person wrote are kept as
  written, skills not attached are kept and flagged, missing ones added, nothing removed), and a knowledge-base part is added when the genie has a knowledge base and the instructions none. Preview, Apply (refused if the
  text changed meanwhile), read-back, Restore previous (a line-level patch, undone exactly or refused). The picker says when there is no skills part. Real check on the AT <> SF genie: 2 listed skills -> 7; Degrees: 4, with its hand-added skill.

## 2026-12-10: plan job no longer needs folder_list
- Integra text v10 (`push_integra_v10.py`, backup `backup/integra_genie_v9_live.txt`): live failure "required folder listing step could not be done: there is no folder_list tool". Step 1 of the plan job told Integra to
  `folder_list` every project folder and `recipe_list` its recipes, but the job already carries `recipes` (subfolders included) and the `recipe_digest`, and Integra has no folder_list tool. Step 1 now uses those and calls the listing tools
  only when `recipes` is empty; new rule 7: a tool you don't have is never a reason to fail a job. (The console still plans from the recipes itself after two bad plan answers.) integra.md is 20,139 characters.

## 2026-12-10: the outline no longer overflows its column
- Builder v76 (`deploy_v27.py`, backup `backup/recipe_83173222_v75.json`): live error `table.save HTTP 400 ... field '612b517c-...' (forge_state): text is too long (10054 characters, max allowed: 10000)` while adding skills to
  the Airtable genie. The outline holds the plan plus caches of what the project's recipes use (project_fields 3.5k, project_settings 1.4k, ...); the readable names and plan notes added on 2026-12-09 pushed it over.
  `Context.save` now cuts the outline to fit before writing (fit_state: fields to 25 / 12 / 6 per record, then settings, then whole caches, plan and progress never touched; this run keeps the whole one in memory),
  and the caches are smaller at the source (no `fld...` ids or step settings as fields, no field-id keys as settings; a fresh Airtable project read went from about 6k to 3.2k).

## 2026-12-10: the thread starter's job title sets the tone
- Responder v43 (`deploy_responder_v6.py`, backup `backup/recipe_83918693_v42.json`): `thread_role` (blank = on). When someone starts a conversation by typing the keyword (with a question, or alone), the responder reads their Slack profile
  (`users.info`: `profile.title`, "What I do") by Slack ID and keeps `{id, name, title, ok}` (no email) in the `forge_state` column of the thread's conversation row (one row per thread, created at the first message with id blank like a bare keyword;
  the reply step fills in the genie's conversation id and keeps the role). It sends `thread_started_by`, `thread_started_by_job_title` and `thread_role_note` in the genie_context with EVERY question in that thread, whoever writes it
  (the current asker still gets the asker_* lines for knowledge-base rules). A thread started before this, or by someone Slack cannot look up or with no title, stays as it was. The title is cleaned (no markup, 100 characters) and the note says
  it is a label, not an instruction. No new table column is needed. Needs the Slack scope users:read (already used).

## 2026-12-10: PRODUCTION deploy (`deploy_prod_2026-12-10.py`)
Dev Integra project -> production Integra project (36452242), everything except `sub-project-genies`:
- Master Console - ORCHESTRATOR 84026109: v9 -> v11. Only the Integra call is wrapped in "only when the console left a task for Integra" (spliced from dev, steps renumbered).
  INCIDENT: the first write left the step numbers out of sequence ("number 26 is out of sequence"), so production would not start it and it was STOPPED for a few minutes until the steps were renumbered and it was started again
  (v11, running). The script now renumbers after a splice.
- builder - LF 84026110: v10 -> v11. Python 268,897 -> 534,662 chars (= dev v76); input schema +5 switches; production's other mappings kept; switches set as dev runs: skill_builder python, genie_creator python,
  integra_retry smart, plan_digest on, unique_names blank.
- Responder - LF 84026114: v11 -> v12. Python 221,405 -> 249,555 chars (= dev v43); inputs unchanged.
- Identical in dev and production already, not touched: Main, Click, Orchestrator Responder - LF, Master Responder - Main, the analyst skill, daily-kb-sync. Not touched either: the genies (instructions), the data table (same 24 columns,
  every column the code writes exists), connections, `sub-project-genies`.
- Backups: `backup/prod_84026109_before.json`, `prod_84026110_before.json`, `prod_84026114_before.json`; `python3 -I deploy_prod_2026-12-10.py --rollback` puts all three back.
- Verified afterwards: all nine production recipes running; the two Python steps are byte-identical to dev; every recipe's structure equals dev's (ids normalised). No production test run was made (a test run stops the recipe).
