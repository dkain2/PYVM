[
  {
    "control_type": "text",
    "label": "action",
    "type": "string",
    "name": "action",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "action"
    },
    "hint": "Trigger recipe: start. Click recipe: leave blank (read from payload_json). Inside the Integra REPEAT loop: forge_next supplies the task and forge_result processes it on both the success and Handle errors paths. Use the latest forge_result call_forge to continue the loop. kb_attach_result: after the recipe attached the knowledge base's documents (with kb_attach_status)."
  },
  {
    "control_type": "text",
    "label": "env",
    "type": "string",
    "name": "env",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "env"
    },
    "hint": "dev or prod: which genie_console table to read and write (same columns in both). Blank = dev, the table this step has always used -- the production recipe must set this to prod explicitly. Map it from a project property or environment variable, not a fixed value, so the same recipe reads dev in dev and prod in prod with no manual change after deployment. Overridden by table_id if that is also set. Must match the env given to the responder and click recipes, or they will read and write different tables."
  },
  {
    "control_type": "text",
    "label": "table_id",
    "type": "string",
    "name": "table_id",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "table_id"
    },
    "hint": "Optional. ID of the genie_console data table (as it appears in the table's URL in Workato), overriding env entirely. Blank = use env instead. Point it at a one-off table (e.g. a sandbox copy) without a code change. Must match the table_id given to the responder and click recipes, or they will read and write different tables."
  },
  {
    "control_type": "text",
    "label": "workato_api_token",
    "type": "string",
    "name": "workato_api_token",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "workato_api_token"
    },
    "hint": "Workato API client token. Needs access to Projects, Export manifests (folder assets) and the genie_console data table."
  },
  {
    "control_type": "text",
    "label": "slack_bot_token",
    "type": "string",
    "name": "slack_bot_token",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "slack_bot_token"
    },
    "hint": "Bot token (xoxb-...) of the Slack app whose button clicks start the click recipe. Scopes: chat:write, users:read, users:read.email. Add to channel uses channels:read for public channels and groups:read for private channels. Use the same app that receives questions in the responder recipe."
  },
  {
    "control_type": "text",
    "label": "master_genie_handle",
    "type": "string",
    "name": "master_genie_handle",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "master_genie_handle"
    },
    "hint": "Genie the router sends questions to, e.g. gin-AaXdQ4xr-cegmKw-CD. Stored in the id column. Optional."
  },
  {
    "control_type": "text",
    "label": "payload_json",
    "type": "string",
    "name": "payload_json",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "payload_json"
    },
    "hint": "Click recipe only: the Slack block_actions payload. Map it as a formula with .to_json, e.g. =block_actions_button_pill.to_json. Leave blank on start."
  },
  {
    "control_type": "text",
    "label": "action_value",
    "type": "string",
    "name": "action_value",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "action_value"
    },
    "hint": "Click recipe: only needed when payload_json is not mapped. forge_next / forge_result: step 3's record_key output (draft:<thread_ts>)."
  },
  {
    "control_type": "text",
    "label": "user_id",
    "type": "string",
    "name": "user_id",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "user_id"
    },
    "hint": "Slack member ID of the person running the setup, e.g. U038ZCDAY6P. Trigger recipe: map the message user."
  },
  {
    "control_type": "text",
    "label": "channel",
    "type": "string",
    "name": "channel",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "channel"
    },
    "hint": "Slack channel ID where recipeconfig was typed, e.g. C0A3PGRT3EX. Trigger recipe: map the message channel."
  },
  {
    "control_type": "text",
    "label": "message_ts",
    "type": "string",
    "name": "message_ts",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "message_ts"
    },
    "hint": "ts of the recipeconfig message (trigger recipe) or of the clicked message (click recipe, if payload_json is not mapped). Not needed in the Integra loop: the building card is remembered."
  },
  {
    "control_type": "text",
    "label": "thread_ts",
    "type": "string",
    "name": "thread_ts",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thread_ts"
    },
    "hint": "Thread the setup runs in. Trigger recipe: map thread_ts if recipeconfig was typed in a thread, otherwise leave blank. forge_result: the setup thread (the details step's thread)."
  },
  {
    "control_type": "text",
    "label": "dry_run",
    "type": "string",
    "name": "dry_run",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "dry_run"
    },
    "hint": "true = read only: nothing is posted to Slack or written to the table; the blocks come back in blocks_json. Leave blank in production."
  },
  {
    "control_type": "text",
    "label": "banner_url",
    "type": "string",
    "name": "banner_url",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "banner_url"
    },
    "hint": "Optional. Public https URL of the Genie Console banner (1200x240 PNG, under 1 MB), shown at the top of the first setup message. Slack must be able to fetch it without a login; if it can't, the message is posted without the banner. Blank = no banner."
  },
  {
    "control_type": "text",
    "label": "analyst_skill_handle",
    "type": "string",
    "name": "analyst_skill_handle",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "analyst_skill_handle"
    },
    "hint": "Handle (skl-...) of the shared 'Workato · Ask integration analyst' skill. Integra attaches it to every genie it builds, so the genie can hand recipe, job and table questions to the master genie. Same value in every Python step of the function recipe."
  },
  {
    "control_type": "text",
    "label": "analyst_skill_always",
    "type": "string",
    "name": "analyst_skill_always",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "analyst_skill_always"
    },
    "hint": "Optional. on or off, blank = off. on: the shared analyst skill (analyst_skill_handle) is attached to every genie Integra builds, even when 'No skills' was picked on the details step -- 'No skills' then means no project-specific lookup skills, not literally none. off: the old behaviour ('No skills' means none, the shared skill included)."
  },
  {
    "control_type": "text",
    "label": "kb_doc_detail",
    "type": "string",
    "name": "kb_doc_detail",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "kb_doc_detail"
    },
    "hint": "Optional. The documents people can pick for the knowledge base, as JSON: {\"file_name\": \"Doc A,Doc B\", \"file_id\": \"id1,id2\"}. The names and the IDs are each comma-separated, in the same order, so a name that contains a comma cannot be used (the lists then no longer line up and no documents are offered). Up to 100 are listed. Map an object with .to_json, like payload_json. Needed by the Python step that handles the clicks. Fetch it for the gc_console_docs and gc_console_kb_add clicks as well (Manage > Add documents / Add knowledge base). Blank = no document picker."
  },
  {
    "control_type": "text",
    "label": "forge_folder_id",
    "type": "string",
    "name": "forge_folder_id",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_folder_id"
    },
    "hint": "Optional. ID of the folder every genie and its skills are built in, e.g. the genie console folder (35842663 while testing; pass the production folder ID when this moves to production). This is the PARENT: each genie gets its own 'Genie - <genie name>' folder inside it (made once, reused on a retry), and the genie, its skills and its knowledge base are built there. See folder_mode for the old way. Blank = the 'Genie - <name>' folder is created inside the first chosen project."
  },
  {
    "control_type": "text",
    "label": "folder_mode",
    "type": "string",
    "name": "folder_mode",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "folder_mode"
    },
    "hint": "Optional. inside (the default) or shared. inside: forge_folder_id is the parent, and each genie is built in its own 'Genie - <genie name>' folder created in it. shared: the old behaviour, forge_folder_id is the one folder every genie and its skills are built in, nothing is created and its running recipes are not stopped. Needed on every call that starts a build or makes a knowledge base, with the same value."
  },
  {
    "control_type": "text",
    "label": "forge_status",
    "type": "string",
    "name": "forge_status",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_status"
    },
    "hint": "forge_result: Integra's status output (success, partial or failed). Failures retry the current job up to 10 times before showing Try again or continuing without a failed skill."
  },
  {
    "control_type": "text",
    "label": "forge_genie_id",
    "type": "string",
    "name": "forge_genie_id",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_genie_id"
    },
    "hint": "forge_result: Integra's genie_id output (gin-...)."
  },
  {
    "control_type": "text",
    "label": "forge_skills_json",
    "type": "string",
    "name": "forge_skills_json",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_skills_json"
    },
    "hint": "forge_result: Integra's skills_json output, a JSON list of {handle, name, recipe_id, ...}."
  },
  {
    "control_type": "text",
    "label": "forge_summary",
    "type": "string",
    "name": "forge_summary",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_summary"
    },
    "hint": "forge_result: Integra's summary output. Shown in Slack."
  },
  {
    "control_type": "text",
    "label": "forge_error",
    "type": "string",
    "name": "forge_error",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_error"
    },
    "hint": "forge_result: Map Integra's error output on success and the Workato Handle errors block's Error message datapill when Assign task throws. Both paths must call forge_result so the builder can show the actual error and retry."
  },
  {
    "control_type": "text",
    "label": "forge_plan_json",
    "type": "string",
    "name": "forge_plan_json",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_plan_json"
    },
    "hint": "forge_result: Integra's plan_json output (only filled after the plan job)."
  },
  {
    "control_type": "text",
    "label": "forge_project_knowledge",
    "type": "string",
    "name": "forge_project_knowledge",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "forge_project_knowledge"
    },
    "hint": "forge_result: Integra's project_knowledge output (only filled after the plan job)."
  },
  {
    "control_type": "text",
    "label": "kb_attach_status",
    "type": "string",
    "name": "kb_attach_status",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "kb_attach_status"
    },
    "hint": "Only when action = kb_attach_result. success once the recipe attached selected_kb_file to kb_id; anything else counts as failed. The outcome is shown on the knowledge base line in Slack, then Integra starts either way."
  },
  {
    "control_type": "text",
    "label": "kb_attach_error",
    "type": "string",
    "name": "kb_attach_error",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "kb_attach_error"
    },
    "hint": "Only when action = kb_attach_result. Why attaching failed, shown in Slack. Any text here counts as a failure, whatever kb_attach_status says."
  },
  {
    "control_type": "text",
    "label": "authorized_users",
    "type": "string",
    "name": "authorized_users",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "authorized_users"
    },
    "hint": "Optional. Email addresses of the people allowed to create genies, comma-separated, e.g. a@company.com, b@company.com. Only they can type recipeconfig or click Create a new genie; anyone else gets a polite message that only they can see, and nothing is saved. Matched against the Slack profile email (the Slack app needs the users:read.email scope), ignoring case. Blank = anyone can. If the email can't be read, or the list holds no address, nobody is let through. Needed by the Python step that handles the trigger and the clicks."
  },
  {
    "control_type": "text",
    "label": "persona_picker",
    "type": "string",
    "name": "persona_picker",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "persona_picker"
    },
    "hint": "Optional. How the first step offers the personas: list (a dropdown, the default) or carousel (one card per persona). If Slack refuses the cards, the dropdown is posted instead."
  },
  {
    "control_type": "text",
    "label": "look",
    "type": "string",
    "name": "look",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "look"
    },
    "hint": "Optional. How the confirm summary looks: new (a table for each kind of thing, the default), single (one combined table) or old (text lists). If Slack refuses a look, the next plainer one is posted."
  },
  {
    "control_type": "text",
    "label": "lifecycle",
    "type": "string",
    "name": "lifecycle",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "lifecycle"
    },
    "hint": "Optional. on (the default) or off. on: the person who CREATED a genie sees Pause genie (Resume genie when paused) and Delete genie on its Manage card, and nobody else does. off: the card is as it was before, with neither button."
  },
  {
    "control_type": "text",
    "label": "skill_naming",
    "type": "string",
    "name": "skill_naming",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_naming"
    },
    "hint": "Optional. simple (the default) or old. simple: Integra is told to plan small lookup skills named like 'Get account from Salesforce', not 'Diagnose why an Account did not sync...'. old: Integra gets no naming note, as before."
  },
  {
    "control_type": "text",
    "label": "skill_fields",
    "type": "string",
    "name": "skill_fields",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_fields"
    },
    "hint": "Optional. all (the default) or old. all: Integra is told to return every field the project's recipes use for a record, with a reference's readable name next to its id (the customer's name, not only its id), and to map each of those fields in the skill's return step. old: Integra gets no such note and returns only the fields it judges a person would ask about, as before."
  },
  {
    "control_type": "text",
    "label": "fail_detail",
    "type": "string",
    "name": "fail_detail",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "fail_detail"
    },
    "hint": "Optional. on (the default) or off. on: a skill Integra could not build shows the actual error on a grey line right under it on the building card (up to 280 characters; when Integra sent no skill, what it did say: its status, summary and skills_json). off: the card as before, the reason cut to 80 characters in brackets. Needed on the forge_result call. Also map forge_summary there."
  },
  {
    "control_type": "text",
    "label": "integra_retry",
    "type": "string",
    "name": "integra_retry",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "integra_retry"
    },
    "hint": "Optional. old (the default; blank = old) or smart. old: every failure is retried 10 times, as before. smart: a failure that asking again cannot fix stops at once with what to do next: Integra's runtime has no recipe-editing tools (no retries; when it is a skill, the whole build stops, since every other skill would fail the same way, unless skill_builder is python: then that skill is marked failed and the build goes on, because Python may build the next ones), a genie with that name already exists, or a tool call refused as malformed (one retry each). Everything else is still retried up to 10 times. Needed on the forge_result call."
  },
  {
    "control_type": "text",
    "label": "skill_builder",
    "type": "string",
    "name": "skill_builder",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_builder"
    },
    "hint": "Optional. integra (the default) or python. python: a skill is built here, in code, by calling Workato's own MCP endpoint with the API token (the operations, input fields and datapills come from the connector itself, and the tool's own validation must come back clean before the push), instead of by Integra's genie. Any skill the code cannot build for sure, or that fails, goes to Integra exactly as before. Needed on the forge_next and forge_result calls. The skill plan can carry `action`, `lookup` and per-input `field` to help it. For the cleanest run the console recipe should skip 'Assign task to genie' when forge_task_instructions is empty; until it does, Integra gets an empty task and its answer is ignored."
  },
  {
    "control_type": "text",
    "label": "skill_shape",
    "type": "string",
    "name": "skill_shape",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_shape"
    },
    "hint": "Optional. simple (the default; blank = simple) or old. How a skill built by Python (skill_builder = python) looks. simple: six steps (start, a check that at least one input was given, the lookup, one return whose found and message are worked out from whether the lookup gave a record, and an else that asks for an input); the record's own ID (quote_id for a Quote) is always one of the inputs when the plan left it out and the lookup can filter on the record ID. old: nine steps as before (a second if on found, with its own not-found return), and only the plan's inputs. Needed on the forge_next call."
  },
  {
    "control_type": "text",
    "label": "skill_test",
    "type": "string",
    "name": "skill_test",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_test"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: after Python builds a skill (skill_builder = python) it runs it once like a genie would (Workato's test_recipe): with a real key taken from a recent successful job of the project's recipes on the same object, with a made-up value, and with no input. The building card shows under the skill what came back and which fields were empty for that record, or the real error. The values are only used for the runs, never shown or kept. Adds about 20-40 seconds per skill and a few jobs to the skill's history. off: no test run, as before. Needed on the forge_next call."
  },
  {
    "control_type": "text",
    "label": "skill_returns",
    "type": "string",
    "name": "skill_returns",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_returns"
    },
    "hint": "Optional. record (the default; blank = record), fields or old. What a skill built by Python (skill_builder = python) returns. record: found, message and response = the whole record the lookup found, as one JSON string, so the genie sees every field whatever the plan listed. fields: one result field per field, for the plan's fields and every field the project's recipes select or set on that record. old: one result field per field the plan listed, as before. Needed on the forge_next call."
  },
  {
    "control_type": "text",
    "label": "skill_repair",
    "type": "string",
    "name": "skill_repair",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_repair"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: a cycle with every error passed on. When Python cannot build a skill (skill_builder = python), or builds it and its test run goes wrong, Integra gets a text-only fix_skill job with all errors so far and what the connector shows (its read actions, the action tried, its input fields and outputs, the working connections of that app, what the project's recipes do with the record) and answers a corrected plan entry (it may also switch to another working connection); Python builds and tests it again. Up to 3 rounds per skill, then Integra builds it itself, given every error so far. The job needs no tools. off: the skill goes to Integra at once, as before. Needed on the forge_next and forge_result calls."
  },
  {
    "control_type": "text",
    "label": "skill_lookup",
    "type": "string",
    "name": "skill_lookup",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "skill_lookup"
    },
    "hint": "Optional. query (the default; blank = query) or search. query: when the connector has a filter-only query action (Salesforce: Search records using SOQL query WHERE clause), a skill built by Python (skill_builder = python) uses it: the filter is written as a formula from the inputs that were given (joined with AND, text escaped and quoted, dates and numbers bare), and the object's field names come from the connector's structured search, added for a moment and removed. The plan's own action still wins. search: the structured search, every input matched to a field, as before. Needed on the forge_next call."
  },
  {
    "control_type": "text",
    "label": "part_cleanup",
    "type": "string",
    "name": "part_cleanup",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "part_cleanup"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: when a genie goes live (Confirm), the rows the build wrote only for itself are deleted from the data table (Integra's part rows: the plan of each skill and the project notes), and when an 'add skills' run ends, its part rows and the run's own copy of the genie's row are deleted. The live genie's row, its channel links (genie_channel), its knowledge-base documents (kb_doc) and the audit rows stay. A delete that fails is only a warning. off: every row is kept, as before. Needed on the click call (Confirm) and the forge_result call."
  },
  {
    "control_type": "text",
    "label": "edit_instructions",
    "type": "string",
    "name": "edit_instructions",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "edit_instructions"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: the Manage card of a live genie has an 'Edit instructions' button: the genie's instructions are read live from Workato, cut into parts (one per heading, long ones in pieces of 2,800 characters), and one part at a time can be changed in Slack, with a before/after card, a 'Restore previous' button, and a 'Download full text' file (needs the Slack scope files:write). The knowledge-base block and the build marker are never editable. off: no button, as before."
  },
  {
    "control_type": "text",
    "label": "hello_questions",
    "type": "string",
    "name": "hello_questions",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "hello_questions"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: the plan job asks Integra for 2-3 questions per project (ASK_ABOUT lines), kept with the genie and shown under each project in the genie's hello message. off: Integra is not asked and none are stored."
  },
  {
    "control_type": "text",
    "label": "plan_systems",
    "type": "string",
    "name": "plan_systems",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "plan_systems"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: after Integra's plan comes back the console checks that every system the project's recipes work with (source and target) has a skill in it: a system left out gets skills made from the recipes, skills the genie already has are dropped, and a plan over the limit is cut evenly across the systems. off: Integra's plan as it comes."
  },
  {
    "control_type": "text",
    "label": "genie_creator",
    "type": "string",
    "name": "genie_creator",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_creator"
    },
    "hint": "Optional. integra (the default; blank = integra) or python. python: the genie is created here through the Workato API instead of by Integra: found by the ID kept from an earlier try or by its build marker (a genie that only shares the name is left alone and reported, never overwritten), created or updated, skills attached, read back. A retry never makes a second genie. integra: the old hand-off. Needed on the forge_next and forge_result calls. For the cleanest run the console recipe should skip 'Assign task to genie' when forge_task_instructions is empty; until it does, Integra gets an empty task and its answer is ignored."
  },
  {
    "control_type": "text",
    "label": "unique_names",
    "type": "string",
    "name": "unique_names",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "unique_names"
    },
    "hint": "Optional. off (the default; blank = off), on, or old. A skill or genie whose name is already taken (a recipe of that name in the skill's folder; a genie this setup did not make): on = the NEW one gets a number (Get quote from Salesforce 2, snap support 2) and the old one is untouched; old = an OLD one that is not in use (a recipe that is not running and is on no genie; a genie that is not started) is renamed 'name (old)' and the new one keeps the clean name, falling back to on when the old one is in use. Either way the final message says what was renamed and why, and asks the person to tidy up. Needed on the forge_next and forge_result calls."
  },
  {
    "control_type": "text",
    "label": "connections",
    "type": "string",
    "name": "connections",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "connections"
    },
    "hint": "Optional. auto (the default), quiet, ask or off. auto: once the skills are known (after they are picked, when you pick them), for each app those skills read the console lists the WORKING connections (a failed one, or one Workato marks lost, is never used): one working connection is used without asking; several = a 'Which connections?' dropdown of all of them, the one most of the project's recipes use first and ticked; none = said in the warnings. quiet: the same apps, but the most-used working connection is taken without asking (a dropdown only on a tie). ask: the older card, asked before the skills for every app the project's recipes use. off: nothing is read or sent and Integra picks its own. Needs the API client to be allowed to list connections and recipes."
  },
  {
    "control_type": "text",
    "label": "manage_kb",
    "type": "string",
    "name": "manage_kb",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "manage_kb"
    },
    "hint": "Optional. on (the default) or off. on: the Manage card of a genie with no knowledge base has an Add knowledge base button. off: the card is as it was before, with no such button."
  },
  {
    "control_type": "text",
    "label": "kb_instructions",
    "type": "string",
    "name": "kb_instructions",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "kb_instructions"
    },
    "hint": "Optional. on (the default) or off. on: when a knowledge base is added from Manage, a 'check your knowledge base first' section is added to the genie's instructions in Workato (replaced, not repeated, if it is added again). Needs the API client to be allowed to edit genies. off: the instructions are left alone."
  },
  {
    "control_type": "text",
    "label": "plan_digest",
    "type": "string",
    "name": "plan_digest",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "plan_digest"
    },
    "hint": "Optional. on or off (the default: blank = off, as before). on: the console reads the project's recipes by API and gives Integra a short digest of them (the fields they select, set and use, each step, each condition) in the plan task, so Integra does not have to read them with recipe_get, whose answer is often too big for it to open. Needs the API client to be allowed to read recipes. off: Integra reads the recipes itself, as before."
  }
]